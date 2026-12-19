#!/usr/bin/env python3
import itertools
import os
import threading
import time
from collections import deque

from msgq.visionipc import VisionIpcServer
from openpilot.cereal import messaging
from openpilot.cereal.visionipc import VisionStreamType
from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from openpilot.system.camerad.webcam.camera import Camera, Frame
from openpilot.system.camerad.webcam.devices import list_devices, resolve_devices

STREAMS = {
  "ROAD": ("narrowRoadCameraState", VisionStreamType.VISION_STREAM_NARROW_ROAD),
  "WIDE": ("wideRoadCameraState", VisionStreamType.VISION_STREAM_WIDE_ROAD),
  "DRIVER": ("cabinCameraState", VisionStreamType.VISION_STREAM_CABIN),
}
PERIOD_NS = 50_000_000
# modeld treats 25 ms as the boundary between successive 20 Hz pairs.
MAX_SKEW_NS = 24_000_000
MAX_AGE_NS = 2 * PERIOD_NS


def camera_requests():
  requests = {"ROAD": os.getenv("NARROW_ROAD_CAM") or os.getenv("ROAD_CAM") or "0"}
  for role in ("WIDE", "DRIVER"):
    if selector := os.getenv(f"{role}_CAM", "").strip():
      requests[role] = selector
  return requests


class FrameGroup:
  """One pair of road cameras, or one independent cabin stream."""
  def __init__(self, roles):
    self.frames = {role: deque(maxlen=2) for role in roles}
    self.lock = threading.Lock()
    self.next_at = 0
    self.frame_id = 0

  def push(self, role: str, frame: Frame | None):
    with self.lock:
      if frame is None:
        for queue in self.frames.values():
          queue.clear()
      else:
        self.frames[role].append(frame)

  def take(self, now: int):
    if now < self.next_at:
      return None
    with self.lock:
      for queue in self.frames.values():
        while queue and now - queue[0].sof > MAX_AGE_NS:
          queue.popleft()
      # Find a fresh pair, preferring close capture times. Never duplicate
      # a camera to fill a missing side, even during a disconnect.
      best = None
      for frames in itertools.product(*self.frames.values()):
        timestamps = [f.sof for f in frames]
        skew = max(timestamps) - min(timestamps)
        score = (skew, -min(timestamps))
        if skew <= MAX_SKEW_NS and (best is None or score < best[0]):
          best = (score, frames)
      if best is None:
        return None
      result = dict(zip(self.frames, best[1], strict=True))
      for role, frame in result.items():
        while self.frames[role].popleft() is not frame:
          pass

    if self.next_at == 0:
      self.next_at = now
    # Account for lost pairs across a stall, without a catch-up burst.
    skipped = (now - self.next_at + PERIOD_NS // 2) // PERIOD_NS
    self.next_at += (skipped + 1) * PERIOD_NS
    self.frame_id = (self.frame_id + 1 + skipped) & 0xffffffff
    return self.frame_id, result


class Camerad:
  def __init__(self, devices, name="camerad"):
    self.pm = messaging.PubMaster([STREAMS[role][0] for role in devices])
    self.vipc_server = VisionIpcServer(name)
    config = DEVICE_CAMERAS["pc", devices["ROAD"].sensor]
    self.cameras = {}
    roads = FrameGroup(role for role in devices if role != "DRIVER")
    self.groups = {role: FrameGroup([role]) if role == "DRIVER" else roads for role in devices}
    self.wake = threading.Event()
    self.stop = threading.Event()
    for role, dev in devices.items():
      size = config.cabin.size if role == "DRIVER" else config.narrow_road.size
      print(f"{role} {dev.source} {dev.name} uid:{dev.uid} -> {size}", flush=True)
      self.cameras[role] = Camera(role, dev, size)
      stride, y_height, _, length = get_nv12_info(*size)
      self.vipc_server.create_buffers_with_sizes(STREAMS[role][1], 8, *size, length, stride, stride * y_height)
    self.vipc_server.start_listener()

  def publish(self, frame_id: int, frames: dict[str, Frame]):
    for role, frame in frames.items():
      topic, stream = STREAMS[role]
      self.vipc_server.send(stream, frame.data, frame_id, frame.sof, frame.eof)
      dat = messaging.new_message(topic, valid=True)
      setattr(dat, topic, {"frameId": frame_id, "timestampSof": frame.sof, "timestampEof": frame.eof,
                           "sensor": self.cameras[role].device.sensor, "transform": [1., 0., 0., 0., 1., 0., 0., 0., 1.]})
      self.pm.send(topic, dat)

  def capture(self, cam: Camera):
    import cv2 as cv
    while not self.stop.is_set():
      try:
        for frame in cam.read_frames(self.stop):
          self.groups[cam.role].push(cam.role, frame)
          self.wake.set()
      except (cv.error, OSError) as exc:
        self.groups[cam.role].push(cam.role, None)
        print(f"{cam.role} disconnected, retrying in 1 s ({exc})", flush=True)
        self.stop.wait(1.)

  def run(self):
    threads = [threading.Thread(target=self.capture, args=(cam,), daemon=True) for cam in self.cameras.values()]
    for thread in threads:
      thread.start()
    groups = set(self.groups.values())
    try:
      while not self.stop.is_set():
        self.wake.clear()
        if not all(thread.is_alive() for thread in threads):
          raise RuntimeError("Webcam capture thread terminated")
        for group in groups:
          if result := group.take(time.monotonic_ns()):
            self.publish(*result)
        now = time.monotonic_ns()
        delay = min((g.next_at - now for g in groups if g.next_at > now), default=PERIOD_NS)
        self.wake.wait(delay / 1e9)
    finally:
      self.stop.set()
      for thread in threads:
        thread.join(timeout=1.)


def main():
  requests = camera_requests()
  while True:
    try:
      cameras = resolve_devices(requests, list_devices())
      break
    except LookupError as exc:
      print(f"Waiting for cameras ({exc})", flush=True)
      time.sleep(2.)
  Camerad(cameras).run()


if __name__ == "__main__":
  main()
