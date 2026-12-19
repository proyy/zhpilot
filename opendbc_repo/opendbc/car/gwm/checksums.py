# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

from functools import partial

from opendbc.car.crc import CRC8J1850


MK4_DBC = "gwm_haval_h6_phev_mk4"
SYNCED_COUNTERS = {
  0x060: ("COUNTER", "COUNTER_2"),
  0x12B: ("COUNTER", "COUNTER_2"),
  0x12F: ("COUNTER", "COUNTER_2"),
  0x13B: ("COUNTER", "COUNTER_X"),
  0x143: ("COUNTER_BRAKE", "COUNTER_MID", "COUNTER_ACC"),
  0x147: ("A_COUNTER", "B_COUNTER"),
  0x2AB: ("COUNTER", "COUNTER_2", "OEM_TARGET_COUNTER", "COUNTER_5"),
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
  0x2AB: {8: 0x25, 16: 0x40, 32: 0x69, 40: 0x0C},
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

# H6 MK3, confirmed on three recorded segments of 5046371b6e9f0f3e/0000006f--fed43edbf9.
# The DBC calls the first EPS CRC "A_CRC_X61", but its xorout is CE.
MK3_DBC = "gwm_haval_h6_mk3"
MK3_BLOCK_XOR = {
  0x060: {0: 0xF3, 8: 0x95, 16: 0xAE},
  0x093: {0: 0xCA},
  0x0A1: {0: 0x2D},
  0x111: {0: 0xBE},
  0x120: {0: 0xEE},
  0x12B: BLOCK_XOR[0x12B],
  0x12F: BLOCK_XOR[0x12F],
  0x13B: BLOCK_XOR[0x13B],
  0x143: BLOCK_XOR[0x143],
  0x147: BLOCK_XOR[0x147],
  0x23D: {16: 0x66},
  0x245: {0: 0x82},
  0x2AB: {8: 0x25, 16: 0x40, 32: 0x69, 40: 0x0C},
  0x351: {0: 0xE7},
}

# Expose the protection fields inside the original DBC's opaque blocks.
MK3_EXTRA_FIELDS = {
  0x093: (("CRC_XCA", 0, 8),),
  0x12B: (("CRC_X34", 16, 8), ("COUNTER_X34", 23, 4)),
  0x143: (("CRC_MID", 16, 8), ("COUNTER_MID", 23, 4)),
  0x245: (("CRC_X82", 0, 8),),
  0x2AB: (("CRC_X25", 8, 8), ("CRC_X69", 32, 8), ("CRC_X0C", 40, 8), ("COUNTER4", 39, 4), ("COUNTER5", 47, 4)),
}

# Haval H6 PHEV19 MK4: CRC-8 poly 0x1D with a per-block non-zero init (no final
# xor), unlike the J1850 init-0 scheme. (crc_byte -> init) per message, matching
# gwmcan.MK4_ACC_CRC_BLOCKS and the MK4 steer CRC inits.
MK4_CRC_INIT = {
  0x0C7: {0: 0xC1},
  0x12B: {8: 0xD1, 16: 0x05},
  0x143: {0: 0xF9, 8: 0x73, 16: 0x3F, 24: 0x79},
}


def mk4_crc8(data: bytes | bytearray, init: int) -> int:
  crc = init
  for b in data:
    crc = CRC8J1850[crc ^ b]
  return crc


def mk4_block_checksum(address: int, sig, data: bytes | bytearray) -> int:
  start = sig.start_bit // 8
  return mk4_crc8(data[start + 1:start + 8], MK4_CRC_INIT[address][start])


BLOCK_XOR_BY_DBC = {
  "gwm_tank_500_pt": BLOCK_XOR,
  "gwm_haval_raptor_pt": BLOCK_XOR | {0x12E: {0: 0x2C}},
  "gwm_haval_dg": DG_BLOCK_XOR,
  MK3_DBC: MK3_BLOCK_XOR,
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
  MK3_DBC: {
    0x060: ("COUNTER1", "COUNTER2", "COUNTER3"),
    0x12B: ("COUNTER", "COUNTER_X34"),
    0x12F: ("COUNTER1", "COUNTER2"),
    0x13B: ("COUNTER", "REAR_COUNTER"),
    0x143: ("COUNTER_BRAKE", "COUNTER_MID", "COUNTER_ACC"),
    0x147: ("A_COUNTER", "B_COUNTER"),
    0x2AB: ("COUNTER1", "COUNTER2", "COUNTER4", "COUNTER5"),
  },
  MK4_DBC: {0x12B: ("COUNTER_1", "COUNTER_2")},
}


def crc8(data: bytes | bytearray, xorout: int) -> int:
  crc = 0
  for b in data:
    crc = CRC8J1850[crc ^ b]
  return crc ^ xorout


def gwm_checksum(address: int, sig, data: bytes | bytearray, block_xor=BLOCK_XOR) -> int:
  start = sig.start_bit // 8
  return crc8(data[start + 1:start + 8], block_xor[address][start])


GWM_PT_DBCS = frozenset((*BLOCK_XOR_BY_DBC, MK4_DBC))


def setup_gwm_message(dbc_name, msg):
  from opendbc.can.dbc import Signal, SignalType

  mk4 = dbc_name == MK4_DBC
  fields = MK3_EXTRA_FIELDS.get(msg.address, ()) if dbc_name == MK3_DBC else ()
  if msg.address == 0x2AB and dbc_name in ("gwm_tank_500_pt", "gwm_haval_raptor_pt"):
    # All four copies match in 29,698 status frames across both platforms.
    fields = (("CRC_X0C", 40, 8), ("COUNTER_5", 47, 4))
    if dbc_name == "gwm_tank_500_pt":
      fields += (("OEM_TARGET_CRC", 32, 8), ("OEM_TARGET_COUNTER", 39, 4))
  for name, byte, size in fields:
    msb = byte * 8 + size - 1
    msg.sigs[name] = Signal(name, msb, msb, byte * 8, size, False, 1., 0., False)
  blocks = MK4_CRC_INIT if mk4 else BLOCK_XOR_BY_DBC[dbc_name]
  for sig in msg.sigs.values():
    if "CRC" in sig.name and sig.size == 8 and sig.start_bit // 8 in blocks.get(msg.address, {}):
      sig.type = SignalType.GWM_BLOCK_CHECKSUM
      sig.calc_checksum = mk4_block_checksum if mk4 else partial(gwm_checksum, block_xor=blocks)

  # Repeated nibbles are one counter, unlike the split bit fields on other brands.
  # DG steering and MK4 longitudinal blocks each have independent secondary counts.
  names = SYNCED_COUNTERS_BY_DBC.get(dbc_name, {}).get(msg.address)
  if names:
    primary = msg.sigs[names[0]]
    msg.counter_copies = tuple(msg.sigs[name] for name in names[1:])
  elif dbc_name == "gwm_haval_dg":
    primary = next((s for s in msg.sigs.values() if "COUNTER" in s.name and s.size == 4), None)
  elif mk4 and msg.address == 0x143:
    primary = msg.sigs["COUNTER_BRAKE"]
  elif mk4 and msg.address == 0x147:
    primary = msg.sigs.get("A_COUNTER")
  else:
    primary = msg.sigs.get("COUNTER")

  if primary is not None:
    primary.type = SignalType.COUNTER
    primary.max_counter = 15 if mk4 else 14


def valid_gwm_frame(dbc_name: str, address: int, dat: bytes) -> bool:
  """Extra integrity checks for fields with no named checksum in the DBC."""
  if address in (0x12B, 0x143) and dbc_name in ("gwm_tank_500_pt", "gwm_haval_raptor_pt", MK3_DBC):
    # The unnamed blocks have xorout zero. Leave the final eight bytes opaque.
    return all(dat[i] == crc8(dat[i + 1:i + 8], 0) for i, key in BLOCK_XOR[address].items() if key == 0)
  if address == 0x12B and dbc_name == "gwm_haval_dg":
    return (dat[23] & 15) < 15
  return True
