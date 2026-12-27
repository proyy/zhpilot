import math
import unittest
from types import SimpleNamespace

from opendbc.can import CANPacker
from opendbc.car import Bus, structs
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.carcontroller import CarController
from opendbc.car.gwm.checksums import crc8, mk4_crc8
from opendbc.car.gwm.protocol import TemplateFreshness
from opendbc.car.gwm.values import CAR, DBC, CarControllerParams, GearShifter

TANK = CAR.GWM_TANK_500
RAPTOR = CAR.GWM_HAVAL_RAPTOR_23_24
DG = CAR.GWM_HAVAL_DG
MK3 = CAR.GWM_HAVAL_H6_PHEV_2024
MK4 = CAR.GWM_HAVAL_H6_PHEV19_MK4
TAIL = bytes.fromhex("ffeeddccbbaa9988")


class TestGwmCommands(unittest.TestCase):
  def test_torque_layout(self):
    for car in (TANK, RAPTOR, DG, MK3):
      packer = CANPacker(DBC[car][Bus.pt])
      maximum = CarControllerParams(structs.CarParams(carFingerprint=car)).STEER_MAX
      for torque in range(-maximum, maximum + 1):
        counter = (torque + maximum) % 15
        base = packer.make_can_msg("STEER_CMD", 2, {"COUNTER": counter}, base=bytes(56) + TAIL)[1]
        address, data, bus = gwmcan.create_torque_command(packer, car, base, torque)
        self.assertEqual((address, bus, len(data)), (0x12B, 0, 64))
        self.assertEqual(data[24:], base[24:])
        self.assertEqual(data[8], crc8(data[9:16], 0x9b))
        self.assertEqual((int.from_bytes(data[12:14], 'big') >> 5) & 1023, (torque - 1) & 1023)
        self.assertEqual((int.from_bytes(data[9:11], 'big') >> 2) & 255, (1 - torque) & 255)
        self.assertEqual(data[12] >> 7, int(torque > (1 if car in (TANK, RAPTOR) else 0)))
        self.assertTrue(data[15] & 0x20)
        self.assertEqual(data[15] & 15, (counter + 1) % 15)
        self.assertEqual(data[16], crc8(data[17:24], 0xd5 if car == RAPTOR else 0x34))
        self.assertEqual(data[23] & 15, 1 if car == DG else data[15] & 15)
        self.assertEqual(data[17:23], base[17:23])

  def test_cancel_preserves_sensor(self):
    for car in (TANK, RAPTOR, DG, MK3):
      packer = CANPacker(DBC[car][Bus.pt])
      base = bytes.fromhex("12345678abbdff") + bytes([14])
      addr, data, bus = gwmcan.create_cancel_command(packer, car, base)
      self.assertEqual((addr, bus), (0xa1, 2))
      self.assertEqual(data[1:5], base[1:5])
      self.assertEqual(data[5:], b'\x4d\xf3\x00')
      self.assertEqual(data[0], crc8(data[1:], 0x2d))

  def test_dg_brake_hysteresis_and_hold(self):
    p = CANPacker(DBC[DG][Bus.pt])
    (_, data, _), _ = gwmcan.create_dg_acc_command(p, bytes(64), 2.5, 22.5, False, False, False, False)
    self.assertEqual(data[10:12], b'\xff\xff')  # raw +32768 w.r.t. neutral, no wraparound
    braking = False
    for accel, expected in ((-.4, True), (.01, True), (.1, False), (-.1, False)):
      (_, data, _), braking = gwmcan.create_dg_acc_command(p, bytes(64), accel, 20., braking, False, False, False)
      self.assertEqual(braking, expected)
      self.assertEqual(data[9] & 3, 3 if braking else 2)
      self.assertEqual(data[13] < 181, braking)
      self.assertEqual(data[24], crc8(data[25:32], 0x35))
    for speed, expected, state in ((1.5, False, 3), (1.4, True, 3), (0., True, 6)):
      (_, data, _), _ = gwmcan.create_dg_acc_command(p, bytes(64), -1., speed, True, True, speed == 0., True)
      self.assertEqual(bool(data[12] & 32), expected)
      self.assertEqual(data[9] >> 2, state)
      if expected:
        self.assertEqual(data[13], 100)

  def test_mk4_counters_and_states(self):
    p = CANPacker(DBC[MK4][Bus.pt])
    base = p.make_can_msg("ACC_CMD", 2, {"COUNTER_0": 15, "COUNTER_BRAKE": 11, "COUNTER_2": 2, "COUNTER_ACC": 4}, base=bytes(56) + TAIL)[1]
    for braking in (True, False):
      _, data, _ = gwmcan.create_mk4_acc_command(p, base, 2500, 60, braking)
      self.assertEqual([data[i] & 15 for i in (7, 15, 23, 31)], [0, 12, 3, 5])
      self.assertEqual(data[9] & 31, 13 if braking else 12)
      self.assertEqual(data[13], 80 if braking else 140)
      self.assertEqual(int.from_bytes(data[27:29], "big") & 8191, 0 if braking else 2500)
      self.assertEqual((data[12] >> 7, data[29] >> 7), (int(not braking),) * 2)
      self.assertEqual(data[32:], base[32:])
      for start, init in ((0, 0xf9), (8, 0x73), (16, 0x3f), (24, 0x79)):
        self.assertEqual(data[start], mk4_crc8(data[start + 1:start + 8], init))

  def test_pedal_extremes(self):
    for car, gas_off, gas_max, brake_off, brake_max in ((TANK, 192, 3680, 181, 135), (RAPTOR, 0, 2048, 140, 67), (MK3, 192, 4769, 181, 107)):
      packer = CANPacker(DBC[car][Bus.pt])
      params = CarControllerParams(structs.CarParams(carFingerprint=car))
      base = packer.make_can_msg("ACC_CMD", 2, {"COUNTER_BRAKE": 14}, base=bytes(56) + TAIL)[1]
      for accel in (params.ACCEL_MIN, 0., params.ACCEL_MAX):
        if car == MK3:
          _, data, _ = gwmcan.create_mk3_acc_command(packer, base, params, accel, False)
          self.assertEqual([data[i] & 15 for i in (15, 23, 31)], [0, 0, 0])
        else:
          _, data, _ = gwmcan.create_longitudinal_command(packer, car, base, params, accel, False)
          self.assertEqual([data[i] & 15 for i in (15, 23, 31)], [0, 0, 0])
          self.assertEqual(data[10:12], b'\x7f\xff')
        self.assertEqual(data[13], brake_off - (brake_max if accel < 0 else 0))
        self.assertEqual(int.from_bytes(data[27:29], 'big') & 8191, gas_max if accel > 0 else gas_off)
        self.assertEqual(data[32:], base[32:])

  def test_template_clocks(self):
    guard = TemplateFreshness()
    self.assertFalse(guard.update(bytes(63), 5, 5, 100))
    self.assertFalse(guard.update(bytes(64), 5, 4, 100))
    self.assertTrue(guard.update(bytes(64), 5, 5, 1_000_000_000))
    self.assertFalse(guard.update(bytes(64), 4, 5, 1_000_000_001))
    self.assertFalse(guard.update(bytes(64), 5, 5, 1_100_000_001))
    self.assertFalse(guard.update(bytes(64), 10, 100_000_011, 1_100_000_002))
    self.assertTrue(guard.update(bytes(64), 11, 100_000_011, 1_100_000_003))
    self.assertTrue(guard.consume())
    self.assertFalse(guard.consume())


class TestGwmControl(unittest.TestCase):
  @staticmethod
  def setup_controls(car, alpha=True):
    from opendbc.car.gwm.interface import CarInterface
    cp = CarInterface.get_params(car, {}, [], alpha, False, False)
    controller = CarController(DBC[car], cp)
    out = structs.CarState(canValid=True, gearShifter=GearShifter.drive, vEgo=15., vEgoRaw=15.)
    out.cruiseState.enabled = not alpha
    cs = SimpleNamespace(out=out, can_input_timestamp=1, cruise_timestamp=1, oem_healthy=True, accel_hold_until_ns=0, cancel_requested=False)
    for name, address in (("eps", 0x162 if car == DG else 0x147), ("steer", 0x12B), ("acc", 0x143), ("stalk", 0xA1)):
      setattr(cs, f"{name}_stock_data", controller.packer.make_can_msg(address, 0, {})[1])
      setattr(cs, f"{name}_stock_timestamp", 1)
    cc = structs.CarControl(enabled=True, latActive=True, longActive=True)
    cc.actuators.accel = 1.
    cc.actuators.torque = 1.
    cc.actuators.steeringAngleDeg = 15.
    return controller, cs, cc

  def test_axes_and_template_reuse(self):
    for car in CAR:
      for alpha in (False, True):
        controller, cs, cc = self.setup_controls(car, alpha)
        out, frames = controller.update(cc.as_reader(), cs, 1)
        self.assertEqual({a for a, _, _ in frames}, {0x12B, 0x143} if alpha else {0x12B})
        self.assertEqual(out.accel, float(alpha))
        if car == MK4:
          self.assertGreater(out.steeringAngleDeg, 0)
          self.assertLessEqual(out.steeringAngleDeg, 2.)
        else:
          self.assertEqual(out.torqueOutputCan, 10 if car == DG else 4 if car == MK3 else 3)
        for frame in range(1, 4):
          self.assertEqual(controller.update(cc, cs, frame * 10_000_000)[1], [])

  def test_disengage_and_overrides(self):
    for car in CAR:
      for field, value in (("canValid", False), ("canTimeout", True), ("brakePressed", True), ("stockAeb", True),
                           ("steerFaultPermanent", True), ("steeringDisengage", True), ("gearShifter", GearShifter.reverse)):
        controller, cs, cc = self.setup_controls(car)
        setattr(cs.out, field, value)
        self.assertEqual(controller.update(cc, cs, 1)[1], [])
      controller, cs, cc = self.setup_controls(car)
      cc.enabled = False
      self.assertEqual(controller.update(cc, cs, 1)[1], [])
      cc.enabled = True
      cs.out.gasPressed = True
      # DG sends on the first eligible template. Other platforms use even ticks.
      self.assertEqual([a for a, _, _ in controller.update(cc, cs, 2)[1]], [0x12B] if car == DG else [])
      self.assertEqual([a for a, _, _ in controller.update(cc, cs, 3)[1]], [] if car == DG else [0x12B])
      controller, cs, cc = self.setup_controls(car)
      cs.out.steerFaultTemporary = True
      self.assertEqual([a for a, _, _ in controller.update(cc, cs, 1)[1]], [0x143])

  def test_nonfinite_and_stale_inputs(self):
    for car in CAR:
      controller, cs, cc = self.setup_controls(car)
      cc.actuators.accel = cc.actuators.torque = cc.actuators.steeringAngleDeg = math.nan
      self.assertEqual(controller.update(cc, cs, 1)[1], [])
      controller, cs, cc = self.setup_controls(car)
      cs.can_input_timestamp = cs.eps_stock_timestamp = cs.steer_stock_timestamp = cs.stalk_stock_timestamp = 100_000_002
      self.assertEqual([a for a, _, _ in controller.update(cc, cs, 1)[1]], [0x12B])
      controller, cs, cc = self.setup_controls(car)
      cs.eps_stock_data = b''
      self.assertEqual([a for a, _, _ in controller.update(cc, cs, 1)[1]], [0x143])

  def test_target_inhibition(self):
    for car in (DG, RAPTOR):
      controller, cs, cc = self.setup_controls(car)
      cs.accel_hold_until_ns = 300_000_000
      out, frames = controller.update(cc, cs, 1)
      self.assertEqual(len(frames), 2)
      self.assertEqual((out.gas, out.accel), (0., 0.))
      controller, cs, cc = self.setup_controls(car)
      cs.oem_healthy = False
      self.assertEqual([a for a, _, _ in controller.update(cc, cs, 1)[1]], [0x12B])

  def test_mk4_angle_limits_and_override(self):
    controller, cs, cc = self.setup_controls(MK4)
    cs.out.steeringAngleDeg = -5.
    out, _ = controller.update(cc, cs, 1)
    self.assertLess(out.steeringAngleDeg, -3.)
    self.assertGreater(out.steeringAngleDeg, -5.)
    controller, cs, cc = self.setup_controls(MK4)
    cs.out.steeringTorque = 410.
    self.assertEqual([a for a, _, _ in controller.update(cc, cs, 1)[1]], [0x143])

  def test_dg_steering_follows_camera_phase(self):
    controller, cs, cc = self.setup_controls(DG, False)
    sent = []
    # A 50 Hz camera can change phase relative to the 100 Hz host. A short
    # interval must defer, not consume, the newly received template.
    for t, stamp in ((1, 1), (10, 10), (19, 10), (37, 37), (47, 37), (57, 57), (81, 60)):
      now = t * 1_000_000
      cs.can_input_timestamp = now
      cs.steer_stock_timestamp = stamp * 1_000_000
      if controller.update(cc, cs, now)[1]:
        sent.append(t)
    self.assertEqual(sent, [1, 19, 37, 57])
    cs.out.blockPcmEnable = True
    cs.can_input_timestamp = cs.steer_stock_timestamp = 90_000_000
    self.assertFalse(controller.update(cc, cs, 90_000_000)[1])

  def test_dg_compressed_rx_batches_do_not_burst_or_skip(self):
    controller, cs, cc = self.setup_controls(DG, False)
    sent = []
    for us, stamp in ((1000, 1000), (3800, 3800), (12840, 3800), (25620, 25620)):
      cs.can_input_timestamp = us * 1000
      cs.steer_stock_timestamp = stamp * 1000
      if controller.update(cc, cs, us * 1000)[1]:
        sent.append(us)
    self.assertEqual(sent, [1000, 12840, 25620])

  def test_dg_deferred_template_expires_on_frozen_can_clock(self):
    controller, cs, cc = self.setup_controls(DG, False)
    self.assertTrue(controller.update(cc, cs, 1)[1])
    cs.can_input_timestamp = cs.steer_stock_timestamp = 10_000_001
    self.assertFalse(controller.update(cc, cs, 10_000_001)[1])
    self.assertFalse(controller.update(cc, cs, 30_000_001)[1])

  def test_dg_cancel_waits_for_camera_feedback(self):
    controller, cs, cc = self.setup_controls(DG, False)
    cc.enabled = cc.latActive = False
    cc.cruiseControl.cancel = True

    def tick(ms, status, cruise=True):
      now = (ms + 1)*1_000_000
      cs.stalk_stock_timestamp = cs.can_input_timestamp = now
      cs.cruise_timestamp = (status + 1)*1_000_000
      cs.out.cruiseState.enabled = cruise
      return [a for a, _, _ in controller.update(cc, cs, now)[1]]
    self.assertEqual(tick(0, 0), [0xA1])
    self.assertFalse(tick(50, 0))
    self.assertEqual(tick(100, 100), [0xA1])
    self.assertFalse(tick(500, 500))
    self.assertEqual(tick(1100, 1100), [0xA1])
    self.assertFalse(tick(2100, 1200))
    self.assertFalse(tick(2200, 2200, False))
    self.assertEqual(tick(2300, 2300), [0xA1])

  def test_cancel_and_passive(self):
    for car in CAR:
      controller, cs, cc = self.setup_controls(car)
      cs.stalk_stock_data = controller.packer.make_can_msg(0xa1, 0, {"AP_CANCEL_COMMAND": 1})[1]
      cc.cruiseControl.cancel = True
      self.assertEqual(controller.update(cc, cs, 1)[1], [])
      controller, cs, cc = self.setup_controls(car)
      cc.cruiseControl.cancel = True
      cc.enabled = False
      self.assertEqual([a for a, _, _ in controller.update(cc, cs, 1)[1]], [] if car == MK4 else [0xa1])
      controller, cs, cc = self.setup_controls(car)
      controller.CP.passive = True
      cc.cruiseControl.cancel = True
      self.assertEqual(controller.update(cc, cs, 1)[1], [])

  def test_mk4_longitudinal_handoff(self):
    controller, cs, cc = self.setup_controls(MK4)
    cs.out.cruiseState.enabled = True
    self.assertEqual(controller.update(cc, cs, 1)[1], [])
    controller, cs, cc = self.setup_controls(MK4)
    cs.out.standstill = True
    cs.out.vEgoRaw = cs.out.vEgo = cc.actuators.accel = 0.
    out, _ = controller.update(cc, cs, 1)
    self.assertEqual(out.gas, 0.)
