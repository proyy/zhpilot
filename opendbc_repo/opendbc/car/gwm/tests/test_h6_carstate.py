# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import unittest

from opendbc.can import CANPacker
from opendbc.car import structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.checksums import crc8
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.values import CAR

FP = {0: {0x16F: 64}}


class TestH6CarState(unittest.TestCase):
  """Haval H6 PHEV 2024 on the Sato MK3 DBC (torque steering port)."""

  def setUp(self):
    self.packer = CANPacker('gwm_haval_h6_mk3')
    self.cp = CarInterface.get_params(CAR.GWM_HAVAL_H6_PHEV_2024, FP, [], True, False, False)
    self.cps = CarInterface.get_params_sp(self.cp, CAR.GWM_HAVAL_H6_PHEV_2024, FP, [], True, False, False)
    self.ci = CarInterface(self.cp, self.cps)
    self.ci.update([])  # lazy CANParser messages

  def _frames(self, enable=0, cancel=0, brake=0, gas=10.0, drive=1, angle=100.0, steer_torque=123):
    p = self.packer
    fr = []

    def m(addr, vals, bus=0):
      d = bytearray(p.make_can_msg(addr, bus, vals)[1])
      if addr == 0x0A1:
        d[0] = crc8(bytes(d[1:8]), 0x2D)
      elif addr == 0x13B:
        d[0] = crc8(bytes(d[1:8]), 0x7F)
      fr.append((addr, bytes(d), bus))

    m(0x13B, {'FRONT_LEFT_WHEEL_SPEED': 60.0, 'FRONT_RIGHT_WHEEL_SPEED': 60.0,
              'REAR_LEFT_WHEEL_SPEED': 60.0, 'REAR_RIGHT_WHEEL_SPEED': 60.0, 'COUNTER': 1})
    m(0x0A1, {'STEERING_ANGLE': angle, 'STEERING_DIRECTION': 0, 'STEERING_RATE': 10.0,
              'RATE_DIRECTION': 0, 'AP_ENABLE_COMMAND': enable, 'AP_CANCEL_COMMAND': cancel, 'COUNTER': 1})
    m(0x147, {'B_RX_DRIVER_TORQUE': steer_torque, 'B_RX_EPS_TORQUE': 10, 'EPS_FAULT_PERMANENT': 0})
    m(0x060, {'GAS_POSITION': gas})
    m(0x120, {'PEDAL_BRAKE_PRESSED': 1 if brake else 0})
    m(0x12F, {'DRIVE_MODE': drive})
    m(0x2AB, {'CRUISE_STATE_2': 3, 'ACC_SPEED_SELECTION': 50}, 2)
    m(0x19C, {'LEFT_TURN_SIGNAL': 1, 'RIGHT_TURN_SIGNAL': 0})
    m(0x319, {'DOOR_DRIVER_OPEN': 1})
    m(0x351, {'SEAT_BELT_DRIVER_STATE': 1})
    m(0x16F, {'BSM_LEFT': 1, 'BSM_RIGHT': 0})
    m(0x12B, {}, 2)
    m(0x143, {}, 2)
    m(0x23D, {}, 2)
    return fr

  def _feed(self, **kw):
    return self.ci.update([(1, self._frames(**kw))])[0]

  def test_h6_decode_supported_fields(self):
    cs = self._feed(brake=1)
    self.assertAlmostEqual(cs.vEgo, 60 * 0.2777778, places=1)
    self.assertAlmostEqual(cs.steeringAngleDeg, 100.0)
    self.assertEqual(cs.steeringTorque, 123.0)
    self.assertEqual(cs.steeringTorqueEps, 10.0)
    self.assertTrue(cs.brakePressed)
    self.assertTrue(cs.gasPressed)
    self.assertEqual(str(cs.gearShifter), 'drive')
    self.assertTrue(cs.leftBlinker)
    self.assertTrue(cs.doorOpen)
    self.assertTrue(cs.seatbeltUnlatched)
    self.assertTrue(cs.leftBlindspot)
    self.assertFalse(cs.rightBlindspot)
    self.assertFalse(cs.accFaulted)
    self.assertAlmostEqual(cs.cruiseState.speed / 0.2777778, 50.0, places=1)

  def test_h6_gear_from_drive_mode(self):
    for raw, expected in ((0, 'park'), (1, 'drive'), (2, 'neutral'), (3, 'reverse')):
      ci = CarInterface(self.cp, self.cps)
      ci.update([])
      out = ci.update([(1, self._frames(drive=raw))])[0]
      self.assertEqual(str(out.gearShifter), expected)

  def test_h6_ap_enable_falling_edge_engages_and_cancel_disarms(self):
    out = self._feed(enable=1)
    self.assertFalse(out.cruiseState.enabled)
    out = self._feed(enable=0)
    self.assertTrue(out.cruiseState.enabled)
    self.assertTrue(out.cruiseState.available)
    out = self._feed(enable=0, cancel=1)
    self.assertFalse(out.cruiseState.enabled)
    out = self._feed(enable=1)
    self.assertFalse(out.cruiseState.enabled)
    out = self._feed(enable=0)
    self.assertTrue(out.cruiseState.enabled)
    out = self._feed(enable=0, brake=1)
    self.assertFalse(out.cruiseState.enabled)

  def test_h6_controller_sends_mk3_frames(self):
    self._feed(enable=1, steer_torque=0)
    self._feed(enable=0, steer_torque=0)
    cc = structs.CarControl()
    cc.enabled = cc.latActive = cc.longActive = True
    cc.actuators.torque = 0.01
    cc.actuators.accel = 0.5
    out, sends = self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 3)
    addrs = [a for a, _, _ in sends]
    self.assertIn(0x12B, addrs)
    self.assertIn(0x147, addrs)
    self.assertIn(0x143, addrs)
    self.assertIn(0x23D, addrs)
    steer = next(d for a, d, _ in sends if a == 0x12B)
    self.assertEqual(steer[8], crc8(steer[9:16], 0x9B))
    from opendbc.can.parser import CANParser
    parser = CANParser('gwm_haval_h6_mk3', [(0x12B, 50)], 0)
    parser.update([(1, [(0x12B, steer, 0)])])
    self.assertEqual(parser.vl[0x12B]['BASIC_CHECKSUM'], gwmcan.mk3_basic_checksum_for_0x12b(bytearray(steer)))
    self.assertNotEqual(out.torqueOutputCan, 0)

  def test_h6_stale_camera_template_stops_actuation(self):
    # B3 regression: once the camera bus goes silent the controller must stop
    # re-sending the last stock template (100 ms boundary, same as Tank/MK4).
    self._feed(enable=1, steer_torque=0)
    self._feed(enable=0, steer_torque=0)
    cc = structs.CarControl()
    cc.enabled = cc.latActive = cc.longActive = True
    cc.actuators.torque = 0.01
    cc.actuators.accel = 0.5
    _out, sends = self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 3)
    self.assertNotEqual(sends, [])  # fresh template actuates
    self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 4)  # off-step frame
    _out, sends = self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 3 + 500_000_000)
    self.assertEqual(sends, [])  # stale template -> no actuation

  def test_h6_no_longitudinal_when_alpha_long_off(self):
    cp = CarInterface.get_params(CAR.GWM_HAVAL_H6_PHEV_2024, FP, [], False, False, False)
    cps = CarInterface.get_params_sp(cp, CAR.GWM_HAVAL_H6_PHEV_2024, FP, [], False, False, False)
    ci = CarInterface(cp, cps)
    ci.update([])
    ci.update([(1, self._frames(enable=1, steer_torque=0))])
    ci.update([(2, self._frames(enable=0, steer_torque=0))])
    cc = structs.CarControl()
    cc.enabled = cc.latActive = cc.longActive = True
    cc.actuators.torque = 0.01
    cc.actuators.accel = 0.5
    _, sends = ci.CC.update(cc, structs.CarControlSP(), ci.CS, 3)
    self.assertNotIn(0x143, [a for a, _, _ in sends])


if __name__ == '__main__':
  unittest.main()
