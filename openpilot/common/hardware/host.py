"""Declared inputs of the Linux tablet and Mac launchers, fixed at process startup."""
import os

from openpilot.common.hardware import PC


def host_inputs(pc: bool, env: dict[str, str]) -> tuple[bool, bool, bool]:
  # Never infer a missing device from a timeout. A configured camera or
  # external sensor that disappears must still trigger its normal checks.
  if not pc or env.get("ZHPILOT_TARGET") not in ("macos", "pad5"):
    return False, False, False
  return not env.get("DRIVER_CAM", "").strip(), env.get("ZHPILOT_IMU", "0") == "0", env.get("ZHPILOT_GPS", "0") == "0"


WHEEL_ONLY, NO_IMU, NO_GPS = host_inputs(PC, dict(os.environ))
HOST_WEBCAM = PC and os.getenv("ZHPILOT_TARGET") in ("macos", "pad5") and bool(os.getenv("USE_WEBCAM"))
