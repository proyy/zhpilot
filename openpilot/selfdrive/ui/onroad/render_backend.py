"""Display materials, atmospheric lighting and camera-derived road shoulders."""
import math
import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.panorama.live import display_cv
from openpilot.system.ui.lib.application import gui_app


class Motion:
  """Advance material highlights by metres travelled, independent of display FPS."""
  def __init__(self):
    self.timestamp = None
    self.distance = 0.
    self.dark = False
    self.light = None
    self.roadside = Roadside()
    self.video = VideoStabilizer()
    self.sky = None
    self.sky_time = None

  def update(self, now, speed, light):
    dt = now - self.timestamp if self.timestamp is not None else 0.
    self.timestamp = now
    if not 0 <= dt < .4:
      self.distance = 0.
      self.roadside.history.clear()
      self.sky = None
    elif math.isfinite(speed) and 0.1 <= speed <= 100:
      self.distance = (self.distance + speed * dt) % 120
    if light >= 0:
      if self.light is None or not 0 <= dt < .4:
        self.light = light
      else:
        self.light += min(dt, 1.) * (light-self.light)
      self.dark = self.light < (18 if self.dark else 8)


def _landscape(dark, width, height):
  # A distant decorative skyline, kept entirely above the vanishing plane.
  # No road furniture, maps or traffic are synthesised by the backdrop.
  x = np.linspace(-1, 1, width, dtype=np.float32)
  y = np.linspace(0, 1, height, dtype=np.float32)[:, None]
  stops = (0, .13, .218, .249, .29, .46, .72, 1.)
  palette = ((11, 22, 43), (40, 62, 92), (90, 117, 146), (64, 89, 113),
             (43, 59, 79), (28, 39, 56), (21, 30, 44), (10, 17, 30)) if dark else (
             (161, 198, 232), (212, 232, 249), (250, 253, 255), (211, 224, 235),
             (151, 171, 192), (92, 110, 133), (66, 81, 102), (42, 54, 72))
  rng = np.random.default_rng(46)
  light = np.exp(-((x-.38)**2 * 4 + (y-.177)**2 * 72.0))
  grain = rng.standard_normal((height, width), dtype=np.float32)
  shade = grain * (1.1 + y*2) + (7 if dark else 22)*light - x*x*y*10
  # Three ridges blend into aerial haze. Fine noise is band-limited at the
  # final texture resolution so it stays still on software-rendered screens.
  for layer, count in enumerate((15, 11, 7)):
    ridge = np.zeros_like(x)
    for octave in range(6):
      knots = count * 2**octave
      ridge += np.interp(x, np.linspace(-1, 1, knots), rng.uniform(-1, 1, knots)) * (.028 / 2**octave)
    boundary = .196 + layer*.016 - .039*np.abs(x) + ridge
    shade -= np.clip((y-boundary)*600, 0, 1) * np.clip((.239-y)*16, 0, 1) * (14+layer*8)
  pixels = np.empty((height, width, 4), np.uint8)
  for c, values in enumerate(zip(*palette, strict=True)):
    pixels[:, :, c] = np.clip(np.interp(y, stops, values) + shade * (1.-.18*c), 0, 255)
  pixels[:, :, 3] = 255
  return pixels


class Backdrop:
  def __init__(self):
    self.textures = {}

  def draw(self, rect, dark):
    w, h = 896, 480
    texture = gui_app.rgba_texture("sr-night" if dark else "sr-day", w, h)
    if self.textures.get(dark) is not texture:
      rl.update_texture(texture, _landscape(dark, w, h))
      self.textures[dark] = texture
    rl.draw_texture_pro(texture, rl.Rectangle(0, 0, w, h), rect, rl.Vector2(0, 0), 0, rl.WHITE)


def ambient_light(camera, light):
  if light >= 0:
    return light
  # Single-camera hosts have no wideRoadCameraState exposure. Subsample
  # the current Y plane, avoiding the bonnet and isolated bright lamps.
  frame = getattr(camera, "frame", None)
  if frame is None or frame.stride < frame.width or min(frame.width, frame.height) < 8:
    return -1.
  try:
    plane = np.ndarray((frame.height, frame.width), np.uint8, buffer=frame.data, strides=(frame.stride, 1))
  except (TypeError, ValueError, BufferError):
    return -1.
  return max(0., (float(np.median(plane[:frame.height*3//4:16, ::16])) - 16)*.32)


def camera_samples(camera, wide):
  # Borrow only the current luminance plane, for this draw call. Never retain
  # a VisionIPC buffer or re-use an old frame after a stream change.
  frame = getattr(camera, "frame", None)
  if frame is None or frame.stride < frame.width or min(frame.height, frame.width) < 2:
    return None
  lens = camera.device_camera.wide_road if wide else camera.device_camera.narrow_road
  matrix = lens.intrinsics @ (camera.view_from_wide_calib if wide else camera.view_from_calib)
  if not np.isfinite(matrix).all():
    return None
  try:
    y = np.ndarray((frame.height, frame.width), np.uint8, buffer=frame.data, strides=(frame.stride, 1))
  except (TypeError, ValueError, BufferError):
    return None
  return y, matrix


class VideoStabilizer:
  """Estimate high-frequency image translation near the horizon, for video display only."""
  def __init__(self):
    self.previous = None
    self.stamp = 0.
    self.offset = np.zeros(2)

  def update(self, samples, stamp, yaw_rate):
    if samples is None or stamp <= 0:
      self.previous = None
      self.offset.fill(0.)
      return None
    if stamp == self.stamp and self.previous is not None:
      return tuple(self.offset)
    try:
      cv2 = display_cv()
    except ImportError:
      return None
    image, matrix = samples
    h, w = image.shape
    if min(h, w) < 64 or matrix[2, 0] < .5 or not np.isfinite(matrix).all():
      return None
    # Sample only the horizon band. Road texture rushing past the bonnet
    # and sky carry very little information about camera vibration.
    cy = int(np.clip(matrix[1, 0]/matrix[2, 0], h*.2, h*.8))
    radius = h//6
    current = cv2.resize(image[cy-radius:cy+radius], (384, 72), interpolation=cv2.INTER_AREA)
    previous, dt = self.previous, stamp-self.stamp
    self.previous, self.stamp = current, stamp
    if previous is None or not 0 < dt < .2:
      self.offset.fill(0.)
    else:
      delta = np.zeros(2)
      try:
        corners = cv2.goodFeaturesToTrack(previous, 64, .025, 10, blockSize=5)
        if corners is not None and len(corners) >= 8:
          new, status, error = cv2.calcOpticalFlowPyrLK(previous, current, corners, None, winSize=(13, 13), maxLevel=2)
          ok = (status.ravel() == 1) & (error.ravel() < 16)
          shifts = (new-corners)[ok, 0]
          if len(shifts) >= 8 and np.ptp(corners[ok, 0, 0]) > 96:
            median = np.median(shifts, axis=0)
            consistent = np.mean(np.abs(shifts-median) < 1.5, axis=0) > .55
            # Forward travel creates opposing horizontal motion on the
            # two sides of the image. Only correct a shared translation.
            x = corners[ok, 0, 0]
            left, right = shifts[x < 160, 0], shifts[x > 224, 0]
            consistent[0] = (consistent[0] and min(len(left), len(right)) >= 3 and
                             abs(np.median(left) - np.median(right)) < .8)
            delta = np.where(consistent, median, 0.) / [384, 72*h/(2*radius)]
      except cv2.error:
        self.previous = None
      # Pass through deliberate panning and large scene changes. A fixed
      # crop leaves room to absorb small impulses without pulsing the zoom.
      if not abs(yaw_rate) < .045 or abs(delta[0]) > .016:
        delta[0] = 0.
      else:
        # Small lateral flow is often parallax from neighbouring traffic.
        delta[0] = np.sign(delta[0])*max(0., abs(delta[0])-.0016)
      if abs(delta[1]) > .024:
        delta[1] = 0.
      self.offset = np.clip((self.offset+delta)*np.exp(-dt/.17), -.014, .014)
    return tuple(self.offset)


class Roadside:
  """A relief mesh at the two measured verges. Height is illustrative.

  Keep only short-lived, coarse light profiles in road coordinates. As a
  sample leaves the camera frustum it can finish passing the virtual eye.
  """
  def __init__(self):
    self.history = {}

  def draw(self, proj, points, confidence, samples, motion):
    image, matrix = samples
    h, w = image.shape
    if min(h, w) < 4 or matrix[2, 0] < .5 or points[-1, 0] < 6 or abs(points[0, 1]) < 1 or motion.timestamp is None:
      return
    # Determine the side once near ego. In a bend the right edge can pass
    # left of the camera centreline without changing which side is outside.
    sign = np.sign(points[0, 1])
    distance = np.arange(0., 100., .625)
    side, z = (np.interp(distance, points[:, 0], points[:, i]) for i in (1, 2))
    height = np.arange(.0, 7., .25)[:, None]
    wall = np.stack(np.broadcast_arrays(distance, side, z-height), axis=-1)
    pixels = wall @ matrix.T
    u, v = np.moveaxis(pixels[:, :, :2] / np.maximum(.1, pixels[:, :, 2:]), -1, 0)
    valid = (pixels[:, :, 2] > .1) & (u > 1) & (u < w-2) & (v >= 0) & (v < h) & (distance <= points[-1, 0]) & (distance > 2)
    u, v = np.clip(u, 1, w-2).astype(int), np.clip(v, 0, h-1).astype(int)
    values = (image[v, u].astype(np.float32)*2 + image[v, u-1] + image[v, u+1])*.25
    stamp = motion.timestamp
    age = np.where(valid, 0., 2.)
    if sign in self.history:
      last, odometer, old, times = self.history[sign]
      moved = (motion.distance-odometer) % 120
      if 0 <= stamp-last < .30 and moved < 12:
        # Warp the old profile by distance, blending only like-for-like
        # samples. Expire the unsighted near field within one second.
        q = np.arange(len(distance)) + moved/.625
        lower = np.minimum(q.astype(int), len(distance)-2)
        fraction = np.clip(q-lower, 0, 1)
        before = old[:, lower]*(1-fraction) + old[:, lower+1]*fraction
        old_age = np.where(fraction > 0, np.maximum(times[:, lower], times[:, lower+1]), times[:, lower])
        old_age += stamp-last
        reuse = (old_age < 1.) & (q < len(distance)-1)
        mix = np.where(valid, np.exp(-(stamp-last)/.13), 1.) * reuse
        values += (before-values)*mix
        age = np.where(valid, 0., old_age)
    self.history[sign] = stamp, motion.distance, values, age

    # The silhouette follows contrast above the road. Don't extrude sky or
    # infer object classes. The surface fades where input support ends.
    sky = max(80., float(np.median(image[:max(1, h//4):16, ::16])))
    support = np.clip((sky*.88-values)/44, 0, 1) * np.clip((1.-age)*3, 0, 1)
    elevation = np.sum(support, axis=0)*.25
    # Soften the end of the sampled surface before projecting. A hard
    # validity cut used to stretch one triangular face down to the road.
    elevation = np.convolve(elevation, [.05, .10, .20, .30, .20, .10, .05], mode="same")
    validity = np.clip((1.-age[:6].mean(axis=0))*3., 0, 1)
    fade = (validity * np.clip((points[-1, 0]-distance)/10, 0, 1) * np.clip((95-distance)/45, 0, 1)
            * np.clip(confidence*2.1, 0, 1) * np.clip(distance/7, 0, 1))
    if not fade.any():
      return
    # Sculpt the outer surface from vertical bands of the observed luma.
    # A brighter recessed band and a dark foot give the mesh depth while
    # keeping all silhouettes outside the current road boundary.
    level = np.minimum(.88, elevation*.47)
    n = len(distance)
    crest = np.maximum(level, elevation*.84)
    layers = np.linspace(1., 0., 13)[:, None]
    rise = level*.41 + layers*(crest-level*.41)
    band = np.minimum((rise*4).astype(int), len(height)-2)
    frac = rise*4-band
    signal = values[band, np.arange(n)]*(1-frac) + values[band+1, np.arange(n)]*frac
    shade = np.clip((signal-102)*.58, -46, 55)
    offsets = 1.02 + layers**2*1.49 + shade*.003
    gradient = np.array([58., 84., 105.]) + layers[:, :, None]*[84., 89., 87.]
    ink = gradient + shade[:, :, None]
    # Side lighting reveals variations along the surface without adding
    # invented landmarks, poles or obstacles.
    ink += np.clip(np.gradient(offsets, axis=1)*96, -20, 19)[:, :, None]
    # A narrow stepped bevel follows the actual edge under the relief.
    lip = np.array([[.8, .27], [.48, .67], [.32, 1.], [.13, .98], [.09, .89],
                    [.08, .74], [.13, .67], [.11, .32], [.04, .07], [.03, 0.]])
    colors = np.array([[49, 73, 97], [81, 107, 135], [150, 175, 196], [223, 236, 244], [115, 142, 166],
                       [80, 106, 131], [49, 68, 89], [97, 123, 146], [59, 78, 99], [27, 43, 61]])
    lit = np.clip((values[2]-82)*.26, -18, 24)
    ink = np.vstack((ink, colors[:, None, :] + lit[None, :, None]))
    rise = np.vstack((rise, lip[:, 1:]*level))
    offsets = np.vstack((offsets, np.broadcast_to(lip[:, :1], (len(lip), n))))
    xyz = np.stack(np.broadcast_arrays(distance, side+sign*offsets, z-rise), axis=-1)
    screen = proj.project(xyz.reshape(-1, 3)).astype(np.float32)
    rgba = np.empty((*xyz.shape[:2], 4), np.uint8)
    rgba[:, :, :3] = np.clip(ink*(.44 if motion.dark else 1.), 0, 255)
    opacity = np.r_[112, 178, np.full(len(layers)-2, 214), np.full(len(lip), 248)]
    rgba[:, :, 3] = opacity[:, None] * fade * np.clip(elevation, 0, 1)
    base = np.arange(len(rise)*n).reshape(-1, n)[:-1, :-1].ravel()
    idx = (base[:, None] + [0, n, 1, 1, n, n+1]).ravel()
    rl.cpu.target_raylib()
    rl.cpu.triangles(screen[idx], rgba.view(np.uint32).ravel()[idx], rl.cpu.TRIANGLE_LIST)


def skyline(rect, samples, motion):
  # Reproject the upper field of the same exposure above the virtual
  # horizon. Remove roll and fade out before the physical vanishing point
  # so road traffic is never repeated underneath the lead proxies.
  image, matrix = samples
  h, w = image.shape
  cols, rows = 448, 76
  if matrix[2, 0] < .5 or abs(matrix[0, 1]) < 1:
    return
  vx, vy = matrix[:2, 0] / matrix[2, 0]
  if not (0 < vx < w and 0 < vy < h):
    return
  u = np.linspace(0., 1., cols, dtype=np.float32)[None, :]
  v = np.linspace(0., 1., rows, dtype=np.float32)[:, None]
  src_x = vx + (2*u-1)*min(vx, w-vx)
  slope = (matrix[1, 1]-vy*matrix[2, 1]) / matrix[0, 1]
  src_y = vy + slope*(src_x-vx) - h*(.025+.36*(1-v))
  luma = image[np.clip(src_y, 0, h-1).astype(int), np.clip(src_x, 0, w-1).astype(int)]
  fade = np.clip((v-.17)*4, 0, 1)*np.clip((1-v)*6, 0, 1)
  # In dim surroundings, replace the decorative ridges with the observed
  # upper field. Retain high contrast under the instruments at the top.
  dim = np.clip((152. - np.median(luma[:rows//2, ::8]))/72., 0., 1.)
  alpha = fade * np.clip((212.-luma)*.88, 0, 144)
  alpha = np.maximum(alpha, dim * fade * np.clip(246.-luma*.65, 5, 224))
  data = np.empty((rows, cols, 4), np.uint8)
  data[:, :, :3] = (20, 37, 56) if motion.dark else (91, 122, 150)
  if motion.sky is not None and motion.sky_time is not None:
    dt = motion.timestamp-motion.sky_time
    if 0 <= dt < .4:
      alpha += (motion.sky-alpha)*np.exp(-dt/.16)
  motion.sky = alpha
  motion.sky_time = motion.timestamp
  data[:, :, 3] = alpha
  tex = gui_app.rgba_texture("sr-sky", cols, rows)
  rl.update_texture(tex, data)
  dst = rl.Rectangle(rect.x, rect.y, rect.width, rect.height*.242)
  rl.draw_texture_pro(tex, rl.Rectangle(0, 0, cols, rows), dst, rl.Vector2(0, 0), 0, rl.WHITE)
