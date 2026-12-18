# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import os
import sys
import time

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

    self._width, self._height, self._fps, self._fourcc = capture_settings()
    self._darwin = sys.platform == "darwin"
    # A strict IMX678 request must not silently accept a different camera
    # (macOS can hand out the 1552x1552 MacBook stream). Validate the negotiated
    # mode and try the other native AVFoundation indices if it is wrong.
    self._strict = self._darwin and os.environ.get("ROAD_CAM", "").strip().lower() == "usb:imx678"

    self._candidates = [camera_id]
    if self._darwin and self._strict:
      try:
        from openpilot.common.zhpilot_platform import list_avfoundation_video_devices
        devices = list_avfoundation_video_devices()
      except Exception:
        devices = []
      self._candidates = [camera_id] + [i for i, _ in devices if i != camera_id]

    self.cap = None
    self.W = self._width
    self.H = self._height
    self._open()

  def _open(self):
    width, height, fps, fourcc = self._width, self._height, self._fps, self._fourcc
    for ci in self._candidates:
      print(f"Opening {self.cam_type_state} at {ci}", flush=True)

      if self._darwin:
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
      if self._strict and (w, h) != (width, height):
        print(f"AVFoundation index {ci} negotiated {w}x{h}, required {width}x{height}; trying next camera", flush=True)
        cap.release()
        continue
      self.cap = cap
      self.W = w
      self.H = h
      return

    raise RuntimeError(f"{self.cam_type_state}: no usable camera (requested {width}x{height}, candidates={self._candidates})")

  def _reopen(self):
    # Release the dead capture and keep retrying until the camera is back. Never
    # let a transient USB / AVFoundation drop kill webcamerad (that froze the view).
    if self.cap is not None:
      try:
        self.cap.release()
      except Exception:
        pass
      self.cap = None
    while True:
      try:
        self._open()
        print(f"{self.cam_type_state}: camera reopened ({self.W}x{self.H})", flush=True)
        return
      except Exception as e:
        print(f"{self.cam_type_state}: reopen failed ({e}); retrying in 1s", flush=True)
        time.sleep(1.0)

  @classmethod
  def bgr2nv12(self, bgr):
    frame = av.VideoFrame.from_ndarray(bgr, format='bgr24')
    return frame.reformat(format='nv12').to_ndarray()

  def read_frames(self):
    flip = os.getenv("CAMERA_FLIP", "-1").strip().lower()
    failures = 0
    while True:
      try:
        ret, frame = self.cap.read()
      except Exception as e:
        print(f"{self.cam_type_state}: read error ({e}); will reopen", flush=True)
        ret, frame = False, None

      if not ret or frame is None:
        failures += 1
        # A few empty reads can be a transient glitch; give them a moment, then
        # reopen the capture instead of ending the stream (and the process).
        if failures >= 10:
          self._reopen()
          failures = 0
        else:
          time.sleep(0.02)
        continue
      failures = 0

      # CAMERA_FLIP: none/off = identity, vertical = vertical flip,
      # horizontal = horizontal flip, both/180 = rotate 180 (historical default).
      if flip in ("vertical", "v"):
        frame = cv.flip(frame, 0)
      elif flip in ("horizontal", "h"):
        frame = cv.flip(frame, 1)
      elif flip in ("both", "180", "-1", "rotate"):
        frame = cv.flip(frame, -1)
      # none/off: no transform (mac IMX678 is already upright)
      try:
        yuv = Camera.bgr2nv12(frame)
      except Exception as e:
        print(f"{self.cam_type_state}: frame convert error ({e}); skipping frame", flush=True)
        continue
      yield yuv.data.tobytes()