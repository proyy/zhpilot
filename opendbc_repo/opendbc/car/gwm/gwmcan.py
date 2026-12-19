"""GWM CAN-FD commands. Preserve opaque bytes by patching accepted camera frames.

Wire encodings and actuator curves follow zhpilot's Tank/Raptor and DG captures
and Alexandre Sato's H6 MK3/MK4 protocols (43002b0d^ and 310fc59d5).
"""
import numpy as np

from opendbc.can import CANPacker
from opendbc.car.gwm.checksums import crc8
from opendbc.car.gwm.values import CAR, CanBus, CarControllerParams

REQ_GAS = 12
REQ_BRAKE = 13


def create_cancel_command(packer: CANPacker, car: str, base: bytes):
  # Never generate an enable, resume, speed or gap request. Preserve the
  # steering sensor and all unrelated stalk bits exactly.
  values = {
    "COUNTER": ((base[7] & 15) + 1) % 15,
    "AP_CANCEL_COMMAND": 1,
    "AP_ACTIVATE_COMMAND" if car == CAR.GWM_HAVAL_DG else "AP_ENABLE_COMMAND": 0,
    "AP_INCREASE_SPEED_COMMAND": 0,
    "AP_DECREASE_SPEED_COMMAND": 0,
    "AP_INCREASE_DISTANCE_COMMAND": 0,
    "AP_REDUCE_DISTANCE_COMMAND": 0,
  }
  return packer.make_can_msg("STEER_AND_AP_STALK", CanBus.camera, values, base=base)


def create_torque_command(packer: CANPacker, car: str, base: bytes, torque: int):
  mk3 = car == CAR.GWM_HAVAL_H6_PHEV_2024
  counter = ((base[15] & 15) + 1) % 15
  # TORQUE_CMD has a +1 offset, TORQUE_REFLECTED a -1 offset. Encoding
  # opposite physical values therefore also negates the raw low byte.
  values = {"TORQUE_CMD": torque, "TORQUE_REFLECTED": -torque, "STEER_REQUEST": 1, "COUNTER": counter}
  if mk3 or car == CAR.GWM_HAVAL_DG:
    invert = int(torque > 0)
    checksum = 28 - 8 - counter - invert
    if not mk3:
      # DG tracks the second block independently. The 5-bit checksum also
      # changes at raw zero and where the reflected torque byte wraps.
      values["COUNTER_X34"] = ((base[23] & 15) + 1) % 15
      checksum += int(torque == 1) + ((1 - torque) // 256 if torque <= 1 else -((torque - 2) // 256))
    values.update(SET_ME_X01=1, INVERT_DIRECTION=invert, BASIC_CHECKSUM=checksum & 0x1f)
  else:
    # Tank/Raptor use the sign of the raw torque field in the 6-bit checksum.
    invert = int(torque > 1)
    values.update(INVERT_DIRECTION=invert, BASIC_CHECKSUM=(60 - 8 - counter - invert) & 0x3f)

  address, data, bus = packer.make_can_msg("STEER_CMD", CanBus.main, values, base=base)
  if car == CAR.GWM_HAVAL_RAPTOR_23_24:
    # Raptor EPS uses xorout D5 for this block, the inbound camera uses 34.
    data = data[:16] + bytes([crc8(data[17:24], 0xD5)]) + data[17:]
  return address, data, bus


def create_angle_command(packer: CANPacker, base: bytes, angle: float):
  counter = (base[15] + 1) & 15
  values = {
    "COUNTER_1": counter, "COUNTER_2": counter,
    "STEER_REQUEST": angle, "EPS_LKAS_ANGLE_ENABLE": 0x3f, "EPS_LKAS_ANGLE_CFG": 0xe5,
  }
  return packer.make_can_msg("STEER_CMD", CanBus.main, values, base=base)


def create_longitudinal_command(packer: CANPacker, car: str, base: bytes, params: CarControllerParams, accel: float, stopping: bool):
  """Tank and Raptor pedal requests in DBC percent units."""
  braking = accel < 0.
  raptor = car == CAR.GWM_HAVAL_RAPTOR_23_24
  request = REQ_BRAKE if braking else REQ_GAS
  # The first 16 bits of BYPASSME_1 carry neutral acceleration in pedal mode.
  flags = base[12] >> 6
  values = {
    "COUNTER_BRAKE": ((base[15] & 15) + 1) % 15,
    "BRAKE_OR_GAS_REQ": request,
    "BRAKE_CMD": -float(np.interp(-accel, params.BRAKE_LADDER_ABS, params.BRAKE_LADDER_PCT)) if braking else 0.,
    "GAS_CMD": min(43.6, max(0., accel * params.GAS_PCT_PER_MS2)),
    "ACC_MODE": 0 if raptor else 2,
    "LONG_STATE": 0 if raptor else 3,
    "STANDSTILL_1": int(stopping and not raptor),
    "STANDSTILL_2": 4 if raptor else 3,
    "STANDSTILL_3": int(raptor and not braking),
  }
  if raptor and (base[9] & 0x1f) != request:
    flags = 0
    values["REQUEST_FLAGS"] = 0
  values["BYPASSME_1"] = (0x7fff << 2) | flags
  return packer.make_can_msg("ACC_CMD", CanBus.main, values, base=base)


# Inverse fit from DG stock acceleration requests and measured response.
DG_SPEED_BP = (0., 5., 12.5, 17.5, 22.5)
DG_SLOPE = (1., 1., .5548, .3905, .3473)
DG_INTERCEPT = (0., 0., -.1590, -.1234, -.1033)
DG_MIN_ACCEL = -1872 / 8192
DG_BRAKE_SLOPE = .05023
DG_BRAKE_OFFSET = 2.096
DG_HOLD_MAX_SPEED = 1.4


def create_dg_acc_command(packer: CANPacker, base: bytes, accel: float, speed: float, braking: bool,
                          stopping: bool, standstill: bool, inhibit_accel: bool):
  slope = float(np.interp(speed, DG_SPEED_BP, DG_SLOPE))
  intercept = float(np.interp(speed, DG_SPEED_BP, DG_INTERCEPT))
  hold = stopping and speed <= DG_HOLD_MAX_SPEED
  stopped = hold and standstill
  # Hysteresis around the coast/brake transition. A stop request above the
  # low-speed hold range stays in the normal service-brake domain.
  threshold = DG_BRAKE_SLOPE if braking else slope * DG_MIN_ACCEL + intercept
  braking = hold or accel < threshold
  accel_cmd = min(0. if inhibit_accel else 4., max(DG_MIN_ACCEL, (accel - intercept) / slope))
  brake_cmd = -81 if hold else max(-139., min(-13., (accel - DG_BRAKE_OFFSET) / DG_BRAKE_SLOPE))
  values = {
    "COUNTER_BRAKE": ((base[15] & 15) + 1) % 15,
    "ACC_COMMAND_BYTE_HIGH_RAW": 0,
    "BRAKE_STATIC_NIBBLE_HIGH": 0xf,
    "ACC_STATIC_NIBBLE_LOW": 0,
    "ACC_COMMAND_STATE_RAW": 6 if stopped else 3,
    "ACC_ACTUATOR_DOMAIN": 3 if braking else 2,
    "ACCEL_CMD": 0. if braking else accel_cmd,
    "ACCEL_CMD_STATUS": 0 if braking else 2,
    "ACC_STOP_HOLD_REQUEST": int(hold),
    "BRAKE_CMD": brake_cmd if braking else 0.,
    "CAMERA_CONTROL_STATUS_RAW": 2 if stopped else 3,
    "ACC_CONTROL_STATUS_RAW": 7 if stopped else 3,
  }
  return packer.make_can_msg("ACC_CMD", CanBus.main, values, base=base), braking


def create_mk3_acc_command(packer: CANPacker, base: bytes, params: CarControllerParams, accel: float, stopping: bool):
  # Advance both independent counters since the first stock frame has already
  # been forwarded. Brake prefill starts at 41 counts, gas has a 25% deadband.
  braking = accel < 0.
  stop = stopping and braking
  values = {
    "COUNTER_BRAKE": ((base[15] & 15) + 1) % 15,
    "BRAKE_OR_GAS_REQ": REQ_BRAKE if braking else REQ_GAS,
    "BRAKE_CMD": -41. - 66. * accel / params.ACCEL_MIN if braking else 0.,
    "GAS_CMD": float(np.interp(accel / params.ACCEL_MAX, [.25, 1.], [0., 4577.])),
    "STANDSTILL_1": int(stop),
    "STANDSTILL_2": 3 if stop else 4,
    "STANDSTILL_3": int(not stop),
  }
  return packer.make_can_msg("ACC_CMD", CanBus.main, values, base=base)


def create_mk4_acc_command(packer: CANPacker, base: bytes, gas_raw: int, brake_magnitude: int, braking: bool):
  # The two state bits select regenerative braking. Keep the other bits in
  # both state fields as received. All four counters advance independently.
  frame = bytearray(base)
  for byte in (12, 29):
    frame[byte] = (frame[byte] & 0x7f) | (0 if braking else 0x80)
  values = {
    "COUNTER_0": (base[7] + 1) & 15,
    "COUNTER_BRAKE": (base[15] + 1) & 15,
    "COUNTER_2": (base[23] + 1) & 15,
    "COUNTER_ACC": (base[31] + 1) & 15,
    "BRAKE_OR_GAS_REQ": REQ_BRAKE if braking else REQ_GAS,
    # The MK4 brake-off baseline is raw 140, i.e. -41 in DBC units.
    "BRAKE_CMD": -41 - (brake_magnitude if braking else 0),
    "GAS_CMD": (0 if braking else gas_raw) - 192,
  }
  return packer.make_can_msg("ACC_CMD", CanBus.main, values, base=bytes(frame))
