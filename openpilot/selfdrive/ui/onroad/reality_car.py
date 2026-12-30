"""Software-rendered vehicle, cached by pose and light state on the UI thread."""
import ctypes
import functools
import math
from pathlib import Path
import sys
import zlib
from zipfile import BadZipFile

import numpy as np
import raylib_nb as rl

from openpilot.system.ui.lib.application import gui_app


@functools.cache
def _rasterizer():
  suffix = ".dylib" if sys.platform == "darwin" else ".so"
  try:
    render = ctypes.CDLL(Path(__file__).with_name("libvehicle" + suffix)).render_sr_vehicle
  except (OSError, AttributeError):
    # A partial update must not take down the HUD or the alert layer.
    return None
  render.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_float, ctypes.c_float, ctypes.c_int,
                     ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
  render.restype = None
  return render


@functools.cache
def _mesh(traffic: bool):
  path = Path(__file__).resolve().parents[2] / "assets/reality" / ("suv.npz" if traffic else "sedan.npz")
  try:
    with np.load(path, allow_pickle=False) as packed:
      vertices, faces, paint = (np.ascontiguousarray(packed[k]) for k in ("vertices", "triangles", "paint"))
  except (OSError, KeyError, ValueError, BadZipFile, EOFError, zlib.error):
    return None
  # Validate all array shapes, strides and ranges before handing memory to C++.
  if (vertices.dtype != np.float32 or vertices.ndim != 2 or vertices.shape[1] != 8 or not 0 < len(vertices) <= 65536
      or faces.dtype != np.uint16 or faces.ndim != 2 or faces.shape[1] != 3 or not 0 < len(faces) <= 100000
      or paint.dtype != np.uint8 or paint.shape != (768, 768) or faces.max() >= len(vertices)
      or not np.isfinite(vertices).all() or np.abs(vertices).max() > 5 or vertices[:, 1].min() < -.1):
    return None
  return vertices, faces, paint


def prepare_vehicles():
  # Resolve the native library and unpack assets before the first camera frame.
  if _rasterizer() is not None:
    _mesh(False)
    _mesh(True)


def pose(car, ratio: float) -> tuple[float, float]:
  # A small camera orbit follows the measured turn. Never extrapolate an
  # unobserved turn from a blinker. Road-wheel deflection uses the car ratio.
  yaw = car.yawRate if math.isfinite(car.yawRate) and not car.standstill else 0.
  steer = math.radians(car.steeringAngleDeg) / ratio if math.isfinite(car.steeringAngleDeg) and 1 < ratio < 60 else 0.
  return round(max(-.18, min(.18, yaw * .44)), 2), round(max(-.6, min(.6, steer)), 2)


class Vehicle:
  def __init__(self, width, slot=0, tall=False):
    self.slot = slot
    self.w = width
    self.h = width if tall else width * 3 // 4
    self.rgba = np.empty((self.h, self.w, 4), dtype=np.uint8)
    self.texture = None
    self.previous = None

  def pixels(self, yaw, steer, lamps):
    vertices, faces, paint = _mesh(bool(lamps & 8) and not lamps & 16)
    _rasterizer()(self.rgba.ctypes.data, self.w, self.h, yaw, steer, lamps, vertices.ctypes.data, len(vertices),
                  faces.ctypes.data, len(faces), paint.ctypes.data)
    return self.rgba

  def draw(self, cx, bottom, width, yaw, steer, lamps):
    texture = gui_app.rgba_texture(f"vehicle-{self.slot}", self.w, self.h)
    key = (yaw, steer, lamps)
    if self.previous != key or texture is not self.texture:
      rl.update_texture(texture, self.pixels(*key))
      self.texture, self.previous = texture, key
    w = width * 3.86 / 1.96
    h = w * self.h / self.w
    rl.draw_texture_pro(self.texture, rl.Rectangle(0, 0, self.w, self.h),
                        rl.Rectangle(cx-w/2, bottom-.85*h, w, h), rl.Vector2(0, 0), 0, rl.WHITE)


@functools.cache
def _vehicle(resolution, slot=0, tall=False):
  return Vehicle(resolution, slot, tall)


def _fallback(cx, bottom, width, lamps):
  atlas = gui_app.texture("images/reality_car.png")
  scale = width / 1000
  # The existing atlas has the body followed by three independent lamp masks.
  for flag, x, y, w, h, offset in ((0, 0, 0, 1200, 970, 0), (1, 350, 970, 500, 110, 756),
                                  (1, 20, 1080, 1160, 170, 667), (2, 95, 1250, 380, 140, 808), (4, 725, 1250, 380, 140, 808)):
    if not flag or lamps & flag:
      dest = rl.Rectangle(cx + (x-600)*scale, bottom + (y-offset-895)*scale, w*scale, h*scale)
      rl.draw_texture_pro(atlas, rl.Rectangle(x, y, w, h), dest, rl.Vector2(0, 0), 0, rl.WHITE)


def draw_car(cx: float, bottom: float, width: float, *, car=None, ratio: float = 0., traffic: bool = False,
             bearing: float = 0., kind: str = "lead") -> None:
  if width <= 0:
    return
  yaw, steer, lamps = (round(bearing, 2), 0., 8) if traffic else (.31, 0., 0)
  if car is not None:
    yaw, steer = pose(car, ratio)
    blink = rl.get_time() % .8 < .45
    lamps = int(car.brakePressed) | (int(car.leftBlinker and blink) << 1) | (int(car.rightBlinker and blink) << 2)
  if traffic:
    lamps |= {"sedan": 16, "van": 32, "bus": 64, "truck": 128}.get(kind, 0)
  if _rasterizer() is None or _mesh(traffic and kind != "sedan") is None:
    _fallback(cx, bottom, width, lamps)
    return
  # Small traffic meshes share a bounded set of views. Distinct surfaces
  # prevent one draw from overwriting another on a deferred renderer.
  if traffic:
    bucket = max(-5, min(5, round(yaw/.055)))
    yaw = bucket*.055
    vehicle = _vehicle(192, lamps*16 + bucket, kind in ("bus", "truck"))
  else:
    vehicle = _vehicle(576 if car is not None else 960)
  vehicle.draw(cx, bottom, width, yaw, steer, lamps)
