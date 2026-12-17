# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import os
import sys

import av
import cv2 as cv


def capture_settings() -> tuple[int, int, float, str]:
  """Optional CAMERA_WIDTH/HEIGHT/FPS/FOURCC overrides (IMX678 USB camera).

  Defaults stay the historic 1280x720 @ 25 fps webcam path. The platform
  launchers set the IMX678 mode (macOS 4K, Pad 1080p); this never affects the
  native C3X camera stack.
  """
  def _num(name, default, cast):
    try:
      return cast(os.getenv(name, default))
    except (TypeError, ValueError):
      return default

  width = _num("CAMERA_WIDTH", 1280, int)
  height = _num("CAMERA_HEIGHT", 720, int)
  fps = _num("CAMERA_FPS", 25.0, float)
  fourcc = os.getenv("CAMERA_FOURCC", "").strip()
  return width, height, fps, fourcc

class Camera:
  def __init__(self, cam_type_state, stream_type, camera_id):
    try:
      camera_id = int(camera_id)
    except ValueError: # allow strings, ex: /dev/video0
      pass
    self.cam_type_state = cam_type_state
    self.stream_type = stream_type
    self.cur_frame_id = 0

    width, height, fps, fourcc = capture_settings()
    darwin = sys.platform == "darwin"
    # A strict IMX678 request must not silently accept a different camera
    # (macOS can hand out the 1552x1552 MacBook stream). Validate the negotiated
    # mode and try the other native AVFoundation indices if it is wrong.
    strict = darwin and os.environ.get("ROAD_CAM", "").strip().lower() == "usb:imx678"

    candidates = [camera_id]
    if darwin and strict:
      try:
        from openpilot.common.zhpilot_platform import list_avfoundation_video_devices
        devices = list_avfoundation_video_devices()
      except Exception:
        devices = []
      candidates = [camera_id] + [i for i, _ in devices if i != camera_id]

    self.cap = None
    for ci in candidates:
      print(f"Opening {cam_type_state} at {ci}")

      if darwin:
        # Atomic mode negotiation while opening (zw/wg opencv AFOUNDATION):
        # the IMX678 exposes 3840x2160 as NV12; setting properties afterwards
        # can leave the default 1552x1552 stream in place.
        cap = cv.VideoCapture(int(ci), cv.CAP_AVFOUNDATION,
                              [int(cv.CAP_PROP_FRAME_WIDTH), int(width),
                               int(cv.CAP_PROP_FRAME_HEIGHT), int(height),
                               int(cv.CAP_PROP_FPS), int(round(fps))])
      else:
        cap = cv.VideoCapture(ci)
        if len(fourcc) == 4:
          cap.set(cv.CAP_PROP_FOURCC, cv.VideoWriter_fourcc(*fourcc))
        cap.set(cv.CAP_PROP_FRAME_WIDTH, float(width))
        cap.set(cv.CAP_PROP_FRAME_HEIGHT, float(height))
        cap.set(cv.CAP_PROP_FPS, fps)

      if not cap.isOpened():
        cap.release()
        continue

      w = int(cap.get(cv.CAP_PROP_FRAME_WIDTH))
      h = int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
      if strict and (w, h) != (width, height):
        print(f"AVFoundation index {ci} negotiated {w}x{h}, required {width}x{height}; trying next camera")
        cap.release()
        continue
      self.cap = cap
      self.W = w
      self.H = h
      break

    if self.cap is None:
      raise RuntimeError(f"{cam_type_state}: no usable camera (requested {width}x{height}, candidates={candidates})")

  @classmethod
  def bgr2nv12(self, bgr):
    frame = av.VideoFrame.from_ndarray(bgr, format='bgr24')
    return frame.reformat(format='nv12').to_ndarray()

  def read_frames(self):
    flip = os.getenv("CAMERA_FLIP", "-1").strip().lower()
    while True:
      ret, frame = self.cap.read()
      if not ret:
        break
      # CAMERA_FLIP: none/off = identity, vertical = vertical flip,
      # horizontal = horizontal flip, both/180 = rotate 180 (historical default).
      if flip in ("vertical", "v"):
        frame = cv.flip(frame, 0)
      elif flip in ("horizontal", "h"):
        frame = cv.flip(frame, 1)
      elif flip in ("both", "180", "-1", "rotate"):
        frame = cv.flip(frame, -1)
      # none/off: no transform (mac IMX678 is already upright)
      yuv = Camera.bgr2nv12(frame)
      yield yuv.data.tobytes()
    self.cap.release()
