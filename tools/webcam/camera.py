# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import os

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

    print(f"Opening {cam_type_state} at {camera_id}")

    self.cap = cv.VideoCapture(camera_id)

    width, height, fps, fourcc = capture_settings()
    if len(fourcc) == 4:
      self.cap.set(cv.CAP_PROP_FOURCC, cv.VideoWriter_fourcc(*fourcc))
    self.cap.set(cv.CAP_PROP_FRAME_WIDTH, float(width))
    self.cap.set(cv.CAP_PROP_FRAME_HEIGHT, float(height))
    self.cap.set(cv.CAP_PROP_FPS, fps)

    self.W = self.cap.get(cv.CAP_PROP_FRAME_WIDTH)
    self.H = self.cap.get(cv.CAP_PROP_FRAME_HEIGHT)

  @classmethod
  def bgr2nv12(self, bgr):
    frame = av.VideoFrame.from_ndarray(bgr, format='bgr24')
    return frame.reformat(format='nv12').to_ndarray()

  def read_frames(self):
    while True:
      ret, frame = self.cap.read()
      if not ret:
        break
      # Rotate the frame 180 degrees (flip both axes)
      frame = cv.flip(frame, -1)
      yuv = Camera.bgr2nv12(frame)
      yield yuv.data.tobytes()
    self.cap.release()
