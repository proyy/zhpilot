"""Validated, file-backed parameters written by the optional phone app."""
from __future__ import annotations

import json
import hashlib
import math
import os
import time
from pathlib import Path


CONTROL_PARAM_FILE = Path("/data/params/zhpilot_app/control.json")
CONTROL_DEFAULTS = {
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
}
CONTROL_LIMITS = {
  "accelResponse": (1.0, 1.25),
  "brakeResponse": (1.0, 1.15),
  "turnEntryLatAccel": (0.8, 1.6),
  "turnEntryDecel": (0.4, 1.3),
  "turnMaxLatAccel": (1.4, 2.0),
  "lateralMaxAccel": (1.5, 3.0),
  "lateralMaxJerk": (1.0, 5.0),
  "followStopDistanceMeters": (4.5, 8.0),
  "laneCenterAssist": (0, 1),
  "laneCenterOffsetMeters": (-.2, .2),
  "modelStopAssist": (0, 1),
}

_cached_values = dict(CONTROL_DEFAULTS)
_cached_signature: tuple[int, int] | None = None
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


def get_control_params(component=None) -> dict:
  """Read settings at most once per second and clamp them to firmware limits."""
  global _cached_values, _cached_signature, _next_read
  now = time.monotonic()
  if now < _next_read:
    return _result(component)
  _next_read = now + 1.0

  try:
    stat = CONTROL_PARAM_FILE.stat()
    signature = (stat.st_mtime_ns, stat.st_size)
    if signature == _cached_signature:
      return _result(component)
    raw = json.loads(CONTROL_PARAM_FILE.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
      raise ValueError("control parameter file must be an object")
    values = dict(CONTROL_DEFAULTS)
    for key, (lower, upper) in CONTROL_LIMITS.items():
      value = raw.get(key, values[key])
      if isinstance(CONTROL_DEFAULTS[key], bool):
        if type(value) is bool:
          values[key] = value
        continue
      if isinstance(value, bool):
        continue
      try:
        number = float(value)
      except (ValueError, TypeError, OverflowError):
        continue
      if math.isfinite(number):
        values[key] = min(max(number, lower), upper)
    _cached_values = values
    _cached_signature = signature
  except (OSError, ValueError, TypeError, json.JSONDecodeError):
    _cached_values = dict(CONTROL_DEFAULTS)
    _cached_signature = None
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
