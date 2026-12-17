# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

from opendbc.car.gwm.values import CAR
from opendbc.car.gwm.checksums import BLOCK_XOR, crc8


# Tank 500, isolated PT bus and the same vehicle with the harness relay closed at startup.
_TANK_500_PT = {
  0x060: 64, 0x07C: 64, 0x0A1: 8, 0x0F9: 8, 0x103: 64, 0x111: 8, 0x12E: 64,
  0x12F: 64, 0x137: 64, 0x13B: 64, 0x147: 64, 0x15B: 64, 0x165: 8, 0x16F: 64,
  0x19B: 8, 0x19C: 16, 0x203: 64, 0x221: 8, 0x236: 64, 0x238: 8, 0x243: 64,
  0x245: 8, 0x248: 8, 0x24D: 64, 0x26F: 8, 0x273: 8, 0x274: 64, 0x27F: 16,
  0x287: 16, 0x289: 64, 0x293: 8, 0x295: 8, 0x298: 64, 0x29F: 8, 0x2C3: 64,
  0x2CA: 8, 0x2CD: 8, 0x2EC: 64, 0x2F7: 8, 0x300: 8, 0x319: 16, 0x341: 16,
  0x345: 16, 0x348: 8, 0x351: 16, 0x370: 8, 0x385: 8, 0x395: 16, 0x3E9: 16,
  0x415: 8, 0x461: 16, 0x501: 8,
}
_TANK_500_CAMERA = {
  0x12B: 64, 0x143: 64, 0x18B: 64, 0x19F: 64, 0x222: 64, 0x227: 64, 0x23D: 64,
  0x240: 64, 0x2A2: 48, 0x2AB: 64, 0x2B4: 64, 0x2B8: 64, 0x2CF: 64,
}

FINGERPRINTS = {
  CAR.GWM_TANK_500: [_TANK_500_PT, _TANK_500_PT | _TANK_500_CAMERA],
}


# Haval Raptor 2023-24, from a driving capture (PT bus 0 + camera bus 2).
_RAPTOR_PT = {
  0x060: 64, 0x093: 8, 0x0A1: 8, 0x103: 64, 0x111: 8, 0x127: 8, 0x12E: 64, 0x12F: 64,
  0x137: 64, 0x13B: 64, 0x147: 64, 0x15B: 64, 0x165: 8, 0x16F: 64, 0x19B: 8, 0x19C: 16,
  0x203: 64, 0x238: 8, 0x243: 64, 0x245: 8, 0x24D: 64, 0x25C: 8, 0x26F: 8, 0x27F: 16,
  0x293: 8, 0x295: 8, 0x298: 64, 0x29F: 8, 0x2BB: 64, 0x2C3: 64, 0x2CA: 8, 0x2CD: 8,
  0x2EC: 64, 0x2F7: 8, 0x300: 8, 0x302: 8, 0x319: 16, 0x341: 16, 0x345: 16, 0x351: 16,
  0x370: 8, 0x385: 8, 0x395: 16, 0x3E9: 16, 0x415: 8, 0x461: 16, 0x501: 8,
}
_RAPTOR_CAMERA = {
  0x12B: 64, 0x143: 64, 0x18B: 64, 0x19F: 64, 0x222: 64, 0x227: 64, 0x23D: 64, 0x2AB: 64,
  0x2B4: 64, 0x2B8: 64, 0x2CF: 64,
}

FINGERPRINTS[CAR.GWM_HAVAL_RAPTOR_23_24] = [_RAPTOR_PT, _RAPTOR_PT | _RAPTOR_CAMERA]


# Haval DG 2020-26: every entry is a message present in gwm_haval_dg.dbc (bus 0
# + bus 2). Unlike Tank/Raptor the DG address set has many unique ids
# (0x082/0x084/0x086/0x090/0x0A6/0x102/0x149/0x162/0x221/0x231/0x246 ...), so
# the normal eliminate-incompatible path singles it out.
_DG_PT_CAMERA = {
  0x082: 8, 0x084: 8, 0x086: 8, 0x090: 8, 0x0A1: 8, 0x0A6: 8, 0x102: 8, 0x111: 8,
  0x12B: 64, 0x143: 64, 0x145: 16, 0x149: 16, 0x15B: 64, 0x15F: 8, 0x162: 8, 0x165: 8,
  0x168: 8, 0x16B: 8, 0x16F: 64, 0x170: 8, 0x18B: 64, 0x19B: 8, 0x19C: 16, 0x19F: 64,
  0x1ED: 8, 0x1EE: 16, 0x221: 8, 0x222: 64, 0x227: 64, 0x231: 8, 0x235: 16, 0x23D: 64,
  0x240: 64, 0x245: 8, 0x246: 8, 0x25C: 8, 0x265: 16, 0x26F: 8, 0x271: 8, 0x274: 64,
  0x27F: 16, 0x288: 64, 0x295: 8, 0x298: 64, 0x29F: 8, 0x2A8: 8, 0x2AB: 64, 0x2B4: 64,
  0x2B8: 64, 0x2C3: 64, 0x2CA: 8, 0x2CD: 8, 0x2CF: 64, 0x2EC: 64, 0x319: 16, 0x345: 16,
  0x351: 16, 0x370: 8, 0x371: 8, 0x385: 8, 0x3E9: 16, 0x415: 8, 0x501: 8,
}
FINGERPRINTS[CAR.GWM_HAVAL_DG] = [_DG_PT_CAMERA]

# Haval H6 PHEV 2024: 27 messages, 26 shared with Tank/Raptor plus the unique
# 0x093. The shared part is not enough to identify it; see the fingerprint
# resolver in car_helpers.can_fingerprint.
_H6_PHEV_2024 = {
  0x060: 64, 0x093: 8, 0x0A1: 8, 0x103: 64, 0x111: 8, 0x120: 64, 0x12B: 64, 0x12F: 64,
  0x137: 64, 0x13B: 64, 0x143: 64, 0x147: 64, 0x15B: 64, 0x165: 8, 0x16F: 64, 0x19C: 16,
  0x19F: 64, 0x222: 64, 0x23D: 64, 0x245: 8, 0x27F: 16, 0x289: 64, 0x29F: 8, 0x2AB: 64,
  0x2B8: 64, 0x2CA: 8, 0x319: 16, 0x345: 16, 0x351: 16,
}
FINGERPRINTS[CAR.GWM_HAVAL_H6_PHEV_2024] = [_H6_PHEV_2024]

# Haval H6 PHEV19 MK4 (2024-present LEMON platform), DBC gwm_haval_h6_phev_mk4.
# Unique addresses (0x0B5/0x0C7/0x120) separate it from the other GWM ports.
_H6_PHEV19_MK4 = {
  0x0A1: 8, 0x0B5: 64, 0x0C7: 8, 0x120: 64, 0x12B: 64, 0x13B: 64, 0x143: 64,
  0x147: 64, 0x19C: 16, 0x221: 8, 0x23D: 64, 0x2AB: 64, 0x319: 16, 0x351: 16,
}
FINGERPRINTS[CAR.GWM_HAVAL_H6_PHEV19_MK4] = [_H6_PHEV19_MK4]

# DG boot captures contain four physical diagnostic clients and four response
# endpoints on both vehicle CAN paths (22 F1xx requests / variable-length
# responses). They overlap the 1 s fingerprint window but stop after startup,
# so they must not eliminate the DG candidate. Same list as zpilot DG.
FINGERPRINT_EXCLUDED_ADDRS = {
  CAR.GWM_HAVAL_DG: frozenset({
    0x76E, 0x76F, 0x776, 0x77A,
    0x7AE, 0x7AF, 0x7B6, 0x7BA,
  }),
}



def camera_idle_profile(data: bytes) -> tuple[CAR, int] | None:
  """Distinct neutral pedal calibration on the factory camera's idle ACC frame."""
  if len(data) != 64 or data[9] & 31 not in (0, 4, 8):
    return None
  counter = data[15] & 15
  if counter >= 15 or counter != data[23] & 15 or counter != data[31] & 15:
    return None
  for start in (8, 16, 24):
    if data[start] != crc8(data[start + 1:start + 8], BLOCK_XOR[0x143][start]):
      return None
  neutral = data[13], (data[27] & 31) << 8 | data[28]
  model = {(181, 192): CAR.GWM_TANK_500, (140, 0): CAR.GWM_HAVAL_RAPTOR_23_24}.get(neutral)
  return (model, counter) if model is not None else None
