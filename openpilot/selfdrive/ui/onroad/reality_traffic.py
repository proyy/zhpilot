"""Local, display-only multi-vehicle detection. Nothing here publishes to the driving stack."""
from dataclasses import dataclass
from queue import Empty, Queue
from threading import Event, Thread
import time

import numpy as np

from openpilot.common.realtime import drop_realtime
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.ui.onroad.reality_scene import Lead
from openpilot.selfdrive.ui.panorama.live import copy_nv12, display_cv

MAX_AGE = .30


@dataclass(frozen=True)
class Vehicle:
  distance: float
  lateral: float
  large: bool
  score: float
  box: tuple[float, ...] = ()
  body: str = ""


def locate(box, score, large, inverse, height, category=0):
  """Estimate a road contact in metres. Bound monocular pitch errors using apparent width."""
  x, y, w, h = box
  if not (w > 0 and h > 0 and 0 <= score <= 1):
    return None
  rays = np.array([[x, y+h, 1.], [x+w, y+h, 1.]]) @ inverse.T
  if not np.isfinite(rays).all() or np.min(rays[:, 0]) <= .1:
    return None
  rays /= rays[:, :1]
  _, slope, down = rays.mean(axis=0)
  angle = abs(rays[1, 1] - rays[0, 1])
  if angle < .012 or down < -.002 or not .4 < height < 3.:
    return None
  width_range = (2.30 if large else 1.84) / angle
  ground = height / max(.001, down)
  if not .36 < ground / width_range < 4.5:
    return None
  # Small boxes have noisy tyre contact rows. At close range, favour contact.
  blend = np.clip(22 / width_range, .42, .72)
  depth = width_range + blend * np.clip(ground - width_range, -.38*width_range, .38*width_range)
  if not 3 < depth < 150 or abs(depth*slope) > 16:
    return None
  body = ""
  # A close off-axis view includes a long side panel. Account for
  # this apparent width only when the detector identifies a lorry.
  if large and (h > w*1.12 or (category == 7 and abs(slope) > .13 and h > w*.72)):
    body = {5: "bus", 7: "truck"}.get(category, "")
  return Vehicle(float(depth), float(depth*slope), bool(large), float(score), tuple(box), body)


class Detector:
  def __init__(self):
    from openpilot.selfdrive.ui.panorama.foreground import Foreground
    self.cv = display_cv()
    self.model = Foreground()

  def detect(self, y, uv, matrix, height):
    cv = self.cv
    h, w = y.shape
    if min(h, w) < 64 or not np.isfinite(matrix).all() or matrix[2, 0] < .5:
      return []
    try:
      inverse = np.linalg.inv(matrix)
    except np.linalg.LinAlgError:
      return []
    vx, vy = matrix[:2, 0] / matrix[2, 0]
    # Full width for adjacent traffic and a second, higher resolution crop of
    # the vanishing region. Both fit in one pass through the 640-square net.
    # Use angular coverage so distant cars remain resolvable on wide
    # cameras. Full-width detections still cover close, adjacent traffic.
    crop_w = int(np.clip(abs(matrix[0, 1])*.315, .22*w, .5*w)) & ~1
    crop_h = min(h, int(crop_w*.4)) & ~1
    x = int(np.clip(vx-crop_w/2, 0, w-crop_w)) & ~1
    top = int(np.clip(vy-crop_h*.56, 0, h-crop_h)) & ~1
    canvas = self.model.canvas
    canvas.fill(114)
    tiles = ((0, 360, 0, 0, w, h), (376, 256, x, top, crop_w, crop_h))
    for row, rows, left, start, tw, th in tiles:
      gray = cv.resize(y[start:start+th, left:left+tw], (640, rows), interpolation=cv.INTER_AREA)
      chroma = cv.resize(uv[start//2:(start+th)//2, left//2:(left+tw)//2], (320, rows//2), interpolation=cv.INTER_AREA)
      canvas[row:row+rows] = cv.cvtColorTwoPlane(gray, chroma, cv.COLOR_YUV2BGR_NV12)
    self.model.net.setInput(cv.dnn.blobFromImage(canvas))
    pred = self.model.net.forward()[0]
    labels = np.argmax(pred[:, 5:], axis=1)
    scores = pred[:, 4] * pred[np.arange(len(labels)), 5+labels]
    valid = (scores >= .34) & np.isin(labels, (2, 5, 7))
    p, g = pred[valid], self.model.grid[valid]
    size = np.exp(np.clip(p[:, 2:4], -8, 8))*g[:, 2:]
    xy = (p[:, :2]+g[:, :2])*g[:, 2:] - size/2
    boxes, confidence, kinds = [], [], []
    for (u, v), (bw, bh), score, category in zip(xy, size, scores[valid], labels[valid], strict=True):
      row, rows, left, start, tw, th = tiles[int(v >= 376)]
      # Reject fragments cut by a tile boundary rather than turning them into
      # a small, distant vehicle in the larger scene.
      if not (1 < u and u+bw < 639 and row+1 < v and v+bh < row+rows-1 and bw >= 9 and bh >= 9 and .46 < bw/bh < 2.6):
        continue
      boxes.append([u*tw/640+left, (v-row)*th/rows+start, bw*tw/640, bh*th/rows])
      confidence.append(float(score))
      kinds.append(int(category))
    if not boxes:
      return []
    vehicles = []
    for i in np.ravel(cv.dnn.NMSBoxes(boxes, confidence, .34, .43))[:12]:
      vehicle = locate(boxes[i], confidence[i], kinds[i] != 2, inverse, height, kinds[i])
      if vehicle is not None:
        vehicles.append(vehicle)
    return vehicles


@dataclass
class Track:
  vehicle: Vehicle
  seen: float
  hits: int = 1
  votes: int = 0
  last_body: str = ""
  received: float | None = None


def overlap(a, b):
  """Compare actual image footprints before merging nearby depth estimates."""
  if not a.box or not b.box:
    return 0.
  x, y, w, h = a.box
  u, v, bw, bh = b.box
  area = max(0., min(x+w, u+bw)-max(x, u)) * max(0., min(y+h, v+bh)-max(y, v))
  return area / min(w*h, bw*bh)


def association(car, prior):
  """Select tracks in image space as well as on the estimated ground plane."""
  dx = (car.distance-prior.distance) / max(4., .30*car.distance)
  dy = (car.lateral-prior.lateral) / max(1.1, .021*car.distance)
  cost = dx*dx + dy*dy
  if car.box and prior.box:
    x, y, w, h = car.box
    u, v, bw, bh = prior.box
    # Two distant vehicles may have almost identical estimated ranges but
    # separate image centres. A label change can also perturb the range.
    du = (2*(x-u)+w-bw)/(w+bw)
    dv = (2*(y-v)+h-bh)/(h+bh)
    cost = .58*cost + 1.4*du*du + dv*dv - .25*overlap(car, prior)
  return cost


class Tracker:
  def __init__(self):
    self.tracks = []

  def update(self, observations, stamp, received=None):
    # A missed detection must not acquire a new receipt time when the
    # remaining cars are published. Bound age on both clocks per object.
    pending = [t for t in self.tracks if 0 < stamp-t.seen < MAX_AGE and
               (received is None or t.received is None or 0 <= received-t.received < MAX_AGE)]
    # Order every candidate pair by geometry, independent of detector
    # confidence order. Each observation and old track can be used once.
    pairs = sorted((association(obs, t.vehicle), i, j)
                   for i, obs in enumerate(observations) for j, t in enumerate(pending))
    matches = {}
    used = set()
    for cost, i, j in pairs:
      if cost > 1:
        break
      if i not in matches and j not in used:
        matches[i] = pending[j]
        used.add(j)

    matched = []
    for i, obs in enumerate(observations):
      track = matches.get(i)
      if track is None:
        matched.append(Track(obs, stamp, 1, 1 if obs.large else -1, obs.body, received))
        continue
      prev = track.vehicle
      a = 1-np.exp(-(stamp-track.seen)/(.14 + min(prev.distance, 105)*.001))
      votes = max(-4, min(4, track.votes + (1 if obs.large else -1)))
      large = prev.large if abs(votes) < 2 else votes > 0
      # Retain the established body through isolated changes of class.
      body = prev.body if large and track.hits >= 2 else ""
      if large and obs.body and obs.body == track.last_body:
        body = obs.body
      factor = 1. if obs.large == large else (1.15 if large else 1/1.15)
      vehicle = Vehicle(min(150., prev.distance+a*(obs.distance*factor-prev.distance)),
                        prev.lateral+a*(obs.lateral*factor-prev.lateral), large, obs.score, obs.box, body)
      matched.append(Track(vehicle, stamp, track.hits+1, votes, obs.body, received))
    self.tracks = matched + [t for j, t in enumerate(pending) if j not in used and t.hits >= 2 and stamp-t.seen < .24]
    return tuple(t for t in self.tracks if t.hits >= 2)


def visible(tracks, stamp, now=None):
  # Suppress overlapping fragments from the two crops before removing
  # matches for the fused leads, or a duplicate of a lead can survive.
  cars = []
  for track in sorted(tracks, key=lambda t: (t.seen, t.vehicle.score), reverse=True):
    if now is not None and track.received is not None and not 0 <= now-track.received < MAX_AGE:
      continue
    car = track.vehicle
    if 0 <= stamp-track.seen < MAX_AGE and not any(overlap(car, c) > .65 for c in cars):
      cars.append(car)
  return cars


def place_vehicles(cars, leads):
  """Associate one camera track per fused lead. Keep range and source data intact."""
  remaining = list(cars)
  markers = []
  for lead in leads:
    # The two fusion hypotheses can include the same model observation
    # with and without a radar range. Keep a single marker in that case.
    if lead.vision_only and any(m.vision and abs(m.vision[0]-lead.distance) < 4. and
                                abs(m.vision[1]-lead.lateral) < .85 for m in markers):
      continue
    marker = lead
    best = None
    if lead.vision:
      x, y = lead.vision
      # Correct the sprite bearing only with agreement between the
      # associated model observation and one unambiguous image track.
      matches = [c for c in remaining if abs(c.distance-x) < max(4., .25*x) and abs(c.lateral-y) < 1.]
      if len(matches) == 1 and abs(y-lead.lateral) < .05*lead.distance+.65:
        best = matches[0]
        marker = Lead(lead.distance, y, lead.vision)
    if best is None:
      def error(car, lead=lead):
        dx = abs(car.distance-lead.distance) / max(5., .34*car.distance)
        dy = abs(car.lateral-lead.lateral) / 1.9
        return max(dx, dy) + .05*min(dx, dy)
      candidate = min(remaining, key=error, default=None)
      if candidate is not None and error(candidate) < 1.:
        best = candidate
    if best is not None:
      remaining.remove(best)
    markers.append(marker)
  return markers, remaining


class LiveTraffic:
  def __init__(self, stream):
    self.stream = stream
    self.closed = Event()
    self.queue = Queue(maxsize=1)
    self.latest = None
    self.last = 0.
    self.failed = False
    self.missing = False
    self.thread = Thread(target=self._run, name="sr-traffic", daemon=True)
    self.thread.start()

  def close(self):
    self.closed.set()
    self.latest = None

  def read(self, frame, matrix, height, stamp, now):
    if self.failed or self.closed.is_set():
      return []
    if stamp <= 0 or not np.isfinite(stamp) or not np.isfinite(now):
      return []
    if stamp-self.last >= .085:
      self.last = stamp
      try:
        self.queue.get_nowait()
      except Empty:
        pass
      self.queue.put_nowait((stamp, now, matrix, height, *copy_nv12(frame)))
    latest = self.latest
    if latest is None or not 0 <= now-latest[0] < MAX_AGE:
      return []
    return visible(latest[1], stamp, now)

  def _run(self):
    try:
      drop_realtime()
      detector, tracker = Detector(), Tracker()
      while not self.closed.is_set():
        try:
          stamp, now, matrix, height, y, uv = self.queue.get(timeout=.5)
        except Empty:
          continue
        if self.closed.is_set() or time.monotonic()-now >= MAX_AGE:
          continue
        tracks = tracker.update(detector.detect(y, uv, matrix, height), stamp, now)
        if not self.closed.is_set():
          self.latest = now, tracks
    except FileNotFoundError:
      self.missing = self.failed = True
    except Exception:
      self.failed = True
      self.latest = None
      cloudlog.exception("SR traffic detection unavailable")
