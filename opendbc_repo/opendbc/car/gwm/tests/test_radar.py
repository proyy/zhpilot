import math
import unittest

from opendbc.can import CANPacker
from opendbc.car import Bus, structs
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.tests.helpers import Chassis
from opendbc.car.gwm.values import CAR, DBC

DG = CAR.GWM_HAVAL_DG
RAPTOR = CAR.GWM_HAVAL_RAPTOR_23_24


class RadarStream:
  """Play identical packets through the 100 Hz chassis and 20 Hz radar paths."""
  def __init__(self, car, alpha=True):
    self.ci = CarInterface(CarInterface.get_params(car, {}, [], alpha, False, False))
    self.ri = self.ci.RadarInterface(self.ci.CP)
    self.packer = CANPacker(DBC[car][Bus.pt])
    self.now = 1_000_000_000
    self.counter = 0

  def cycle(self, sample, *, wheels=True, wheel_kph=36, delayed=()):
    # Targets arrive at 10 Hz. Publish twice per sample, using only the
    # recorded timestamps so replay does not depend on system uptime.
    outputs = []
    for tick in range(10):
      frames = list(sample) if tick == 0 else []
      if tick == 1:
        frames.extend(delayed)
      if wheels and tick % 2 == 0 and self.ci.CP.carFingerprint == DG:
        for addr, axle in ((0x231, "FRONT"), (0x246, "REAR")):
          frames.append(self.packer.make_can_msg(addr, 0, {f"{axle}_LEFT_WHEEL_SPEED": wheel_kph, f"{axle}_RIGHT_WHEEL_SPEED": wheel_kph}))
      packets = [(self.now, frames)]
      self.ci.update(packets)
      result = self.ri.update(packets)
      if result is not None:
        outputs.append(result)
      self.now += 10_000_000
    assert len(outputs) == 2
    return outputs[-1]

  def dg(self, distance, status=1, raw=160, azimuth=0., **kwargs):
    msg = self.packer.make_can_msg(0x2B8, 2, {"PRIMARY_TARGET_STATUS_RAW": status, "PRIMARY_TARGET_DISTANCE": distance,
                                            "PRIMARY_TARGET_AZIMUTH": azimuth, "PRIMARY_TARGET_LONGITUDINAL_SPEED_RAW": raw})
    return self.cycle([msg], **kwargs)

  def raptor(self, distance_raw=952, echo=118, state=1, identifier=26, omit_range=False, mismatch=False, stagger=False):
    counter = self.counter
    self.counter = (counter + 1) % 15
    acc = self.packer.make_can_msg(0x2AB, 2, {"OEM_TARGET_STATE": state, "OEM_TARGET_RANGE_ECHO_RAW": echo, "COUNTER": counter,
                                             "OEM_TARGET_COUNTER": (counter + int(mismatch)) % 15})
    target = self.packer.make_can_msg(0x2B8, 2, {"OEM_TARGET_RANGE_RAW": distance_raw,
                                                "OEM_TARGET_ID": identifier, "OEM_TARGET_REL_SPEED_RAW": 4064})
    if stagger:
      return self.cycle([target], delayed=[acc])
    return self.cycle([acc] if omit_range else [acc, target])


class TestGwmRadar(unittest.TestCase):
  def test_new_or_invalid_target_prevents_stale_acceleration(self):
    for car in (DG, RAPTOR):
      f = Chassis(car)
      cc = structs.CarControl(enabled=True, longActive=True)
      cc.actuators.accel = 1.
      for _ in range(4):
        f.step()
      self.assertGreater(f.ci.apply(cc, f.now)[0].gas, 0.)
      if car == DG:
        target = {0x2B8: {"PRIMARY_TARGET_STATUS_RAW": 1, "PRIMARY_TARGET_DISTANCE": 30}}
        error = {0x2B8: {"PRIMARY_TARGET_STATUS_RAW": 1, "PRIMARY_TARGET_DISTANCE": 0}}
      else:
        target = {0x2AB: {"OEM_TARGET_STATE": 1, "OEM_TARGET_RANGE_ECHO_RAW": 60},
                  0x2B8: {"OEM_TARGET_RANGE_RAW": 480, "OEM_TARGET_ID": 11, "OEM_TARGET_REL_SPEED_RAW": 4096}}
        error = target | {0x2AB: {"OEM_TARGET_STATE": 1, "OEM_TARGET_RANGE_ECHO_RAW": 1}}
      for values in (target, error):
        f.step(skip=(0x2B8, 0x2AB))
        f.ci.apply(cc, f.now)
        f.step(values)
        out, tx = f.ci.apply(cc, f.now)
        self.assertEqual((out.accel, out.gas), (0., 0.))
        self.assertEqual([addr for addr, _, _ in tx], [0x143] if values is target else [])

  def test_dg_confirm_velocity_and_azimuth(self):
    f = RadarStream(DG)
    self.assertFalse(f.dg(110., azimuth=2.).points)
    self.assertGreater(f.ci.CS.accel_hold_until_ns, f.now)
    point = f.dg(110., azimuth=2.).points[0]
    self.assertAlmostEqual(point.vRel, 0., places=3)
    self.assertAlmostEqual(point.dRel, 110.)
    self.assertAlmostEqual(point.yRel, -110. * math.tan(math.radians(2.)), places=3)
    self.assertTrue(f.ci.CS.oem_healthy)
    self.assertFalse(f.dg(20.).points)
    self.assertGreater(f.ci.CS.accel_hold_until_ns, f.now)
    self.assertNotEqual(f.dg(20.).points[0].trackId, point.trackId)

  def test_dg_speed_signedness(self):
    for state, raw, v_rel in ((1, 512, 22.), (2, 992, -12.)):
      f = RadarStream(DG)
      f.dg(30., state, raw)
      point = f.dg(30. + 0.1 * v_rel, state, raw).points[0]
      self.assertAlmostEqual(point.vRel, v_rel, places=3)

  def test_dg_clear_invalid_and_missing_wheels(self):
    f = RadarStream(DG)
    self.assertFalse(f.dg(0., 0).points)
    self.assertTrue(f.ci.CS.oem_healthy)
    for distance, state in ((0., 1), (15., 4), (10., 0)):
      bad = f.dg(distance, state)
      self.assertTrue(bad.errors.radarUnavailableTemporary)
      self.assertFalse(bad.points)
      self.assertFalse(f.ci.CS.oem_healthy)
    f.dg(30.)
    f.dg(30., wheels=False)
    self.assertFalse(f.dg(30., wheels=False).points)
    self.assertFalse(f.ci.CS.oem_healthy)

  def test_dg_off_axis_capture(self):
    # Recorded 0x2B8 prefixes: a moving target beyond 100 m drifts from
    # -3 to -3.5 degrees, crossing the 6 m lateral limit with fresh wheel data.
    for alpha in (False, True):
      with self.subTest(alpha=alpha):
        f = RadarStream(DG, alpha)
        for prefix in ("dc019407dc505bf0207e8080", "dc019407e0506bf0207e8080"):
          rr = f.cycle([(0x2B8, bytes.fromhex(prefix) + bytes(52), 2)], wheel_kph=59.4)
        self.assertAlmostEqual(rr.points[0].dRel, 100.8, places=4)
        self.assertAlmostEqual(rr.points[0].yRel, 5.28, places=2)
        rr = f.cycle([(0x2B8, bytes.fromhex("dc019407e8509bef207e4080") + bytes(52), 2)], wheel_kph=59.4)
        self.assertFalse(rr.points or rr.errors.canError or f.ci.CS.oem_healthy)
        self.assertTrue(rr.errors.radarUnavailableTemporary)
        self.assertFalse(f.dg(0., 0).errors.radarUnavailableTemporary)

  def test_raptor_reacquires_after_gap_without_intermediate_ticks(self):
    f = RadarStream(RAPTOR)
    for _ in range(3):
      rr = f.raptor()
    previous = rr.points[0].trackId
    # The first tick after a stalled receive loop can contain both new
    # reports. It must not inherit a confirmed pair from before the stall.
    f.now += 400_000_000
    for _ in range(2):
      rr = f.raptor()
      self.assertFalse(f.ci.CS.oem_healthy)
      self.assertTrue(rr.errors.radarUnavailableTemporary)
      self.assertFalse(rr.points)
    self.assertNotEqual(f.raptor().points[0].trackId, previous)
    self.assertTrue(f.ci.CS.oem_healthy)

  def test_raptor_staggered_target_loss(self):
    # Recorded handoff. ACC follows the range by about 11 ms. A positive
    # range with ID 0 is not a clear until three more valid pairs arrive.
    f = RadarStream(RAPTOR)
    for _ in range(3):
      rr = f.raptor(147, 18, 1, 19, stagger=True)
    self.assertTrue(rr.points)
    for pair in ((1727, 215, 1, 0), (0, 0, 0, 0), (0, 0, 0, 255)):
      rr = f.raptor(*pair, stagger=True)
      self.assertFalse(f.ci.CS.oem_healthy)
      self.assertTrue(rr.errors.radarUnavailableTemporary)
      self.assertFalse(rr.points)
    rr = f.raptor(0, 0, 0, 255, stagger=True)
    self.assertTrue(f.ci.CS.oem_healthy)
    self.assertFalse(rr.errors.radarUnavailableTemporary or rr.points)

  def test_raptor_target_pair_recovery_and_reselection(self):
    f = RadarStream(RAPTOR)
    self.assertFalse(f.raptor().points)
    self.assertFalse(f.raptor().points)
    point = f.raptor().points[0]
    self.assertTrue(f.ci.CS.oem_healthy)
    self.assertAlmostEqual(point.dRel, 59.5)
    self.assertAlmostEqual(point.vRel, -1.)
    self.assertNotEqual(f.raptor(1906, 238).points[0].trackId, point.trackId)
    self.assertGreater(f.ci.CS.accel_hold_until_ns, f.now)
    for override in ({"identifier": 0}, {"echo": 98}, {"state": 0}, {"mismatch": True}, {"distance_raw": 2200, "echo": 275}):
      bad = f.raptor(**override)
      self.assertTrue(bad.errors.radarUnavailableTemporary)
      self.assertFalse(bad.points)
      self.assertFalse(f.ci.CS.oem_healthy)
    for _ in range(3):
      clear = f.raptor(0, 0, 0, 0)
    self.assertFalse(clear.points)
    self.assertTrue(f.ci.CS.oem_healthy)
    for _ in range(4):
      f.raptor(omit_range=True)
    self.assertFalse(f.ci.CS.oem_healthy)

  def test_target_loss_expires_without_packets(self):
    for car in (DG, RAPTOR):
      with self.subTest(car=car):
        f = RadarStream(car)
        for _ in range(3):
          radar = f.raptor() if car == RAPTOR else f.dg(30.)
        self.assertTrue(radar.points)
        for _ in range(35):
          f.ci.update([])
          radar = f.ri.update([])
        self.assertFalse(radar.points)
        self.assertTrue(radar.errors.radarUnavailableTemporary or radar.errors.canError)
        self.assertFalse(f.ci.CS.oem_healthy)

  def test_no_synthetic_lead_for_other_platforms(self):
    for car in (CAR.GWM_TANK_500, CAR.GWM_HAVAL_H6_PHEV_2024, CAR.GWM_HAVAL_H6_PHEV19_MK4):
      f = RadarStream(car)
      radar = f.cycle([])
      self.assertFalse(radar.points)
      self.assertFalse(radar.errors.canError or radar.errors.radarUnavailableTemporary)
