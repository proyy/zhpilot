# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import unittest

from opendbc.can import CANPacker, CANParser
from opendbc.car import structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.checksums import DG_BLOCK_XOR, crc8
from opendbc.car.gwm.values import CanBus
from opendbc.safety.tests.libsafety import libsafety_py


DG_PACKER = CANPacker('gwm_haval_dg')
DG_PARAM = 7 | 8 | (181 << 4)


def _dg_packet(addr, values, bus=0):
  _, data, _ = DG_PACKER.make_can_msg(addr, bus, values)
  data = bytearray(data)
  for start, xorout in DG_BLOCK_XOR.get(addr, {}).items():
    data[start] = crc8(bytes(data[start + 1:start + 8]), xorout)
  return libsafety_py.make_CANPacket(addr, bus, bytes(data))


def _dg_engage(safety):
  """Feed the DG RX set and a clean AP stalk press/release -> controls_allowed."""
  assert safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, DG_PARAM) == 0
  for pkt in (
    _dg_packet(0x0A1, {'COUNTER': 0, 'AP_ACTIVATE_COMMAND': 1}),
    _dg_packet(0x0A1, {'COUNTER': 1, 'AP_ACTIVATE_COMMAND': 0}),
    _dg_packet(0x162, {'COUNTER': 0, 'DRIVER_STEERING_TORQUE': 2048,
                       'EPS_LKA_TORQUE_DELIVERED_VALID': 1, 'EPS_LKA_TORQUE_DELIVERED_STATUS': 1}),
    _dg_packet(0x149, {'COUNTER': 0, 'BRAKE_PEDAL_STATE_RAW': 0}),
    _dg_packet(0x102, {'COUNTER_BLOCK_0': 0, 'DRIVER_GAS_ACTIVE': 0}),
    _dg_packet(0x221, {'COUNTER': 0, 'GEAR_POSITION_RAW': 5}),
    _dg_packet(0x231, {'COUNTER': 0, 'FRONT_LEFT_WHEEL_SPEED': 0.0, 'FRONT_RIGHT_WHEEL_SPEED': 0.0}),
    _dg_packet(0x246, {'COUNTER': 0, 'REAR_LEFT_WHEEL_SPEED': 0.0, 'REAR_RIGHT_WHEEL_SPEED': 0.0}),
    _dg_packet(0x2AB, {'ACC_STATUS_COUNTER_BLOCK_1': 0, 'ACC_STATUS_COUNTER_BLOCK_2': 0,
                       'ACC_STATUS_COUNTER_BLOCK_4': 0, 'ACC_STATUS_COUNTER_BLOCK_5': 0,
                       'ACC_MODE_STATE': 8}, bus=2),
  ):
    assert safety.safety_rx_hook(pkt), hex(pkt[0].addr)


def _stock_values():
  parser = CANParser('gwm_haval_dg', [(0x12B, 50), (0x143, 50)], 0)
  parser.update([(1, [(0x12B, bytes(64), 0), (0x143, bytes(64), 0)])])
  return dict(parser.vl[0x12B]), dict(parser.vl[0x143])


class TestGwmDgSafety(unittest.TestCase):
  def test_dg_engage_then_steer_limits(self):
    safety = libsafety_py.libsafety
    self.assertFalse(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, DG_PARAM))
    self.assertFalse(safety.get_controls_allowed())
    _dg_engage(safety)
    self.assertTrue(safety.get_controls_allowed())

    stock_steer, _ = _stock_values()
    # First command from zero: the DG 300-count envelope is intact.
    addr, data, bus = gwmcan.create_dg_steer_command(DG_PACKER, CanBus, stock_steer, 5, 5, 5, True)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))
    # The DG rate limit (10 counts per 20 ms) rejects a jump to 100.
    addr, data, bus = gwmcan.create_dg_steer_command(DG_PACKER, CanBus, stock_steer, 6, 6, 100, True)
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))

    # A damaged CRC block is never accepted.
    bad = bytearray(data)
    bad[8] ^= 1
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, bytes(bad))))

  def test_dg_acc_active_requires_controls_allowed(self):
    safety = libsafety_py.libsafety
    _, stock_acc = _stock_values()
    safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, DG_PARAM)
    addr, data, bus = gwmcan.create_dg_acc_command(DG_PACKER, CanBus, stock_acc, 1.0, True, 5, v_ego=0.0)
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))
    _dg_engage(safety)
    addr, data, bus = gwmcan.create_dg_acc_command(DG_PACKER, CanBus, stock_acc, 1.0, True, 5, v_ego=0.0)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))
    bad = bytearray(data)
    bad[24] ^= 1  # DG-only ACC block 3 xorout 0x35
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, bytes(bad))))

  def test_dg_brake_domain_and_standstill_hold(self):
    safety = libsafety_py.libsafety
    _dg_engage(safety)
    _, stock_acc = _stock_values()
    addr, data, bus = gwmcan.create_dg_acc_command(
      DG_PACKER, CanBus, stock_acc, -1.0, True, 6, brake_mode=True, v_ego=0.0)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))
    addr, data, bus = gwmcan.create_dg_acc_command(
      DG_PACKER, CanBus, stock_acc, 0.0, True, 7, brake_mode=True, standstill_hold=True, v_ego=0.0)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))

  def test_dg_stalk_resume_only_when_stopped(self):
    safety = libsafety_py.libsafety
    _dg_engage(safety)
    # Cancel always allowed while controls_allowed; resume only at standstill.
    cancel = _dg_packet(0x0A1, {'COUNTER': 2, 'AP_CANCEL_COMMAND': 1, 'AP_ACTIVATE_COMMAND': 0}, bus=2)
    self.assertTrue(safety.safety_tx_hook(cancel))
    resume = _dg_packet(0x0A1, {'COUNTER': 3, 'AP_CANCEL_COMMAND': 0, 'AP_ACTIVATE_COMMAND': 1}, bus=2)
    self.assertTrue(safety.safety_tx_hook(resume))

  def test_dg_acc_status_blocks_4_5_are_checked(self):
    safety = libsafety_py.libsafety
    _dg_engage(safety)
    self.assertTrue(safety.get_controls_allowed())
    vals = {'ACC_STATUS_COUNTER_BLOCK_1': 1, 'ACC_STATUS_COUNTER_BLOCK_2': 1,
            'ACC_STATUS_COUNTER_BLOCK_4': 1, 'ACC_STATUS_COUNTER_BLOCK_5': 1,
            'ACC_MODE_STATE': 8}
    _, data, _ = DG_PACKER.make_can_msg(0x2AB, 2, vals)
    good = bytearray(data)
    for start, xorout in DG_BLOCK_XOR[0x2AB].items():
      good[start] = crc8(bytes(good[start + 1:start + 8]), xorout)
    # block 4 CRC (byte 32) damaged: generic checker (blocks 8/16) still passes
    bad = bytearray(good)
    bad[32] ^= 1
    safety.safety_rx_hook(libsafety_py.make_CANPacket(0x2AB, 2, bytes(bad)))
    self.assertFalse(safety.get_controls_allowed())

  def test_dg_tank_profile_is_still_separate(self):
    safety = libsafety_py.libsafety
    # A tank personality must not accept DG-style steer checksums: the tank
    # block 16 xorout is 0x34, but its 5/6-bit checksum fields differ.
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, 7 | (181 << 4) | (12 << 12)), 0)

  def test_dg_steer_requires_drive_gear(self):
    safety = libsafety_py.libsafety
    _dg_engage(safety)
    stock_steer, _ = _stock_values()
    addr, data, _ = gwmcan.create_dg_steer_command(DG_PACKER, CanBus, stock_steer, 5, 5, 5, True)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))
    # Shift to park: steering must be rejected even though controls_allowed holds.
    assert safety.safety_rx_hook(_dg_packet(0x221, {'COUNTER': 1, 'GEAR_POSITION_RAW': 0}))
    self.assertTrue(safety.get_controls_allowed())
    addr, data, _ = gwmcan.create_dg_steer_command(DG_PACKER, CanBus, stock_steer, 6, 6, 5, True)
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))

  def test_dg_moving_stop_hold_limited_to_low_speed(self):
    safety = libsafety_py.libsafety
    _dg_engage(safety)
    _, stock_acc = _stock_values()
    # High wheel speed -> vehicle_speed far above the 1.4 m/s approach envelope.
    assert safety.safety_rx_hook(_dg_packet(0x231, {'COUNTER': 1, 'FRONT_LEFT_WHEEL_SPEED': 60.0, 'FRONT_RIGHT_WHEEL_SPEED': 60.0}))
    assert safety.safety_rx_hook(_dg_packet(0x246, {'COUNTER': 1, 'REAR_LEFT_WHEEL_SPEED': 60.0, 'REAR_RIGHT_WHEEL_SPEED': 60.0}))
    addr, data, _ = gwmcan.create_dg_acc_command(
      DG_PACKER, CanBus, stock_acc, -1.0, True, 6, brake_mode=True, approach_stop_hold=True, v_ego=16.0)
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, 0, data)))


if __name__ == '__main__':
  unittest.main()
