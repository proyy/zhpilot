# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

"""GWM CAN encoders (Tank 500 + Haval Raptor). Actuator fields use DBC physical units."""
import numpy as np
import math
from opendbc.car.gwm.checksums import BLOCK_XOR, crc8

# DBC name of the Haval Raptor platform (used to select Raptor-specific longitudinal
# release behavior in the carcontroller).
RAPTOR_DBC_NAME = "gwm_haval_raptor_pt"

# CRC-8 block table for ACC_CMD: (crc_byte, data_start, data_end, xorout)
ACC_CMD_CRC_BLOCKS = [(b, b + 1, b + 7, xorout) for b, xorout in BLOCK_XOR[0x143].items()]

COUNTER_MOD = 15

# longitudinal command encoding
ACC_MODE_STEADY = 2
LONG_STATE_DEMANDING = 3
LONG_STATE_STANDBY = 2

REQ_GAS = 12
REQ_BRAKE = 13

GAS_PCT_MAX = 43.6


def apply_acc_cmd_crcs(dat: bytearray) -> None:
  for cb, s, e, xo in ACC_CMD_CRC_BLOCKS:
    dat[cb] = crc8(bytes(dat[s:e + 1]), xo)


def _set_counter(dat: bytearray, counter: int) -> None:
  c = counter % COUNTER_MOD
  for b in (15, 23, 31):
    dat[b] = (dat[b] & 0xF0) | c


def brake_neutral_raw(brake_factor: float, brake_offset: float) -> int:
  """Wire byte for zero brake, derived from the car's DBC BRAKE_CMD scaling."""
  return int(round((0.0 - brake_offset) / brake_factor))


def brake_cmd_from_accel(accel: float, brake_factor: float, brake_offset: float,
                         ladder_abs: tuple, ladder_pct: tuple) -> int:
  """Map a desired decel (m/s^2, negative) to the b13 brake command byte.

  Interpolates this car's physical brake-percent ladder, then converts to the
  wire byte using its DBC factor/offset. Rounding matches the legacy Tank
  encoder (floor(counts + 0.5)) so Tank output is unchanged.
  """
  neutral = brake_neutral_raw(brake_factor, brake_offset)
  if accel >= 0:
    return neutral
  pct = float(np.interp(-accel, ladder_abs, ladder_pct))
  return neutral - int(np.floor(pct / brake_factor + 0.5))


def create_longitudinal_command(packer, CAN, stock_vals: dict, counter: int,
                                accel: float, active: bool, standstill: bool,
                                params, set_speed_kph: float | None = None, *, base: bytes | None = None, gas_extra_pct: float = 0.0):
  """Build ACC_CMD with brake and accelerator in mutually exclusive domains.

  ``params`` is the car's CarControllerParams: it carries the per-car brake
  ladder and gas feedforward (upstream GM-style lookups); the wire scaling
  (neutral, factor) is read from the car's DBC.
  """
  vals = dict(stock_vals)
  vals["COUNTER_BRAKE"] = counter % COUNTER_MOD
  vals["COUNTER_ACC"] = counter % COUNTER_MOD
  extra = min(10., max(0., gas_extra_pct)) if math.isfinite(gas_extra_pct) and accel>0. and active and not standstill else 0.
  vals["GAS_CMD"] = min(GAS_PCT_MAX, max(0.0, accel * params.GAS_PCT_PER_MS2) + extra) if active else 0.0
  is_raptor = packer.dbc.name == RAPTOR_DBC_NAME
  # Raptor host commands mimic the factory camera frame (acc_mode/long_state 0,
  # STANDSTILL_2 4); the panda safety model validates that shape. Tank uses the
  # openpilot ACC state machine (ACC_MODE_STEADY / LONG_STATE_DEMANDING).
  vals["STANDSTILL_2"] = 4 if is_raptor else (3 if active else 4)
  addr, dat, bus = packer.make_can_msg("ACC_CMD", CAN.main, vals, base=base)
  dat = bytearray(dat)

  braking = accel < 0 and active
  req = REQ_BRAKE if braking else REQ_GAS

  # b9 low5 = request domain
  dat[9] = (dat[9] & 0xE0) | req
  # The reference host uses the neutral acceleration field in pedal-request mode.
  if "REQUEST_FLAGS" in stock_vals and req != stock_vals.get("BRAKE_OR_GAS_REQ"):
    dat[9] = req
    dat[12] &= 0x3F
  dat[10] = 0x7F
  dat[11] = 0xFF
  # brake command (wire byte derived from this car's DBC BRAKE_CMD scaling)
  brake_sig = packer.dbc.addr_to_msg[addr].sigs["BRAKE_CMD"]
  dat[13] = (brake_cmd_from_accel(accel, brake_sig.factor, brake_sig.offset,
                                  params.BRAKE_LADDER_ABS, params.BRAKE_LADDER_PCT)
             if active else brake_neutral_raw(brake_sig.factor, brake_sig.offset))
  if is_raptor:
    # acc_mode = 0, long_state = 0, STANDSTILL_1 = 0 (factory-frame shape)
    dat[17] &= 0x0F
    dat[19] &= 0x0F
    dat[12] &= 0xDF
    # STANDSTILL_3 (b29 bit7): 1 on accelerator request, 0 on brake request
    dat[29] = (dat[29] & 0x7F) | ((0 if braking else 1) << 7)
  else:
    # Mode observed on stock brake requests.
    dat[17] = (dat[17] & 0x0F) | (ACC_MODE_STEADY << 4)
    # LONG_STATE
    long_state = LONG_STATE_DEMANDING if active else LONG_STATE_STANDBY
    dat[19] = (dat[19] & 0x0F) | (long_state << 4)
    # STANDSTILL_3 = b29 bit7, STANDSTILL_1 = b12 bit5
    dat[29] = (dat[29] & 0x7F) | ((0 if active else 1) << 7)
    dat[12] = (dat[12] & 0xDF) | ((1 if standstill else 0) << 5)

  _set_counter(dat, counter)
  apply_acc_cmd_crcs(dat)
  return addr, bytes(dat), bus

# STEER_CMD (0x12B) E2E CRC blocks (verified match 1.000)
STEER_CMD_CRC_BLOCKS = [(b, b + 1, b + 7, xorout) for b, xorout in BLOCK_XOR[0x12B].items()]

# Block-16 xorout for the HOST steer command differs by car EPS E2E profile:
# the camera always emits 0x34, Tank EPS accepts 0x34, Raptor EPS requires 0xD5
# (verified on every forwarded STEER_CMD frame of each car's driving capture).
STEER_BLOCK16_XOROUT_BY_DBC = {"gwm_tank_500_pt": 0x34, "gwm_haval_raptor_pt": 0xD5}

STEER_TORQUE_MAX = 253


def apply_steer_cmd_crcs(dat: bytearray, block16_xorout: int = 0x34) -> None:
  for cb, s, e, xo in STEER_CMD_CRC_BLOCKS:
    if cb == 16:
      xo = block16_xorout
    dat[cb] = crc8(bytes(dat[s:e + 1]), xo)


def steer_basic_checksum(counter: int, steer_req: int, invert_direction: int) -> int:
  return (60 - counter - 8 * steer_req - 2 * invert_direction + steer_req * invert_direction) & 0x3F


def create_steer_command(packer, CAN, stock_vals: dict, counter: int,
                         steer: float, steer_req: bool, *, base: bytes | None = None):
  """Build STEER_CMD (0x12B) preserving the stock camera LIVE_TAIL/bypass.

  steer is the desired torque in raw units (-STEER_TORQUE_MAX..STEER_TORQUE_MAX).
  TORQUE_CMD is a 10-bit signed field (offset 1) spanning b12 low7 + b13 high3.
  """
  c = counter % COUNTER_MOD
  req = int(bool(steer_req))
  vals = dict(stock_vals)
  vals["COUNTER"] = c
  vals["STEER_REQUEST"] = req
  vals["TORQUE_CMD"] = int(max(-STEER_TORQUE_MAX, min(STEER_TORQUE_MAX, steer))) if steer_req else 0
  addr, dat, bus = packer.make_can_msg("STEER_CMD", CAN.main, vals, base=base)
  dat = bytearray(dat)
  # The second counter shares the low nibble of the packed 64-bit block.
  dat[23] = (dat[23] & 0xF0) | c

  # The EPS cross-checks the commanded torque, so these must track it (not the
  # stock camera template): TORQUE_REFLECTED is the 8-bit two's-complement
  # negation of TORQUE_CMD, and INVERT_DIRECTION flags a positive torque.
  # Verified against all 59,917 Raptor frames actually forwarded to the EPS.
  torque_raw = ((dat[12] & 0x7F) << 3) | (dat[13] >> 5)
  torque_signed = torque_raw - 0x400 if torque_raw & 0x200 else torque_raw
  invert_direction = 1 if torque_signed > 0 else 0
  dat[12] = (dat[12] & 0x7F) | (invert_direction << 7)
  reflected = (-torque_signed) & 0xFF
  dat[10] = (dat[10] & 0x03) | ((reflected & 0x3F) << 2)

  # The lowest checksum bit also changes when the host advances the counter.
  bc = steer_basic_checksum(c, req, invert_direction)
  dat[9] = (bc << 2) | (reflected >> 6)

  apply_steer_cmd_crcs(dat, STEER_BLOCK16_XOROUT_BY_DBC[packer.dbc.name])
  return addr, bytes(dat), bus


# STEER_AND_AP_STALK (0xA1), 8-byte frame: CRC(b0) over b1..b7, poly 0x1D init 0 xorout 0x2D
STALK_CRC_XOROUT = BLOCK_XOR[0x0A1][0]


def create_buttons_command(packer, CAN, stock_vals: dict, counter: int,
                           cancel: bool = False, resume: bool = False,
                           speed_up: bool = False, speed_down: bool = False,
                           distance_up: bool = False, distance_down: bool = False, *, base: bytes | None = None):
  vals = dict(stock_vals)
  vals["COUNTER"] = counter % COUNTER_MOD
  cancel = cancel or bool(vals.get("AP_CANCEL_COMMAND"))
  if cancel or resume:
    vals["AP_CANCEL_COMMAND"] = int(cancel)
    vals["AP_ENABLE_COMMAND"] = int(resume and not cancel)
  for signal, requested in (("AP_REDUCE_DISTANCE_COMMAND", distance_down),
                            ("AP_INCREASE_DISTANCE_COMMAND", distance_up),
                            ("AP_DECREASE_SPEED_COMMAND", speed_down),
                            ("AP_INCREASE_SPEED_COMMAND", speed_up)):
    if requested:
      vals[signal] = 1
  # The physical stalk is on chassis bus 0 and its consumer is the camera on bus 2.
  addr, dat, bus = packer.make_can_msg("STEER_AND_AP_STALK", CAN.camera, vals, base=base)
  dat = bytearray(dat)
  dat[0] = crc8(bytes(dat[1:8]), STALK_CRC_XOROUT)
  return addr, bytes(dat), bus


# ---------------------------------------------------------------------------
# Haval DG (2020-26), ported from the zpilot DG implementation.
# DG shares message ids with Tank/Raptor but has its own ACC_CMD protocol
# (ACCEL_CMD in m/s^2 + ACC_ACTUATOR_DOMAIN) and a different STEER_CMD
# checksum/reflection layout.
# ---------------------------------------------------------------------------
DG_DBC_NAME = "gwm_haval_dg"

# DG steering command ceiling, matching CarControllerParams.STEER_MAX and the
# panda safety GWM_DG_STEER_LIMITS.max_torque (the DBC field itself is 10-bit).
DG_STEER_TORQUE_MAX = 300

DG_ACCEL_CMD_ENCODE_MIN = -3.9998779296875
DG_ACCEL_CMD_ENCODE_MAX = 4.0
# Speed-dependent inverse feed-forward measured on DG stock-control traffic.
DG_ACCEL_RESPONSE_BP = (0.0, 5.0, 12.5, 17.5, 22.5)
DG_ACCEL_RESPONSE_SLOPE = (1.0, 1.0, 0.5548, 0.3905, 0.3473)
DG_ACCEL_RESPONSE_INTERCEPT = (0.0, 0.0, -0.1590, -0.1234, -0.1033)
DG_BRAKE_ACCEL_PER_RAW_COUNT = 0.05023
DG_BRAKE_ACCEL_OFFSET = 2.096
# Enter the brake domain below the acceleration endpoint, leave it only once a
# positive acceleration is genuinely needed.
DG_BRAKE_MODE_EXIT_ACCEL = DG_BRAKE_ACCEL_PER_RAW_COUNT
DG_BRAKE_COMMAND_RAW_MIN = -139.0
DG_BRAKE_CONTROL_RAW_MIN = -111.0
DG_BRAKE_COMMAND_RAW_MAX = -13.0
DG_STANDSTILL_HOLD_BRAKE_CMD = -81.0

DG_ACC_CMD_STATE_INACTIVE = 2
DG_ACC_CMD_STATE_ACTIVE = 3
DG_ACC_CMD_STATE_STANDSTILL_HOLD = 6
DG_ACC_DOMAIN_ACCEL_OR_NEUTRAL = 2
DG_ACC_DOMAIN_BRAKE = 3


def dg_accel_response_params(v_ego: float) -> tuple[float, float]:
  v_ego = float(v_ego)
  if not math.isfinite(v_ego):
    v_ego = 0.0
  v_ego = max(0.0, v_ego)
  return (float(np.interp(v_ego, DG_ACCEL_RESPONSE_BP, DG_ACCEL_RESPONSE_SLOPE)),
          float(np.interp(v_ego, DG_ACCEL_RESPONSE_BP, DG_ACCEL_RESPONSE_INTERCEPT)))


def dg_accel_command_from_request(accel: float, v_ego: float) -> float:
  slope, intercept = dg_accel_response_params(v_ego)
  return (float(accel) - intercept) / slope


def dg_brake_command_for_accel(accel: float) -> float:
  return float(np.clip((float(accel) - DG_BRAKE_ACCEL_OFFSET) / DG_BRAKE_ACCEL_PER_RAW_COUNT,
                       DG_BRAKE_COMMAND_RAW_MIN, DG_BRAKE_COMMAND_RAW_MAX))


def dg_accel_for_brake_command(command: float) -> float:
  return DG_BRAKE_ACCEL_OFFSET + DG_BRAKE_ACCEL_PER_RAW_COUNT * float(command)


# Verified stock DG acceleration-domain minimum (-1872 / 8192 m/s^2).
DG_ACCEL_CMD_MIN = -1872 / 8192


def dg_accel_request_from_command(command: float, v_ego: float) -> float:
  slope, intercept = dg_accel_response_params(v_ego)
  return slope * float(command) + intercept


def dg_brake_mode_for_accel(accel: float, v_ego: float, brake_mode: bool) -> bool:
  brake_enter = dg_accel_request_from_command(DG_ACCEL_CMD_MIN, v_ego)
  return float(accel) < (DG_BRAKE_MODE_EXIT_ACCEL if brake_mode else brake_enter)


def dg_reflected_torque(torque: int) -> int:
  """Physical DBC value for TORQUE_REFLECTED, raw = (1 - TORQUE_CMD) & 0xFF."""
  raw = (1 - int(torque)) & 0xFF
  signed_raw = raw if raw < 0x80 else raw - 0x100
  return signed_raw - 1


def dg_steer_basic_checksum(torque: int, steer_req: bool, counter: int, invert_direction: bool) -> int:
  torque_one_adjust = int(steer_req and torque == 1)
  torque = int(torque)
  torque_byte_adjust = (1 - torque) // 256 if torque <= 1 else -((torque - 2) // 256)
  return (28 - 8 * int(steer_req) - int(counter) - int(invert_direction)
          + torque_one_adjust + torque_byte_adjust) & 0x1F


def create_dg_steer_command(packer, CAN, stock_values: dict, counter: int, counter_x34: int,
                            torque: int, steer_req: bool):
  """Build the DG STEER_CMD (0x12B) with its own 5-bit basic checksum and CRCs."""
  torque = int(max(-DG_STEER_TORQUE_MAX, min(DG_STEER_TORQUE_MAX, int(torque))))
  invert_direction = bool(steer_req and torque > 0)
  values = dict(stock_values)
  values.update({
    "TORQUE_REFLECTED": dg_reflected_torque(torque),
    "BASIC_CHECKSUM": dg_steer_basic_checksum(torque, steer_req, counter, invert_direction),
    "SET_ME_X01": 1,
    "TORQUE_CMD": torque,
    "INVERT_DIRECTION": int(invert_direction),
    "COUNTER": counter % COUNTER_MOD,
    "COUNTER_X34": counter_x34 % COUNTER_MOD,
    "STEER_REQUEST": int(bool(steer_req)),
  })
  data = packer.make_can_msg("STEER_CMD", CAN.main, values)[1]
  values["CRC_X9B"] = crc8(data[9:16], 0x9B)
  values["CRC_X34"] = crc8(data[17:24], 0x34)
  return packer.make_can_msg("STEER_CMD", CAN.main, values)


def create_dg_acc_command(packer, CAN, stock_values: dict, accel: float, active: bool,
                          counter: int, *, brake_mode: bool = False,
                          standstill_hold: bool = False, approach_stop_hold: bool = False,
                          v_ego: float = 0.0):
  """Build DG ACC_CMD (0x143): ACCEL_CMD in m/s^2 or independent BRAKE_CMD domain.

  Mirrors zpilot gwmcan.create_acc_command with the same defaults.
  """
  values = dict(stock_values)
  values.update({
    "ACC_COMMAND_BYTE_HIGH_RAW": 0,
    "BRAKE_STATIC_NIBBLE_HIGH": 0xF,
    "COUNTER_BRAKE": counter % COUNTER_MOD,
    "COUNTER_MID": counter % COUNTER_MOD,
    "ACC_STATIC_NIBBLE_LOW": 0,
  })

  if not active:
    values.update({
      "ACC_COMMAND_STATE_RAW": DG_ACC_CMD_STATE_INACTIVE,
      "ACC_ACTUATOR_DOMAIN": DG_ACC_DOMAIN_ACCEL_OR_NEUTRAL,
      "ACCEL_CMD": 0.0,
      "ACCEL_CMD_STATUS": 0,
      "ACC_STOP_HOLD_REQUEST": 0,
      "BRAKE_CMD": 0,
      "CAMERA_CONTROL_STATUS_RAW": 2,
      "ACC_CONTROL_STATUS_RAW": 2,
    })
  elif standstill_hold or approach_stop_hold:
    values.update({
      "ACC_COMMAND_STATE_RAW": (DG_ACC_CMD_STATE_STANDSTILL_HOLD if standstill_hold
                                else DG_ACC_CMD_STATE_ACTIVE),
      "ACC_ACTUATOR_DOMAIN": DG_ACC_DOMAIN_BRAKE,
      "ACCEL_CMD": 0.0,
      "ACCEL_CMD_STATUS": 0,
      "ACC_STOP_HOLD_REQUEST": 1,
      "BRAKE_CMD": DG_STANDSTILL_HOLD_BRAKE_CMD,
      "CAMERA_CONTROL_STATUS_RAW": 2 if standstill_hold else 3,
      "ACC_CONTROL_STATUS_RAW": 7 if standstill_hold else 3,
    })
  elif brake_mode:
    values.update({
      "ACC_COMMAND_STATE_RAW": DG_ACC_CMD_STATE_ACTIVE,
      "ACC_ACTUATOR_DOMAIN": DG_ACC_DOMAIN_BRAKE,
      "ACCEL_CMD": 0.0,
      "ACCEL_CMD_STATUS": 0,
      "ACC_STOP_HOLD_REQUEST": 0,
      "BRAKE_CMD": dg_brake_command_for_accel(accel),
      "CAMERA_CONTROL_STATUS_RAW": 3,
      "ACC_CONTROL_STATUS_RAW": 3,
    })
  else:
    accel_command = dg_accel_command_from_request(accel, v_ego)
    values.update({
      "ACC_COMMAND_STATE_RAW": DG_ACC_CMD_STATE_ACTIVE,
      "ACC_ACTUATOR_DOMAIN": DG_ACC_DOMAIN_ACCEL_OR_NEUTRAL,
      "ACCEL_CMD": float(np.clip(accel_command, DG_ACCEL_CMD_ENCODE_MIN, DG_ACCEL_CMD_ENCODE_MAX)),
      "ACCEL_CMD_STATUS": 2,
      "ACC_STOP_HOLD_REQUEST": 0,
      "BRAKE_CMD": 0,
      "CAMERA_CONTROL_STATUS_RAW": 3,
      "ACC_CONTROL_STATUS_RAW": 3,
    })

  data = packer.make_can_msg("ACC_CMD", CAN.main, values)[1]
  values["CRC_BRAKE_0xEF"] = crc8(data[9:16], 0xEF)
  values["CRC_MID_0x8A"] = crc8(data[17:24], 0x8A)
  values["CRC_ACC_0x35"] = crc8(data[25:32], 0x35)
  return packer.make_can_msg("ACC_CMD", CAN.main, values)


def create_dg_buttons_command(packer, CAN, stock_vals: dict, counter: int, cancel: bool = False,
                              resume: bool = False, speed_up: bool = False, speed_down: bool = False,
                              distance_up: bool = False, distance_down: bool = False, *, base=None):
  """DG stalk uses AP_ACTIVATE_COMMAND (same bit as Tank's AP_ENABLE_COMMAND)."""
  vals = dict(stock_vals)
  vals["COUNTER"] = counter % COUNTER_MOD
  cancel = cancel or bool(vals.get("AP_CANCEL_COMMAND"))
  if cancel or resume:
    vals["AP_CANCEL_COMMAND"] = int(cancel)
    vals["AP_ACTIVATE_COMMAND"] = int(resume and not cancel)
  for signal, requested in (("AP_REDUCE_DISTANCE_COMMAND", distance_down),
                            ("AP_INCREASE_DISTANCE_COMMAND", distance_up),
                            ("AP_DECREASE_SPEED_COMMAND", speed_down),
                            ("AP_INCREASE_SPEED_COMMAND", speed_up)):
    if requested:
      vals[signal] = 1
  addr, dat, bus = packer.make_can_msg("STEER_AND_AP_STALK", CAN.camera, vals, base=base)
  dat = bytearray(dat)
  dat[0] = crc8(bytes(dat[1:8]), STALK_CRC_XOROUT)
  return addr, bytes(dat), bus


# ---------------------------------------------------------------------------
# Haval H6 PHEV19 MK4 (2024-present LEMON platform), ported from
# AlexandreSato/opendbc branch haval2026-ngoline_gwm-haval-h6-phev-mk4
# (310fc59d5). Angle steering: patch the camera's own STEER_CMD / ACC_CMD
# frames rather than composing them.
# ---------------------------------------------------------------------------
MK4_DBC_NAME = "gwm_haval_h6_phev_mk4"
MK4_STEER_CRC_POLY = 0x1D
MK4_STEER_CRC_INIT = 0x05
MK4_COUNTER_CRC_INIT = 0xD1
MK4_STEER_ANGLE_OFFSET = -779.6
MK4_STEER_ANGLE_SCALE = 0.1
MK4_LKAS_ENABLE_ACTIVE = 0x3F
MK4_LKAS_CFG_ACTIVE = 0xE5
# ACC_CMD has four independent CRC blocks: (crc byte, start, end, init)
MK4_ACC_CRC_BLOCKS = ((0, 1, 8, 0xF9), (8, 9, 16, 0x73), (16, 17, 24, 0x3F), (24, 25, 32, 0x79))
MK4_ACC_COUNTERS = (7, 15, 23, 31)
# Raw "brake off" baseline on the wire, matching panda safety GWM_MK4_BRAKE_OFF_RAW.
# MK4 patches the camera ACC_CMD raw bytes directly, so the DBC BRAKE_CMD physical
# offset (-181) is not used here; brake_mag is how far below this raw baseline.
MK4_BRAKE_OFF_RAW = 140
MK4_REQ_GAS = 12
MK4_REQ_BRAKE = 13


def mk4_crc8(data: bytes, poly: int = MK4_STEER_CRC_POLY, init: int = 0) -> int:
  crc = init
  for b in data:
    crc ^= b
    for _ in range(8):
      crc = ((crc << 1) ^ poly) & 0xFF if (crc & 0x80) else (crc << 1) & 0xFF
  return crc


def create_mk4_steer_command(stock_frame: bytes, apply_angle: float, active: bool) -> bytes:
  """Patch the camera's STEER_CMD (0x12B) with our angle, counter and CRCs."""
  d = bytearray(stock_frame)
  raw = round((apply_angle - MK4_STEER_ANGLE_OFFSET) / MK4_STEER_ANGLE_SCALE)
  raw = max(0, min(0x3FFF, raw))
  d[17] = (raw >> 6) & 0xFF
  d[18] = (d[18] & 0x03) | ((raw & 0x3F) << 2)
  if active:
    d[21] = MK4_LKAS_ENABLE_ACTIVE
    d[22] = MK4_LKAS_CFG_ACTIVE
  # one logical counter written into both CRC domains
  counter = ((d[15] & 0x0F) + 1) & 0x0F
  d[15] = (d[15] & 0xF0) | counter
  d[23] = (d[23] & 0xF0) | counter
  d[8] = mk4_crc8(bytes(d[9:16]), MK4_STEER_CRC_POLY, MK4_COUNTER_CRC_INIT)
  d[16] = mk4_crc8(bytes(d[17:24]), MK4_STEER_CRC_POLY, MK4_STEER_CRC_INIT)
  return bytes(d)


def _mk4_set_brake_gas_state(d: bytearray, braking: bool) -> None:
  if braking:
    d[29] &= 0x7F
    d[12] &= 0x7F
  else:
    d[29] |= 0x80
    d[12] |= 0x80


def create_mk4_longitudinal_command(stock_frame: bytes, gas_raw: int, brake_mag: int,
                                     braking: bool, active: bool) -> bytes:
  """Patch the camera's ACC_CMD (0x143) with gas/brake demand, counters, CRCs.

  gas_raw is the GAS_CMD raw field value; brake_mag is how far BELOW the off
  baseline (140) to pull BRAKE_CMD - zero means brake off.
  """
  d = bytearray(stock_frame)
  if active:
    d[9] = (d[9] & 0xE0) | (MK4_REQ_BRAKE if braking else MK4_REQ_GAS)
    d[13] = max(0, min(0xFF, MK4_BRAKE_OFF_RAW - brake_mag))
    graw = max(0, min(0x1FFF, gas_raw))
    d[27] = (d[27] & 0xE0) | ((graw >> 8) & 0x1F)
    d[28] = graw & 0xFF
    _mk4_set_brake_gas_state(d, braking)
  for i in MK4_ACC_COUNTERS:
    d[i] = (d[i] & 0xF0) | (((d[i] & 0x0F) + 1) & 0x0F)
  for cb, lo, hi, init in MK4_ACC_CRC_BLOCKS:
    d[cb] = mk4_crc8(bytes(d[lo:hi]), MK4_STEER_CRC_POLY, init)
  return bytes(d)


# ---------------------------------------------------------------------------
# Haval H6 PHEV 2024 (MK3 platform) torque-steering port.
# From AlexandreSato/opendbc pre-MK4 commit 43002b0d^ (gwmcan.py, 181 lines).
# ---------------------------------------------------------------------------
# MK3 rolling counters use the full 4-bit range [0|15] (DBC 0x0A1/0x12B/0x143),
# unlike Tank/Raptor/DG which reserve 15 and roll 0..14 (COUNTER_MOD=15).
MK3_COUNTER_MOD = 16

# MK3 longitudinal actuator calibration (normalized accel in [-1,1] from the
# controller). Named instead of inline magic; the brake/gas maxima mirror the
# panda safety model GWM_MK3_LONG_LIMITS (max_brake=107, max_gas=4577).
# NOTE: the brake pre-fill baseline (41) and gas deadband (0.25) are the Sato
# MK3 calibration; the 0->41 brake step at the accel zero-crossing is a known
# characteristic to revisit on HIL, preserved here to avoid changing behavior.
MK3_BRAKE_MAG_MAX = 107
MK3_BRAKE_MAG_MIN = 41
MK3_GAS_DEADBAND = 0.25
MK3_GAS_RAW_MAX = 4577


def mk3_basic_checksum_for_0x12b(d: bytearray) -> int:
  invert_direction = d[12] >> 7 & 0x1
  counter = d[15] & 0xF
  steer_requested = d[15] >> 5 & 0x1
  return (28 - (steer_requested * 8) - counter - invert_direction) & 0x1F


def create_mk3_steer_command(packer, CAN, camera_stock_values, steer: float, steer_req: bool):
  steer = int(steer)
  values = {
    "STEER_REQUEST": 1 if steer_req else 0,
    "SET_ME_X01": 1,
    "TORQUE_CMD": steer,
    "TORQUE_REFLECTED": -steer,
    "INVERT_DIRECTION": 1 if (steer > 0 and steer_req) else 0,
    "COUNTER": (camera_stock_values["COUNTER"] + 1) % MK3_COUNTER_MOD,
    "BYPASS_ME": camera_stock_values["BYPASS_ME"],
  }

  dat = packer.make_can_msg("STEER_CMD", 0, values)[1]
  values["BASIC_CHECKSUM"] = mk3_basic_checksum_for_0x12b(dat)
  dat = packer.make_can_msg("STEER_CMD", 0, values)[1]
  values["CRC_X9B"] = crc8(dat[9:16], 0x9B)

  return packer.make_can_msg("STEER_CMD", CAN.main, values)


def create_mk3_longitudinal_command(packer, CAN, longitudinal_stock_values, accel, active, standstill):
  values = {s: longitudinal_stock_values[s] for s in [
    "BYPASSME_1", "SPEED_REAL", "COUNTER_BRAKE", "BYPASSME_2",
    "BYPASS_ACC1", "BYPASS_ACC2", "COUNTER_ACC",
  ]}

  brake_or_gas = longitudinal_stock_values["BRAKE_OR_GAS_REQ"]
  standstill1 = longitudinal_stock_values["STANDSTILL_1"]
  standstill2 = longitudinal_stock_values["STANDSTILL_2"]
  standstill3 = longitudinal_stock_values["STANDSTILL_3"]
  brake_cmd = 0
  accel_cmd = 0
  if accel < 0 and active:
    brake_or_gas = REQ_BRAKE
    brake_cmd = accel * (MK3_BRAKE_MAG_MAX - MK3_BRAKE_MAG_MIN) - MK3_BRAKE_MAG_MIN
    accel_cmd = 0
    standstill1 = 1 if standstill else 0
    standstill2 = 3 if standstill else 4
    standstill3 = 0 if standstill else 1
  elif active:
    brake_or_gas = REQ_GAS
    brake_cmd = 0
    accel_cmd = np.interp(accel, [MK3_GAS_DEADBAND, 1], [0, MK3_GAS_RAW_MAX])
    standstill1 = 0
    standstill2 = 4
    standstill3 = 1
  values |= {
    "BRAKE_OR_GAS_REQ": brake_or_gas,
    "BRAKE_CMD": brake_cmd,
    "GAS_CMD": accel_cmd,
    "STANDSTILL_1": standstill1,
    "STANDSTILL_2": standstill2,
    "STANDSTILL_3": standstill3,
  }

  data = packer.make_can_msg("ACC_CMD", 0, values)[1]
  values["CRC_BRAKE_0xEF"] = crc8(data[9:16], 0xEF)
  values["CRC_ACC_0x87"] = crc8(data[25:32], 0x87)

  return packer.make_can_msg("ACC_CMD", CAN.main, values)


def create_mk3_wheel_touch(packer, CAN, eps_stock_values, ea_simulated_torque: float):
  values = {s: eps_stock_values[s] for s in [
    "A_CRC_X61", "A_BYPASSME_2", "A_RX_STEER_REQUESTED", "A_BYPASSME_1", "A_COUNTER",
    "B_CRC_X61", "B_RX_DRIVER_TORQUE", "B_BYPASSME_1", "B_BYPASSME_2", "B_RX_EPS_TORQUE",
    "B_COUNTER", "B_BYPASSME_3",
  ]}
  values.update({"B_RX_DRIVER_TORQUE": ea_simulated_torque})
  dat = packer.make_can_msg("RX_STEER_RELATED", 0, values)[1]
  values["B_CRC_X61"] = crc8(dat[9:16], 0x61)
  return packer.make_can_msg("RX_STEER_RELATED", CAN.camera, values)


def create_mk3_buttons_command(packer, CAN, counter, stock_msg, cancel_command=False):
  values = {s: stock_msg[s] for s in [
    "STEERING_ANGLE", "STEERING_DIRECTION", "STEERING_RATE", "RATE_DIRECTION",
    "AP_ENABLE_COMMAND", "AP_DECREASE_SPEED_COMMAND", "AP_INCREASE_SPEED_COMMAND",
    "AP_REDUCE_DISTANCE_COMMAND", "AP_INCREASE_DISTANCE_COMMAND",
  ]}
  values |= {
    "AP_CANCEL_COMMAND": stock_msg["AP_CANCEL_COMMAND"] or cancel_command,
    "COUNTER": counter,
  }
  data = packer.make_can_msg("STEER_AND_AP_STALK", 0, values)[1]
  values["CRC_X2D"] = crc8(data[1:8], 0x2D)
  return packer.make_can_msg("STEER_AND_AP_STALK", CAN.camera, values)


def create_mk3_hud_command(packer, CAN, hud_stock_values, steer_required):
  values = {s: hud_stock_values[s] for s in [
    "BYPASSME_1", "BYPASSME_2", "BY_PASSME", "COUNTER", "BYPASSME_3",
    "BYPASSME_4", "BYPASSME_5", "BYPASSME_6", "CRUISE_STATE",
  ]}
  values |= {"LKAS_STATE": 5 if steer_required else hud_stock_values["LKAS_STATE"]}
  data = packer.make_can_msg("LATERAL_STATE", 0, values)[1]
  values["CRC_X66"] = crc8(data[17:24], 0x66)
  return packer.make_can_msg("LATERAL_STATE", CAN.main, values)
