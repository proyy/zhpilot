"""One private, latest-frame-only reconstruction worker. No IPC publishers."""
from dataclasses import dataclass
from functools import cache
from queue import Empty, Queue
from threading import Event, Thread
import time

import numpy as np

from openpilot.common.realtime import drop_realtime
from openpilot.common.swaglog import cloudlog

MAX_DELAY = 0.65


@cache
def display_cv():
  # This is a process-wide setting. Do not reconfigure the thread pool
  # when a worker starts while another view is finishing inference.
  import cv2
  cv2.setNumThreads(3)
  return cv2


def mark_synthetic(rgb, mask):
  # Diagonal amber hatching identifies unknown pixels even in a paused frame.
  result = rgb.copy()
  rows, cols = np.nonzero(mask)
  stripe = (rows + cols) % 10 < 2
  where = rows[stripe], cols[stripe]
  result[where] = (result[where].astype(np.uint16)*2 + [255, 177, 58]) // 3
  return result


@dataclass(frozen=True)
class Preview:
  timestamp: float
  received: float
  rgb: np.ndarray
  history: int
  generated: int

  def fresh(self, timestamp, now):
    return 0 <= timestamp - self.timestamp < MAX_DELAY and 0 <= now - self.received < MAX_DELAY


def copy_nv12(frame):
  # Copy before releasing the VisionIPC frame. A producer may recycle its storage.
  h, w, stride, uv = frame.height, frame.width, frame.stride, frame.uv_offset
  if min(w, h) < 2 or w % 2 or h % 2 or stride < w or uv < stride*h:
    raise ValueError("Invalid NV12 geometry")
  data = frame.data
  y = np.ndarray((h, w), np.uint8, buffer=data, strides=(stride, 1))
  chroma = np.ndarray((h//2, w//2, 2), np.uint8, buffer=data, offset=uv, strides=(stride, 2, 1))
  return y.copy(), chroma.copy()


class LivePanorama:
  def __init__(self, stream):
    self.stream = stream
    self.queue: Queue = Queue(maxsize=1)
    self.closed = Event()
    self.latest: Preview | None = None
    self.failed = False
    self.missing = False
    self.last = 0.
    self.thread = Thread(target=self._run, name="panorama", daemon=True)
    self.thread.start()

  def close(self):
    self.closed.set()
    self.latest = None

  def submit(self, camera, wide, car, height, timestamp, now):
    if self.failed or self.closed.is_set() or timestamp <= self.last or timestamp - self.last < 0.045:
      return
    config = camera.device_camera.wide_road if wide else camera.device_camera.narrow_road
    if min(config.size) <= 0:
      raise ValueError("Missing camera geometry")
    matrix = config.intrinsics @ (camera.view_from_wide_calib if wide else camera.view_from_calib)
    matrix[0] /= config.width
    matrix[1] /= config.height
    item = (timestamp, now, float(car.vEgo), float(car.yawRate), height, matrix, *copy_nv12(camera.frame))
    try:
      self.queue.get_nowait()
    except Empty:
      pass
    self.queue.put_nowait(item)
    self.last = timestamp

  def _run(self):
    try:
      drop_realtime()
      cv2 = display_cv()
      from openpilot.selfdrive.ui.panorama.foreground import Foreground
      from openpilot.selfdrive.ui.panorama.reconstruction import HISTORY, GENERATED, SOURCE_H, SOURCE_W, Reconstructor, Sample, Generator
      scene = Reconstructor(Generator(), Foreground())
      next_render = 0.
      while not self.closed.is_set():
        try:
          t, received, speed, rate, height, matrix, y, uv = self.queue.get(timeout=1.)
        except Empty:
          break
        if self.closed.is_set() or time.monotonic() - received >= MAX_DELAY:
          continue
        gray = cv2.resize(y, (SOURCE_W, SOURCE_H), interpolation=cv2.INTER_AREA)
        chroma = cv2.resize(uv, (SOURCE_W//2, SOURCE_H//2), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColorTwoPlane(gray, chroma, cv2.COLOR_YUV2RGB_NV12)
        scene.observe(Sample(t, speed, rate, height, matrix, rgb))
        if scene.blocked or len(scene.poses) < 3 or scene.distance - scene.poses[-1][1] < 6:
          self.latest = None
          scene.previous = None
          continue
        if t < next_render or self.closed.is_set():
          continue
        view = scene.render()
        mask = view.source == GENERATED
        fraction = float(np.mean(mask))
        if fraction > 0.55:
          self.latest = None
        elif not self.closed.is_set():
          self.latest = Preview(t, received, mark_synthetic(view.rgb, mask), round(100*np.mean(view.source == HISTORY)), round(100*fraction))
        next_render = t + 0.25
    except FileNotFoundError:
      self.missing = self.failed = True
    except Exception:
      self.failed = True
      cloudlog.exception("Panorama unavailable")
    finally:
      self.close()
