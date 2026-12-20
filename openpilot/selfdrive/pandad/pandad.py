#!/usr/bin/env python3
# Internal SPI recovery on comma hardware; read-only discovery and verification on USB hosts.
import os
import signal
import struct
import subprocess
import time
from pathlib import Path

from panda import FW_PATH, McuType, Panda, PandaDFU
from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
from openpilot.common.hardware import HARDWARE, PC
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.pandad.firmware import validate_app, verify_firmware


def usb_panda_ready(requested: str | None, firmware: Path) -> str:
  """Verify the exact board without issuing any writes, resets or flash commands."""
  serials = Panda.usb_list()
  matches = [s for s in serials if not requested or s.lower() == requested.lower()]
  if not matches:
    raise RuntimeError("waiting for USB Panda, check cable and USB permissions")
  if len(matches) != 1:
    raise RuntimeError("multiple USB Pandas found, specify PANDA_SERIAL")
  serial = matches[0]

  # Panda() resets CAN and changes heartbeat settings during construction.
  # Claim the raw USB interface instead. Never fall back to an SPI device.
  context, handle, _, bootstub = Panda.usb_connect(serial)
  if handle is None:
    raise RuntimeError("unable to claim USB Panda interface")
  try:
    if bootstub:
      raise RuntimeError("USB Panda is in bootstub, manual firmware update required")
    if handle.controlRead(Panda.REQUEST_IN, 0xc1, 0, 0, 1) != Panda.HW_TYPE_RED_PANDA:
      raise RuntimeError("expected an external H7 Red Panda")
    versions = handle.controlRead(Panda.REQUEST_IN, 0xdd, 0, 0, 8)
    if versions != struct.pack("<II", Panda.HEALTH_PACKET_VERSION, Panda.CAN_PACKET_VERSION):
      raise RuntimeError("USB Panda health/CAN packet version mismatch")
    signature = b"".join(handle.controlRead(Panda.REQUEST_IN, part, 0, 0, 64) for part in (0xd3, 0xd4))
    if len(signature) != 128 or signature != Panda.get_signature_from_firmware(firmware):
      raise RuntimeError(f"USB Panda firmware mismatch, expected {firmware}")
    return serial
  finally:
    handle.close()
    context.close()


def panda_ready() -> bool:
  """Is the panda up and running the firmware we ship?"""
  try:
    # a healthy panda answers on SPI within ~200ms of reset
    if not Panda.wait_for_panda(None, timeout=1, spi_only=True):
      cloudlog.warning("no panda found")
      return False
    with Panda(cli=False, spi_only=True) as p:
      if p.bootstub:
        cloudlog.warning(f"panda stuck in bootstub, version {p.get_version()}")
        return False
      if not p.up_to_date():
        cloudlog.warning(f"panda firmware out of date, version {p.get_version()}")
        return False
      return True
  except Exception:
    # e.g. SPI protocol mismatch with old firmware
    cloudlog.exception("pandad.panda_check_failed")
    return False


def flash_panda() -> None:
  """Reflash bootstub + app from the ST bootloader. Works from any state the panda can be in."""
  if PC:
    raise RuntimeError("automatic flashing is only supported for internal SPI hardware")
  boot, app = verify_firmware()
  cloudlog.warning("flashing panda")
  HARDWARE.recover_internal_panda()
  if not Panda.wait_for_dfu(None, timeout=5, spi_only=True):
    raise RuntimeError("internal panda did not enter DFU")
  with PandaDFU(None, spi_only=True) as dfu:
    dfu.program_bootstub(boot)
    dfu.reset()

  if not Panda.wait_for_panda(None, timeout=5, spi_only=True):
    raise RuntimeError("internal panda did not boot into bootstub")
  with Panda(cli=False, spi_only=True) as p:
    p.flash(code=app)
  cloudlog.warning("done flashing panda")


def main() -> None:
  # signal pandad to close the relay and exit
  def signal_handler(signum, frame):
    cloudlog.info(f"Caught signal {signum}, exiting")
    nonlocal do_exit
    do_exit = True
    if process is not None:
      process.send_signal(signal.SIGINT)

  process = None
  do_exit = False
  signal.signal(signal.SIGINT, signal_handler)
  signal.signal(signal.SIGTERM, signal_handler)

  serial = os.environ.get("PANDA_SERIAL")
  firmware = Path(os.environ.get("PANDA_FW_PATH") or Path(FW_PATH) / McuType.H7.config.app_fn).resolve()
  env = dict(os.environ, MANAGER_DAEMON="pandad")
  if PC:
    env["PANDA_FW_PATH"] = str(firmware)
    if Path(BASEDIR, ".zhpilot-target").is_file():
      verify_firmware()
      if os.environ.get("PANDA_FW_PATH"):
        validate_app(firmware.read_bytes(), Path(FW_PATH, "version").read_bytes())
  else:
    try:
      for s in Panda.spi_list():
        with Panda(s, spi_only=True) as p:
          health = p.health()
          if p.is_internal() and health["heartbeat_lost"]:
            Params().put_bool("PandaHeartbeatLost", True, block=True)
            cloudlog.event("heartbeat lost", deviceState=health)
    except Exception:
      cloudlog.exception("pandad.uncaught_exception")

  previous_error = None
  flash_attempted = False
  while not do_exit:
    try:
      command = ["./pandad"]
      if PC:
        # Pin the first verified serial across unplug/replug. Do not switch vehicles.
        serial = usb_panda_ready(serial, firmware)
        command.append(serial)
      else:
        verify_firmware()
        HARDWARE.reset_internal_panda()
        if not panda_ready():
          if flash_attempted:
            raise RuntimeError("internal Panda still unavailable, refusing repeated DFU erase")
          flash_attempted = True
          flash_panda()
          if not panda_ready():
            raise RuntimeError("internal panda not ready after flashing")
        flash_attempted = False

      if do_exit:
        break
      previous_error = None
      process = subprocess.Popen(command, cwd=os.path.join(BASEDIR, "openpilot/selfdrive/pandad"), env=env)
      if do_exit:
        process.send_signal(signal.SIGINT)
      process.wait()
      process = None
    except Exception as exc:
      if not PC:
        cloudlog.exception("pandad.uncaught_exception")
      elif str(exc) != previous_error:
        cloudlog.warning(f"pandad: {exc}")
        previous_error = str(exc)
    if not do_exit:
      time.sleep(1.0)


if __name__ == "__main__":
  main()
