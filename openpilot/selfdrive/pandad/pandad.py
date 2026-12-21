#!/usr/bin/env python3
"""Verify the selected board before handing it to native pandad."""
import contextlib
import os
import re
import signal
import struct
import subprocess
import time
from pathlib import Path

from panda import FW_PATH, McuType, Panda, PandaDFU, PandaProtocolMismatch
from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
from openpilot.common.hardware import HARDWARE, PC
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.pandad.firmware import validate_app, verify_firmware

# release-tizi-staging (33a253cf6) predates the packed flags in openpilot 1.0.
LEGACY_HEALTH = 0xbe6ad9d2
PACKETS = struct.pack("<II", Panda.HEALTH_PACKET_VERSION, Panda.CAN_PACKET_VERSION)


class PandaUpdatePending(RuntimeError):
  def __init__(self, **signals):
    self.signals = "  ".join(f"{key}={int(value)}" for key, value in signals.items())
    reason = f"Panda firmware update waiting for controls to turn off ({self.signals})."
    super().__init__(f"{reason} Keep power connected. Retrying automatically.")


def update_notice(signals):
  from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
  set_offroad_alert("Offroad_PandaUpdate", bool(signals), signals)


@contextlib.contextmanager
def firmware_change():
  params = Params()
  params.put_bool("PandaFirmwareBusy", True, block=True)
  try:
    # Parking/key-off are not required; only an in-progress software update defers.
    # The controls-off check in check_parked still prevents a mid-drive erase.
    if params.get("UpdaterState") in ("preparing", "restarting"):
      raise RuntimeError("Panda update deferred until software update complete")
    yield
  finally:
    params.put_bool("PandaFirmwareBusy", False, block=True)


def read(handle, request, size):
  data = handle.controlRead(Panda.REQUEST_IN, request, 0, 0, size)
  if len(data) != size:
    raise RuntimeError(f"Short Panda response to {request:#x}")
  return bytes(data)


def check_parked(handle, versions):
  health_version, _ = struct.unpack("<II", versions)
  if health_version == Panda.HEALTH_PACKET_VERSION:
    flags = Panda.HEALTH_STRUCT.unpack(read(handle, 0xd2, Panda.HEALTH_STRUCT.size))[8]
    signals = {"ignitionLine": bool(flags & Panda.HEALTH_FLAG_IGNITION_LINE),
               "ignitionCan": bool(flags & Panda.HEALTH_FLAG_IGNITION_CAN),
               "controlsAllowed": bool(flags & Panda.HEALTH_FLAG_CONTROLS_ALLOWED)}
  elif health_version == LEGACY_HEALTH:
    # Eight uint32 fields, ignition line/CAN, controls, ... lateral and longitudinal.
    health = read(handle, 0xd2, 61)
    signals = {"ignitionLine": bool(health[32]), "ignitionCan": bool(health[33]), "controlsAllowed": bool(health[34]),
               "lateral": bool(health[59]), "longitudinal": bool(health[60])}
  else:
    raise RuntimeError("Unknown Panda health format, cannot verify ignition state")
  # Ignition is only a power/accessory signal; never gate a flash on key-off.
  # Still refuse while controls are allowed (or parked-check fails) so a board
  # is never erased mid-drive, on both USB and internal SPI transports.
  signals = {k: v for k, v in signals.items() if k not in ("ignitionLine", "ignitionCan")}
  if any(signals.values()):
    raise PandaUpdatePending(**signals)


def check_app(handle, expected):
  versions = read(handle, 0xdd, 8)
  if read(handle, 0xd3, 64) + read(handle, 0xd4, 64) == expected:
    if versions != PACKETS:
      raise RuntimeError("Panda packet versions disagree with the matching application")
    return True
  check_parked(handle, versions)
  return False


def check_identity(handle, serial, internal):
  hw = read(handle, 0xc1, 1)
  if hw not in (Panda.INTERNAL_DEVICES if internal else (Panda.HW_TYPE_RED_PANDA,)):
    raise RuntimeError("Unexpected Panda hardware on selected transport")
  if read(handle, 0xc3, 12).hex() != serial.lower():
    raise RuntimeError("Panda UID changed during firmware update")


def enter_loader(handle, *, dfu):
  # A reset may disconnect before the control transfer completes. The next
  # observation must identify the expected device in its new mode.
  with contextlib.suppress(Exception):
    handle.controlWrite(Panda.REQUEST_IN, 0xd1, 0 if dfu else 1, 0, b"", timeout=2000, expect_disconnect=True)


class UsbUpdater:
  """Pin a single Red Panda across app, bootstub, DFU and re-enumeration."""
  def __init__(self, serial):
    self.serial = serial
    self.requested = False
    self.written = False
    self.dfu_serial = None
    self.dfu_deadline = 0.
    self.recovered = False
    self.write_failed = False

  def update(self, handle, serial, bootstub, firmware):
    if not PC:
      raise RuntimeError("USB updates are disabled on internal SPI hardware")
    check_identity(handle, serial, False)
    self.serial = serial
    with firmware_change():
      _, app = verify_firmware()
      if firmware.read_bytes() != app:
        raise RuntimeError("Only the H7 image in this build's manifest may be flashed")
      if self.write_failed:
        raise RuntimeError("Interrupted USB write, refusing another erase")
      if not bootstub:
        if self.requested or self.written:
          raise RuntimeError("USB Panda still mismatched after update, not repeating reset")
        check_parked(handle, read(handle, 0xdd, 8))
        self.requested = True
        cloudlog.warning("USB Panda: entering bootstub for firmware update")
        enter_loader(handle, dfu=False)
      elif not self.written:
        cloudlog.warning("USB Panda: writing verified H7 application")
        self.write_failed = True
        Panda.flash_static(handle, app, McuType.H7)
        self.write_failed = False
        self.written = True
      elif not self.recovered and not self.dfu_serial:
        # Only a known board that returned to its bootstub after an app write
        # may receive the matching bootstub. Never adopt a generic STM32 DFU.
        if not Panda.flasher_present(handle):
          raise RuntimeError("Missing Panda flasher response")
        target = PandaDFU.st_serial_to_dfu_serial(serial)
        if not target or target in PandaDFU.usb_list():
          raise RuntimeError("Ambiguous USB DFU identity")
        self.dfu_serial = target
        self.dfu_deadline = time.monotonic() + 15
        enter_loader(handle, dfu=True)
      else:
        raise RuntimeError("USB Panda still in bootstub, not repeating erase")

  def recover(self):
    target = self.dfu_serial
    if time.monotonic() >= self.dfu_deadline:
      raise TimeoutError("USB DFU transition expired, refusing a late device")
    if not PC or not target or self.recovered or PandaDFU.usb_list().count(target) != 1:
      raise RuntimeError("Waiting for the selected USB Panda in DFU")
    with firmware_change():
      boot, _ = verify_firmware()
      with PandaDFU(target, usb_only=True) as dfu:
        if dfu.get_mcu_type() != McuType.H7:
          raise RuntimeError("Unexpected MCU in USB DFU")
        self.recovered = True
        self.dfu_serial = None
        cloudlog.warning("USB Panda: restoring matching H7 bootstub")
        dfu.program_bootstub(boot)
        dfu.reset()
        self.written = False


def usb_panda_ready(requested: str | None, firmware: Path, updater: UsbUpdater | None = None) -> str:
  """Without an updater, this is a read-only probe."""
  if updater and updater.serial:
    requested = updater.serial
  serials = Panda.usb_list()
  matches = [s for s in serials if not requested or s.lower() == requested.lower()]
  if not matches and updater and updater.dfu_serial:
    updater.recover()
    raise RuntimeError("Waiting for USB bootstub after recovery")
  if not matches:
    raise RuntimeError("waiting for USB Panda, check cable and USB permissions")
  if len(matches) != 1:
    raise RuntimeError("multiple USB Pandas found, specify PANDA_SERIAL")
  serial = matches[0]
  if not re.fullmatch("[a-fA-F0-9]{24}", serial):
    raise RuntimeError("Invalid USB Panda serial")
  context, handle, connected, bootstub = Panda.usb_connect(serial)
  if handle is None:
    raise RuntimeError("unable to claim USB Panda interface")
  try:
    if connected != serial:
      raise RuntimeError("Unexpected USB Panda serial")
    if bootstub and updater is None:
      raise RuntimeError("USB Panda is in bootstub")
    if read(handle, 0xc1, 1) != Panda.HW_TYPE_RED_PANDA:
      raise RuntimeError("expected an external H7 Red Panda")
    if updater:
      # Bind the target even if it must wait for ignition off before its first reset.
      check_identity(handle, serial, False)
      updater.serial = serial
    if not bootstub and check_app(handle, Panda.get_signature_from_firmware(firmware)):
      return serial
    if updater is not None:
      updater.update(handle, serial, bootstub, firmware)
      raise RuntimeError("Waiting for selected USB Panda to re-enumerate")
    raise RuntimeError("USB Panda firmware mismatch")
  finally:
    handle.close()
    context.close()


def panda_ready() -> bool:
  """Inspect the internal SPI Panda without disabling heartbeat or changing CAN."""
  try:
    _, handle, serial, bootstub = Panda.spi_connect(None)
  except PandaProtocolMismatch:
    return False
  if handle is None:
    return False
  with contextlib.closing(handle):
    check_identity(handle, serial, True)
    if bootstub:
      return False
    _, app = verify_firmware()
    if not check_app(handle, app[-128:]):
      return False
    flags = Panda.HEALTH_STRUCT.unpack(read(handle, 0xd2, Panda.HEALTH_STRUCT.size))[8]
    if flags & Panda.HEALTH_FLAG_HEARTBEAT_LOST:
      Params().put_bool("PandaHeartbeatLost", True, block=True)
    return True


def flash_panda() -> None:
  if PC:
    raise RuntimeError("internal recovery requires SPI hardware")
  boot, app = verify_firmware()
  cloudlog.warning("Recovering internal Panda over SPI")
  HARDWARE.recover_internal_panda()
  if not Panda.wait_for_dfu(None, timeout=5, spi_only=True):
    raise RuntimeError("internal panda did not enter DFU")
  with PandaDFU(None, spi_only=True) as dfu:
    if dfu.get_mcu_type() != McuType.H7:
      raise RuntimeError("Unexpected internal Panda MCU")
    dfu.program_bootstub(boot)
    dfu.reset()

  if not Panda.wait_for_panda(None, timeout=5, spi_only=True):
    raise RuntimeError("internal panda did not boot into bootstub")
  _, handle, serial, bootstub = Panda.spi_connect(None)
  if handle is None:
    raise RuntimeError("Lost SPI Panda after recovery")
  with contextlib.closing(handle):
    if not bootstub:
      raise RuntimeError("Expected the internal Panda bootstub")
    check_identity(handle, serial, True)
    # Use the claimed SPI handle, without the library's transport fallback or
    # an unbounded reconnect. The supervisor verifies the application below.
    Panda.flash_static(handle, app, McuType.H7)
  if not Panda.wait_for_panda(None, timeout=5, spi_only=True) or not panda_ready():
    raise RuntimeError("Internal Panda failed application verification")
  cloudlog.warning("Internal Panda firmware verified")

def main() -> None:
  def signal_handler(signum, frame):
    nonlocal do_exit
    do_exit = True
    if process is not None:
      process.send_signal(signal.SIGINT)

  process = None
  do_exit = False
  signal.signal(signal.SIGINT, signal_handler)
  signal.signal(signal.SIGTERM, signal_handler)

  firmware = Path(FW_PATH, McuType.H7.config.app_fn).resolve()
  env = dict(os.environ, MANAGER_DAEMON="pandad")
  serial = os.environ.get("PANDA_SERIAL")
  usb = None
  if PC:
    if Path(BASEDIR, ".zhpilot-target").is_file():
      _, app = verify_firmware()
      usb = UsbUpdater(serial)
      override = os.environ.get("PANDA_FW_PATH")
      if override:
        custom = Path(override).resolve()
        data = custom.read_bytes()
        firmware = custom
        validate_app(data, Path(FW_PATH, "version").read_bytes())
        if data != app:
          # A separate toolchain's application is only a comparison target.
          usb = None
          cloudlog.warning("Custom PANDA_FW_PATH: verification only")
    env["PANDA_FW_PATH"] = str(firmware)

  previous_error = None
  pending = None
  update_notice(None)
  flash_attempted = False
  while not do_exit:
    try:
      command = ["./pandad"]
      if PC:
        if usb:
          verify_firmware()
        serial = usb_panda_ready(serial, firmware, usb)
        if usb:
          usb = UsbUpdater(serial)
        command.append(serial)
      else:
        verify_firmware()
        if not panda_ready():
          if flash_attempted:
            raise RuntimeError("Internal Panda unavailable after recovery, refusing another erase")
          with firmware_change():
            HARDWARE.reset_internal_panda()
            time.sleep(0.5)
            if not panda_ready():
              flash_attempted = True
              flash_panda()
        flash_attempted = False

      if do_exit:
        break
      if pending:
        update_notice(None)
        pending = None
        cloudlog.warning("Panda firmware verified. Starting pandad.")
      previous_error = None
      process = subprocess.Popen(command, cwd=os.path.join(BASEDIR, "openpilot/selfdrive/pandad"), env=env)
      if do_exit:
        process.send_signal(signal.SIGINT)
      process.wait()
      process = None
    except Exception as exc:
      signals = exc.signals if isinstance(exc, PandaUpdatePending) else None
      if signals != pending:
        update_notice(signals)
        pending = signals
      if str(exc) != previous_error:
        cloudlog.warning(f"pandad: {exc}")
        previous_error = str(exc)
    if not do_exit:
      time.sleep(1.0)
  if pending:
    update_notice(None)


if __name__ == "__main__":
  main()
