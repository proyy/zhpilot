#!/usr/bin/env python3
# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import threading
import time
import os
import platform
from collections import namedtuple

from msgq.visionipc import VisionIpcServer, VisionStreamType
from cereal import messaging

from openpilot.tools.webcam.camera import Camera
from openpilot.common.realtime import Ratekeeper

from openpilot.common.zhpilot_platform import (CameraNotFound, camera_device_selector,
                                                default_camera_profile, resolve_camera_request)

_requested_road_cam = os.getenv("ROAD_CAM", "0")
_road_cam_error: str | None = None
try:
  ROAD_CAM = resolve_camera_request(_requested_road_cam)
except CameraNotFound as exc:
  # A missing USB camera must never block manager startup: defer resolution
  # until main() and wait for the camera to be plugged in.
  ROAD_CAM = None
  _road_cam_error = str(exc)
if _requested_road_cam.strip().lower() == "usb:imx678":
  # Adaptive IMX678 mode: macOS = 4K, Xiaomi Pad = 1080p (same as zpilot).
  _w, _h, _fps = default_camera_profile()
  os.environ.setdefault("CAMERA_WIDTH", str(_w))
  os.environ.setdefault("CAMERA_HEIGHT", str(_h))
  os.environ.setdefault("CAMERA_FPS", str(_fps))
  os.environ.setdefault("CAMERA_FOURCC", "MJPG")
WIDE_CAM = os.getenv("WIDE_CAM")
DRIVER_CAM = os.getenv("DRIVER_CAM")

CameraType = namedtuple("CameraType", ["msg_name", "stream_type", "cam_id"])


def _camera_types(road_cam):
  cameras = [CameraType("roadCameraState", VisionStreamType.VISION_STREAM_ROAD, road_cam)]
  if WIDE_CAM:
    cameras.append(CameraType("wideRoadCameraState", VisionStreamType.VISION_STREAM_WIDE_ROAD, WIDE_CAM))
  if DRIVER_CAM:
    cameras.append(CameraType("driverCameraState", VisionStreamType.VISION_STREAM_DRIVER, DRIVER_CAM))
  return cameras


CAMERAS = _camera_types(ROAD_CAM) if ROAD_CAM is not None else []

class Camerad:
  def __init__(self):
    self.pm = messaging.PubMaster([c.msg_name for c in CAMERAS])
    self.vipc_server = VisionIpcServer("camerad")

    self.cameras = []
    for c in CAMERAS:
      cam_device = camera_device_selector(c.cam_id)
      cam = Camera(c.msg_name, c.stream_type, cam_device)
      self.cameras.append(cam)
      self.vipc_server.create_buffers(c.stream_type, 20, cam.W, cam.H)

    self.vipc_server.start_listener()

  def _send_yuv(self, yuv, frame_id, pub_type, yuv_type):
    eof = int(frame_id * 0.05 * 1e9)
    self.vipc_server.send(yuv_type, yuv, frame_id, eof, eof)
    dat = messaging.new_message(pub_type, valid=True)
    msg = {
      "frameId": frame_id,
      "sensor": os.getenv("ROAD_CAMERA_SENSOR") or ("imx678" if _requested_road_cam.strip().lower() == "usb:imx678" else "unknown"),
      "transform": [1.0, 0.0, 0.0,
                    0.0, 1.0, 0.0,
                    0.0, 0.0, 1.0]
    }
    setattr(dat, pub_type, msg)
    self.pm.send(pub_type, dat)

  def camera_runner(self, cam):
    rk = Ratekeeper(20, None)
    for yuv in cam.read_frames():
      self._send_yuv(yuv, cam.cur_frame_id, cam.cam_type_state, cam.stream_type)
      cam.cur_frame_id += 1
      rk.keep_time()

  def run(self):
    threads = []
    for cam in self.cameras:
      cam_thread = threading.Thread(target=self.camera_runner, args=(cam,))
      cam_thread.start()
      threads.append(cam_thread)

    for t in threads:
      t.join()


def main():
  road_cam = ROAD_CAM
  while road_cam is None:
    print(f"webcamerad: camera not available ({_road_cam_error or _requested_road_cam}); "
          "waiting for it to be plugged in ...", flush=True)
    time.sleep(2)
    try:
      road_cam = resolve_camera_request(_requested_road_cam)
    except CameraNotFound:
      continue
  if not CAMERAS:
    CAMERAS.extend(_camera_types(road_cam))
  camerad = Camerad()
  camerad.run()


if __name__ == "__main__":
  main()
