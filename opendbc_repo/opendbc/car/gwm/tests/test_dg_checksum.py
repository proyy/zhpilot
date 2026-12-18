# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import unittest
from functools import partial

from opendbc.can import CANPacker, CANParser
from opendbc.can.dbc import DBC
from opendbc.car.gwm.checksums import (BLOCK_XOR, BLOCK_XOR_BY_DBC, DG_BLOCK_XOR,
                                       SYNCED_COUNTERS_BY_DBC, crc8)


def _dg_frame(packer, address, values):
  """Pack a DG frame and stamp its DG-block CRCs (xorouts from the DBC names)."""
  _, dat, _ = packer.make_can_msg(address, 0, values)
  data = bytearray(dat)
  for start, xorout in DG_BLOCK_XOR[address].items():
    data[start] = crc8(bytes(data[start + 1:start + 8]), xorout)
  return bytes(data)


class TestDgChecksumTables(unittest.TestCase):
  def test_dg_table_covers_every_crc_signal(self):
    dbc = DBC('gwm_haval_dg')
    # Every 8-bit signal whose name carries CRC must be wired to a checksum.
    for address, msg in dbc.msgs.items():
      for name, sig in msg.sigs.items():
        if 'CRC' in name and sig.size == 8 and sig.name != 'REQ_REVIEW_CRC':
          self.assertIsInstance(sig.calc_checksum, partial, f'{address:#x} {name}')
          self.assertEqual(sig.calc_checksum.keywords, {'block_xor': DG_BLOCK_XOR})

  def test_tank_table_is_unchanged(self):
    # DG's 0x143 block 3 is 0x35; Tank/Raptor is 0x87. The tables stay separate.
    self.assertEqual(BLOCK_XOR_BY_DBC['gwm_tank_500_pt'][0x143][24], 0x87)
    self.assertEqual(BLOCK_XOR_BY_DBC['gwm_haval_raptor_pt'][0x143][24], 0x87)
    self.assertEqual(DG_BLOCK_XOR[0x143][24], 0x35)
    self.assertEqual(BLOCK_XOR[0x143][24], 0x87)
    # MK3 now has its own J1850 block table (host E2E enabled, B2); it stays
    # separate from Tank/DG. MK4 uses per-block CRC inits, not a block_xor table.
    self.assertIn('gwm_haval_h6_mk3', BLOCK_XOR_BY_DBC)
    self.assertEqual(BLOCK_XOR_BY_DBC['gwm_haval_h6_mk3'][0x143][24], 0x87)
    self.assertNotIn('gwm_haval_h6_phev_mk4', BLOCK_XOR_BY_DBC)
    self.assertNotIn('gwm_haval_h6_mk3', SYNCED_COUNTERS_BY_DBC)

  def test_dg_parser_accepts_crc_valid_stalk_and_rejects_corruption(self):
    packer = CANPacker('gwm_haval_dg')
    data = _dg_frame(packer, 0x0A1, {'COUNTER': 3, 'STEERING_ANGLE': 100, 'STEERING_DIRECTION': 0})
    parser = CANParser('gwm_haval_dg', [(0x0A1, 100)], 0)
    self.assertEqual(parser.update([(1, [(0x0A1, data, 0)])]), {0x0A1})
    self.assertEqual(parser.vl[0x0A1]['STEERING_ANGLE'], 100.0)
    bad = bytearray(data)
    bad[0] ^= 1
    self.assertEqual(parser.update([(2, [(0x0A1, bytes(bad), 0)])]), set())

  def test_dg_parser_uses_dg_acc_crc_blocks(self):
    packer = CANPacker('gwm_haval_dg')
    data = _dg_frame(packer, 0x143, {'COUNTER_BRAKE': 5, 'COUNTER_MID': 5, 'ACCEL_CMD': 1.0, 'BRAKE_CMD': -10})
    parser = CANParser('gwm_haval_dg', [(0x143, 50)], 0)
    self.assertEqual(parser.update([(1, [(0x143, data, 0)])]), {0x143})
    self.assertEqual(parser.vl[0x143]['ACCEL_CMD'], 1.0)
    bad = bytearray(data)
    bad[24] ^= 1  # block 3 xorout is DG-only (0x35)
    self.assertEqual(parser.update([(2, [(0x143, bytes(bad), 0)])]), set())

  def test_dg_synced_counter_check_only_for_0x143(self):
    packer = CANPacker('gwm_haval_dg')
    # 0x143 has synced COUNTER_BRAKE/COUNTER_MID; 0x12B's two counters are independent.
    data = _dg_frame(packer, 0x143, {'COUNTER_BRAKE': 5, 'COUNTER_MID': 6})
    parser = CANParser('gwm_haval_dg', [(0x143, 50)], 0)
    self.assertEqual(parser.update([(1, [(0x143, data, 0)])]), set())
    data = _dg_frame(packer, 0x12B, {'COUNTER': 5, 'COUNTER_X34': 3})
    parser = CANParser('gwm_haval_dg', [(0x12B, 50)], 0)
    self.assertEqual(parser.update([(1, [(0x12B, data, 0)])]), {0x12B})

  def test_dg_steer_independent_counters_parse_continuous(self):
    # COUNTER rolls 0..14 while COUNTER_X34 runs at a constant +3 phase offset.
    # The parser must sequence-track only COUNTER; forcing the two independent
    # counters through one shared state would drop canValid within ~5 frames and
    # stop the steer template (lateral inhibited).
    packer = CANPacker('gwm_haval_dg')
    parser = CANParser('gwm_haval_dg', [(0x12B, 50)], 0)
    for i in range(30):
      c = i % 15
      data = _dg_frame(packer, 0x12B, {'COUNTER': c, 'COUNTER_X34': (c + 3) % 15,
                                       'TORQUE_CMD': 0, 'STEER_REQUEST': 0})
      self.assertEqual(parser.update([(i + 1, [(0x12B, data, 0)])]), {0x12B}, f'frame {i}')


if __name__ == '__main__':
  unittest.main()
