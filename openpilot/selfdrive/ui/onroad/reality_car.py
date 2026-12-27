"""Software-rendered vehicle, cached by pose and light state on the UI thread."""
import ctypes
import functools
import math
from pathlib import Path
import sys

import numpy as np
import raylib_nb as rl

from openpilot.system.ui.lib.application import gui_app


@functools.cache
def _rasterizer():
  suffix = ".dylib" if sys.platform == "darwin" else ".so"
  try:
    render = ctypes.CDLL(Path(__file__).with_name("libvehicle" + suffix)).render_vehicle
  except (OSError, AttributeError):
    # A partial update must not take down the HUD or the alert layer.
    return None
  render.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_float, ctypes.c_float, ctypes.c_int)
  render.restype = None
  return render


def pose(car, ratio: float) -> tuple[float, float]:
  # A small camera orbit follows the measured turn. Never extrapolate an
  # unobserved turn from a blinker. Road-wheel deflection uses the car ratio.
  yaw = car.yawRate if math.isfinite(car.yawRate) and not car.standstill else 0.
  steer = math.radians(car.steeringAngleDeg) / ratio if math.isfinite(car.steeringAngleDeg) and 1 < ratio < 60 else 0.
  return round(max(-.18, min(.18, yaw * .44)), 2), round(max(-.6, min(.6, steer)), 2)


class Vehicle:
  def __init__(self, width):
    self.w = width
    self.h = width * 3 // 4
    self.rgba = np.empty((self.h, self.w, 4), dtype=np.uint8)
    self.texture = None
    self.previous = None

  def pixels(self, yaw, steer, lamps):
    _rasterizer()(self.rgba.ctypes.data, self.w, self.h, yaw, steer, lamps)
    return self.rgba

  def draw(self, cx, bottom, width, yaw, steer, lamps):
    texture = gui_app.rgba_texture("vehicle", self.w, self.h)
    key = (yaw, steer, lamps)
    if self.previous != key or texture is not self.texture:
      rl.update_texture(texture, self.pixels(*key))
      self.texture, self.previous = texture, key
    w = width * 3.86 / 1.96
    h = w * self.h / self.w
    rl.draw_texture_pro(self.texture, rl.Rectangle(0, 0, self.w, self.h),
                        rl.Rectangle(cx-w/2, bottom-.85*h, w, h), rl.Vector2(0, 0), 0, rl.WHITE)


@functools.cache
def _vehicle(resolution):
  return Vehicle(resolution)


def _fallback(cx, bottom, width, lamps):
  atlas = gui_app.texture("images/reality_car.png")
  scale = width / 1000
  # The existing atlas has the body followed by three independent lamp masks.
  for flag, x, y, w, h, offset in ((0, 0, 0, 1200, 970, 0), (1, 350, 970, 500, 110, 756),
                                  (1, 20, 1080, 1160, 170, 667), (2, 95, 1250, 380, 140, 808), (4, 725, 1250, 380, 140, 808)):
    if not flag or lamps & flag:
      dest = rl.Rectangle(cx + (x-600)*scale, bottom + (y-offset-895)*scale, w*scale, h*scale)
      rl.draw_texture_pro(atlas, rl.Rectangle(x, y, w, h), dest, rl.Vector2(0, 0), 0, rl.WHITE)


def draw_car(cx: float, bottom: float, width: float, *, car=None, ratio: float = 0., traffic: bool = False) -> None:
  if width <= 0:
    return
  yaw, steer, lamps = (0., 0., 8) if traffic else (.31, 0., 0)
  if car is not None:
    yaw, steer = pose(car, ratio)
    blink = rl.get_time() % .8 < .45
    lamps = int(car.brakePressed) | (int(car.leftBlinker and blink) << 1) | (int(car.rightBlinker and blink) << 2)
  if _rasterizer() is None:
    _fallback(cx, bottom, width, lamps)
    return
  # One reusable surface each for traffic, driving and parked illustrations.
  vehicle = _vehicle(208 if traffic else 512 if car is not None else 960)
  vehicle.draw(cx, bottom, width, yaw, steer, lamps)
