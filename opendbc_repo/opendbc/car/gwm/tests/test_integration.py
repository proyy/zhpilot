"""Replay simulated vehicle inputs through the production API and both C safety copies."""
import unittest
from unittest.mock import patch

from opendbc.car import CanData, structs
from opendbc.car.car_helpers import get_car
from opendbc.car.gwm.fingerprints import FINGERPRINTS
from opendbc.car.gwm.tests.helpers import Chassis, MK3, MK4, engagement
from opendbc.car.gwm.values import CAR, DBC, SAFETY_PROFILES
from opendbc.safety.tests.libsafety import libsafety_py


def identify(car, alpha, release=False):
  frames = [CanData(addr, bytes(size), 0) for addr, size in FINGERPRINTS[car][0].items()]
  with patch.dict("os.environ", SKIP_FW_QUERY="1", FINGERPRINT=""):
    return get_car(lambda wait_for_one=False: [frames], lambda msgs: None, lambda enabled: None, alpha, release)


class TestGwmIntegration(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.release_safety = libsafety_py.ffi.dlopen(libsafety_py._build_libsafety(release=True))

  def test_platforms_and_release(self):
    self.assertEqual(set(DBC), set(CAR))
    self.assertEqual(set(FINGERPRINTS), set(CAR))
    self.assertEqual(len(set(SAFETY_PROFILES.values())), len(CAR))
    self.assertEqual(structs.CarParams.SafetyModel.byd, 35)
    for car in CAR:
      for alpha in (False, True):
        with self.subTest(car=car, alpha=alpha):
          self._drive(car, alpha, release=True)

  def test_camera_to_panda(self):
    for car in CAR:
      for alpha in (False, True):
        with self.subTest(car=car, alpha=alpha):
          self._drive(car, alpha)

  def test_reacquire_after_host_stall(self):
    for car in CAR:
      f = Chassis(car)
      cfg = f.ci.CP.safetyConfigs[0]
      safety = self.release_safety
      self.assertEqual(safety.set_safety_hooks(cfg.safetyModel.raw, cfg.safetyParam), 0)
      safety.init_tests()
      cc = structs.CarControl(enabled=True, latActive=True, longActive=True)
      cc.actuators.torque = 1.
      cc.actuators.steeringAngleDeg = -14.
      cc.actuators.accel = .5
      for tick in range(21):
        f.step(engagement(car, True, tick), dt=90_000_000 if tick == 20 else 10_000_000)
        safety.set_timer(f.now // 1000)
        for addr, data, bus in f.frames:
          self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, bus, data)))
        if tick < 6:
          continue
        _, sends = f.ci.apply(cc, f.now)
        if tick == 20:
          self.assertEqual({addr for addr, _, _ in sends}, {0x12B, 0x143})
        for addr, data, bus in sends:
          self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, bus, data)), (car, tick, hex(addr)))

  def _drive(self, car, alpha, release=False):
    ci = identify(car, alpha, release)
    self.assertEqual(ci.CP.carFingerprint, car)
    self.assertFalse(ci.CP.dashcamOnly)
    self.assertTrue(ci.CP.alphaLongitudinalAvailable)
    self.assertEqual(ci.CP.pcmCruise, not alpha)
    self.assertEqual(ci.CP.openpilotLongitudinalControl, alpha)
    self.assertEqual(ci.CP.steerControlType, "angle" if car == MK4 else "torque")
    cfg = ci.CP.safetyConfigs[0]
    self.assertEqual(cfg.safetyModel.raw, 39)
    self.assertEqual(cfg.safetyParam, (SAFETY_PROFILES[car] << 4) | ((1 if car in (MK3, MK4) else 7) if alpha else 0))
    safety = self.release_safety if release else libsafety_py.libsafety
    self.assertEqual(safety.set_safety_hooks(cfg.safetyModel.raw, cfg.safetyParam), 0)
    safety.init_tests()
    f = Chassis(car, ci=ci)
    cc = structs.CarControl()
    cc.actuators.steeringAngleDeg = -19.
    cancel_tick = 240
    for tick in range(cancel_tick + 1):
      cc.actuators.torque = 1. if tick < 100 else -1.
      signals = engagement(car, alpha, tick)
      if tick == cancel_tick:
        signals[0xA1] = {"AP_CANCEL_COMMAND": 1}
      cs = f.step(signals, skip=(0x12B, 0x143) if tick % 2 else ())
      self.assertTrue(cs.canValid)
      safety.set_timer(f.now // 1000)
      for addr, data, bus in f.frames:
        self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, bus, data)), (tick, hex(addr)))
      self.assertEqual(cs.buttonEnable, alpha and tick == 6)
      self.assertEqual(safety.get_controls_allowed(), 6 <= tick < cancel_tick, tick)
      # Keep the previous control request at cancellation to check immediate override.
      cc.enabled = cc.latActive = tick >= 6
      cc.longActive = cc.enabled and alpha
      cc.actuators.accel = .8 if tick < 24 else -1.
      _, sends = ci.apply(cc.as_reader(), f.now)
      expected = {0x12B, 0x143} if alpha else {0x12B}
      active = 6 <= tick < cancel_tick and tick % 2 == 0
      self.assertEqual({addr for addr, _, _ in sends}, expected if active else set(), tick)
      for addr, data, bus in sends:
        self.assertEqual(bus, 0)
        packet = libsafety_py.make_CANPacket(addr, bus, data)
        self.assertTrue(safety.safety_tx_hook(packet), (tick, hex(addr), data.hex()))
        self.assertFalse(safety.safety_tx_hook(packet))
        self.assertEqual(safety.safety_fwd_hook(2, addr), -1)
      if not alpha or tick == cancel_tick:
        self.assertEqual(safety.safety_fwd_hook(2, 0x143), 0)
      self.assertFalse(safety.safety_redundancy_fault)
    self.assertEqual(safety.safety_fwd_hook(2, 0x12B), 0)
