"""Validated, file-backed parameters written by the optional phone app."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path


CONTROL_PARAM_FILE = Path("/data/params/zhpilot_app/control.json")
CONTROL_DEFAULTS = {
  "accelResponse": 1.0,
  "brakeResponse": 1.0,
  "turnEntryLatAccel": 1.3,
  "turnEntryDecel": 1.0,
  "turnMaxLatAccel": 2.0,
}
CONTROL_LIMITS = {
  "accelResponse": (1.0, 1.25),
  "brakeResponse": (1.0, 1.15),
  "turnEntryLatAccel": (0.8, 1.6),
  "turnEntryDecel": (0.4, 1.3),
  "turnMaxLatAccel": (1.4, 2.0),
}

_cached_values = dict(CONTROL_DEFAULTS)
_cached_signature: tuple[int, int] | None = None
_next_read = 0.0


def get_control_params() -> dict[str, float]:
  """Read settings at most once per second and clamp them to firmware limits."""
  global _cached_values, _cached_signature, _next_read
  now = time.monotonic()
  if now < _next_read:
    return dict(_cached_values)
  _next_read = now + 1.0

  try:
    stat = CONTROL_PARAM_FILE.stat()
    signature = (stat.st_mtime_ns, stat.st_size)
    if signature == _cached_signature:
      return dict(_cached_values)
    raw = json.loads(CONTROL_PARAM_FILE.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
      raise ValueError("control parameter file must be an object")
    values = dict(CONTROL_DEFAULTS)
    for key, (lower, upper) in CONTROL_LIMITS.items():
      value = raw.get(key, values[key])
      if isinstance(value, bool):
        continue
      number = float(value)
      if math.isfinite(number):
        values[key] = min(max(number, lower), upper)
    _cached_values = values
    _cached_signature = signature
  except (OSError, ValueError, TypeError, json.JSONDecodeError):
    _cached_values = dict(CONTROL_DEFAULTS)
    _cached_signature = None
  return dict(_cached_values)
