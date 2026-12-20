"""Offline tests. Never enumerate, reset or flash attached boards."""
import json
import os
import signal
import struct
import unittest
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from panda import Panda, PandaDFU
from openpilot.selfdrive.pandad import pandad, pandad_api_impl
from openpilot.selfdrive.pandad.firmware import H7, verify_firmware

SERIAL = "a1" * 12
OTHER = "bc" * 12
FIRMWARE = Path("/test/panda_h7.bin.signed")


class TestUsbPanda(unittest.TestCase):
  def setUp(self):
    self.context = MagicMock()
    self.handle = MagicMock()
    self.responses = {0xc1: Panda.HW_TYPE_RED_PANDA, 0xdd: struct.pack("<II", Panda.HEALTH_PACKET_VERSION, Panda.CAN_PACKET_VERSION),
                      0xd3: b"1" * 64, 0xd4: b"2" * 64}
    self.handle.controlRead.side_effect = lambda _, req, *args: self.responses[req]
    self.boards = self.enterContext(patch.object(Panda, "usb_list", return_value=[SERIAL]))
    self.connect = self.enterContext(patch.object(Panda, "usb_connect", return_value=(self.context, self.handle, SERIAL, False)))
    self.enterContext(patch.object(Panda, "get_signature_from_firmware", return_value=b"1" * 64 + b"2" * 64))
    self.enterContext(patch.object(Panda, "spi_connect", side_effect=AssertionError("unexpected SPI")))
    self.enterContext(patch.object(pandad, "PC", True))

  def test_select_and_verify(self):
    self.boards.return_value = [SERIAL, OTHER]
    for requested in (None, "missing"):
      with self.assertRaises(RuntimeError):
        pandad.usb_panda_ready(requested, FIRMWARE)
    self.connect.assert_not_called()
    self.assertEqual(pandad.usb_panda_ready(SERIAL.upper(), FIRMWARE), SERIAL)
    self.connect.assert_called_once_with(SERIAL)
    self.handle.controlWrite.assert_not_called()
    self.handle.close.assert_called_once()
    self.context.close.assert_called_once()

  def test_never_recover_usb(self):
    self.connect.return_value = (self.context, self.handle, SERIAL, True)
    with self.assertRaisesRegex(RuntimeError, "bootstub"):
      pandad.usb_panda_ready(None, FIRMWARE)
    self.handle.controlRead.assert_not_called()
    self.handle.controlWrite.assert_not_called()
    self.handle.close.assert_called_once()
    with self.assertRaises(RuntimeError):
      pandad.flash_panda()

  def test_reject_wrong_board_protocol_or_firmware(self):
    for req, value in ((0xc1, Panda.HW_TYPE_TRES), (0xdd, bytes(8)), (0xd3, b"1"), (0xd4, bytes(64))):
      with self.subTest(request=req), patch.dict(self.responses, {req: value}), self.assertRaises(RuntimeError):
        pandad.usb_panda_ready(None, FIRMWARE)
    self.assertEqual(self.handle.close.call_count, 4)
    self.assertEqual(self.context.close.call_count, 4)
    self.handle.controlWrite.assert_not_called()

  def test_hotplug_and_reverify(self):
    handlers = {}
    self.boards.side_effect = [[], [SERIAL], [OTHER], [SERIAL]]
    def retry(_):
      if self.boards.call_count == 4:
        handlers[signal.SIGTERM](signal.SIGTERM, None)

    with patch.dict(os.environ, PANDA_SERIAL="", PANDA_FW_PATH=str(FIRMWARE)), patch.object(pandad, "cloudlog"), \
         patch.object(pandad, "verify_firmware"), patch.object(pandad, "validate_app"), patch.object(Path, "read_bytes"), \
         patch.object(pandad.signal, "signal", side_effect=handlers.__setitem__), patch.object(pandad.time, "sleep", side_effect=retry), \
         patch.object(pandad.subprocess, "Popen") as launch, patch.object(pandad, "flash_panda") as flash:
      pandad.main()
    self.assertEqual(launch.call_count, 2)
    self.assertEqual(self.connect.call_count, 2)
    for args, kwargs in launch.call_args_list:
      self.assertEqual(args, (["./pandad", SERIAL],))
      self.assertEqual(kwargs["env"]["PANDA_FW_PATH"], str(FIRMWARE))
    flash.assert_not_called()

  def test_internal_transport_isolation(self):
    with patch.object(Panda, "spi_list", return_value=[SERIAL]), patch.object(PandaDFU, "spi_list", return_value=[SERIAL]), \
         patch.object(PandaDFU, "usb_list") as dfu, patch.object(PandaDFU, "usb_connect") as connect, \
         patch.object(PandaDFU, "spi_connect", return_value=(None, MagicMock())):
      self.assertTrue(Panda.wait_for_panda(None, timeout=1, spi_only=True))
      self.assertTrue(Panda.wait_for_dfu(None, timeout=1, spi_only=True))
      with PandaDFU(None, spi_only=True):
        pass
      dfu.assert_not_called()
      connect.assert_not_called()
    self.boards.assert_not_called()
    self.connect.assert_not_called()


class TestFirmwarePreflight(unittest.TestCase):
  def test_sendcan_uses_pandad_clock(self):
    with patch.object(pandad_api_impl.time, "clock_gettime_ns", return_value=8_000_000_000) as clock:
      packet = pandad_api_impl.can_list_to_can_capnp([(0x143, bytes(64), 0)], "sendcan")
    clock.assert_called_once_with(pandad_api_impl.SENDCAN_CLOCK)
    self.assertEqual(pandad_api_impl.can_capnp_to_list([packet], "sendcan")[0][0], 8_000_000_000)

  def test_incomplete_or_changed_firmware_never_enters_dfu(self):
    with TemporaryDirectory() as tmp:
      root = Path(tmp)
      version = b"DEV-12345678-DEBUG"
      (root / "build.json").write_text(json.dumps({"openpilot": {"git_commit": "12345678" * 5}}))
      (root / "version").write_bytes(version)
      boot = bytes(256) + version + b"\0"
      payload = struct.pack("<I", len(boot) + 16) + boot
      app = payload + struct.pack("<I4sI", zlib.crc32(payload), b"VERS", 2) + bytes(128)
      (root / H7.bootstub_fn).write_bytes(boot)
      (root / H7.app_fn).write_bytes(app)
      verify_firmware(root, root, record=True)
      self.assertEqual(verify_firmware(root, root), (boot, app))
      self.assertEqual(verify_firmware(root, root, expected_commit="12345678" * 5), (boot, app))
      with self.assertRaisesRegex(ValueError, "different commit"):
        verify_firmware(root, root, expected_commit="12345678" + "0" * 32)
      with patch.object(pandad, "PC", False), patch.object(pandad, "HARDWARE") as hw, \
           patch.object(pandad, "verify_firmware", side_effect=lambda: verify_firmware(root, root)):
        for data in (app[:-1], app[:4] + b"?" + app[5:], app[:-1] + b"?"):
          (root / H7.app_fn).write_bytes(data)
          with self.assertRaises(ValueError):
            pandad.flash_panda()
        (root / H7.app_fn).unlink()
        with self.assertRaises(FileNotFoundError):
          pandad.flash_panda()
        hw.recover_internal_panda.assert_not_called()

  def test_flash_uses_verified_bytes_and_spi_only(self):
    with patch.object(pandad, "PC", False), patch.object(pandad, "HARDWARE"), \
         patch.object(pandad, "verify_firmware", return_value=(b"boot", b"app")), \
         patch.object(pandad, "Panda") as board, patch.object(pandad, "PandaDFU") as dfu:
      pandad.flash_panda()
      dfu.assert_called_once_with(None, spi_only=True)
      dfu.return_value.__enter__.return_value.program_bootstub.assert_called_once_with(b"boot")
      board.assert_called_once_with(cli=False, spi_only=True)
      board.return_value.__enter__.return_value.flash.assert_called_once_with(code=b"app")
