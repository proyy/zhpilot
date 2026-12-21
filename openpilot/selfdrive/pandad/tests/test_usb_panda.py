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

from panda import McuType, Panda, PandaDFU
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
    self.responses.update({0xc3: bytes.fromhex(SERIAL), 0xd2: bytes(Panda.HEALTH_STRUCT.size)})
    self.handle.controlRead.side_effect = lambda _, req, *args: self.responses[req]
    self.boards = self.enterContext(patch.object(Panda, "usb_list", return_value=[SERIAL]))
    self.connect = self.enterContext(patch.object(Panda, "usb_connect", return_value=(self.context, self.handle, SERIAL, False)))
    self.enterContext(patch.object(Panda, "get_signature_from_firmware", return_value=b"1" * 64 + b"2" * 64))
    self.enterContext(patch.object(Panda, "spi_connect", side_effect=AssertionError("unexpected SPI")))
    self.enterContext(patch.object(pandad, "PC", True))
    self.notice = self.enterContext(patch.object(pandad, "update_notice"))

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

  def test_read_only_probe_never_flashes(self):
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
         patch.object(pandad, "verify_firmware", return_value=(b"boot", b"app")), patch.object(pandad, "validate_app"), \
         patch.object(Path, "read_bytes", return_value=b"app"), \
         patch.object(pandad.signal, "signal", side_effect=handlers.__setitem__), patch.object(pandad.time, "sleep", side_effect=retry), \
         patch.object(pandad.subprocess, "Popen") as launch, patch.object(pandad, "flash_panda") as flash:
      pandad.main()
    self.assertEqual(launch.call_count, 2)
    self.assertEqual(self.connect.call_count, 2)
    for args, kwargs in launch.call_args_list:
      self.assertEqual(args, (["./pandad", SERIAL],))
      self.assertEqual(kwargs["env"]["PANDA_FW_PATH"], str(FIRMWARE))
    flash.assert_not_called()

  def start_update(self):
    self.updater = pandad.UsbUpdater(None)
    self.responses[0xd4] = b"0" * 64
    self.responses[0xb0] = b"\0" * 4 + b"\xde\xad\xd0\x0d" + b"\0" * 4
    self.params = self.enterContext(patch.object(pandad, "Params")).return_value
    self.params.get_bool.return_value = True
    self.params.get.return_value = "idle"
    self.enterContext(patch.object(Path, "read_bytes", return_value=b"image"))
    self.check = self.enterContext(patch.object(pandad, "verify_firmware", return_value=(b"boot", b"image")))
    self.handle.bulkWrite.side_effect = lambda ep, data: len(data)

  def poll(self, bootstub=False):
    self.connect.return_value = (self.context, self.handle, SERIAL, bootstub)
    return pandad.usb_panda_ready(None, FIRMWARE, self.updater)

  def test_auto_update_and_pin_through_reset(self):
    self.start_update()
    with self.assertRaisesRegex(RuntimeError, "re-enumerate"):
      self.poll()
    self.assertEqual(self.updater.serial, SERIAL)
    self.assertEqual(self.handle.controlWrite.call_args.args[1:3], (0xd1, 1))
    self.boards.return_value = [OTHER]
    with self.assertRaisesRegex(RuntimeError, "waiting"):
      self.poll(True)
    self.handle.bulkWrite.assert_not_called()
    self.boards.return_value = [OTHER, SERIAL]
    with self.assertRaisesRegex(RuntimeError, "re-enumerate"):
      self.poll(True)
    self.assertEqual(self.handle.bulkWrite.call_count, H7.sector_sizes[1] // 512)
    self.assertEqual(self.handle.bulkWrite.call_args_list[0].args[1][:5], b"image")
    writes = [c.args[1] for c in self.handle.controlWrite.call_args_list]
    self.assertEqual(writes, [0xd1, 0xb1, 0xb2, 0xd8])
    self.responses[0xd4] = b"2" * 64
    self.assertEqual(self.poll(), SERIAL)
    self.assertEqual(self.handle.controlWrite.call_count, 4)
    self.params.put_bool.assert_called_with("PandaFirmwareBusy", False, block=True)

  def test_no_write_on_ignition_controls_or_bad_health(self):
    self.start_update()
    # On a host the ignition line is only power; only active controls block a flash.
    for flag in (4,):
      health = bytearray(Panda.HEALTH_STRUCT.size)
      struct.pack_into("<H", health, 28, flag)
      with patch.dict(self.responses, {0xd2: health}), self.assertRaisesRegex(RuntimeError, "controls"):
        self.poll()
    for key, payload in ((0xdd, bytes(8)), (0xd3, bytes(63)), (0xc1, Panda.HW_TYPE_TRES),
                         (0xd2, b""), (0xc3, bytes.fromhex(OTHER))):
      with patch.dict(self.responses, {key: payload}), self.assertRaises(RuntimeError):
        self.poll()
    # Parking is no longer required; only an in-progress software update defers.
    self.params.get_bool.return_value = False
    self.params.get.return_value = "preparing"
    with self.assertRaises(RuntimeError):
      self.poll()
    self.params.get.return_value = "idle"
    self.check.side_effect = ValueError("bad image")
    with self.assertRaises(ValueError):
      self.poll(True)
    self.handle.controlWrite.assert_not_called()
    self.handle.bulkWrite.assert_not_called()

  def test_previous_zhpilot_health_and_protocol_migration(self):
    self.start_update()
    self.responses[0xdd] = struct.pack("<II", 0xbe6ad9d2, 0)
    for pos in (34, 59, 60):
      data = bytearray(61)
      data[pos] = 1
      self.responses[0xd2] = data
      with self.assertRaisesRegex(RuntimeError, "controls"):
        self.poll()
    self.handle.controlWrite.assert_not_called()
    self.responses[0xd2] = bytes(61)
    with self.assertRaisesRegex(RuntimeError, "re-enumerate"):
      self.poll()
    self.assertEqual(self.handle.controlWrite.call_args.args[1:3], (0xd1, 1))

  def test_host_ignition_does_not_block_but_controls_do(self):
    self.start_update()
    self.responses[0xdd] = struct.pack("<II", 0xbe6ad9d2, 0x75abf276)
    # Ignition line on but controls off: a host flash proceeds without key-off.
    health = bytearray(61)
    health[32] = 1
    self.responses[0xd2] = health
    with self.assertRaisesRegex(RuntimeError, "re-enumerate"):
      self.poll()
    self.assertEqual(self.updater.serial, SERIAL)
    self.assertEqual(self.handle.controlWrite.call_args.args[1:3], (0xd1, 1))
    # Active controls still block a host flash.
    self.updater = pandad.UsbUpdater(None)
    health[34] = 1
    with self.assertRaisesRegex(pandad.PandaUpdatePending, "controlsAllowed=1"):
      self.poll()
    self.handle.bulkWrite.assert_not_called()

  def test_no_parking_required_when_not_controlling(self):
    self.start_update()
    self.params.get_bool.return_value = False  # onroad / not parked
    with self.assertRaisesRegex(RuntimeError, "re-enumerate"):
      self.poll()
    self.assertEqual(self.handle.controlWrite.call_args.args[1:3], (0xd1, 1))

  def test_update_notice_changes_only_on_transition(self):
    handlers = {}
    wait = pandad.PandaUpdatePending(ignitionLine=True, ignitionCan=False, controlsAllowed=False)
    with patch.object(pandad, "usb_panda_ready", side_effect=[wait, wait, SERIAL]), \
         patch.object(pandad, "verify_firmware", return_value=(b"boot", b"app")), patch.object(pandad, "cloudlog"), \
         patch.object(pandad.signal, "signal", side_effect=handlers.__setitem__), patch.object(pandad.time, "sleep"), \
         patch.object(pandad.subprocess, "Popen") as launch:
      launch.return_value.wait.side_effect = lambda: handlers[signal.SIGINT](signal.SIGINT, None)
      pandad.main()
    self.assertEqual([c.args[0] for c in self.notice.call_args_list], [None, wait.signals, None])
    launch.assert_called_once()

  def test_usb_bootstub_dfu_recovery_is_serial_bound_and_limited(self):
    self.start_update()
    dfu_id = PandaDFU.st_serial_to_dfu_serial(SERIAL)
    with patch.object(Panda, "flash_static") as flash, patch.object(PandaDFU, "usb_list", return_value=[]) as devices, \
         patch.object(pandad, "PandaDFU", wraps=PandaDFU) as dfu:
      dfu.return_value = MagicMock()
      dfu.return_value.__enter__.return_value.get_mcu_type.return_value = McuType.H7
      for _ in range(2):
        with self.assertRaisesRegex(RuntimeError, "re-enumerate"):
          self.poll(True)
      self.assertEqual(self.handle.controlWrite.call_args.args[1:3], (0xd1, 0))
      self.boards.return_value = []
      for serials in ([], ["unrelated"], [dfu_id, dfu_id]):
        devices.return_value = serials
        with self.assertRaises(RuntimeError):
          self.poll()
      dfu.assert_not_called()
      devices.return_value = [dfu_id]
      with self.assertRaisesRegex(RuntimeError, "after recovery"):
        self.poll()
      dfu.assert_called_once_with(dfu_id, usb_only=True)
      dfu.return_value.__enter__.return_value.program_bootstub.assert_called_once_with(b"boot")
      self.boards.return_value = [SERIAL]
      with self.assertRaisesRegex(RuntimeError, "re-enumerate"):
        self.poll(True)
      with self.assertRaisesRegex(RuntimeError, "not repeating"):
        self.poll(True)
      self.assertEqual(flash.call_count, 2)
      self.assertEqual(dfu.call_count, 1)

  def test_short_transfer_stops_and_does_not_repeat(self):
    self.start_update()
    self.handle.bulkWrite.side_effect = lambda ep, data: len(data) - 1
    with self.assertRaisesRegex(IOError, "Short"):
      self.poll(True)
    with self.assertRaisesRegex(RuntimeError, "Interrupted"):
      self.poll(True)
    self.assertEqual(self.handle.bulkWrite.call_count, 1)

  def test_dfu_cannot_cross_transports(self):
    with patch.object(PandaDFU, "usb_connect", return_value=(MagicMock(), None)), patch.object(PandaDFU, "spi_connect") as spi:
      with self.assertRaises(ValueError):
        PandaDFU(None, usb_only=True)
      with self.assertRaisesRegex(Exception, "failed to open"):
        PandaDFU("1234567890AB", usb_only=True)
      spi.assert_not_called()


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
      dfu.return_value.__enter__.return_value.get_mcu_type.return_value = McuType.H7
      handle = MagicMock()
      board.INTERNAL_DEVICES = Panda.INTERNAL_DEVICES
      handle.controlRead.side_effect = [Panda.HW_TYPE_TRES, bytes.fromhex(SERIAL)]
      board.spi_connect.return_value = (None, handle, SERIAL, True)
      with patch.object(pandad, "panda_ready", return_value=True) as verify:
        pandad.flash_panda()
      verify.assert_called_once()
      dfu.assert_called_once_with(None, spi_only=True)
      dfu.return_value.__enter__.return_value.program_bootstub.assert_called_once_with(b"boot")
      board.spi_connect.assert_called_once_with(None)
      board.wait_for_dfu.assert_called_once_with(None, timeout=5, spi_only=True)
      board.flash_static.assert_called_once_with(handle, b"app", McuType.H7)
      handle.close.assert_called_once()


class TestInternalPanda(unittest.TestCase):
  def setUp(self):
    self.enterContext(patch.object(pandad, "update_notice"))
    self.enterContext(patch.object(pandad, "PC", False))
    self.enterContext(patch.object(Panda, "usb_connect", side_effect=AssertionError("unexpected USB")))
    self.enterContext(patch.object(Panda, "usb_list", side_effect=AssertionError("unexpected USB")))
    self.enterContext(patch.object(PandaDFU, "usb_connect", side_effect=AssertionError("unexpected USB DFU")))
    self.params = self.enterContext(patch.object(pandad, "Params")).return_value
    self.params.get_bool.return_value = True
    self.params.get.return_value = "idle"
    self.hw = self.enterContext(patch.object(pandad, "HARDWARE"))
    self.enterContext(patch.object(pandad, "verify_firmware", return_value=(b"boot", b"a" * 128)))
    self.handle = MagicMock()
    self.responses = {0xc1: Panda.HW_TYPE_TRES, 0xc3: bytes.fromhex(SERIAL), 0xdd: pandad.PACKETS, 0xd2: bytes(Panda.HEALTH_STRUCT.size),
                      0xd3: b"a" * 64, 0xd4: b"a" * 64}
    self.handle.controlRead.side_effect = lambda _, req, *args: self.responses[req]
    self.connect = self.enterContext(patch.object(Panda, "spi_connect", return_value=(None, self.handle, SERIAL, False)))

  def test_current_board_and_active_controls(self):
    self.assertTrue(pandad.panda_ready())
    self.handle.controlWrite.assert_not_called()
    self.responses[0xd3] = b"b" * 64
    self.assertFalse(pandad.panda_ready())
    # Ignition on but controls off no longer blocks an internal recovery flash.
    health = bytearray(Panda.HEALTH_STRUCT.size)
    struct.pack_into("<H", health, 28, Panda.HEALTH_FLAG_IGNITION_LINE)
    self.responses[0xd2] = health
    self.assertFalse(pandad.panda_ready())
    # Active controls still block.
    struct.pack_into("<H", health, 28, Panda.HEALTH_FLAG_IGNITION_LINE | Panda.HEALTH_FLAG_CONTROLS_ALLOWED)
    with self.assertRaisesRegex(RuntimeError, "controls"):
      pandad.panda_ready()
    self.responses[0xc1] = Panda.HW_TYPE_RED_PANDA
    with self.assertRaisesRegex(RuntimeError, "hardware"):
      pandad.panda_ready()
    self.hw.recover_internal_panda.assert_not_called()

  def test_verify_after_flash_and_no_repeated_erase(self):
    self.responses[0xd3] = b"b" * 64
    signals = {}
    poll_count = 0

    def sleep(n):
      nonlocal poll_count
      if n == 1.0:
        poll_count += 1
        if poll_count == 3:
          signals[signal.SIGINT](signal.SIGINT, None)

    self.connect.side_effect = [(None, self.handle, SERIAL, boot) for boot in (False, False, True, False, False, False)]
    with patch.object(pandad.signal, "signal", side_effect=signals.__setitem__), patch.object(pandad.time, "sleep", side_effect=sleep), \
         patch.object(pandad, "PandaDFU") as dfu, patch.object(Panda, "wait_for_dfu", return_value=True), \
         patch.object(Panda, "wait_for_panda", return_value=True), patch.object(Panda, "flash_static") as flash, \
         patch.object(pandad.subprocess, "Popen") as launch:
      dfu.return_value.__enter__.return_value.get_mcu_type.return_value = McuType.H7
      pandad.main()
      flash.assert_called_once_with(self.handle, b"a" * 128, McuType.H7)
      dfu.assert_called_once_with(None, spi_only=True)
      self.hw.recover_internal_panda.assert_called_once()
      launch.assert_not_called()
      self.params.put_bool.assert_called_with("PandaFirmwareBusy", False, block=True)

  def test_healthy_board_starts_native_without_flash(self):
    handlers = {}
    with patch.object(pandad.signal, "signal", side_effect=handlers.__setitem__), patch.object(pandad, "flash_panda") as flash, \
         patch.object(pandad.subprocess, "Popen") as launch:
      launch.return_value.wait.side_effect = lambda: handlers[signal.SIGTERM](signal.SIGTERM, None)
      pandad.main()
      self.assertEqual(launch.call_args.args[0], ["./pandad"])
      flash.assert_not_called()
      self.hw.reset_internal_panda.assert_not_called()

  def test_spi_dfu_timeout_never_programs(self):
    with patch.object(Panda, "wait_for_dfu", return_value=False) as wait, patch.object(pandad, "PandaDFU") as dfu:
      with self.assertRaisesRegex(RuntimeError, "enter DFU"):
        pandad.flash_panda()
      wait.assert_called_once_with(None, timeout=5, spi_only=True)
      dfu.assert_not_called()


class TestUsbDfu(unittest.TestCase):
  def setUp(self):
    from panda.python.usb import STBootloaderUSBHandle
    self.usb = MagicMock()
    self.usb.getStringDescriptor.return_value = "@Internal Flash /0x08000000/08*128Kg"
    self.dfu = STBootloaderUSBHandle(MagicMock(), self.usb)

  def test_error_clear_busy_to_idle_and_short_write(self):
    self.usb.controlRead.side_effect = [bytes([1, 0, 0, 0, 10, 0]), bytes([0, 1, 0, 0, 4, 0]), bytes([0, 0, 0, 0, 2, 0])]
    self.usb.controlWrite.return_value = 0
    self.dfu.clear_status()
    self.assertEqual(self.usb.controlWrite.call_args.args[1], self.dfu.DFU_CLRSTATUS)
    self.assertRaises(IOError, self.dfu.erase_sector, 1)

  def test_dfu_failure_and_timeout(self):
    self.usb.controlRead.return_value = bytes([1, 0, 0, 0, 10, 0])
    self.assertRaises(RuntimeError, self.dfu._status)
    with patch("panda.python.usb.time.monotonic", side_effect=[0, 21]):
      self.assertRaises(TimeoutError, self.dfu._status)
    self.usb.controlWrite.assert_not_called()
