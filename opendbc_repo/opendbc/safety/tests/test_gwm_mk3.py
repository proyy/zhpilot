# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import unittest

from opendbc.can import CANPacker
from opendbc.car import structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.checksums import crc8
from opendbc.car.gwm.values import CanBus
from opendbc.safety.tests.libsafety import libsafety_py

PACKER = CANPacker('gwm_haval_h6_mk3')
MK3_PARAM = (197 << 4) | 1  # profile 197 + LONG_CONTROL


def _pkt(addr, values, bus=0, crc_xor=None):
  data = bytearray(PACKER.make_can_msg(addr, bus, values)[1])
  if crc_xor is not None:
    data[0] = crc8(bytes(data[1:8]), crc_xor)
  return libsafety_py.make_CANPacket(addr, bus, bytes(data))


def _rx_base(safety, enable=1):
  assert safety.safety_rx_hook(_pkt(0x13B, {'FRONT_LEFT_WHEEL_SPEED': 60.0, 'COUNTER': 1}, 0, 0x7F))
  assert safety.safety_rx_hook(_pkt(0x060, {'GAS_POSITION': 0.0}, 0))
  assert safety.safety_rx_hook(_pkt(0x120, {'PEDAL_BRAKE_PRESSED': 0}, 0))
  assert safety.safety_rx_hook(_pkt(0x147, {'B_RX_DRIVER_TORQUE': 0, 'B_RX_EPS_TORQUE': 0}, 0))
  assert safety.safety_rx_hook(_pkt(0x0A1, {'STEERING_ANGLE': 100.0, 'AP_ENABLE_COMMAND': enable, 'COUNTER': 1}, 0, 0x2D))


class TestGwmMk3Safety(unittest.TestCase):
  def test_mk3_ap_enable_engages_and_steer_tx_limits(self):
    safety = libsafety_py.libsafety
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, MK3_PARAM), 0)
    self.assertFalse(safety.get_controls_allowed())
    _rx_base(safety)
    self.assertTrue(safety.get_controls_allowed())
    # pcm cruise: releasing AP_ENABLE again (falling edge) does not disarm
    safety.safety_rx_hook(_pkt(0x0A1, {'STEERING_ANGLE': 100.0, 'AP_ENABLE_COMMAND': 0, 'COUNTER': 1}, 0, 0x2D))
    self.assertTrue(safety.get_controls_allowed())

    stock = {'COUNTER': 0, 'BYPASS_ME': 0}
    frame = gwmcan.create_mk3_steer_command(PACKER, CanBus, stock, 3, True)[1]
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x12B, 0, frame)))
    # a 200-count step exceeds the 4-count/50 Hz rate window
    jump = gwmcan.create_mk3_steer_command(PACKER, CanBus, stock, 200, True)[1]
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x12B, 0, jump)))

  def test_mk3_cancel_and_brake_disarm(self):
    safety = libsafety_py.libsafety
    safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, MK3_PARAM)
    _rx_base(safety)
    self.assertTrue(safety.get_controls_allowed())
    safety.safety_rx_hook(_pkt(0x0A1, {'STEERING_ANGLE': 100.0, 'AP_CANCEL_COMMAND': 1, 'COUNTER': 1}, 0, 0x2D))
    self.assertFalse(safety.get_controls_allowed())

  def test_mk3_acc_tx_gas_brake_limits(self):
    safety = libsafety_py.libsafety
    safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, MK3_PARAM)
    _rx_base(safety)
    stock = {'BYPASSME_1': 0, 'SPEED_REAL': 0, 'COUNTER_BRAKE': 0, 'BYPASSME_2': 0,
             'BYPASS_ACC1': 0, 'BYPASS_ACC2': 0, 'COUNTER_ACC': 0, 'BRAKE_OR_GAS_REQ': 0,
             'STANDSTILL_1': 0, 'STANDSTILL_2': 0, 'STANDSTILL_3': 0}
    gas = gwmcan.create_mk3_longitudinal_command(PACKER, CanBus, stock, 0.5, True, False)[1]
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x143, 0, gas)))
    brake = gwmcan.create_mk3_longitudinal_command(PACKER, CanBus, stock, -0.5, True, False)[1]
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x143, 0, brake)))
    # out-of-range brake demand (107 is the max; this asks for 173)
    bad = gwmcan.create_mk3_longitudinal_command(PACKER, CanBus, stock, -2.0, True, False)[1]
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x143, 0, bad)))


if __name__ == '__main__':
  unittest.main()
