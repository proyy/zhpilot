# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

"""B2 regression: MK3/MK4 host-side CANParser E2E (checksum) validation.

MK3 uses the same CRC-8/J1850 (init 0) as Tank/DG; MK4 uses a per-block non-zero
init. Encoder-built frames must pass host validation, and a corrupted payload
must be detected by the registered calc_checksum.
"""
import unittest

from opendbc.can import CANPacker, CANParser
from opendbc.can.dbc import DBC
from opendbc.car.gwm import gwmcan
from opendbc.car.gwm.values import CanBus


class TestGwmHostE2E(unittest.TestCase):
  def test_mk3_encoder_frames_pass_host_validation(self):
    p = CANPacker('gwm_haval_h6_mk3')
    steer_stock = {'COUNTER': 0, 'BYPASS_ME': 0}
    long_stock = {s: 0 for s in ["BYPASSME_1", "SPEED_REAL", "COUNTER_BRAKE", "BYPASSME_2",
                                 "BYPASS_ACC1", "BYPASS_ACC2", "COUNTER_ACC", "BRAKE_OR_GAS_REQ",
                                 "STANDSTILL_1", "STANDSTILL_2", "STANDSTILL_3"]}
    cp = CANParser('gwm_haval_h6_mk3', [('STEER_CMD', 50), ('ACC_CMD', 50)], 0)
    for i in range(6):
      st = gwmcan.create_mk3_steer_command(p, CanBus, steer_stock, 3, True)
      lo = gwmcan.create_mk3_longitudinal_command(p, CanBus, long_stock, 0.5, True, False)
      cp.update([(i * 20_000_000, [st, lo])])
    self.assertTrue(cp.can_valid)

  def test_mk4_encoder_frames_pass_host_validation(self):
    p = CANPacker('gwm_haval_h6_phev_mk4')
    steer_stock = p.make_can_msg(0x12B, 0, {})[1]
    acc_stock = p.make_can_msg(0x143, 0, {})[1]
    cp = CANParser('gwm_haval_h6_phev_mk4', [('STEER_CMD', 50), ('ACC_CMD', 50)], 0)
    for i in range(6):
      st = gwmcan.create_mk4_steer_command(steer_stock, 5.0, True)
      lo = gwmcan.create_mk4_longitudinal_command(acc_stock, 500, 0, False, True)
      cp.update([(i * 20_000_000, [(0x12B, st, 0), (0x143, lo, 0)])])
    self.assertTrue(cp.can_valid)

  def _corruption_detected(self, dbc_name, addr, crc_sig, frame, covered_byte):
    sig = DBC(dbc_name).addr_to_msg[addr].sigs[crc_sig]
    self.assertIsNotNone(sig.calc_checksum)
    good = bytearray(frame)
    expected = sig.calc_checksum(addr, sig, good)
    self.assertEqual(good[sig.start_bit // 8], expected)  # valid frame matches
    bad = bytearray(frame)
    bad[covered_byte] ^= 0xFF
    self.assertNotEqual(sig.calc_checksum(addr, sig, bad), bad[sig.start_bit // 8])

  def test_mk3_corrupted_payload_detected(self):
    p = CANPacker('gwm_haval_h6_mk3')
    frame = gwmcan.create_mk3_steer_command(p, CanBus, {'COUNTER': 0, 'BYPASS_ME': 0}, 3, True)[1]
    # CRC_X9B lives at byte 8 and covers bytes 9..15.
    self._corruption_detected('gwm_haval_h6_mk3', 0x12B, 'CRC_X9B', frame, 10)

  def test_mk4_corrupted_payload_detected(self):
    p = CANPacker('gwm_haval_h6_phev_mk4')
    stock = p.make_can_msg(0x12B, 0, {})[1]
    frame = gwmcan.create_mk4_steer_command(stock, 5.0, True)
    # CRC_COUNTER lives at byte 8 and covers bytes 9..15.
    self._corruption_detected('gwm_haval_h6_phev_mk4', 0x12B, 'CRC_COUNTER', frame, 10)


if __name__ == '__main__':
  unittest.main()