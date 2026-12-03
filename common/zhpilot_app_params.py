"""GWM longitudinal calibration shared by the planner and the phone app."""
import json
import math
import time
from functools import lru_cache
from pathlib import Path

from openpilot.common.params import Params


CONTROL_KEYS = {
  "accelResponse": "ZhPilotAccelResponseScale",
  "brakeResponse": "ZhPilotBrakeResponseScale",
  "turnEntryLatAccel": "ZhPilotTurnEntryLatAccel",
  "turnEntryDecel": "ZhPilotTurnEntryDecel",
  "turnMaxLatAccel": "ZhPilotTurnMaxLatAccel",
}
LEGACY_CONTROL_FILE = Path("/data/params/zhpilot_app/control.json")


@lru_cache(maxsize=1)
def _read_control_params(second: int) -> dict[str, float]:
  params = Params()
  return {name: params.get(key, return_default=True) for name, key in CONTROL_KEYS.items()}


def get_control_params() -> dict[str, float]:
  return _read_control_params(int(time.monotonic())).copy()


def migrate_legacy_control_params(params: Params, path: Path = LEGACY_CONTROL_FILE) -> None:
  """Import valid v3.2.8 settings before manager fills unset Params with defaults."""
  try:
    settings = json.loads(path.read_text(encoding="utf-8"))
  except (OSError, ValueError):
    return
  if not isinstance(settings, dict):
    return

  for name, key in CONTROL_KEYS.items():
    value = settings.get(name)
    if value is None or isinstance(value, bool) or params.get(key) is not None:
      continue
    try:
      number = float(value)
    except (TypeError, ValueError, OverflowError):
      continue
    if math.isfinite(number):
      lower, upper = params.get_float_bounds(key)
      params.put(key, min(max(number, lower), upper), block=True)
