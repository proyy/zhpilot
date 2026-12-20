"""Causal RGB view synthesis. Ground and facades are proxies, not measured scene depth."""
from dataclasses import dataclass
import math

import cv2
import numpy as np

from openpilot.selfdrive.ui.panorama.foreground import obscured
from openpilot.selfdrive.ui.panorama.weights import verified, model_path

WIDTH, CHASE_H, STRIP_H = 640, 320, 160
SOURCE_W, SOURCE_H = 640, 360
SLOTS = 34
MAX_AGE = 2.8
MAX_GAP = 0.45
# The direction of each pixel is independent of its provenance.
MISSING, GENERATED, HISTORY, CURRENT = 0, 1, 2, 3


@dataclass(frozen=True)
class Sample:
  timestamp: float
  speed: float
  yaw_rate: float  # rad/s, positive to left
  height: float
  matrix: np.ndarray  # calibrated road (forward,right,down) -> normalized camera UV
  rgb: np.ndarray


@dataclass(frozen=True)
class Panorama:
  timestamp: float
  rgb: np.ndarray
  source: np.ndarray


class Generator:
  """RGB, NCHW, mask 255 means known. The network never writes a measured pixel."""
  def __init__(self):
    path = model_path("migan.onnx")
    if not verified(path):
      raise FileNotFoundError("Missing or incorrect MI-GAN model")
    self.net = cv2.dnn.readNetFromONNX(str(path))

  def __call__(self, rgb, known):
    self.net.setInput(np.ascontiguousarray(rgb.transpose(2, 0, 1)[None]), "image")
    self.net.setInput(np.ascontiguousarray(known[None, None]), "mask")
    return self.net.forward()[0].transpose(1, 2, 0).copy()


def _geometry():
  # Perspective chase and a cylindrical 360-degree band share one reconstructed scene.
  # The two surfaces meet along the road shoulder. No side or rear camera is assumed.
  u = (np.arange(WIDTH, dtype=np.float32) + 0.5) / WIDTH - 0.5
  v = (np.arange(CHASE_H, dtype=np.float32)[:, None] + 0.5) / CHASE_H
  a = 2 * np.pi * u
  elevation = np.deg2rad((np.arange(STRIP_H, dtype=np.float32)[:, None] + 0.5) * (90 / STRIP_H) - 28)
  views = [(1., u / 0.59, (v - 0.245) / 1.18, -10.4, 3.85),
           (np.cos(a), np.sin(a), np.tan(elevation), -1.4, 3.3)]
  xyz = []
  for dx, dy, down, eye, height in views:
    t = np.minimum(height / np.maximum(down, 0.001), 9.5 / np.maximum(abs(dy), 0.001))
    t = np.minimum(t, 42.)
    xyz.append(np.stack(np.broadcast_arrays(eye + dx*t, dy*t, height - down*t), axis=-1))
  return np.concatenate(xyz).astype(np.float32).transpose(2, 0, 1).copy()


class Reconstructor:
  def __init__(self, generator, foreground):
    self.foreground = foreground
    self.generator = generator
    self.x, self.y, self.z = _geometry()
    self.atlas = np.empty((SLOTS * SOURCE_H, SOURCE_W, 3), np.uint8)
    self.valid = np.zeros(self.atlas.shape[:2], np.uint8)
    self.reset()

  def reset(self):
    self.poses: list[tuple] = []
    self.distance = self.forward = self.right = self.heading = 0.
    self.previous: Panorama | None = None
    self.slot = 0

  def observe(self, sample: Sample):
    t, speed, rate = sample.timestamp, sample.speed, sample.yaw_rate
    if (not all(map(math.isfinite, (t, speed, rate))) or not 0 <= speed <= 80 or abs(rate) > 1.5 or not 0.4 < sample.height < 3 or
        sample.matrix.shape != (3, 3) or not np.isfinite(sample.matrix).all() or sample.matrix[2, 0] <= 0.1 or
        sample.matrix[0, 1] <= 0.01 or abs(np.linalg.det(sample.matrix)) < 1e-6 or
        sample.rgb.shape != (SOURCE_H, SOURCE_W, 3) or sample.rgb.dtype != np.uint8):
      self.reset()
      raise ValueError("Invalid camera or ego motion")
    if self.poses:
      dt = t - self.poses[0][0]
      if not 0 < dt <= MAX_GAP or abs(rate) > 0.45:
        self.reset()
      else:
        ds = (speed + self.last_speed) * 0.5 * dt
        turn = -(rate + self.last_rate) * 0.5 * dt
        self.distance += ds
        self.forward += math.cos(self.heading + turn/2) * ds
        self.right += math.sin(self.heading + turn/2) * ds
        self.heading += turn
    self.last_speed, self.last_rate = speed, rate
    # Keep one current image and distance-spaced keyframes. Never retain a VisionIPC view.
    if len(self.poses) >= 2 and self.distance - self.poses[1][1] < 0.85:
      self.poses.pop(0)
    else:
      self.slot = (self.slot + 1) % SLOTS
    row = self.slot * SOURCE_H
    self.atlas[row:row+SOURCE_H] = sample.rgb
    self.boxes = self.foreground.detect(sample.rgb)
    visible = self.valid[row:row+SOURCE_H]
    self.blocked = obscured(sample.rgb)
    visible.fill(0 if self.blocked else 1)
    for x0, y0, x1, y1 in self.boxes:
      visible[y0:y1, x0:x1] = 0
    pose = (t, self.distance, self.forward, self.right, self.heading, sample.height, sample.matrix.copy(), row)
    self.poses = [pose] + [p for p in self.poses if p[-1] != row and t - p[0] < MAX_AGE and self.distance - p[1] < 40
                           and abs(self.heading - p[4]) < 0.33]

  def project(self):
    t, _, _, _, _, h, matrix, _ = self.poses[0]
    transforms, rows, ds = [], [], []
    for _, distance, x, y, yaw, cam_h, k, row in self.poses:
      c, s = math.cos(self.heading - yaw), math.sin(self.heading - yaw)
      dx, dy = self.forward - x, self.right - y
      tx = math.cos(yaw)*dx + math.sin(yaw)*dy
      ty = -math.sin(yaw)*dx + math.cos(yaw)*dy
      transforms.append(k @ np.array([[c, -s, 0, tx], [s, c, 0, ty], [0, 0, -1, cam_h]]))
      rows.append(row)
      ds.append(self.distance - distance)
    # Pick the most recent camera likely to contain the surface sample. Crop out the bonnet.
    horizon = float(np.clip(matrix[1, 0] / matrix[2, 0], 0.32, 0.70))
    fx, fy = np.linalg.norm(matrix[:2, 1:], axis=1).astype(np.float32)
    needed = np.maximum(np.abs(self.y) * fx / 0.44, np.maximum((h - self.z) / (0.785 - horizon), (self.z - h) / (horizon - 0.05)) * fy)
    # Choose a common keyframe for upright surfaces to avoid slicing a building into vertical strips.
    wall = (self.z > 0.05) & (np.abs(self.y) > 9.4)
    needed[wall] = self.x[wall] + min(ds[-1], 25.)
    idx = np.searchsorted(ds, needed - self.x).clip(max=len(ds) - 1).astype(np.uint8)
    coeff = np.array(transforms, dtype=np.float32).transpose(1, 2, 0)
    def component(i, pick=idx, x=self.x, y=self.y, z=self.z):
      a, b, c, d = coeff[i]
      return a[pick]*x + b[pick]*y + c[pick]*z + d[pick]
    depth = component(2)
    inv = 1 / np.maximum(depth, 0.05)
    u, v = component(0)*inv, component(1)*inv
    seen = (depth > 0.5) & (u > 0.01) & (u < 0.99) & (v > 0.01) & (v < 0.84)
    # The back of a facade was never seen. Rear road texture can come from history.
    visible_side = (self.x > -2) | (self.z < 0.02)
    seen &= visible_side
    uv_y = v*SOURCE_H + np.array(rows, dtype=np.float32)[idx]
    seen &= cv2.remap(self.valid, u*SOURCE_W, uv_y, cv2.INTER_NEAREST) != 0
    rgb = cv2.remap(self.atlas, u*SOURCE_W, uv_y, cv2.INTER_LINEAR)
    # A road patch occluded by a moving object may be visible in an earlier observation.
    for step in (3, 8, 14):
      pending = np.where(~seen & visible_side & (idx + step < len(rows)))
      if not len(pending[0]):
        break
      pick = idx[pending] + step
      xyz = self.x[pending], self.y[pending], self.z[pending]
      z = component(2, pick, *xyz)
      x1 = (component(0, pick, *xyz)/np.maximum(z, 0.1)*SOURCE_W).astype(int)
      y1 = (component(1, pick, *xyz)/np.maximum(z, 0.1)*SOURCE_H).astype(int)
      ok = (z > 0.5) & (x1 >= 4) & (x1 < SOURCE_W-4) & (y1 >= 4) & (y1 < 0.84*SOURCE_H)
      cols, lines = x1[ok], y1[ok] + np.asarray(rows)[pick[ok]]
      good = self.valid[lines, cols] != 0
      dst = tuple(axis[ok][good] for axis in pending)
      rgb[dst] = self.atlas[lines[good], cols[good]]
      seen[dst] = True
      idx[dst] = pick[ok][good]
    rgb[~seen] = 0
    provenance = np.where(seen, np.where(idx == 0, CURRENT, HISTORY), MISSING).astype(np.uint8)
    return Panorama(t, rgb, provenance)

  def _current_objects(self, rgb, source):
    # Put upright cutouts from the *current frame only* back at their estimated contacts.
    _, _, _, _, _, h, matrix, row = self.poses[0]
    inv = np.linalg.inv(matrix)
    for x0, y0, x1, y1 in sorted(self.boxes, key=lambda box: box[3]):
      if y1 >= 353 or x1 <= x0 or y1 <= y0:
        continue
      ray = inv @ np.array([(x0+x1)/2/SOURCE_W, y1/SOURCE_H, 1.])
      if ray[2] <= 0.01:
        continue
      x, y, _ = ray * (h/ray[2])
      if not 1 < x < 100:
        continue
      scale = 0.59 * WIDTH / (x + 10.4)
      factor = scale * x / (SOURCE_W * matrix[0, 1])
      w, height = max(1, round((x1-x0)*factor)), max(1, round((y1-y0)*factor))
      left = int(WIDTH / 2 + scale*y - w/2)
      bottom = int(CHASE_H*0.245 + scale*3.85)
      if left < 0 or left+w > WIDTH or bottom < height or bottom > CHASE_H:
        continue
      roi = np.s_[bottom-height:bottom, left:left+w]
      rgb[roi] = cv2.resize(self.atlas[row+y0:row+y1, x0:x1], (w, height))
      source[roi] = CURRENT

  def render(self) -> Panorama:
    projection = self.project()
    rgb, source = projection.rgb, projection.source
    known = (source != MISSING).astype(np.uint8)*255
    # Shift the strip cut away from the rear so the network sees both sides of that seam.
    shift = WIDTH//4
    rgb[CHASE_H:] = np.roll(rgb[CHASE_H:], shift, axis=1)
    known[CHASE_H:] = np.roll(known[CHASE_H:], shift, axis=1)
    # Keep sky in the lower panorama from leaking into foreground road in the chase camera.
    spacer = np.repeat(rgb[CHASE_H-1:CHASE_H], 48, axis=0)
    road = self.atlas[self.poses[0][-1] + 260:self.poses[0][-1] + 285, 276:364]
    spacer[:] = np.median(road, axis=(0, 1))
    canvas = np.vstack((rgb[:CHASE_H], spacer, rgb[CHASE_H:]))
    valid = np.vstack((known[:CHASE_H], np.full(spacer.shape[:2], 255, np.uint8), known[CHASE_H:]))
    prediction = self.generator(canvas, valid)
    generated = np.vstack((prediction[:CHASE_H], prediction[CHASE_H+len(spacer):]))
    generated[CHASE_H:] = np.roll(generated[CHASE_H:], -shift, axis=1)
    rgb[CHASE_H:] = np.roll(rgb[CHASE_H:], -shift, axis=1)
    holes = source == MISSING
    if self.previous is not None and 0 < projection.timestamp - self.previous.timestamp < MAX_GAP:
      # Only denoise synthesized regions. The previous generator output is never sensor evidence.
      stable = holes & (self.previous.source == GENERATED)
      smooth = cv2.addWeighted(generated, 0.55, self.previous.rgb, 0.45, 0)
      rgb[stable] = smooth[stable]
      holes &= ~stable
    rgb[holes] = generated[holes]
    source[source == MISSING] = GENERATED
    self._current_objects(rgb, source)
    self.previous = projection
    return projection
