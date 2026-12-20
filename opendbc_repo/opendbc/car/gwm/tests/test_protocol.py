import random
import unittest
from unittest.mock import patch

from opendbc.can import CANPacker, CANParser
from opendbc.can.dbc import DBC as Database
from opendbc.can.packer import set_value
from opendbc.car import Bus, CanData, structs
from opendbc.car.car_helpers import FRAME_FINGERPRINT, can_fingerprint, fingerprint
from opendbc.car.gwm.checksums import BLOCK_XOR_BY_DBC, MK4_CRC_INIT, MK4_DBC, SYNCED_COUNTERS_BY_DBC
from opendbc.car.gwm.fingerprints import FINGERPRINTS, FW_VERSIONS, REQUIRED_PT, camera_idle_profile, match_gwm
from opendbc.car.gwm.tests.helpers import DG, MK3, MK4, RAPTOR, TANK
from opendbc.car.gwm.values import DBC


class TestGwmProtocol(unittest.TestCase):
  def test_signal_bit_layout(self):
    # Use an independent full-payload shift as an oracle for both byte orders.
    rng = random.Random(19)
    for name in sorted({table[Bus.pt] for table in DBC.values()}):
      for msg in Database(name).msgs.values():
        size = msg.size
        for sig in msg.sigs.values():
          with self.subTest(dbc=name, msg=msg.name, signal=sig.name):
            bit = sig.start_bit
            shift = bit if sig.is_little_endian else size * 8 - (bit // 8 * 8 + 7 - bit % 8) - sig.size
            self.assertGreaterEqual(shift, 0)
            self.assertLessEqual(shift + sig.size, size * 8)
            mask = (1 << sig.size) - 1
            order = "little" if sig.is_little_endian else "big"
            for data in (bytes(size), b"\xff" * size, rng.randbytes(size)):
              payload = int.from_bytes(data, order)
              raw = (payload >> shift) & mask
              self.assertEqual(sig.get_raw_value(data), raw)
              buf = bytearray(data)
              set_value(buf, sig, raw ^ mask)
              self.assertEqual(int.from_bytes(buf, order) ^ payload, mask << shift)

  def test_crc_and_dlc(self):
    for dbc, messages in (BLOCK_XOR_BY_DBC | {MK4_DBC: MK4_CRC_INIT}).items():
      packer = CANPacker(dbc)
      for addr, blocks in messages.items():
        with self.subTest(dbc=dbc, addr=hex(addr)):
          parser = CANParser(dbc, [(addr, 50)], 0)
          data = packer.pack(addr, {})
          self.assertEqual(parser.update([(1, [(addr, bytes(data), 0)])]), {addr})
          next_frame = packer.pack(addr, {})
          for offset in blocks:
            bad = next_frame.copy()
            bad[offset + 1] ^= 1
            self.assertFalse(parser.update([(2, [(addr, bytes(bad), 0)])]), offset)
          for bad in (next_frame[:-1], next_frame + b'\x00'):
            self.assertFalse(parser.update([(3, [(addr, bytes(bad), 0)])]))
          self.assertEqual(parser.message_states[addr].last_data, data)
          self.assertEqual(parser.update([(4, [(addr, bytes(next_frame), 0)])]), {addr})

  def test_copied_counters(self):
    for dbc, messages in SYNCED_COUNTERS_BY_DBC.items():
      packer = CANPacker(dbc)
      for addr, names in messages.items():
        with self.subTest(dbc=dbc, addr=hex(addr)):
          parser = CANParser(dbc, [(addr, 50)], 0)
          last = 15 if dbc == MK4_DBC else 14
          msg = packer.make_can_msg(addr, 0, {names[-1]: last})
          self.assertEqual(parser.update([(1, [msg])]), {addr})
          self.assertTrue(all(parser.vl[addr][key] == last for key in names))
          self.assertFalse(parser.update([(2, [msg])]))
          mismatch = packer.make_can_msg(addr, 0, {names[0]: 0, names[-1]: 1})
          self.assertFalse(parser.update([(3, [mismatch])]))
          zero = packer.make_can_msg(addr, 0, {names[0]: 0})
          self.assertEqual(parser.update([(4, [zero])]), {addr})
          self.assertFalse(parser.update([(3, [msg])]))
          self.assertEqual(parser.message_states[addr].last_data, zero[1])

  def test_identification(self):
    packer = CANPacker(DBC[TANK][Bus.pt])
    samples = []
    for count in (13, 14, 0):
      data = bytearray(64)
      data[13], data[28] = 181, 192
      msg = packer.make_can_msg(0x143, 2, {"COUNTER_BRAKE": count}, base=bytes(data))
      samples.append(camera_idle_profile(msg[1]))
    pt = FINGERPRINTS[TANK][0]
    self.assertEqual(match_gwm([TANK, RAPTOR], pt, samples), TANK)
    self.assertIsNone(match_gwm([TANK, RAPTOR], pt, samples[:2]))
    self.assertIsNone(match_gwm([TANK, RAPTOR], pt, samples[::-1]))
    self.assertIsNone(match_gwm([RAPTOR], FINGERPRINTS[RAPTOR][0], samples))
    self.assertIsNone(match_gwm([MK3], pt, samples))
    self.assertIsNone(match_gwm([DG], {0x162: 8}, []))

  def test_mk4_firmware_requires_live_chassis(self):
    (ecu, addr, _), versions = next(iter(FW_VERSIONS[MK4].items()))
    fw = structs.CarParams.CarFw(ecu=ecu, address=addr, fwVersion=versions[0], brand="gwm")
    cached = structs.CarParams(brand="gwm", carFw=[fw], carVin="LGW12345678901234")
    pt = {key: FINGERPRINTS[MK4][0][key] for key in REQUIRED_PT[MK4]}
    # Extra EPS telemetry is not in the minimal MK4 DBC.
    with patch.dict("os.environ", DISABLE_FW_CACHE="", SKIP_FW_QUERY="", FINGERPRINT=""):
      for observed, expected in ((pt | {0x245: 8}, MK4), (pt | {0xC7: 64}, None), (pt | {0x120: 8}, None),
                                 ({}, None), (FINGERPRINTS[TANK][0], None)):
        frames = [CanData(a, bytes(size), 0) for a, size in observed.items()]
        result = fingerprint(lambda wait_for_one=False, frames=frames: [frames], lambda msgs: None, lambda enabled: None, cached)
        self.assertEqual(result[0], expected)
        if expected:
          self.assertEqual(result[4], structs.CarParams.FingerprintSource.fw)

  def test_contradictory_packet_at_end_of_drain(self):
    frames = [CanData(a, bytes(size), 0) for a, size in FINGERPRINTS[DG][0].items()]
    batch = [frames] * (FRAME_FINGERPRINT + 2) + [[CanData(0x162, bytes(64), 0)]]
    self.assertIsNone(can_fingerprint(lambda wait_for_one=False: batch)[0])

  def test_cached_other_brand_does_not_override_gwm(self):
    cached = structs.CarParams(brand="toyota", carFw=[structs.CarParams.CarFw()], carVin="LGW12345678901234")
    frames = [CanData(a, bytes(size), 0) for a, size in FINGERPRINTS[DG][0].items()]
    with patch.dict("os.environ", DISABLE_FW_CACHE="", SKIP_FW_QUERY="", FINGERPRINT=""), \
         patch("opendbc.car.car_helpers.match_fw_to_car", return_value=(True, {"TOYOTA_PRIUS"})):
      result = fingerprint(lambda wait_for_one=False: [frames], lambda msgs: None, lambda enabled: None, cached)
      self.assertIsNone(result[0])
