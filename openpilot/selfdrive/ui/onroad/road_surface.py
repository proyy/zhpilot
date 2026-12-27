"""Depth and material rendering for the measured road geometry."""
import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.onroad.hud_renderer import AMBER, GLASS, label, line
from openpilot.selfdrive.ui.onroad.reality_car import draw_car
from openpilot.selfdrive.ui.onroad.reality_scene import Projection, Scene, clipped_path
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.polygon import draw_polygon, Gradient


class Pavement:
  """A reusable road material with soft horizon falloff and fine asphalt grain."""
  def __init__(self, split):
    self.split = split
    self.texture = None

  def draw(self, rect, horizon):
    width, height = 768, 432
    texture = gui_app.rgba_texture("split" if self.split else "chase", width, height)
    if texture is not self.texture:
      # Only the finish is procedural. Markings and the limits of the road
      # are rendered separately from the actual model points.
      x = np.linspace(-1, 1, width, dtype=np.float32)
      y = np.linspace(0, 1, height, dtype=np.float32)[:, None]
      if self.split:
        stops = (0., .16, .22, .29, .52, .82, 1.)
        colors = [(34, 53, 74), (129, 151, 173), (176, 194, 209), (116, 133, 150),
                  (67, 83, 101), (42, 54, 69), (21, 31, 44)]
        alpha = 255
      else:
        stops = (0., .18, .48, .76, 1.)
        colors = [(147, 161, 175), (103, 118, 135), (65, 80, 97), (47, 59, 72), (25, 34, 46)]
        alpha = np.clip((y-.065)*3.6, 0, 1)
        alpha = 255 * alpha**2 * (3-2*alpha)
      rng = np.random.default_rng(46)
      grain = rng.standard_normal((height, width), dtype=np.float32)
      shade = (1-.36*x*x) * (1+.042*grain*y)
      pixels = np.empty((height, width, 4), np.uint8)
      for channel, values in enumerate(zip(*colors, strict=True)):
        pixels[:, :, channel] = np.interp(y, stops, values) * shade
      pixels[:, :, 3] = alpha
      rl.update_texture(texture, pixels)
      self.texture = texture
    start = rect.y if self.split else min(rect.y+.55*rect.height, max(rect.y+.20*rect.height, horizon-.055*rect.height))
    dest = rl.Rectangle(rect.x, start, rect.width, rect.height+rect.y-start)
    rl.draw_texture_pro(texture, rl.Rectangle(0, 0, width, height), dest, rl.Vector2(0, 0), 0, rl.WHITE)


_PAVEMENT = (Pavement(False), Pavement(True))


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


def _route(rect, proj, scene, active):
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

  y = np.unique(np.concatenate((left[:, 1], right[:, 1], np.linspace(y0, y1, 12))))
  y = y[(y >= y0) & (y <= y1)]
  lo, hi = (np.interp(y, side[::-1, 1], side[::-1, 0]) for side in (left, right))
  mid, radius = (lo+hi)/2, np.maximum(0., (hi-lo)/2)
  t = (y-y0)/(y1-y0)
  fade = np.minimum(1, np.minimum(t*6, (1-t)*2.7))

  def color(r, g, b, alpha):
    return r | (np.asarray(g, dtype=np.uint32) << 8) | (b << 16) | ((fade*alpha).astype(np.uint32) << 24)

  if active:
    core = color(12, 166-60*t, 255, 133)
    edge = color(19, 185-52*t, 255, 182)
    rim = color(117, 229-49*t, 255, 204)
  else:
    core = edge = rim = color(188, 209, 226, 62)
  clear = rim & 0xffffff
  inner = np.maximum(0., radius-2.5)
  _bands(y, (lo-1., lo+1., mid-inner, mid, mid+inner, hi-1., hi+1.),
         (clear, rim, edge, core, edge, rim, clear))


def _marking(rect, proj, points, confidence, stops):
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
  x = np.interp(y, ys, xs)
  edge = proj.project(points[:len(center)] + [0, .048, 0])
  width = np.interp(y, ys, (edge[:, 0]-center[:, 0])[::-1])
  # Analytic feather on both edges instead of several aliased polygons.
  # Subpixel lines in the distance lose opacity rather than breaking up.
  inner = np.maximum(.05, width-.85)
  outer = inner + 1.7
  alpha = np.interp(y, fades, [0, 1, 1, 0]) * confidence * np.clip(width/.9, 0, 1)
  silver = np.uint32(0xfff6ed)
  paint = silver | ((alpha*239).astype(np.uint32) << 24)
  _bands(y, (x-outer, x-inner, x+inner, x+outer), (silver, paint, paint, silver))


def _edge(rect, proj, points, confidence, stops):
  # A shaded shoulder on the outside of a detected road edge. Its inner lip
  # follows the measured contour; no adjacent lanes are extrapolated.
  outside = 1 if points[0, 1] > 0 else -1
  upper = points + [0., outside*.14, -.1]
  for first, last, tint, opacity in ((points, upper, (105, 146, 174), 125),
                                     (upper, upper + [0, outside*.6, 0], (32, 49, 68), 160),
                                     (upper, upper + [0, outside*.065, 0], (194, 218, 235), 175)):
    color = rl.Color(*tint, round(confidence*opacity))
    fade = Gradient((0, 0), (0, 1), [rl.BLANK, color, color, rl.BLANK], stops)
    draw_polygon(rect, proj.project(np.vstack((first, last[::-1]))), gradient=fade)


def draw_scene(rect, proj: Projection, scene: Scene, car, lateral_active: bool, ratio: float):
  split = proj.transform is None
  _PAVEMENT[split].draw(rect, proj.horizon)
  # Fade the projected markings out before they cross live traffic at the horizon.
  start = np.clip((proj.horizon - rect.y) / rect.height + (.015 if split else .092), .12, .6)

  stops = [start, start+.105, .74, .966]
  for points, confidence in scene.edges:
    _edge(rect, proj, points, confidence, stops)
  for points, confidence in scene.lanes:
    # Low-contrast outer context. The two nearest lines read at a glance.
    level = confidence * (.46 if abs(points[0, 1]) > 3.4 else 1.)
    _marking(rect, proj, points, level, stops)
  _route(rect, proj, scene, lateral_active)

  for lead in reversed(scene.leads):
    z = np.interp(lead.distance, scene.path[:, 0], scene.path[:, 2]) if len(scene.path) else 0.
    px, py = proj.project(np.array([[lead.distance, lead.lateral, z]]), path=True)[0]
    if rect.x + 16 < px < rect.x + rect.width - 16 and rect.y < py < rect.y + rect.height:
      w = max(24., 1.84 * proj.focal / (lead.distance + proj.back))
      if split:
        # Both hypotheses use the same neutral proxy; radar provides no class or brake lights.
        draw_car(px, py, w, traffic=True)
      # A short ground marker leaves the actual lead car visible on live video.
      for side in (-1, 1):
        color = rl.Color(170, 235, 255, 246)
        end = px + side*w*.59
        line(px+side*w*.18, py+7, end, py+7, 5, color)
        line(end, py+7, end, py-4, 5, color)

  width = proj.near_scale * (1.65 if split else 1.95)
  bottom = rect.y + rect.height * .925
  draw_car(proj.cx, bottom, width, car=car, ratio=ratio)
  for side, occupied in ((-1, car.leftBlindspot), (1, car.rightBlindspot)):
    if occupied:
      x = proj.cx + side * (width*.59 + 109)
      rl.draw_rectangle_rounded(rl.Rectangle(x-101, bottom-174, 202, 64), .6, 12, GLASS)
      label(x-92, bottom-174, 184, 64, tr("Check left") if side < 0 else tr("Check right"), 30, AMBER)
