"""Validated, file-backed parameters written by the optional phone app."""
from __future__ import annotations

import json
import hashlib
import math
import os
import time
from pathlib import Path

from openpilot.common.params import Params


CONTROL_PARAM_FILE = Path("/data/params/zhpilot_app/control.json")
CONTROL_DEFAULTS = {
  'followStopCalibrationEnabled': True,
  'followStopRequestedMeters': 7.0,
  'followDistanceOffsetMeters': 2.0,
  'cruiseClearRoadAssist': True,
  'cruiseUseMapSpeed': True,
  'blinkerIntentMode': 0,
  'objectDetectionEnabled': False,
  'objectLeadReferenceBoxes': True,
  'stopLineRedLightOnly': False,

  "accelResponse": 1.0,
  "brakeResponse": 1.0,
  "turnEntryLatAccel": 1.3,
  "turnEntryDecel": 1.0,
  "turnMaxLatAccel": 2.0,
  "lateralMaxAccel": 3.0,
  "lateralMaxJerk": 5.0,
  "followStopDistanceMeters": 5.0,
  "laneCenterAssist": True,
  "laneCenterOffsetMeters": 0.0,
  "modelStopAssist": False,
  "gasResponse": 1.0,
  "launchAccelSlew": 1.0,
  "followDistanceEnabled": True,
  "followStandardMeters": 40.0,
  "followRelaxedMeters": 30.0,
  "followAggressiveMeters": 15.0,
  "turnResponseDelay": .5,
  "turnPreviewSeconds": 4.0,
}
CONTROL_LIMITS = {
  'followStopCalibrationEnabled': (0, 1),
  'followStopRequestedMeters': (1.0, 10.0),
  'followDistanceOffsetMeters': (-5.0, 5.0),
  'cruiseClearRoadAssist': (0, 1),
  'cruiseUseMapSpeed': (0, 1),
  'blinkerIntentMode': (0, 2),
  'objectDetectionEnabled': (0, 1),
  'objectLeadReferenceBoxes': (0, 1),
  'stopLineRedLightOnly': (0, 1),

  "accelResponse": (0.5, 2.0),
  "brakeResponse": (1.0, 1.5),
  "turnEntryLatAccel": (0.5, 2.0),
  "turnEntryDecel": (0.2, 2.0),
  "turnMaxLatAccel": (0.5, 2.0),
  "lateralMaxAccel": (1.5, 3.0),
  "lateralMaxJerk": (1.0, 5.0),
  "followStopDistanceMeters": (4.5, 12.0),
  "laneCenterAssist": (0, 1),
  "laneCenterOffsetMeters": (-.2, .2),
  "modelStopAssist": (0, 1),
  "gasResponse": (0.5, 2.0),
  "launchAccelSlew": (0.5, 5.0),
  "followDistanceEnabled": (0, 1),
  "followStandardMeters": (5.0, 80.0),
  "followRelaxedMeters": (5.0, 80.0),
  "followAggressiveMeters": (5.0, 80.0),
  "turnResponseDelay": (.2, 1.5),
  "turnPreviewSeconds": (2.0, 6.0),
}

CONTROL_KEYS = {
  "accelResponse": "ZhPilotAccelResponseScale",
  "brakeResponse": "ZhPilotBrakeResponseScale",
  "turnEntryLatAccel": "ZhPilotTurnEntryLatAccel",
  "turnEntryDecel": "ZhPilotTurnEntryDecel",
  "turnMaxLatAccel": "ZhPilotTurnMaxLatAccel",
}

_cached_values = dict(CONTROL_DEFAULTS)
_next_read = 0.0
_reported = {}


def revision(values):
  return hashlib.sha256(json.dumps(values, sort_keys=True, separators=(',',':')).encode()).hexdigest()


def _result(component):
  values = dict(_cached_values)
  if component:
    digest = revision(values)
    if _reported.get(component) != digest:
      try:
        directory=CONTROL_PARAM_FILE.parent/'applied'
        directory.mkdir(parents=True,exist_ok=True)
        target=directory/(component+'.json'); temporary=directory/(component+'.tmp')
        temporary.write_text(json.dumps(dict(pid=os.getpid(),revision=digest,values=values,
                                             observedMono=time.monotonic())),encoding='utf-8')
        os.replace(temporary,target)
        _reported[component]=digest
      except OSError:
        pass  # Diagnostics must never interrupt control.
  return values


def control_path(params):
  return Path(params.get_param_path()).parent / "zhpilot_app" / "control.json"


def _file_values(path):
  try:
    raw = json.loads(path.read_text(encoding="utf-8"))
  except (OSError, ValueError):
    return {}
  return raw if isinstance(raw, dict) else {}


def _validated_values(raw):
  values = {}
  for key, (lower, upper) in CONTROL_LIMITS.items():
    value = raw.get(key)
    if isinstance(CONTROL_DEFAULTS[key], bool):
      if type(value) is bool:
        values[key] = value
    elif value is not None and not isinstance(value, bool):
      try:
        number = float(value)
      except (ValueError, TypeError, OverflowError):
        continue
      if math.isfinite(number) and (not isinstance(CONTROL_DEFAULTS[key], int) or number.is_integer()):
        values[key] = min(max(number, lower), upper)
  return values


def normalize_control_values(raw):
  values = CONTROL_DEFAULTS | _validated_values(raw)
  if "followStopRequestedMeters" not in raw and "followStopDistanceMeters" in raw:
    requested = values["followStopDistanceMeters"] + values["followDistanceOffsetMeters"]
    lower, upper = CONTROL_LIMITS["followStopRequestedMeters"]
    if lower <= requested <= upper:
      values["followStopRequestedMeters"] = requested
    else:
      values["followStopCalibrationEnabled"] = False
  return values


def read_control_values(params):
  values = _file_values(control_path(params))
  for name, key in CONTROL_KEYS.items():
    value = params.get(key)
    if value is not None:
      values[name] = value
  return normalize_control_values(values)


def migrate_legacy_control_params(params, path=None):
  values = _validated_values(_file_values(control_path(params) if path is None else path))
  for name, key in CONTROL_KEYS.items():
    if name in values and params.get(key) is None:
      params.put(key, float(values[name]), block=True)


def get_control_params(component=None) -> dict:
  global _cached_values, _next_read
  now = time.monotonic()
  if now >= _next_read:
    _cached_values = read_control_values(Params())
    _next_read = now + 1.0
  return _result(component)


def applied_status():
  desired=get_control_params()
  digest=revision(desired)
  result={}
  for component in ('controlsd','plannerd','vision'):
    try:
      data=json.loads((CONTROL_PARAM_FILE.parent/'applied'/(component+'.json')).read_text())
      pid=int(data['pid'])
      if pid != os.getpid():
        if os.name != 'posix':
          raise OSError('runtime confirmation requires the C3X process table')
        os.kill(pid,0)
        expected='plannerd' if component=='vision' else component
        if expected not in Path(f'/proc/{pid}/cmdline').read_text(errors='replace'):
          raise OSError('stale runtime confirmation')
      result[component]=dict(confirmed=data['revision']==digest,values=data['values'],pid=data['pid'])
    except (OSError,ValueError,KeyError,TypeError):
      result[component]=dict(confirmed=False)
  return dict(revision=digest,components=result,
              note='确认表示进程已读取运行参数；功能开关、接管条件和安全限幅仍决定是否执行。')
