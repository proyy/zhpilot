# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import math
import unittest

from opendbc.can import CANPacker
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.values import CAR
from opendbc.car.gwm.checksums import DG_BLOCK_XOR, crc8
from opendbc.car.gwm.radar_interface import oem_longitudinal_ready, dg_target_longitudinal_speed_mps
from opendbc.car.gwm.values import DBC, Bus


PACKER = CANPacker('gwm_haval_dg')


def _frame(addr, values, bus):
  _, data, _ = PACKER.make_can_msg(addr, bus, values)
  data = bytearray(data)
  for start, xorout in DG_BLOCK_XOR.get(addr, {}).items():
    data[start] = crc8(bytes(data[start + 1:start + 8]), xorout)
  return (addr, bytes(data), bus)


def _target(distance, status=1, speed_raw=160, azimuth=0.0):
  return _frame(0x2B8, {'PRIMARY_TARGET_STATUS_RAW': status,
                        'PRIMARY_TARGET_DISTANCE': distance,
                        'PRIMARY_TARGET_AZIMUTH': azimuth,
                        'PRIMARY_TARGET_LONGITUDINAL_SPEED_RAW': speed_raw}, 2)


def _wheels(counter=0):
  wf = _frame(0x231, {'COUNTER': counter, 'FRONT_LEFT_WHEEL_SPEED': 0.0, 'FRONT_RIGHT_WHEEL_SPEED': 0.0}, 0)
  wr = _frame(0x246, {'COUNTER': counter, 'REAR_LEFT_WHEEL_SPEED': 0.0, 'REAR_RIGHT_WHEEL_SPEED': 0.0}, 0)
  return [wf, wr]


class TestDgRadar(unittest.TestCase):
  def setUp(self):
    self.cp = CarInterface.get_params(CAR.GWM_HAVAL_DG, {}, [], True, False, False)
    self.cps = CarInterface.get_params_sp(self.cp, CAR.GWM_HAVAL_DG, {}, [], True, False, False)
    self.ri = CarInterface.RadarInterface(self.cp, self.cps)

  def test_dg_radar_enabled_and_available(self):
    self.assertFalse(self.cp.radarUnavailable)

  def test_dg_radar_confirms_after_two_consistent_targets(self):
    first = self.ri.update([(1_000_000_000, [_target(30.0), *_wheels()])])
    self.assertEqual(len(getattr(first, 'points', [])), 0)
    second = self.ri.update([(1_100_000_000, [_target(31.0), *_wheels()])])
    self.assertEqual(len(second.points), 1)
    point = second.points[0]
    self.assertAlmostEqual(point.dRel, 31.0)
    self.assertAlmostEqual(point.vRel, 10.0)  # 160 * 0.0625 m/s, wheel speed 0
    self.assertTrue(self.ri.oem_healthy)

  def test_dg_target_discontinuity_holds_positive_accel(self):
    # S5 regression: a DG target jump/re-selection briefly inhibits positive
    # accel (same behavior the Raptor path has), via accel_hold_until_ns.
    self.ri.update([(1_000_000_000, [_target(30.0), *_wheels()])])
    self.ri.update([(1_100_000_000, [_target(31.0), *_wheels()])])
    self.assertTrue(self.ri.oem_healthy)
    self.assertEqual(self.ri.accel_hold_until_ns, 0)
    self.ri.update([(1_200_000_000, [_target(100.0), *_wheels()])])  # big jump
    self.assertGreater(self.ri.accel_hold_until_ns, self.ri.clock())

  def test_dg_radar_azimuth_is_left_positive(self):
    az = 2.0
    self.ri.update([(1_000_000_000, [_target(30.0, azimuth=az), *_wheels()])])
    out = self.ri.update([(1_100_000_000, [_target(31.0, azimuth=az), *_wheels()])])
    self.assertAlmostEqual(out.points[0].yRel, -31.0 * math.tan(math.radians(az)), places=3)

  def test_dg_radar_clear_status_is_healthy(self):
    out = self.ri.update([(1_000_000_000, [_target(0.0, status=0, speed_raw=0), *_wheels()])])
    self.assertEqual(list(out.points), [])
    self.assertTrue(self.ri.oem_healthy)

  def test_dg_radar_implausible_distance_is_unhealthy(self):
    self.ri.update([(1_000_000_000, [_target(0.0), *_wheels()])])  # status 1 with zero range
    self.assertFalse(self.ri.oem_healthy)
    self.assertFalse(oem_longitudinal_ready(self.cp, self.ri))

  def test_dg_target_speed_status_decode(self):
    self.assertEqual(dg_target_longitudinal_speed_mps(1, 160), 10.0)
    # status != 1: bit 9 is the sign bit for the 10-bit field
    self.assertAlmostEqual(dg_target_longitudinal_speed_mps(2, 0x3E0), -2.0)


if __name__ == '__main__':
  unittest.main()
