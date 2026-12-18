# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import unittest

from opendbc.can import CANPacker
from opendbc.car import structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.values import CAR, GWM_MK4_PROFILE

MK4_FP = {0: {0x0A1: 8, 0x0B5: 64, 0x0C7: 8, 0x120: 64, 0x12B: 64, 0x13B: 64,
              0x143: 64, 0x147: 64, 0x19C: 16, 0x221: 8, 0x23D: 64, 0x2AB: 64,
              0x319: 16, 0x351: 16}}


class TestH6PhevMk4(unittest.TestCase):
  def setUp(self):
    self.packer = CANPacker('gwm_haval_h6_phev_mk4')
    self.cp = CarInterface.get_params(CAR.GWM_HAVAL_H6_PHEV19_MK4, MK4_FP, [], True, False, False)
    self.cps = CarInterface.get_params_sp(self.cp, CAR.GWM_HAVAL_H6_PHEV19_MK4, MK4_FP, [], True, False, False)
    self.ci = CarInterface(self.cp, self.cps)
    self.ci.update([])  # lazy CANParser message registration

  def _frames(self, soft_down=0, angle=10.0):
    p = self.packer
    fr = []

    def m(addr, vals, bus=0):
      fr.append((addr, p.make_can_msg(addr, bus, vals)[1], bus))

    m(0x13B, {'WHEEL_SPEED_FL': 60.0, 'WHEEL_SPEED_FR': 60.0, 'WHEEL_SPEED_RL': 60.0, 'WHEEL_SPEED_RR': 60.0})
    m(0x0A1, {'STEERING_ANGLE': angle, 'STEERING_DIRECTION': 0, 'STEERING_RATE': 10.0, 'RATE_DIRECTION': 0})
    m(0x147, {'DRIVER_TORQUE': 0, 'EPS_FAULT_PERMANENT': 0})
    m(0xB5, {'GAS_USER': 0.0})
    m(0x120, {'BRAKE_PRESSED': 0})
    m(0x221, {'GEAR_REAL': 1})
    m(0xC7, {'STALK_DOWN': soft_down, 'STALK_FURTHER': 0})
    m(0x2AB, {'CRUISE_ENGAGED': 1, 'ACC_SPEED_SELECTION': 50}, 2)
    m(0x19C, {'LEFT_TURN': 0, 'RIGHT_TURN': 0})
    m(0x319, {'DRIVER_DOOR': 0})
    m(0x351, {'DRIVER_SEATBELT': 0})
    m(0x23D, {'LKAS_STATE': 5}, 2)
    m(0x12B, {}, 2)
    m(0x143, {}, 2)
    return fr

  def test_interface_angle_and_profile(self):
    self.assertEqual(str(self.cp.steerControlType), 'angle')
    self.assertTrue(self.cp.openpilotLongitudinalControl)
    self.assertTrue(self.cp.alphaLongitudinalAvailable)
    self.assertEqual(self.cp.safetyConfigs[0].safetyParam >> 4, GWM_MK4_PROFILE)

  def test_mk4_carstate_and_engagement_gesture(self):
    out = self.ci.update([(1, self._frames(soft_down=0))])[0]
    self.assertAlmostEqual(out.vEgo, 60 * 0.2777778, places=1)
    self.assertAlmostEqual(out.steeringAngleDeg, 10.0)
    self.assertEqual(str(out.gearShifter), 'drive')
    self.assertTrue(out.cruiseState.enabled)
    self.assertFalse(out.buttonEnable)
    out = self.ci.update([(2, self._frames(soft_down=1))])[0]
    self.assertTrue(out.buttonEnable)  # soft-down after a drive frame engages

  def test_mk4_controller_patches_camera_frames(self):
    self.ci.update([(1, self._frames(soft_down=0))])
    self.ci.update([(2, self._frames(soft_down=1))])
    cc = structs.CarControl()
    cc.enabled = cc.latActive = cc.longActive = True
    cc.actuators.steeringAngleDeg = 5.0
    cc.actuators.accel = 0.5
    out, sends = self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 3)
    addrs = [a for a, _, _ in sends]
    self.assertIn(0x12B, addrs)
    self.assertIn(0x143, addrs)
    steer = next(d for a, d, _ in sends if a == 0x12B)
    self.assertEqual(steer[8], gwmcan.mk4_crc8(bytes(steer[9:16]), 0x1D, 0xD1))
    self.assertEqual(steer[16], gwmcan.mk4_crc8(bytes(steer[17:24]), 0x1D, 0x05))
    self.assertEqual(steer[15] & 0xF, steer[23] & 0xF)
    acc = next(d for a, d, _ in sends if a == 0x143)
    for cb, lo, hi, init in gwmcan.MK4_ACC_CRC_BLOCKS:
      self.assertEqual(acc[cb], gwmcan.mk4_crc8(bytes(acc[lo:hi]), 0x1D, init))
    self.assertGreater(out.steeringAngleDeg, 0)

  def test_mk4_full_demand_within_safety_envelope(self):
    # B1 regression: the gas/brake feedforward can exceed the panda safety
    # envelope (max_gas=2500, max_brake=60) at full demand; the controller must
    # clamp so the safety model never drops the whole ACC_CMD frame.
    from opendbc.car.gwm.values import CarControllerParams
    P = CarControllerParams(self.cp)
    self.ci.update([(1, self._frames(soft_down=0))])
    self.ci.update([(2, self._frames(soft_down=1))])
    for accel in (P.ACCEL_MAX, P.ACCEL_MIN):
      cc = structs.CarControl()
      cc.enabled = cc.latActive = cc.longActive = True
      cc.actuators.steeringAngleDeg = 0.0
      cc.actuators.accel = accel
      sends = []
      for _ in range(2):  # ensure one call lands on the 50 Hz step boundary
        _out, s = self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 3)
        sends.extend(s)
      acc = next(d for a, d, _ in sends if a == 0x143)
      gas_raw = ((acc[27] & 0x1F) << 8) | acc[28]
      brake_mag = 140 - acc[13]
      self.assertLessEqual(gas_raw, P.GAS_RAW_MAX)
      self.assertLessEqual(brake_mag, P.BRAKE_MAG_MAX)
      self.assertGreaterEqual(gas_raw, 0)
      self.assertGreaterEqual(brake_mag, 0)

  def test_mk4_stale_camera_template_stops_actuation(self):
    # B3 regression: once the camera bus goes silent the controller must stop
    # re-sending the last stock template (100 ms boundary, same as Tank).
    self.ci.update([(1, self._frames(soft_down=0))])
    self.ci.update([(2, self._frames(soft_down=1))])
    cc = structs.CarControl()
    cc.enabled = cc.latActive = cc.longActive = True
    cc.actuators.steeringAngleDeg = 5.0
    cc.actuators.accel = 0.5
    _out, sends = self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 3)
    self.assertNotEqual(sends, [])  # fresh template actuates
    self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 4)  # off-step frame
    _out, sends = self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 3 + 500_000_000)
    self.assertEqual(sends, [])  # stale template -> no actuation

  def test_mk4_no_frames_without_camera_template(self):
    ci = CarInterface(self.cp, self.cps)
    ci.update([])
    # same carstate but without any camera 0x12B / 0x143 raw frame
    fr = [f for f in self._frames(soft_down=0) if f[0] not in (0x12B, 0x143)]
    ci.update([(1, fr)])
    ci.update([(2, [f for f in self._frames(soft_down=1) if f[0] not in (0x12B, 0x143)])])
    cc = structs.CarControl()
    cc.enabled = cc.latActive = cc.longActive = True
    cc.actuators.steeringAngleDeg = 5.0
    cc.actuators.accel = 0.5
    _out, sends = ci.CC.update(cc, structs.CarControlSP(), ci.CS, 3)
    self.assertEqual(sends, [])


if __name__ == '__main__':
  unittest.main()
