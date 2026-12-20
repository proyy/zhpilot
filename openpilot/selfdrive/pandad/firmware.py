"""Check the local H7 artifacts before entering DFU. The bootloader verifies the signature."""
import hashlib
import json
from pathlib import Path
import zlib

from panda import FW_PATH, McuType
from openpilot.common.basedir import BASEDIR

H7 = McuType.H7.config
MANIFEST = "zhpilot-h7.json"


def validate_app(app: bytes, version: bytes) -> None:
  # SETLEN format from panda/board/crypto/sign.py. Check the image before
  # erasing anything, even if the board cannot currently answer on SPI.
  size = int.from_bytes(app[:4], "little")
  if not (20 < size == len(app) - 128 and len(app) < sum(H7.sector_sizes[1:]) and app[size-8:size-4] == b"VERS"):
    raise ValueError("Invalid H7 application length or trailer")
  if int.from_bytes(app[size-4:size], "little") < 2:
    raise ValueError("Unsupported H7 image format")
  if zlib.crc32(app[:size-12]) != int.from_bytes(app[size-12:size-8], "little"):
    raise ValueError("Corrupt H7 application")
  if version + b"\0" not in app[:size-12]:
    raise ValueError("H7 application build does not match openpilot")


def verify_firmware(root=Path(BASEDIR), directory=Path(FW_PATH), *, record=False, expected_commit=None) -> tuple[bytes, bytes]:
  commit = json.loads((root / "build.json").read_text())["openpilot"]["git_commit"]
  if expected_commit and commit != expected_commit:
    raise ValueError("The staged build is for a different commit. Run --build-only before --run-only.")
  version = (directory / "version").read_bytes()
  if len(commit) != 40 or version not in (f"DEV-{commit[:8]}-DEBUG".encode(), f"DEV-{commit[:8]}-RELEASE".encode()):
    raise ValueError("Panda version does not match build.json")

  boot = (directory / H7.bootstub_fn).read_bytes()
  app = (directory / H7.app_fn).read_bytes()
  if not (8 < len(boot) <= H7.sector_sizes[0] and version + b"\0" in boot):
    raise ValueError("Invalid H7 bootstub or mismatched build")
  validate_app(app, version)
  expected = {"commit": commit, "boot": hashlib.sha256(boot).hexdigest(), "app": hashlib.sha256(app).hexdigest()}
  manifest = directory / MANIFEST
  if record:
    manifest.write_text(json.dumps(expected))
  elif json.loads(manifest.read_text()) != expected:
    raise ValueError("H7 artifacts changed after compilation")
  return boot, app


if __name__ == "__main__":
  verify_firmware(record=True)
