import unittest

from opendbc.car import structs
from opendbc.car.gwm.tests.helpers import Chassis, DG, MK3, MK4, RAPTOR, TANK
from opendbc.car.gwm.values import CAR

ButtonType = structs.CarState.ButtonEvent.Type


class TestGwmCarState(unittest.TestCase):
  def test_dg_display_feedback(self):
    f = Chassis(DG, alpha=False)
    for selector, number, gap, expected in ((5, 7, 4, (7, 4)), (8, 3, 1, (3, 1)), (7, 1, 2, (0, 0)),
                                            (5, 15, 7, (0, 0)), (5, 1, 2, (1, 2))):
      cs = f.step({0x221: {"GEAR_POSITION_RAW": selector, "ACTUAL_GEAR_RAW": number}, 0x2AB: {"CAR_DISTANCE_SELECTION": gap}})
      self.assertEqual((cs.gwmGearNumber, cs.gwmCruiseGap), expected)
    cs = f.step(skip=(0x221, 0x2AB), dt=200_000_000)
    self.assertEqual((cs.gwmGearNumber, cs.gwmCruiseGap), (0, 0))
    self.assertEqual(Chassis(DG).step({0x2AB: {"CAR_DISTANCE_SELECTION": 4}}).gwmCruiseGap, 0)

  def test_chassis_and_pedals(self):
    for car in CAR:
      with self.subTest(car=car):
        f = Chassis(car)
        self.assertEqual(f.ci.update([]).gearShifter, "unknown")
        out = f.step()
        self.assertTrue(out.canValid)
        self.assertAlmostEqual(out.vEgoRaw, 15., delta=0.01)
        for side in ("fl", "fr", "rl", "rr"):
          self.assertAlmostEqual(getattr(out.wheelSpeeds, side), 15., delta=0.01)
        self.assertFalse(out.standstill)
        self.assertEqual(out.gearShifter, "drive")
        self.assertAlmostEqual(out.steeringAngleDeg, -20.)
        self.assertAlmostEqual(out.steeringRateDeg, -8.)
        self.assertEqual(out.steeringTorque, -20 if car == DG else -80)
        self.assertEqual(out.steeringTorqueEps, 0 if car in (DG, MK4) else 10)
        self.assertFalse(out.brakePressed or out.gasPressed)
        self.assertTrue(out.cruiseState.available)
        self.assertFalse(out.cruiseState.enabled)
        self.assertAlmostEqual(out.cruiseState.speed, 20.)

        if car == DG:
          extra = {0x149: {"BRAKE_PEDAL_STATE_RAW": 6}, 0x102: {"DRIVER_GAS_ACTIVE": 1}}
        elif car == MK4:
          extra = {0x120: {"BRAKE_PRESSED": 1}, 0xB5: {"GAS_USER": 4}}
        elif car == MK3:
          extra = {0x120: {"PEDAL_BRAKE_PRESSED": 1}, 0x60: {"GAS_POSITION": 4}}
        else:
          extra = {0x60: {"GAS_POSITION": 4, "BRAKE_PRESSED": 1}}
        extra[0x19C] = {"LEFT_TURN" if car == MK4 else "LEFT_TURN_SIGNAL": 1}
        extra[0x319] = {"DRIVER_DOOR" if car == MK4 else "DOOR_REAR_RIGHT_OPEN": 1}
        extra[0x351] = {"DRIVER_SEATBELT" if car == MK4 else "SEAT_BELT_DRIVER_STATE": 1}
        out = f.step(extra)
        self.assertTrue(out.brakePressed and out.gasPressed and out.seatbeltUnlatched and out.doorOpen)
        self.assertTrue(out.leftBlinker)
        self.assertFalse(out.rightBlinker)
        self.assertEqual(f.step({0x2AB: {"ACC_SPEED_SELECTION": 255}}).cruiseState.speed, -1.)

  def test_bsm_missing_or_stale_blocks_both_sides(self):
    for car in (DG, MK3, TANK, RAPTOR):
      with self.subTest(car=car):
        f = Chassis(car)
        out = f.step(skip=(0x16F,))
        self.assertTrue(out.leftBlindspot and out.rightBlindspot and out.canValid)
        out = f.step({0x16F: {"BSM_RIGHT": 2}})
        self.assertTrue(out.rightBlindspot)
        self.assertFalse(out.leftBlindspot)
        out = f.step(skip=(0x16F,), dt=500_000_001)
        self.assertTrue(out.leftBlindspot and out.rightBlindspot)
        out = f.step()
        self.assertFalse(out.leftBlindspot or out.rightBlindspot)

  def test_cruise_follows_stock_in_pcm_mode(self):
    for car in CAR:
      with self.subTest(car=car):
        f = Chassis(car, alpha=False)
        self.assertFalse(f.step().cruiseState.enabled)
        if car == MK4:
          out = f.step({0xC7: {"GEAR_STALK_POSITION": 90}, 0x2AB: {"CRUISE_ENGAGED": 1}})
        else:
          acc = {"ACC_MODE_STATE": 8} if car == DG else {"CRUISE_STATE_2": 3}
          f.step({0xA1: {"AP_ACTIVATE_COMMAND" if car == DG else "AP_ENABLE_COMMAND": 1}})
          out = f.step({0x2AB: acc})
        self.assertFalse(out.buttonEnable)
        self.assertTrue(out.cruiseState.enabled)
        self.assertFalse(f.step().cruiseState.enabled)

  def test_only_clean_dedicated_release_arms(self):
    for car in (DG, MK3, TANK, RAPTOR):
      with self.subTest(car=car):
        f = Chassis(car)
        press = {0xA1: {"AP_ACTIVATE_COMMAND" if car == DG else "AP_ENABLE_COMMAND": 1}}
        # Held at startup, speed buttons, cancellation and dropped frames.
        f.step(press)
        self.assertFalse(f.step().buttonEnable)
        f.step({0xA1: {"AP_INCREASE_SPEED_COMMAND": 1}})
        speed = f.step()
        self.assertFalse(speed.buttonEnable)
        self.assertEqual(speed.buttonEvents[0].type, ButtonType.accelCruise)
        f.step(press)
        cancel = f.step({0xA1: {"AP_CANCEL_COMMAND": 1}})
        self.assertFalse(cancel.buttonEnable)
        self.assertEqual(cancel.buttonEvents[0].type, ButtonType.cancel)
        f.step()
        f.step(press)
        self.assertFalse(f.step(dt=150_000_000).buttonEnable)
        self.assertFalse(f.step(press).buttonEnable)
        self.assertTrue(f.step().buttonEnable)
        self.assertFalse(f.step().buttonEnable)

  def test_coalesced_stalk_edges(self):
    for car in (DG, MK3, TANK, RAPTOR):
      for levels, cancel, expected in (((1, 0), False, True), ((1, 0), True, False),
                                       ((1, 0, 1), False, False), ((1, 0, 1, 0), False, False)):
        with self.subTest(car=car, levels=levels, cancel=cancel):
          f = Chassis(car)
          f.step()
          key = "AP_ACTIVATE_COMMAND" if car == DG else "AP_ENABLE_COMMAND"
          frames = [(f.now + i * 10_000_000, [f.packer.make_can_msg(0xA1, 0, {key: level, "AP_CANCEL_COMMAND": int(cancel and i == 1)})])
                    for i, level in enumerate(levels, 1)]
          out = f.ci.update(frames)
          self.assertEqual([e.pressed for e in out.buttonEvents if e.type == ButtonType.mainCruise], list(levels))
          self.assertEqual(out.buttonEnable, expected)
          f.now = frames[-1][0]
          self.assertFalse(f.step().buttonEnable)

  def test_button_counter_gap(self):
    for car in (TANK, RAPTOR, DG, MK3, MK4):
      with self.subTest(car=car):
        f = Chassis(car)
        f.step()
        if car == MK4:
          self.assertFalse(f.step({0xC7: {"COUNTER": 2, "GEAR_STALK_POSITION": 75}}).buttonEnable)
        else:
          f.step({0xA1: {"AP_ACTIVATE_COMMAND" if car == DG else "AP_ENABLE_COMMAND": 1}})
          self.assertFalse(f.step({0xA1: {"COUNTER": 3}}).buttonEnable)

  def test_mk4_soft_down_no_hard_stalk_rebound(self):
    f = Chassis(MK4)
    soft = {0xC7: {"GEAR_STALK_POSITION": 75}}
    f.step()
    self.assertFalse(f.step({0xC7: {"GEAR_STALK_POSITION": 90}}).buttonEnable)
    self.assertFalse(f.step(soft).buttonEnable)
    f.step()
    self.assertFalse(f.step(soft).buttonEnable)
    self.assertFalse(f.step(soft).buttonEnable)
    self.assertTrue(f.step().buttonEnable)
    for pos in (75, 90, 75, 15):
      self.assertFalse(f.step({0xC7: {"GEAR_STALK_POSITION": pos}}).buttonEnable)
    self.assertFalse(f.step({**soft, 0x120: {"BRAKE_PRESSED": 1}}).buttonEnable)
    f.step()
    out = f.step({**soft, 0x2AB: {"CRUISE_ENGAGED": 1}})
    self.assertFalse(out.buttonEnable)
    self.assertEqual(out.buttonEvents[0].type, ButtonType.cancel)

  def test_dg_parking_brake_and_transitions(self):
    for state in (0x15, 0x19, 0x14, 0x24, 0xff):
      f = Chassis(DG)
      f.step()
      f.step({0xA1: {"AP_ACTIVATE_COMMAND": 1}})
      out = f.step({0x16B: {"EPB_STATE_RAW": state}})
      self.assertFalse(out.buttonEnable)
      self.assertEqual(out.parkingBrake, state in (0x15, 0x19))
      self.assertEqual(out.carNotReady, state in (0x14, 0x24))
      self.assertEqual(out.vehicleSensorsInvalid, state == 0xff)
      self.assertFalse(f.step().buttonEnable)
      self.assertTrue(f.step(skip=(0x16B,), dt=200_000_001).vehicleSensorsInvalid)

  def test_batched_pedal_edges(self):
    for car in CAR:
      f = Chassis(car)
      f.step()
      brake = (0x149, "BRAKE_PEDAL_STATE_RAW", 6) if car == DG else (0x120 if car in (MK3, MK4) else 0x60,
                                                                   "PEDAL_BRAKE_PRESSED" if car == MK3 else "BRAKE_PRESSED", 1)
      gas = (0x102, "DRIVER_GAS_ACTIVE", 1) if car == DG else (0xB5, "GAS_USER", 0.394) if car == MK4 else (0x60, "GAS_POSITION", 0.394)
      for attr, (addr, signal, value) in (("gasPressed", gas), ("brakePressed", brake)):
        frames = [f.packer.make_can_msg(addr, 0, {signal: v}) for v in (value, 0)]
        self.assertTrue(getattr(f.ci.update([(f.now, frames)]), attr), car)
        self.assertFalse(getattr(f.step(), attr))

  def test_eps_faults(self):
    for car in (TANK, RAPTOR, MK3):
      with self.subTest(car=car):
        self.assertTrue(Chassis(car).step({0x147: {"EPS_FAULT_PERMANENT": 1}}).steerFaultPermanent)

    f = Chassis(DG)
    status = "EPS_LKA_TORQUE_DELIVERED_STATUS"
    valid = "EPS_LKA_TORQUE_DELIVERED_VALID"
    self.assertFalse(f.step({0x162: {status: 3, valid: 0}}).steerFaultPermanent)
    # A short inhibit revokes Panda permission even before the diagnostic debounce.
    self.assertFalse(f.step({0x162: {status: 2, valid: 1}}).steerFaultTemporary)
    self.assertTrue(f.step({0x162: {status: 2, valid: 1}}).steeringDisengage)
    self.assertFalse(f.step({0x162: {status: 1, valid: 1}}).steerFaultTemporary)
    # Only a sustained inhibit (>=1 s) is a temporary fault.
    for _ in range(60):
      out = f.step({0x162: {status: 2, valid: 1}}, dt=20_000_000)
    self.assertTrue(out.steerFaultTemporary)
    self.assertTrue(out.steeringDisengage)
    self.assertFalse(f.step({0x162: {status: 1, valid: 1}}).steerFaultTemporary)
    self.assertTrue(f.step({0x162: {status: 3, valid: 1}}).steerFaultPermanent)
    self.assertTrue(f.step({0xA1: {"STEERING_ANGLE_SENSOR_STATUS": 3}}).steerFaultPermanent)
    self.assertEqual(f.step({0x221: {"GEAR_POSITION_RAW": 8}}).gearShifter, "manumatic")
    self.assertAlmostEqual(f.step({0x245: {"YAW_RATE_VALID": 1, "VEHICLE_YAW_RATE": 0.1}}).yawRate, 0.1, delta=0.0002)

    f = Chassis(MK4)
    fault = {0x147: {"EPS_FAULT_PERMANENT": 1}}
    self.assertFalse(f.step(fault).steerFaultPermanent)
    self.assertFalse(f.step(fault).steerFaultTemporary)
    for _ in range(50):
      out = f.step(fault, dt=20_000_000)
    self.assertTrue(out.steerFaultTemporary)
    self.assertFalse(f.step().steerFaultTemporary)
    self.assertTrue(f.step({0x147: {"DRIVER_TORQUE": 401}}).steeringDisengage)

  def test_templates_and_timeouts(self):
    for car in CAR:
      with self.subTest(car=car):
        f = Chassis(car)
        f.step()
        cs = f.ci.CS
        valid = cs.steer_stock_data
        self.assertEqual(len(valid), 64)
        bad = bytearray(valid)
        bad[8] ^= 1
        for data in (valid[:8], bytes(bad)):
          f.ci.update([(f.now + 10_000_000, [(0x12B, data, 2)])])
          self.assertEqual(cs.steer_stock_data, valid)
          self.assertEqual(cs.steer_stock_timestamp, 0)  # retained for diagnosis, no longer a usable template
        for _ in range(26):
          out = f.step(skip=(0x12B,))
        self.assertFalse(out.canValid)
