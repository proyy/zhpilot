"""UVC capture and aligned NV12 conversion for the openpilot 1.0 vision models."""
import os
import platform
import time
from dataclasses import dataclass

import numpy as np

from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from openpilot.system.camerad.webcam.devices import Device, list_devices


@dataclass(frozen=True)
class Frame:
  sof: int
  eof: int
  data: bytearray
  native_20hz: bool = False
  capture_id: int = 0
  grab_wait_ns: int = 0
  ready_ns: int = 0


@dataclass(frozen=True)
class CaptureSettings:
  width: int
  height: int
  fps: float
  fourcc: str
  flip: int | None

  @classmethod
  def from_env(cls, role: str, sensor: str):
    imx = sensor == "imx678"
    width = int(os.getenv("CAMERA_WIDTH", "1920")) if imx else 1280
    height = int(os.getenv("CAMERA_HEIGHT", "1080")) if imx else 720
    fps = float(os.getenv("CAMERA_FPS", "20")) if imx else 25.0
    fourcc = os.getenv("CAMERA_FOURCC", "MJPG") if imx else ""
    flip = os.getenv(f"{role}_CAM_FLIP", os.getenv("CAMERA_FLIP", "none" if platform.system() == "Darwin" else "-1")).lower()
    if width <= 0 or height <= 0 or width % 2 or height % 2 or (imx and width * 9 != height * 16):
      raise ValueError("IMX678 needs an even 16:9 capture size")
    if not 20 <= fps <= 240 or (fourcc and len(fourcc) != 4) or flip not in ("none", "-1", "0", "1"):
      raise ValueError("Invalid webcam FPS, FOURCC or flip setting")
    return cls(width, height, fps, fourcc, None if flip == "none" else int(flip))


def bgr_to_nv12(bgr: np.ndarray, size: tuple[int, int], flip: int | None) -> bytearray:
  import cv2 as cv
  width, height = size
  h, w = bgr.shape[:2]
  # Scale uniformly and center crop. Preserve the optical center and the
  # vertical focal length used by imx678_camera() at either UVC resolution.
  scale = max(width / w, height / h)
  scaled_w, scaled_h = round(w * scale), round(h * scale)
  if (scaled_w, scaled_h) != (w, h):
    bgr = cv.resize(bgr, (scaled_w, scaled_h), interpolation=cv.INTER_LINEAR)
  x, y = (scaled_w - width) // 2, (scaled_h - height) // 2
  bgr = bgr[y:y+height, x:x+width]
  if flip is not None:
    bgr = cv.flip(bgr, flip)
  i420 = cv.cvtColor(bgr, cv.COLOR_BGR2YUV_I420).reshape(-1)
  stride, y_height, uv_height, length = get_nv12_info(width, height)
  data = bytearray(length)
  planes = np.frombuffer(data, np.uint8, stride * (y_height + uv_height)).reshape(-1, stride)
  planes[:height, :width] = i420[:width * height].reshape(height, width)
  uv = planes[y_height:y_height + height // 2, :width]
  uv[:, 0::2], uv[:, 1::2] = i420[width * height:].reshape(2, height // 2, width // 2)
  return data


class Camera:
  def __init__(self, role: str, device: Device, size: tuple[int, int]):
    self.role = role
    self.device = device
    self.size = size
    self.settings = CaptureSettings.from_env(role, device.sensor)

  def current_device(self) -> Device:
    matches = [dev for dev in list_devices() if dev.uid == self.device.uid and dev.name == self.device.name]
    if len(matches) != 1:
      raise OSError(f"{self.role} camera missing or ambiguous")
    return matches[0]

  def read_frames(self, stop, *, single_road: bool = False):
    import cv2 as cv
    device = self.current_device()
    cfg = self.settings
    system = platform.system()
    darwin = system == "Darwin"
    cap = cv.VideoCapture(device.source, cv.CAP_AVFOUNDATION if darwin else cv.CAP_V4L2)
    try:
      if not cap.isOpened() or self.current_device() != device:
        raise OSError(f"Cannot open {self.role} camera at {device.source}")
      if not darwin:
        if cfg.fourcc:
          cap.set(cv.CAP_PROP_FOURCC, cv.VideoWriter_fourcc(*cfg.fourcc))
        cap.set(cv.CAP_PROP_BUFFERSIZE, 2)
      cap.set(cv.CAP_PROP_FRAME_WIDTH, cfg.width)
      cap.set(cv.CAP_PROP_FRAME_HEIGHT, cfg.height)
      cap.set(cv.CAP_PROP_FPS, cfg.fps)
      # UVC drivers can silently choose a different mode. Read it back on every open.
      fps = float(cap.get(cv.CAP_PROP_FPS))
      width, height = int(cap.get(cv.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv.CAP_PROP_FRAME_HEIGHT))
      code = int(cap.get(cv.CAP_PROP_FOURCC)) & 0xffffffff
      fourcc = code.to_bytes(4, "little").decode("ascii", errors="replace")
      buffers = int(cap.get(cv.CAP_PROP_BUFFERSIZE)) if not darwin else None
      # A single 20 Hz UVC stream already has a clock. Sampling it again
      # against an independent 50 ms deadline can skip a real frame.
      native_clock = (darwin and device.sensor == "imx678") or (system == "Linux" and os.getenv("ZHPILOT_TARGET") == "pad5")
      native = single_road and native_clock and abs(fps - 20.) < 0.01
      print(f"{self.role} negotiated {width}x{height} @ {fps:g} Hz fourcc={fourcc!r} buffers={buffers} flip={cfg.flip} native={native}", flush=True)
      capture_id = 0
      while not stop.is_set():
        started = time.monotonic_ns()
        if not cap.grab():
          raise OSError("Camera stopped delivering frames")
        sof = time.monotonic_ns()
        grab_wait = sof - started
        if native and not darwin:
          # V4L2 exposes the dequeued buffer timestamp in milliseconds. Some
          # drivers use another clock or report zero, so validate its domain.
          capture_ns = cap.get(cv.CAP_PROP_POS_MSEC) * 1e6
          if capture_ns > 0 and 0 <= sof - capture_ns < 1e9:
            sof = round(capture_ns)
        ok, bgr = cap.retrieve()
        eof = time.monotonic_ns()
        if not ok or bgr is None or bgr.size == 0:
          raise OSError("Empty camera frame")
        if device.sensor == "imx678" and bgr.shape[:2] != (cfg.height, cfg.width):
          raise OSError(f"Expected IMX678 {cfg.width}x{cfg.height}, received {bgr.shape[1]}x{bgr.shape[0]}")
        data = bgr_to_nv12(bgr, self.size, cfg.flip)
        capture_id += 1
        yield Frame(sof, eof, data, native, capture_id, grab_wait, time.monotonic_ns())
    finally:
      cap.release()
