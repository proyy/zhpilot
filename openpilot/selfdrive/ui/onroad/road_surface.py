"""Depth and material rendering for the measured road geometry."""
import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.onroad.hud_renderer import AMBER, GLASS, label, line
from openpilot.selfdrive.ui.onroad.reality_car import draw_car
from openpilot.selfdrive.ui.onroad.reality_scene import Projection, Scene, clipped_path
from openpilot.selfdrive.ui.onroad.render_backend import Backdrop, Motion, skyline
from openpilot.system.ui.lib.multilang import tr

_BACKGROUND = Backdrop()


def _bands(y, xs, inks):
  """Join neighbouring columns with shared vertices and per-vertex RGBA."""
  vertices = np.empty((len(y)*2, 2), np.float32)
  vertices[:, 1] = np.repeat(y, 2)
  colors = np.empty(len(vertices), np.uint32)
  rl.cpu.target_raylib()
  for i in range(len(xs)-1):
    vertices[::2, 0], vertices[1::2, 0] = xs[i], xs[i+1]
    colors[::2], colors[1::2] = inks[i], inks[i+1]
    rl.cpu.triangles(vertices, colors, rl.cpu.TRIANGLE_STRIP)


def _route(rect, proj, scene, active, distance=0.):
  path = clipped_path(scene)
  if len(path) < 2:
    return
  # Clip at the first crest. Join the two projected boundaries at the same
  # screen height so the ribbon also follows a banked or sloping road.
  strip = proj.ribbon(path, .78, path=True)
  left, right = strip[:len(path)], strip[len(path):][::-1]
  folds = np.flatnonzero((np.diff(left[:, 1]) >= 0) | (np.diff(right[:, 1]) >= 0))
  if folds.size:
    left, right = left[:folds[0]+1], right[:folds[0]+1]
  y0 = max(left[-1, 1], right[-1, 1], proj.horizon + rect.height*(.02 if proj.transform is None else .078))
  y1 = min(left[0, 1], right[0, 1], rect.y + rect.height)
  if y1-y0 < 3:
    return

  y = np.unique(np.concatenate((left[:, 1], right[:, 1], np.linspace(y0, y1, 56))))
  y = y[(y >= y0) & (y <= y1)]
  lo, hi = (np.interp(y, side[::-1, 1], side[::-1, 0]) for side in (left, right))
  mid, radius = (lo+hi)/2, np.maximum(0., (hi-lo)/2)
  t = (y-y0)/(y1-y0)
  fade = np.minimum(1, np.minimum(t*13, (1-t)*13))

  def color(r, g, b, alpha):
    return (np.asarray(r, np.uint32) | (np.asarray(g, np.uint32) << 8) | (b << 16) |
            (np.clip(fade*alpha, 0, 255).astype(np.uint32) << 24))

  if active:
    meters = np.interp(y, left[::-1, 1], path[:len(left), 0][::-1])
    wave = np.maximum(0, np.cos((meters-distance*.5)*np.pi/10))**6
    core = color(13+wave*32, 165-81*t+wave*42, 255, 211+wave*35)
    edge = color(14, 197-62*t, 255, 231)
    rim = color(145, 243-41*t, 255, 240)
    # Diffuse light cast onto the pavement outside both edges.
    glow = color(4, 152, 255, 85+wave*27)
    clear = glow & 0xffffff
    _bands(y, (lo-radius*.54, lo, hi, hi+radius*.54), (clear, glow, glow, clear))
  else:
    core, edge, rim = color(165, 189, 212, 46), color(182, 207, 229, 75), color(211, 232, 248, 123)
  clear = rim & 0xffffff
  inner = np.maximum(0., radius - np.minimum(4., radius*.20))
  aa = np.minimum(radius-inner, 1.)
  _bands(y, (lo-aa, lo+aa, mid-inner, mid, mid+inner, hi-aa, hi+aa),
         (clear, rim, edge, core, edge, rim, clear))


def _marking(rect, proj, points, confidence, stops, distance=0.):
  # Sample at each measured point and at the opacity stops. Interpolate in the
  # image plane so adding a stop cannot bend a straight projected segment.
  center = proj.project(points)
  folds = np.flatnonzero(np.diff(center[:, 1]) >= 0)
  if folds.size:
    center = center[:folds[0]+1]
  if len(center) < 2:
    return
  xs, ys = center[::-1].T
  fades = rect.y + np.asarray(stops)*rect.height
  y = np.unique(np.concatenate((ys, fades)))
  y = y[(y >= max(ys[0], fades[0])) & (y <= min(ys[-1], fades[-1]))]
  if len(y) < 2:
    return
  # A subtle travelling variation in reflectance. The model has no
  # reliable solid/dashed classifier, so continuity is always preserved.
  sample = np.arange(-10 - (distance % 10), 121., 2.)
  sample = sample[(sample >= points[0, 0]) & (sample <= points[len(center)-1, 0])]
  fine = np.interp(sample, points[:len(center), 0], center[:, 1])
  y = np.unique(np.r_[y, fine[(fine >= y[0]) & (fine <= y[-1])]])
  meters = np.interp(y, ys, points[:len(center), 0][::-1])
  x = np.interp(y, ys, xs)
  edge = proj.project(points[:len(center)] + [0, .065, 0])
  width = np.interp(y, ys, (edge[:, 0]-center[:, 0])[::-1])
  # Analytic feather on both edges instead of several aliased polygons.
  # Subpixel lines in the distance lose opacity rather than breaking up.
  inner = np.maximum(.05, width-.85)
  outer = inner + 1.7
  alpha = np.interp(y, fades, [0, 1, 1, 0]) * confidence * np.clip(width/.9, 0, 1)
  alpha *= .89 + .11*np.cos((meters+distance)*np.pi/5)
  silver = np.uint32(0xfffaf5)
  paint = silver | ((alpha*239).astype(np.uint32) << 24)
  _bands(y, (x-outer, x-inner, x+inner, x+outer), (silver, paint, paint, silver))


def _edge(rect, proj, points, confidence, stops, motion):
  # Use a single projected contour for the verge, bevel and occlusion shadow.
  center = proj.project(points)
  folds = np.flatnonzero(np.diff(center[:, 1]) >= 0)
  if folds.size:
    center = center[:folds[0]+1]
  if len(center) < 2:
    return
  xs, ys = center[::-1].T
  y = np.unique(np.r_[ys, np.linspace(ys[0], ys[-1], 36)])
  x = np.interp(y, ys, xs)
  t = (y-rect.y) / rect.height
  fade = np.interp(t, stops, [0, 1, 1, 0]) * np.sqrt(confidence)
  side = 1 if np.interp(0., points[:, 0], points[:, 1]) > 0 else -1
  dx = side * np.maximum(1., proj.near_scale * .10 * (t-.22)/.74)
  outer = np.maximum(0, (rect.x+rect.width-x) if side > 0 else (x-rect.x))

  def tint(rgb, alpha):
    return np.uint32(rgb) | (np.uint32(fade*alpha) << 24)

  shoulder = 0x574738 if motion.dark else 0xffeee0
  lip = 0xb8a38b if motion.dark else 0xffffff
  outside = x + side*np.maximum(outer, abs(dx)*12)
  _bands(y, (x-2*dx, x, x+.95*dx, x+1.2*dx, x+2*dx, x+8*dx, outside),
         (0x1d150d, tint(0x1d150d, 180), tint(0x886d54, 198), tint(lip, 235),
          tint(shoulder, 236), tint(shoulder, 148), tint(shoulder, 225)))
  # Distance lattice outside the edge. One batched draw, no geometry in
  # missing regions. Do not imply the presence of a wall or guardrail.
  along = np.arange(-4.5-motion.distance % 1.5, 80, 1.5)
  along = along[(along >= points[0, 0]) & (along <= points[len(center)-1, 0])]
  if not len(along):
    return
  row = np.interp(along, points[:len(center), 0], center[:, 1])
  position = np.interp(row, ys, xs)
  size = proj.focal/(along + proj.back)
  across = np.arange(1., 21., 1.25)
  u = position[:, None] + side * size[:, None] * across
  valid = (u > rect.x) & (u < rect.x+rect.width)
  i, j = np.nonzero(valid)
  if not len(i):
    return
  centers = np.column_stack((u[i, j], row[i]))
  radii = np.clip(size[i]/37, .8, 3.6)
  vertices = centers[:, None, :] + radii[:, None, None] * np.array([[-1, 0], [0, -.62], [1, 0], [1, 0], [0, .62], [-1, 0]])
  alpha = np.interp(row[i], y, fade) * (105 - 4*j) * np.minimum(1., size[i]/38)
  colors = np.repeat(np.uint32(0xfff6ec) | (np.uint32(alpha) << 24), 6)
  rl.cpu.triangles(vertices.reshape(-1, 2).astype(np.float32), colors, rl.cpu.TRIANGLE_LIST)


def _traffic(rect, proj, scene):
  # Paint far to near irrespective of the order of radar hypotheses.
  markers = scene.markers if scene.markers is not None else scene.leads
  actors = [(lead, "lead") for lead in markers]
  actors.extend((v, v.body or ("van" if v.large else "sedan")) for v in scene.traffic)
  for lead, kind in sorted(actors, key=lambda entry: -entry[0].distance):
    z = np.interp(lead.distance, scene.path[:, 0], scene.path[:, 2]) if len(scene.path) else 0.
    px, py = proj.project(np.array([[lead.distance, lead.lateral, z]]), path=True)[0]
    width = {"truck": 2.46, "bus": 2.5, "van": 2.14}.get(kind, 1.86) * proj.focal / (lead.distance + proj.back)
    if rect.x - width < px < rect.x + rect.width + width and proj.horizon < py < rect.y + rect.height:
      draw_car(px, py, width, traffic=True, kind=kind, bearing=np.arctan2(lead.lateral, lead.distance + proj.back))
      if markers and lead is markers[0]:
        line(px-width*.38, py+5, px+width*.38, py+5, max(2., width*.034), rl.Color(129, 227, 255, 226))


def _verge(points):
  # Carry the nearest measured tangent past the body, fading it into the
  # dashboard. This extension is visual only and never applied to the path.
  if points[0, 0] > .8:
    return points
  far = min(points[-1, 0], points[0, 0]+5.)
  if far-points[0, 0] < 1:
    return points
  tangent = np.array([np.interp(far, points[:, 0], axis) for axis in points.T]) - points[0]
  tangent /= tangent[0]
  if abs(tangent[1]) > .22 or abs(tangent[2]) > .15:
    return points
  return np.vstack((points[0] - tangent*6, points))


def draw_ground(rect, proj: Projection, scene: Scene, motion: Motion, samples=None):
  _BACKGROUND.draw(rect, motion.dark)
  if samples is not None:
    skyline(rect, samples, motion)
  stops = [.252, .367, .695, .948]
  for points, confidence in scene.edges:
    _edge(rect, proj, _verge(points), confidence, stops, motion)
    if samples is not None:
      motion.roadside.draw(proj, points, confidence, samples, motion)
  for points, confidence in scene.lanes:
    level = confidence * (.65 if abs(points[0, 1]) > 3.4 else 1.)
    _marking(rect, proj, _verge(points), level, stops, motion.distance)


def draw_objects(rect, proj, scene, car, lateral_active, ratio, motion):
  _route(rect, proj, scene, lateral_active, motion.distance)
  _traffic(rect, proj, scene)
  width = proj.near_scale * proj.back / (proj.back - 3.6) * 1.94
  bottom = rect.y + rect.height * .854
  draw_car(proj.cx, bottom, width, car=car, ratio=ratio)
  for side, occupied in ((-1, car.leftBlindspot), (1, car.rightBlindspot)):
    if occupied:
      scale = min(rect.width/900, rect.height/1080, max(.1, (rect.width/2-width*.92-8)/207))
      for i in range(3):
        center = rl.Vector2(proj.cx+side*width*.36, bottom-width*.47)
        inner = width*(.29+i*.081)
        start = -30 if side > 0 else 150
        rl.draw_ring(center, inner, inner+width*.032, start, start+60, 20, rl.Color(255, 179, 46, 240-56*i))
      x = proj.cx + side * (width*.92 + 106*scale)
      y = bottom - width*.64
      rl.draw_rectangle_rounded(rl.Rectangle(x-101*scale, y, 202*scale, 64*scale), 1., 12, GLASS)
      label(x-92*scale, y, 184*scale, 64*scale, tr("Check left") if side < 0 else tr("Check right"), 30*scale, AMBER)


def draw_scene(rect, proj: Projection, scene: Scene, car, lateral_active: bool, ratio: float, motion: Motion, samples=None):
  draw_ground(rect, proj, scene, motion, samples)
  draw_objects(rect, proj, scene, car, lateral_active, ratio, motion)
