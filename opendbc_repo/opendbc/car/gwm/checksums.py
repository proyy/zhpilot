# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

from opendbc.car.crc import CRC8J1850


GWM_PT_DBCS = frozenset(("gwm_tank_500_pt", "gwm_haval_raptor_pt", "gwm_haval_dg", "gwm_haval_h6_mk3"))
SYNCED_COUNTERS = {
  0x12B: ("COUNTER", "COUNTER_2"),
  0x13B: ("COUNTER", "COUNTER_X"),
  0x143: ("COUNTER_BRAKE", "COUNTER_MID", "COUNTER_ACC"),
  0x147: ("A_COUNTER", "B_COUNTER"),
  0x2AB: ("COUNTER", "COUNTER_2"),
}

# CRC byte offset and final XOR for each eight-byte block. Bytes 1..7 are
# covered, including the rolling counter. The last live trailer is opaque.
# Tank 500 and Haval Raptor share one table; DG is a different protocol.
BLOCK_XOR = {
  0x060: {8: 0x95, 16: 0xAE, 24: 0x3A, 32: 0x5F},
  0x0A1: {0: 0x2D},
  0x12B: {0: 0, 8: 0x9B, 16: 0x34, 24: 0, 32: 0, 40: 0, 48: 0},
  0x12E: {0: 0x2C, 16: 0x09},
  0x12F: {8: 0x35, 16: 0x50},
  0x137: {16: 0x9C, 24: 0x70, 40: 0x33},
  0x13B: {0: 0x7F, 40: 0x1A},
  0x143: {0: 0, 8: 0xEF, 16: 0x8A, 24: 0x87, 32: 0, 40: 0, 48: 0},
  0x147: {0: 0xCE, 8: 0x61},
  0x23D: {16: 0x66},
  0x245: {0: 0x82},
  0x2AB: {8: 0x25, 16: 0x40, 32: 0x69},
}

# Haval DG: every xorout is encoded in the DBC CRC signal name (CRC_X9C,
# CRC_BRAKE_0xEF, CRC_BLOCK_0_X11, ADAS16F_CRC_X12, ACC_STATUS_CRC_X25 ...).
# DG shares addresses with Tank/Raptor but not the block xorouts (0x143 block 3
# is 0x35 for DG, 0x87 for Tank), so it needs its own table.
DG_BLOCK_XOR = {
  0x0A1: {0: 0x2D}, 0x082: {0: 0x11}, 0x084: {0: 0x74}, 0x086: {0: 0xDB},
  0x090: {0: 0x59}, 0x0A6: {0: 0xF6}, 0x102: {0: 0x98}, 0x145: {0: 0xBA},
  0x149: {0: 0x9C}, 0x15F: {0: 0x70}, 0x162: {0: 0x61}, 0x168: {0: 0xCE},
  0x16B: {0: 0xF9}, 0x170: {0: 0x15}, 0x18B: {8: 0xA3}, 0x19B: {0: 0xA4},
  0x221: {0: 0xB5}, 0x227: {8: 0xC6, 16: 0xE0}, 0x231: {0: 0x7F},
  0x235: {0: 0xD0},
  0x240: {0: 0x21, 8: 0x8E, 16: 0xEB, 24: 0xCD, 32: 0xA8, 40: 0x07},
  0x246: {0: 0x1A}, 0x25C: {0: 0x56}, 0x265: {0: 0x33}, 0x26F: {0: 0x78},
  0x271: {0: 0x52}, 0x295: {0: 0x8D}, 0x2CF: {8: 0xC9}, 0x371: {0: 0x37},
  0x385: {0: 0x77}, 0x111: {0: 0xBE}, 0x12B: {8: 0x9B, 16: 0x34},
  0x143: {8: 0xEF, 16: 0x8A, 24: 0x35}, 0x15B: {8: 0x6E, 16: 0x0B},
  0x165: {0: 0x04}, 0x16F: {8: 0x12, 16: 0xBD, 24: 0xD8, 32: 0xFE},
  0x23D: {8: 0x51, 16: 0x66, 24: 0x03, 32: 0xAC}, 0x245: {0: 0x82},
  0x29F: {0: 0x5E}, 0x2AB: {8: 0x25, 16: 0x40, 32: 0x69, 40: 0x0C},
  0x351: {0: 0xE7},
}

# Haval H6 PHEV 2024 (MK3): the CRCs named with an explicit xorout use the same
# CRC-8/J1850 (poly 0x1D, init 0) as Tank/DG — verified equal to the panda MK3
# bit-by-bit checksum. Only the blocks whose xorout is confirmed by the encoder
# / safety model are validated here; generically-named CRCs are left unchecked.
MK3_BLOCK_XOR = {
  0x0A1: {0: 0x2D},
  0x12B: {8: 0x9B},
  0x13B: {0: 0x7F},
  0x143: {8: 0xEF, 24: 0x87},
  0x147: {0: 0x61, 8: 0x61},
  0x23D: {16: 0x66},
}

# Haval H6 PHEV19 MK4: CRC-8 poly 0x1D with a per-block non-zero init (no final
# xor), unlike the J1850 init-0 scheme. (crc_byte -> init) per message, matching
# gwmcan.MK4_ACC_CRC_BLOCKS and the MK4 steer CRC inits.
MK4_CRC_POLY = 0x1D
MK4_CRC_INIT = {
  0x12B: {8: 0xD1, 16: 0x05},
  0x143: {0: 0xF9, 8: 0x73, 16: 0x3F, 24: 0x79},
}


def mk4_crc8(data: bytes | bytearray, init: int) -> int:
  crc = init
  for b in data:
    crc ^= b
    for _ in range(8):
      crc = ((crc << 1) ^ MK4_CRC_POLY) & 0xFF if (crc & 0x80) else (crc << 1) & 0xFF
  return crc


def mk4_block_checksum(address: int, sig, data: bytes | bytearray) -> int:
  start = sig.start_bit // 8
  return mk4_crc8(data[start + 1:start + 8], MK4_CRC_INIT[address][start])


BLOCK_XOR_BY_DBC = {
  "gwm_tank_500_pt": BLOCK_XOR,
  "gwm_haval_raptor_pt": BLOCK_XOR,
  "gwm_haval_dg": DG_BLOCK_XOR,
  "gwm_haval_h6_mk3": MK3_BLOCK_XOR,
}

# DG 0x143 COUNTER_BRAKE / COUNTER_MID are driven by the same value (the zpilot
# DG encoder sets both to one counter). 0x12B COUNTER and COUNTER_X34 are
# independent sequences (zpilot tracks them separately), so they are NOT here.
DG_SYNCED_COUNTERS = {
  0x143: ("COUNTER_BRAKE", "COUNTER_MID"),
  # 0x16F DG_ADAS_16F carries four equal block counters (verified across
  # 400 consecutive frames: block1..4 always identical). Mark them synced so
  # the parser checks equality once instead of treating each as its own
  # COUNTER (which would corrupt the shared counter state and set canValid
  # false after 5 frames).
  0x16F: ("ADAS16F_COUNTER_BLOCK_1", "ADAS16F_COUNTER_BLOCK_2",
          "ADAS16F_COUNTER_BLOCK_3", "ADAS16F_COUNTER_BLOCK_4"),
  # Same for the other DG multi-block messages (all counters equal in real
  # frames; treating them as independent COUNTERs trips counter_fail=5).
  0x227: ("COUNTER_BLOCK_1", "COUNTER_BLOCK_2"),
  0x240: ("COUNTER_BLOCK_0", "COUNTER_BLOCK_1", "COUNTER_BLOCK_2",
          "COUNTER_BLOCK_3", "COUNTER_BLOCK_4", "COUNTER_BLOCK_5"),
  0x15B: ("ADAS15B_COUNTER_BLOCK_1", "ADAS15B_COUNTER_BLOCK_2"),
  0x23D: ("HUD_COUNTER_BLOCK_1", "COUNTER", "HUD_COUNTER_BLOCK_3", "HUD_COUNTER_BLOCK_4"),
  0x2AB: ("ACC_STATUS_COUNTER_BLOCK_1", "ACC_STATUS_COUNTER_BLOCK_2",
          "ACC_STATUS_COUNTER_BLOCK_4", "ACC_STATUS_COUNTER_BLOCK_5"),
}

SYNCED_COUNTERS_BY_DBC = {
  "gwm_tank_500_pt": SYNCED_COUNTERS,
  "gwm_haval_raptor_pt": SYNCED_COUNTERS,
  "gwm_haval_dg": DG_SYNCED_COUNTERS,
}


def crc8(data: bytes | bytearray, xorout: int) -> int:
  crc = 0
  for b in data:
    crc = CRC8J1850[crc ^ b]
  return crc ^ xorout


def gwm_checksum(address: int, sig, data: bytes | bytearray, block_xor=BLOCK_XOR) -> int:
  start = sig.start_bit // 8
  return crc8(data[start + 1:start + 8], block_xor[address][start])
