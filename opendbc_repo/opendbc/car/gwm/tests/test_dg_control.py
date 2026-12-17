# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import unittest

from opendbc.can import CANPacker
from opendbc.car import structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.values import CAR
from opendbc.car.gwm.tests.test_dg_carstate import _frame


def _dg_frames(packer):
  return [
    _frame(packer, 0x231, {'COUNTER': 0, 'FRONT_LEFT_WHEEL_SPEED': 60.0, 'FRONT_RIGHT_WHEEL_SPEED': 60.0}),
    _frame(packer, 0x246, {'COUNTER': 0, 'REAR_LEFT_WHEEL_SPEED': 60.0, 'REAR_RIGHT_WHEEL_SPEED': 60.0}),
    _frame(packer, 0x0A1, {'COUNTER': 0, 'STEERING_ANGLE': 0.0, 'STEERING_DIRECTION': 0,
                           'STEERING_RATE': 0.0, 'RATE_DIRECTION': 0, 'AP_ACTIVATE_COMMAND': 0}),
    _frame(packer, 0x162, {'COUNTER': 0, 'DRIVER_STEERING_TORQUE': 0,
                           'EPS_LKA_TORQUE_DELIVERED_STATUS': 0, 'EPS_LKA_TORQUE_DELIVERED_VALID': 1}),
    _frame(packer, 0x149, {'COUNTER': 0, 'BRAKE_PEDAL_STATE_RAW': 0}),
    _frame(packer, 0x102, {'COUNTER_BLOCK_0': 0, 'DRIVER_GAS_ACTIVE': 0}),
    _frame(packer, 0x221, {'COUNTER': 0, 'GEAR_POSITION_RAW': 5}),
    _frame(packer, 0x2AB, {'ACC_STATUS_COUNTER_BLOCK_1': 0, 'ACC_STATUS_COUNTER_BLOCK_2': 0,
                           'ACC_STATUS_COUNTER_BLOCK_4': 0, 'ACC_STATUS_COUNTER_BLOCK_5': 0,
                           'ACC_MODE_STATE': 4, 'ACC_SPEED_SELECTION': 60}),
    _frame(packer, 0x245, {'COUNTER': 0, 'VEHICLE_YAW_RATE': 0.0, 'YAW_RATE_VALID': 1}),
    _frame(packer, 0x19C, {'LEFT_TURN_SIGNAL': 0, 'RIGHT_TURN_SIGNAL': 0}),
    _frame(packer, 0x319, {'DOOR_DRIVER_OPEN': 0}),
    _frame(packer, 0x351, {'COUNTER': 0, 'SEAT_BELT_DRIVER_STATE': 0}),
  ]


def _provision_dg_templates(ci, packer, timestamp=1):
  cs = ci.CS
  cs.acc_stock_data = packer.make_can_msg(0x143, 0, dict(cs.acc_stock_values))[1]
  cs.acc_stock_timestamp = timestamp
  cs.steer_stock_data = packer.make_can_msg(0x12B, 0, dict(cs.steer_stock_values))[1]
  cs.steer_stock_timestamp = timestamp
  cs.eps_stock_data = packer.make_can_msg(0x162, 0, {})[1]
  cs.eps_stock_timestamp = timestamp
  cs.can_input_timestamp = timestamp
  cs.out.canValid = True


class TestDgControl(unittest.TestCase):
  def setUp(self):
    self.packer = CANPacker('gwm_haval_dg')
    self.cp = CarInterface.get_params(CAR.GWM_HAVAL_DG, {}, [], True, False, False)
    self.cps = CarInterface.get_params_sp(self.cp, CAR.GWM_HAVAL_DG, {}, [], True, False, False)
    self.ci = CarInterface(self.cp, self.cps)
    self.ci.update([(1, _dg_frames(self.packer))])
    _provision_dg_templates(self.ci, self.packer)
    self.cc = structs.CarControl()
    self.cc.enabled = True
    self.cc.latActive = True
    self.cc.longActive = True
    self.cc.actuators.accel = 1.0
    self.cc.actuators.torque = 0.4

  def test_dg_controller_builds_dg_acc_and_steer(self):
    out, sends = self.ci.CC.update(self.cc, structs.CarControlSP(), self.ci.CS, 1)
    self.assertEqual([a for a, _, _ in sends], [0x143, 0x12B])
    self.assertGreater(out.accel, 0)
    self.assertGreater(out.torqueOutputCan, 0)
    # The DG steer frame has the DG-only 5-bit basic checksum + XOR 0x34 block.
    steer = sends[1][1]
    self.assertEqual(steer[16], gwmcan.crc8(steer[17:24], 0x34))

  def test_dg_controller_idle_sends_nothing(self):
    cc = structs.CarControl()
    _out, sends = self.ci.CC.update(cc, structs.CarControlSP(), self.ci.CS, 1)
    self.assertEqual(sends, [])


if __name__ == '__main__':
  unittest.main()
