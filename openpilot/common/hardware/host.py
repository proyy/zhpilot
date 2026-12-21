"""Declared inputs of the Linux tablet and Mac launchers, fixed at process startup."""
import os
from pathlib import Path

from openpilot.common.hardware import PC


def host_inputs(pc: bool, env: dict[str, str]) -> tuple[bool, bool, bool]:
  # Never infer a missing device from a timeout. A configured camera or
  # external sensor that disappears must still trigger its normal checks.
  # On comma hardware the cabin camera is fixed, so a no-DM install must be
  # declared explicitly (ZHPILOT_NO_DM=1). On the Mac/tablet launchers an
  # empty DRIVER_CAM already declares it.
  no_dm = env.get("ZHPILOT_NO_DM", "") == "1"
  if not pc:
    return no_dm, False, False
  if env.get("ZHPILOT_TARGET") not in ("macos", "pad5"):
    return False, False, False
  return no_dm or not env.get("DRIVER_CAM", "").strip(), env.get("ZHPILOT_IMU", "0") == "0", env.get("ZHPILOT_GPS", "0") == "0"


WHEEL_ONLY, NO_IMU, NO_GPS = host_inputs(PC, dict(os.environ))
HOST_WEBCAM = PC and os.getenv("ZHPILOT_TARGET") in ("macos", "pad5") and bool(os.getenv("USE_WEBCAM"))


def set_pad_affinity(cores: set[int]) -> bool:
  """Keep the Pad 5 camera workers and inference on separate big cores."""
  if not HOST_WEBCAM or os.getenv("ZHPILOT_TARGET") != "pad5" or os.getenv("ZHPILOT_PERFORMANCE", "1") != "1":
    return False
  try:
    if Path("/proc/device-tree/model").read_bytes().rstrip(b"\0") != b"Xiaomi Pad 5":
      return False
    if available := cores & os.sched_getaffinity(0):
      os.sched_setaffinity(0, available)
      return True
  except OSError:
    pass
  return False
