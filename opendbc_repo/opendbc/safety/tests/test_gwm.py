#!/usr/bin/env python3
"""Exercise both copies of the GWM safety model with complete, DBC-encoded RX streams."""
import unittest

import opendbc.safety.tests.common as common
from opendbc.car import Bus
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.checksums import BLOCK_XOR_BY_DBC, MK4_CRC_INIT, crc8, mk4_crc8
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.values import CAR, DBC, CarControllerParams
from opendbc.car.structs import CarParams
from opendbc.testing import parameterized_class

TANK, RAPTOR, DG = CAR.GWM_TANK_500, CAR.GWM_HAVAL_RAPTOR_23_24, CAR.GWM_HAVAL_DG
MK3, MK4 = CAR.GWM_HAVAL_H6_PHEV_2024, CAR.GWM_HAVAL_H6_PHEV19_MK4
STEER, ACC, STALK, CRUISE = 0x12B, 0x143, 0xA1, 0x2AB
CAMERA = (STEER, ACC, CRUISE)
GEARS = {
  TANK: (0x236, "GEAR_POSITION", 3),
  RAPTOR: (0x12F, "DRIVE_MODE", 1),
  DG: (0x221, "GEAR_POSITION_RAW", 5),
  MK3: (0x12F, "DRIVE_MODE", 1),
  MK4: (0x221, "GEAR_REAL", 1),
}


@parameterized_class("car", [(car,) for car in CAR])
class TestGwmSafetyBase(common.SafetyTest):
  car: CAR
  SAFETY_MODEL = CarParams.SafetyModel.gwm
  TX_MSGS = [[STEER, 0], [ACC, 0], [STALK, 2]]
  TX_MSG_LENGTHS = {STEER: 64, ACC: 64}

  def setUp(self):
    self.DBC = DBC[self.car][Bus.pt]
    self.gear, self.gear_signal, self.drive = GEARS[self.car]
    self.switch = 0xC7 if self.car == MK4 else STALK
    self.enable = "AP_ACTIVATE_COMMAND" if self.car == DG else "AP_ENABLE_COMMAND"
    self.modulus = 16 if self.car == MK4 else 15
    self.blocks = MK4_CRC_INIT if self.car == MK4 else BLOCK_XOR_BY_DBC[self.DBC]
    self._configure()

  def _configure(self, alpha=True):
    cp = CarInterface.get_params(self.car, {}, [], alpha, False, False)
    self.assertEqual(cp.safetyConfigs[0].safetyModel.raw, self.SAFETY_MODEL)
    self.SAFETY_PARAM = cp.safetyConfigs[0].safetyParam
    self.params = CarControllerParams(cp)
    super().setUp()
    self.assertEqual(self.safety.get_current_safety_mode(), self.SAFETY_MODEL)
    self.assertEqual(self.safety.get_current_safety_param(), self.SAFETY_PARAM)
    self.time = 1_000_000
    self.safety.set_timer(self.time)
    self.camera = {}

  def _advance(self, delta=20_000):
    self.time += delta
    self.safety.set_timer(self.time)

  def _cruise(self, active):
    if self.car == MK4:
      return {"CRUISE_ENGAGED": active}
    if self.car == DG:
      return {"ACC_MODE_STATE": 8 if active else 4}
    return {"CRUISE_STATE_2": 3 if active else 2}

  def _inputs(self, speed=18, cruise=False):
    values = {STALK: {}, self.gear: {self.gear_signal: self.drive}, STEER: {}, ACC: {}, CRUISE: self._cruise(cruise)}
    if self.car == DG:
      values.update({0x149: {}, 0x102: {}, 0x162: {"DRIVER_STEERING_TORQUE": 0},
                     0x16B: {"EPB_STATE_RAW": 4},
                     0x231: {"FRONT_LEFT_WHEEL_SPEED": speed, "FRONT_RIGHT_WHEEL_SPEED": speed},
                     0x246: {"REAR_LEFT_WHEEL_SPEED": speed, "REAR_RIGHT_WHEEL_SPEED": speed}})
    elif self.car == MK4:
      values.update({0x147: {}, 0xB5: {}, 0x120: {}, 0xC7: {"GEAR_STALK_POSITION": 15},
                     0x13B: {f"WHEEL_SPEED_{side}": speed for side in ("FL", "FR", "RL", "RR")}})
    else:
      values.update({0x60: {}, 0x147: {"B_RX_EPS_TORQUE": 0},
                     0x13B: {f"{side}_WHEEL_SPEED": speed for side in ("FRONT_LEFT", "FRONT_RIGHT", "REAR_LEFT", "REAR_RIGHT")}})
      if self.car == MK3:
        values[0x120] = {}
    return values

  def _receive(self, addr, values):
    bus = 2 if addr in CAMERA else 0
    _, data, _ = self.packer.make_can_msg(addr, bus, values)
    self.assertTrue(self._rx(common.make_msg(bus, addr, dat=data)), f"{addr:#x}")
    if addr in CAMERA:
      self.camera[addr] = data

  def _stream(self, speed=18, cruise=False, missing=None):
    for addr, values in self._inputs(speed, cruise).items():
      if addr != missing:
        self._receive(addr, values)

  def _press(self):
    if self.car == MK4:
      self._receive(self.switch, {"GEAR_STALK_POSITION": 75})
      self.assertFalse(self.safety.get_controls_allowed())
      self._receive(self.switch, {"GEAR_STALK_POSITION": 15})
    else:
      self._receive(STALK, {self.enable: 1})
      self.assertFalse(self.safety.get_controls_allowed())
      self._receive(STALK, {})

  def _engage(self):
    self._stream()
    self.assertTrue(self.safety.safety_config_valid())
    self.assertFalse(self.safety.get_controls_allowed())
    self._press()
    self.assertTrue(self.safety.get_controls_allowed())

  def _steer(self, value=0):
    if self.car == MK4:
      return gwmcan.create_angle_command(self.packer, self.camera[STEER], value)[1]
    return gwmcan.create_torque_command(self.packer, self.car, self.camera[STEER], value)[1]

  def _acc(self, braking=False):
    base = self.camera[ACC]
    accel = -1. if braking else 1.
    if self.car == DG:
      return gwmcan.create_dg_acc_command(self.packer, base, accel, 5., braking, False, False, False)[0][1]
    if self.car == MK3:
      return gwmcan.create_mk3_acc_command(self.packer, base, self.params, accel, False)[1]
    if self.car == MK4:
      return gwmcan.create_mk4_acc_command(self.packer, base, 2000, 30, braking)[1]
    return gwmcan.create_longitudinal_command(self.packer, self.car, base, self.params, accel, False)[1]

  def _command(self, address, data):
    return self._tx(common.make_msg(0, address, dat=data))

  def _rechecksum(self, addr, data):
    # Recompute CRCs after changing a single signal without also fixing
    # redundant fields or counters that are deliberately inconsistent.
    checksum = mk4_crc8 if self.car == MK4 else crc8
    for start, key in self.blocks[addr].items():
      if self.car == RAPTOR and addr == STEER and start == 16:
        key = 0xd5
      data[start] = checksum(data[start + 1:start + 8], key)
    return bytes(data)

  def _assert_inactive(self):
    self.assertFalse(self.safety.get_controls_allowed())
    self.assertFalse(self._command(STEER, self._steer()))
    self.assertFalse(self._command(ACC, self._acc()))
    for addr in (STEER, ACC):
      self.assertEqual(self.safety.safety_fwd_hook(2, addr), 0)

  def test_allowlist_and_bad_params(self):
    for alpha in (False, True):
      self._configure(alpha)
      cfg = self.safety.safety_a.setup.current_safety_config
      expected = {(STEER, 0, 64)}
      if alpha:
        expected.add((ACC, 0, 64))
      if self.car != MK4:
        expected.add((STALK, 2, 8))
      self.assertEqual({(m.addr, m.bus, m.len) for m in cfg.tx_msgs[0:cfg.tx_msgs_len]}, expected)
      self.assertEqual({m.msg[0].addr for m in cfg.rx_checks[0:cfg.rx_checks_len]}, set(self._inputs()))
    for flags in range(16):
      if flags in (0, 1 if self.car in (MK3, MK4) else 7):
        continue
      self.safety.set_safety_hooks(self.SAFETY_MODEL, (self.SAFETY_PARAM & 0xfff0) | flags)
      self.assertEqual(self.safety.safety_a.setup.current_safety_config.tx_msgs_len, 0)
      self.assertEqual(self.safety.get_rx_checks_len(), 0)
    for param in (0, 1, 0x3b7, 0xffff):
      self.safety.set_safety_hooks(self.SAFETY_MODEL, param)
      self.assertEqual(self.safety.safety_a.setup.current_safety_config.tx_msgs_len, 0)
      self.assertEqual(self.safety.get_rx_checks_len(), 0)
      self.assertEqual(self.safety.safety_fwd_hook(2, STEER), 0)

  def test_required_rx_and_startup(self):
    for missing in self._inputs():
      with self.subTest(missing=hex(missing)):
        self._configure()
        self._stream(missing=missing)
        self._press()
        self.assertFalse(self.safety.get_controls_allowed())
    self._configure()
    self._stream()
    self._assert_inactive()
    self._receive(self.gear, {self.gear_signal: 0})
    self._press()
    self._assert_inactive()

  def test_cruise_edge_stock_long(self):
    self._configure(alpha=False)
    self._stream(cruise=True)
    self._receive(CRUISE, self._cruise(True))
    self._assert_inactive()
    self._receive(CRUISE, self._cruise(False))
    self._press()
    self._assert_inactive()
    self._receive(CRUISE, self._cruise(True))
    self.assertTrue(self.safety.get_controls_allowed())
    self.assertTrue(self._command(STEER, self._steer()))
    self.assertFalse(self._command(ACC, self._acc()))
    self.assertEqual(self.safety.safety_fwd_hook(2, ACC), 0)
    self._receive(CRUISE, self._cruise(False))
    self._assert_inactive()

  def test_incomplete_gesture(self):
    self._stream(missing=self.switch)
    self._press()  # switch held at boot
    self._assert_inactive()
    self._configure()
    self._stream()
    if self.car != MK4:
      self._receive(STALK, {self.enable: 1})
    self.packer.make_can_msg(self.switch, 0, {})  # drop one counter
    self._receive(self.switch, {"GEAR_STALK_POSITION": 75} if self.car == MK4 else {})
    self._assert_inactive()
    self._configure()
    self._stream()
    if self.car == MK4:
      self._receive(0xC7, {"GEAR_STALK_POSITION": 90})
      self._press()  # passing through soft-down on the return stroke
    else:
      self._receive(STALK, {self.enable: 1})
      self._receive(STALK, {"AP_CANCEL_COMMAND": 1})
      self._receive(STALK, {})
    self._assert_inactive()
    self._configure()
    self._stream()
    self._advance(100_001)
    self._press()
    self._assert_inactive()

  def test_cancel_brake_fault_and_gear(self):
    if self.car == DG:
      brake = (0x149, {"BRAKE_PEDAL_STATE_RAW": 6})
      eps = (0x162, {"EPS_LKA_TORQUE_DELIVERED_VALID": 1, "EPS_LKA_TORQUE_DELIVERED_STATUS": 2})
    elif self.car == MK4:
      brake = (0x120, {"BRAKE_PRESSED": 1})
      eps = (0x147, {"DRIVER_TORQUE": 401})
    else:
      brake = (0x120, {"PEDAL_BRAKE_PRESSED": 1}) if self.car == MK3 else (0x60, {"BRAKE_PRESSED": 1})
      eps = (0x147, {"EPS_FAULT_PERMANENT": 1})
    events = [brake, eps, (STALK, {"AP_CANCEL_COMMAND": 1}), (self.gear, {self.gear_signal: 0})]
    if self.car == MK4:
      events.append((CRUISE, self._cruise(True)))
      events.extend((self.switch, {"GEAR_STALK_POSITION": pos}) for pos in (45, 60, 90))
    if self.car == MK3:
      events.append((CRUISE, {"CRUISE_STATE_2": 0}))
    if self.car == DG:
      events.append((STALK, {"STEERING_ANGLE_SENSOR_STATUS": 1}))
      events.extend((0x16B, {"EPB_STATE_RAW": epb}) for epb in (0x15, 0x19, 0x14, 0x24, 0xff))
    for addr, values in events:
      with self.subTest(addr=hex(addr), values=values):
        self._configure()
        self._engage()
        self.assertTrue(self._command(STEER, self._steer()))
        self.assertTrue(self._command(ACC, self._acc()))
        self._advance()
        self._stream()
        self._receive(addr, values)
        self._assert_inactive()

  def test_accelerator_override(self):
    self._engage()
    self.assertTrue(self._command(ACC, self._acc()))
    self._advance()
    self._receive(ACC, {})
    if self.car == DG:
      self._receive(0x102, {"DRIVER_GAS_ACTIVE": 1})
    elif self.car == MK4:
      self._receive(0xB5, {"GAS_USER": 10})
    else:
      self._receive(0x60, {"GAS_POSITION": 10})
    self.assertTrue(self.safety.get_gas_pressed_prev())
    self.assertFalse(self._command(ACC, self._acc()))
    self.assertFalse(self._command(ACC, self._acc(True)))
    self.assertEqual(self.safety.safety_fwd_hook(2, ACC), 0)
    self.assertTrue(self._command(STEER, self._steer()))

  def test_cancel_only(self):
    if self.car == MK4:
      self.assertFalse(self._tx(common.make_msg(2, STALK, dat=bytes.fromhex("0000000000400000"))))
      return
    for extra in ({}, {self.enable: 1}, {"AP_INCREASE_SPEED_COMMAND": 1}, {"AP_DECREASE_SPEED_COMMAND": 1},
                  {"AP_INCREASE_DISTANCE_COMMAND": 1}, {"AP_REDUCE_DISTANCE_COMMAND": 1}):
      msg = self.packer.make_can_msg_safety(STALK, 2, {"AP_CANCEL_COMMAND": 1, **extra})
      self.assertEqual(self._tx(msg), not extra)
      msg[0].data[0] ^= 1
      self.assertFalse(self._tx(msg))
    self.assertFalse(self._tx(self.packer.make_can_msg_safety(STALK, 2, {self.enable: 1})))

  def test_relay_malfunction(self):
    for addr in (STEER, ACC):
      self._configure()
      self._engage()
      self._rx(common.make_msg(0, addr, dat=self.camera[addr]))
      self.assertTrue(self.safety.get_relay_malfunction())
      self.assertFalse(self._command(STEER, self._steer()))
      self.assertFalse(self._command(ACC, self._acc()))
      self.assertEqual(self.safety.safety_fwd_hook(0, STALK), -1)

  def test_command_crc_bus_and_length(self):
    self._engage()
    for addr, data in ((STEER, self._steer()), (ACC, self._acc())):
      for bus in (1, 2, 3):
        self.assertFalse(self._tx(common.make_msg(bus, addr, dat=data)))
      for length in (8, 16, 32, 48):
        self.assertFalse(self._command(addr, data[:length]))
      for start in self.blocks[addr]:
        corrupted = bytearray(data)
        corrupted[start + 1] ^= 1
        self.assertFalse(self._command(addr, corrupted), (addr, start))
      self.assertTrue(self._command(addr, data))

  def test_input_crc(self):
    for addr, values in self._inputs().items():
      # The extra 0x60 blocks on Tank and Raptor do not carry safety inputs.
      for start in self.blocks.get(addr, {}):
        if self.car in (TANK, RAPTOR) and addr == 0x60 and start > 16:
          continue
        with self.subTest(addr=hex(addr), start=start):
          self._configure()
          self._engage()
          msg = self.packer.make_can_msg_safety(addr, 2 if addr in CAMERA else 0, values)
          msg[0].data[start] ^= 1
          self.assertFalse(self._rx(msg))
          self._assert_inactive()

  def test_counter_rollover(self):
    self._engage()
    for frame in range(2 * self.modulus):
      for addr, data in ((STEER, self._steer()), (ACC, self._acc(frame % 2))):
        self.assertEqual(data[15] & 15, (frame + 1) % self.modulus)
        self.assertTrue(self._command(addr, data))
        self.assertFalse(self._command(addr, data))
      self._advance()
      self._stream()

  def test_counter_failures(self):
    self._engage()
    # DG has an independent second counter, with 15 reserved. All
    # other dual-counter steering profiles require identical copies.
    invalid = 15 if self.car == DG else 8
    command = bytearray(self._steer())
    command[23] = (command[23] & 0xf0) | invalid
    self.assertFalse(self._command(STEER, self._rechecksum(STEER, command)))
    received = self.packer.pack(STEER, {})
    received[23] = (received[23] & 0xf0) | invalid
    checksum = mk4_crc8 if self.car == MK4 else crc8
    received[16] = checksum(received[17:24], self.blocks[STEER][16])
    self.assertFalse(self._rx(common.make_msg(2, STEER, dat=received)))
    self._assert_inactive()

    self._configure()
    self._engage()
    repeated = self.packer.make_can_msg_safety(STALK, 0, {})
    self.assertTrue(self._rx(repeated))
    for _ in range(common.MAX_WRONG_COUNTERS - 1):
      self.assertTrue(self._rx(repeated))
    self.assertFalse(self._rx(repeated))
    self._assert_inactive()

  def test_duplicate_template_after_timeout(self):
    self._engage()
    commands = {STEER: self._steer(), ACC: self._acc()}
    for addr, data in commands.items():
      self.assertTrue(self._command(addr, data))
    self._advance(40_001)
    for addr, data in commands.items():
      self._rx(common.make_msg(2, addr, dat=self.camera[addr]))
      self.assertFalse(self._command(addr, data))
      self.assertEqual(self.safety.safety_fwd_hook(2, addr), 0)

  def test_fresh_template_and_tx_spacing(self):
    self._engage()
    stale = {STEER: self._steer(), ACC: self._acc()}
    self._stream()
    for addr, data in stale.items():
      self.assertFalse(self._command(addr, data))  # latest count already forwarded
    for _ in range(2):
      for addr, data in ((STEER, self._steer()), (ACC, self._acc())):
        self.assertTrue(self._command(addr, data))
      self._advance(9_999)
      self._stream()
      for addr, data in ((STEER, self._steer()), (ACC, self._acc())):
        self.assertFalse(self._command(addr, data))
      self._advance(1)
    # If a new camera frame was blocked in transit, its counter can be
    # used by the already active replacement stream.
    steer, acc = self._steer(), self._acc()
    self._stream()
    self.assertTrue(self._command(STEER, steer))
    self.assertTrue(self._command(ACC, acc))

  def test_forwarding_timeout(self):
    self._engage()
    self.assertTrue(self._command(STEER, self._steer()))
    self.assertEqual(self.safety.safety_fwd_hook(2, STEER), -1)
    self.assertEqual(self.safety.safety_fwd_hook(2, ACC), 0)
    self._advance()
    self._stream()
    self.assertTrue(self._command(ACC, self._acc()))
    self._advance(19_999)
    for addr in (STEER, ACC):
      self.assertEqual(self.safety.safety_fwd_hook(2, addr), -1)
    for addr in (STALK, 0x147, 0x162):
      self.assertEqual(self.safety.safety_fwd_hook(0, addr), 2)
    self.assertEqual(self.safety.safety_fwd_hook(2, CRUISE), 0)
    self.assertFalse(self._command(STEER, bytes(64)))  # must not renew the deadline
    self._advance(1)
    self.assertEqual(self.safety.safety_fwd_hook(2, STEER), 0)
    self.assertEqual(self.safety.safety_fwd_hook(2, ACC), -1)
    self._advance()
    self.assertEqual(self.safety.safety_fwd_hook(2, ACC), 0)

  def test_stale_inputs(self):
    for addr in (STEER, ACC, self.gear):
      self._configure()
      self._engage()
      self._advance(100_001 if addr in CAMERA else 500_001)
      self._stream(missing=addr)
      self.assertFalse(self._command(STEER, self._steer()))
      self.assertFalse(self._command(ACC, self._acc()))
      self._advance(1_000_001)
      self.safety.safety_tick()
      self._assert_inactive()

  def test_steer_redundant_signals(self):
    self._engage()
    steer = self._steer(1)
    # Enable/config on MK4. Basic checksum, reflected torque, direction
    # and request bit on torque platforms.
    fields = ((21, 1), (22, 1)) if self.car == MK4 else ((9, 4), (10, 4), (12, 0x80), (15, 0x20))
    for index, mask in fields:
      corrupted = bytearray(steer)
      corrupted[index] ^= mask
      self.assertFalse(self._command(STEER, self._rechecksum(STEER, corrupted)), index)
    self.assertTrue(self._command(STEER, steer))

  def test_steering_limits(self):
    for sign in (-1, 1):
      self._configure()
      self._engage()
      if self.car == MK4:
        self._check_angle_limits(sign)
      else:
        self._check_torque_limits(sign)

  def _check_torque_limits(self, sign):
    maximum, step, rt_delta = {TANK: (253, 4, 52), RAPTOR: (201, 4, 52), DG: (300, 10, 160), MK3: (253, 4, 100)}[self.car]
    self.assertFalse(self._command(STEER, self._steer(sign * (step + 1))))
    self.assertTrue(self._command(STEER, self._steer(sign * step)))
    for limit, reference in ((maximum, maximum), (rt_delta, 0)):
      self._advance()
      self._stream()
      for excess in (1, 0):
        self.safety.set_desired_torque_last(sign * limit)
        self.safety.set_rt_torque_last(sign * reference)
        self.safety.set_torque_meas(sign * limit, sign * limit)
        self.assertEqual(self._command(STEER, self._steer(sign * (limit + excess))), excess == 0)

    # An interruption must force the next command to ramp from zero.
    self._advance(40_000)
    self._stream()
    self.assertFalse(self._command(STEER, self._steer(sign * (step + 1))))
    self.assertTrue(self._command(STEER, self._steer(sign * step)))

  def _check_angle_limits(self, sign):
    self.assertFalse(self._command(STEER, self._steer(sign * 2.2)))
    for target in (2.1, 4.2, 6.3):
      self.assertTrue(self._command(STEER, self._steer(sign * target)))
      self._advance()
      self._stream()
    # Within the 2.1 degree step, enforce the measured-angle window too.
    self.assertFalse(self._command(STEER, self._steer(sign * 8.2)))
    self.assertTrue(self._command(STEER, self._steer(sign * 8.1)))
    self._advance(40_000)
    self._stream()
    self._receive(STALK, {"STEERING_ANGLE": 300, "STEERING_DIRECTION": sign < 0})
    self.assertFalse(self._command(STEER, self._steer(sign * 300.1)))
    self.assertTrue(self._command(STEER, self._steer(sign * 300.)))
    self._advance(40_000)
    for _ in range(common.MAX_SAMPLE_VALS):
      self._stream(speed=120)
    self.assertFalse(self._command(STEER, self._steer(sign * 2.)))
    self.assertTrue(self._command(STEER, self._steer(sign * .1)))

  def test_driver_intervention(self):
    for sign in (-1, 1):
      self._configure()
      self._engage()
      if self.car == MK4:
        self._receive(0x147, {"DRIVER_TORQUE": sign * 400})
        self.assertTrue(self.safety.get_controls_allowed())
        self._receive(0x147, {"DRIVER_TORQUE": sign * 401})
        self._assert_inactive()
      else:
        if self.car == DG:
          addr, values = 0x162, {"DRIVER_STEERING_TORQUE": -sign * 1024}
        else:
          addr, values = 0x147, {"B_RX_DRIVER_TORQUE": -sign * (100 if self.car == MK3 else 200)}
        for _ in range(common.MAX_SAMPLE_VALS):
          self._receive(addr, values)
        self.assertFalse(self._command(STEER, self._steer(sign * 2)))

  def test_longitudinal_limits(self):
    self._engage()
    if self.car == DG:
      # Signed acceleration uses a +32767 wire offset, up to 0xffff.
      lower, upper, brake_off, min_brake, max_brake = 32767 - 1872, 65535, 181, 13, 139
    else:
      lower, upper, brake_off, min_brake, max_brake = {
        TANK: (192, 3680, 181, 0, 135), RAPTOR: (0, 2048, 140, 0, 67),
        MK3: (192, 4769, 181, 0, 107), MK4: (0, 2500, 140, 0, 60),
      }[self.car]
    for value in (lower - 1, lower, upper, upper + 1):
      if value < 0 or value > 65535:
        continue
      data = bytearray(self._acc())
      if self.car == DG:
        data[10:12] = value.to_bytes(2, "big")
      else:
        data[27] = (data[27] & 0xe0) | (value >> 8)
        data[28] = value & 0xff
      self.assertEqual(self._command(ACC, self._rechecksum(ACC, data)), lower <= value <= upper, value)
      self._advance()
      self._stream()
    for brake in (min_brake - 1, min_brake, max_brake, max_brake + 1):
      data = bytearray(self._acc(True))
      data[13] = brake_off - brake
      self.assertEqual(self._command(ACC, self._rechecksum(ACC, data)), min_brake <= brake <= max_brake, brake)
      self._advance()
      self._stream()

  def test_longitudinal_conflicting_requests(self):
    self._engage()
    for braking in (False, True):
      data = bytearray(self._acc(braking))
      if not braking:
        data[13] -= 1
      elif self.car == DG:
        data[11] ^= 1
      else:
        data[28] += 1
      self.assertFalse(self._command(ACC, self._rechecksum(ACC, data)))
    data = bytearray(self._acc())
    data[9] = 0  # unsupported control state
    self.assertFalse(self._command(ACC, self._rechecksum(ACC, data)))
    if self.car == DG:
      for speed in (18, 0):
        self._stream(speed=speed)
        hold = gwmcan.create_dg_acc_command(self.packer, self.camera[ACC], -1., 0., True, True, True, True)[0]
        self.assertEqual(self._command(ACC, hold[1]), speed == 0)
    elif self.car == MK4:
      self._configure()
      self._stream(speed=0)
      self._press()
      self._assert_inactive()


if __name__ == "__main__":
  unittest.main()
