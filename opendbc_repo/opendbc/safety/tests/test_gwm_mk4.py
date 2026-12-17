# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import unittest

from opendbc.can import CANPacker
from opendbc.car import structs
from opendbc.car.gwm import gwmcan
from opendbc.safety.tests.libsafety import libsafety_py

PACKER = CANPacker('gwm_haval_h6_phev_mk4')
MK4_PARAM = (199 << 4) | 1  # profile 199 + LONG_CONTROL


def _pkt(addr, values, bus=0):
  _, data, _ = PACKER.make_can_msg(addr, bus, values)
  return libsafety_py.make_CANPacket(addr, bus, bytes(data))


def _engage(safety):
  for addr, vals, bus in (
    (0x13B, {'WHEEL_SPEED_FL': 60.0, 'WHEEL_SPEED_FR': 60.0, 'WHEEL_SPEED_RL': 60.0, 'WHEEL_SPEED_RR': 60.0}, 0),
    (0x0A1, {'STEERING_ANGLE': 10.0, 'STEERING_DIRECTION': 0}, 0),
    (0x147, {'DRIVER_TORQUE': 0, 'EPS_FAULT_PERMANENT': 0}, 0),
    (0xB5, {'GAS_USER': 0.0}, 0),
    (0x120, {'BRAKE_PRESSED': 0}, 0),
    (0xC7, {'STALK_DOWN': 1, 'STALK_FURTHER': 0}, 0),
    (0x2AB, {'CRUISE_ENGAGED': 1, 'ACC_SPEED_SELECTION': 50}, 2),
  ):
    assert safety.safety_rx_hook(_pkt(addr, vals, bus)), hex(addr)


class TestGwmMk4Safety(unittest.TestCase):
  def test_mk4_soft_down_engages_and_steer_tx_checks(self):
    safety = libsafety_py.libsafety
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, MK4_PARAM), 0)
    self.assertFalse(safety.get_controls_allowed())
    _engage(safety)
    self.assertTrue(safety.get_controls_allowed())

    stock = PACKER.make_can_msg(0x12B, 0, {})[1]
    frame = gwmcan.create_mk4_steer_command(stock, 5.0, True)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x12B, 0, frame)))
    # 400 deg is outside the 300 deg command envelope
    bad = gwmcan.create_mk4_steer_command(stock, 400.0, True)
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x12B, 0, bad)))

  def test_mk4_acc_tx_limits(self):
    safety = libsafety_py.libsafety
    self.assertEqual(safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, MK4_PARAM), 0)
    _engage(safety)
    stock = PACKER.make_can_msg(0x143, 0, {})[1]
    good = gwmcan.create_mk4_longitudinal_command(stock, 500, 0, False, True)
    self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x143, 0, good)))
    # gas request must not carry brake magnitude, and vice versa
    bad = gwmcan.create_mk4_longitudinal_command(stock, 500, 20, False, True)
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x143, 0, bad)))
    # without LONG_CONTROL (alpha_long False) ACC_CMD is not transmittable
    no_long = MK4_PARAM & ~1
    safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, no_long)
    self.assertFalse(safety.safety_tx_hook(libsafety_py.make_CANPacket(0x143, 0, good)))

  def test_mk4_cancel_exits(self):
    safety = libsafety_py.libsafety
    safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, MK4_PARAM)
    _engage(safety)
    self.assertTrue(safety.get_controls_allowed())
    cancel = _pkt(0x0A1, {'STEERING_ANGLE': 10.0, 'STEERING_DIRECTION': 0, 'AP_CANCEL_COMMAND': 1}, 0)
    self.assertTrue(safety.safety_rx_hook(cancel))
    self.assertFalse(safety.get_controls_allowed())

  def test_mk4_hard_down_does_not_engage(self):
    safety = libsafety_py.libsafety
    safety.set_safety_hooks(structs.CarParams.SafetyModel.gwm, MK4_PARAM)
    for addr, vals, bus in (
      (0x13B, {'WHEEL_SPEED_FL': 60.0, 'WHEEL_SPEED_FR': 60.0, 'WHEEL_SPEED_RL': 60.0, 'WHEEL_SPEED_RR': 60.0}, 0),
      (0x0A1, {'STEERING_ANGLE': 10.0, 'STEERING_DIRECTION': 0}, 0),
      (0x147, {'DRIVER_TORQUE': 0}, 0), (0xB5, {'GAS_USER': 0.0}, 0), (0x120, {'BRAKE_PRESSED': 0}, 0),
      (0xC7, {'STALK_DOWN': 1, 'STALK_FURTHER': 1}, 0),  # hard down = stock ACC, not ours
    ):
      safety.safety_rx_hook(_pkt(addr, vals, bus))
    self.assertFalse(safety.get_controls_allowed())


if __name__ == '__main__':
  unittest.main()
