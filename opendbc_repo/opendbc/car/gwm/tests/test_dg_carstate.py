# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import unittest

from opendbc.can import CANPacker
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.gwm.checksums import DG_BLOCK_XOR, crc8
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.values import CAR, CanBus


def _frame(packer, address, values, bus=None):
  _, dat, _ = packer.make_can_msg(address, 0, values)
  data = bytearray(dat)
  for start, xorout in DG_BLOCK_XOR.get(address, {}).items():
    data[start] = crc8(bytes(data[start + 1:start + 8]), xorout)
  if bus is None:
    bus = CanBus.camera if address in (0x12B, 0x143, 0x23D, 0x2AB) else CanBus.main
  return (address, bytes(data), bus)


class TestDgCarState(unittest.TestCase):
  def setUp(self):
    self.packer = CANPacker('gwm_haval_dg')
    self.cp = CarInterface.get_params(CAR.GWM_HAVAL_DG, {}, [], True, False, False)
    self.cps = CarInterface.get_params_sp(self.cp, CAR.GWM_HAVAL_DG, {}, [], True, False, False)
    self.ci = CarInterface(self.cp, self.cps)

  def _feed(self, acc_speed=60, delivered_status=1, delivered_valid=1, **extra):
    p = self.packer
    frames = [
      _frame(p, 0x231, {'COUNTER': 0, 'FRONT_LEFT_WHEEL_SPEED': 60.0, 'FRONT_RIGHT_WHEEL_SPEED': 60.0}),
      _frame(p, 0x246, {'COUNTER': 0, 'REAR_LEFT_WHEEL_SPEED': 60.0, 'REAR_RIGHT_WHEEL_SPEED': 60.0}),
      _frame(p, 0x0A1, {'COUNTER': 0, 'STEERING_ANGLE': 100.0, 'STEERING_DIRECTION': 0,
                        'STEERING_RATE': 10.0, 'RATE_DIRECTION': 0, 'AP_ACTIVATE_COMMAND': 0}),
      _frame(p, 0x162, {'COUNTER': 0, 'DRIVER_STEERING_TORQUE': 320,
                        'EPS_LKA_TORQUE_DELIVERED_STATUS': delivered_status,
                        'EPS_LKA_TORQUE_DELIVERED_VALID': delivered_valid}),
      _frame(p, 0x149, {'COUNTER': 0, 'BRAKE_PEDAL_STATE_RAW': 6}),
      _frame(p, 0x102, {'COUNTER_BLOCK_0': 0, 'DRIVER_GAS_ACTIVE': 1}),
      _frame(p, 0x221, {'COUNTER': 0, 'GEAR_POSITION_RAW': 5}),
      _frame(p, 0x2AB, {'ACC_STATUS_COUNTER_BLOCK_1': 0, 'ACC_STATUS_COUNTER_BLOCK_2': 0,
                        'ACC_STATUS_COUNTER_BLOCK_4': 0, 'ACC_STATUS_COUNTER_BLOCK_5': 0,
                        'ACC_MODE_STATE': 8, 'ACC_SPEED_SELECTION': acc_speed}),
      _frame(p, 0x245, {'COUNTER': 0, 'VEHICLE_YAW_RATE': 0.1, 'YAW_RATE_VALID': 1}),
      _frame(p, 0x19C, {'LEFT_TURN_SIGNAL': 1, 'RIGHT_TURN_SIGNAL': 0}),
      _frame(p, 0x319, {'DOOR_DRIVER_OPEN': 0}),
      _frame(p, 0x351, {'COUNTER': 0, 'SEAT_BELT_DRIVER_STATE': 0}),
    ]
    return self.ci.update([(1, frames)])[0]

  def test_dg_invalid_set_speed_sentinel(self):
    # 0xFF is the OEM "no usable set speed" sentinel; it must not publish 255 kph.
    cs = self._feed(acc_speed=255)
    self.assertEqual(cs.cruiseState.speed, -1.0)
    cs = self._feed(acc_speed=60)
    self.assertAlmostEqual(cs.cruiseState.speed / CV.KPH_TO_MS, 60.0, places=2)

  def test_dg_eps_status_ignored_when_not_valid(self):
    # Startup frames carry DELIVERED_VALID=0 with status bits 2/3; they must not
    # latch a steer fault (DBC CM_ EPS_LKA_TORQUE_DELIVERED_VALID).
    cs = self._feed(delivered_status=3, delivered_valid=0)
    self.assertFalse(cs.steerFaultPermanent)
    self.assertFalse(cs.steerFaultTemporary)
    cs = self._feed(delivered_status=2, delivered_valid=0)
    self.assertFalse(cs.steerFaultTemporary)
    # With VALID=1 the same statuses do map to faults.
    cs = self._feed(delivered_status=3, delivered_valid=1)
    self.assertTrue(cs.steerFaultPermanent)
    cs = self._feed(delivered_status=2, delivered_valid=1)
    self.assertTrue(cs.steerFaultTemporary)

  def test_dg_carstate_decodes_dbc_fields(self):
    cs = self._feed()
    self.assertAlmostEqual(cs.vEgo, 60 * CV.KPH_TO_MS, places=1)  # 13-bit wheel quantization
    self.assertAlmostEqual(cs.steeringAngleDeg, 100.0)
    self.assertEqual(cs.steeringTorque, 20.0)  # 320 / 16 coarse counts
    self.assertTrue(cs.brakePressed)
    self.assertTrue(cs.gasPressed)
    self.assertEqual(str(cs.gearShifter), 'drive')
    self.assertTrue(cs.cruiseState.enabled)
    self.assertAlmostEqual(cs.cruiseState.speed / CV.KPH_TO_MS, 60.0, places=2)
    self.assertTrue(cs.leftBlinker)
    self.assertFalse(cs.steerFaultPermanent)
    self.assertFalse(cs.steerFaultTemporary)

  def test_dg_eps_delivery_status_maps_to_faults(self):
    p = self.packer
    for status, permanent, temporary in ((2, False, True), (3, True, False), (0, False, False)):
      ci = CarInterface(self.cp, self.cps)
      ci.update([(1, [_frame(p, 0x162, {'COUNTER': 0, 'DRIVER_STEERING_TORQUE': 0,
                                        'EPS_LKA_TORQUE_DELIVERED_STATUS': status,
                                        'EPS_LKA_TORQUE_DELIVERED_VALID': 1})])])
      cs = ci.CS.out
      self.assertEqual(cs.steerFaultPermanent, permanent)
      self.assertEqual(cs.steerFaultTemporary, temporary, status)

  def test_dg_gear_values(self):
    p = self.packer
    for raw, expected in ((0, 'park'), (5, 'drive'), (6, 'neutral'), (7, 'reverse'), (8, 'manumatic')):
      ci = CarInterface(self.cp, self.cps)
      ci.update([(1, [_frame(p, 0x221, {'COUNTER': 0, 'GEAR_POSITION_RAW': raw})])])
      self.assertEqual(str(ci.CS.out.gearShifter), expected)


  def test_dg_bsm_blindspot(self):
    cp = CarInterface.get_params(CAR.GWM_HAVAL_DG, {0: {0x16F: 64}}, [], True, False, False)
    self.assertTrue(cp.enableBsm)
    cps = CarInterface.get_params_sp(cp, CAR.GWM_HAVAL_DG, {0: {0x16F: 64}}, [], True, False, False)
    ci = CarInterface(cp, cps)
    p = CANPacker('gwm_haval_dg')
    frames = [
      _frame(p, 0x231, {'COUNTER': 0, 'FRONT_LEFT_WHEEL_SPEED': 0.0, 'FRONT_RIGHT_WHEEL_SPEED': 0.0}),
      _frame(p, 0x16F, {'ADAS16F_COUNTER_BLOCK_1': 0, 'ADAS16F_COUNTER_BLOCK_2': 0,
                        'ADAS16F_COUNTER_BLOCK_3': 0, 'ADAS16F_COUNTER_BLOCK_4': 0,
                        'BSM_LEFT': 1, 'BSM_RIGHT': 2}),
    ]
    cs = ci.update([(1, frames)])[0]
    self.assertTrue(cs.leftBlindspot)
    self.assertTrue(cs.rightBlindspot)

  def test_dg_16f_block_counters_are_synced(self):
    # 0x16F carries four equal block counters. They must be validated as one
    # synced counter; treating all four as independent COUNTERs used to set
    # canValid=false after 5 frames on a real DG route.
    from opendbc.can.parser import CANParser
    p = CANPacker('gwm_haval_dg')
    cp = CANParser('gwm_haval_dg', [('DG_ADAS_16F', 50)], 0)
    for i in range(20):
      vals = {f'ADAS16F_COUNTER_BLOCK_{j}': i % 15 for j in (1, 2, 3, 4)}
      addr, dat, _ = _frame(p, 0x16F, vals)
      cp.update([(i * 20_000_000, [(addr, dat, 0)])])
    self.assertEqual(cp.message_states[0x16F].counter_fail, 0)
    self.assertTrue(cp.can_valid)

  def test_dg_bsm_missing_is_not_clear(self):
    cp = CarInterface.get_params(CAR.GWM_HAVAL_DG, {0: {0x16F: 64}}, [], True, False, False)
    cps = CarInterface.get_params_sp(cp, CAR.GWM_HAVAL_DG, {0: {0x16F: 64}}, [], True, False, False)
    ci = CarInterface(cp, cps)
    cs = ci.update([(1, [])])[0]
    self.assertTrue(cs.leftBlindspot)
    self.assertTrue(cs.rightBlindspot)

  def test_dg_parser_messages_exist_in_dbc(self):
    for cp_obj in self.ci.can_parsers.values():
      self.assertTrue(cp_obj.addresses)
      for address in cp_obj.addresses:
        self.assertIn(address, cp_obj.dbc.addr_to_msg)


if __name__ == '__main__':
  unittest.main()
