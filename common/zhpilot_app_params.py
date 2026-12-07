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
  'distanceConventionVersion': 3,
  'laneCenterReentrySeconds': 1.0,
  'rampEntrySpeedKph': 60.0,
  'rampCruiseSpeedKph': 60.0,
  'rampMergeSpeedKph': 80.0,
  'rampComfortDecel': 1.0,
  'rampPreviewSeconds': 6.0,
  'uphillCompensationGain': 0.0,
  'uphillMaxLoadAccel': .6,
  'uphillCompensationSlew': .2,
  'cruiseClearRoadAssist': True,
  'cruiseUseMapSpeed': True,
  'blinkerIntentMode': 3,
  '_blinkerIntentPatternMigrationVersion': 1,
  'greenLightResponseSeconds': 1.0,
  'objectDetectionEnabled': False,
  'objectLeadReferenceBoxes': True,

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
  "launchAccelSlew": 2.0,
  "followDistanceEnabled": True,
  "followStandardMeters": 40.0,
  "followRelaxedMeters": 30.0,
  "followAggressiveMeters": 15.0,
  "turnResponseDelay": .5,
  "turnPreviewSeconds": 4.0,
}
CONTROL_LIMITS = {
  'laneCenterReentrySeconds': (.3, 2.0),
  'rampEntrySpeedKph': (30., 60.),
  'rampCruiseSpeedKph': (30., 60.),
  'rampMergeSpeedKph': (40., 80.),
  'rampComfortDecel': (.5, 1.5),
  'rampPreviewSeconds': (3., 10.),
  'uphillCompensationGain': (0., 1.),
  'uphillMaxLoadAccel': (0., 1.),
  'uphillCompensationSlew': (.1, .5),
  'cruiseClearRoadAssist': (0, 1),
  'cruiseUseMapSpeed': (0, 1),
  'blinkerIntentMode': (0, 3),
  'objectDetectionEnabled': (0, 1),
  'objectLeadReferenceBoxes': (0, 1),

  "accelResponse": (1.0, 10.0),
  "greenLightResponseSeconds": (1.0, 3.0),
  "brakeResponse": (1.0, 1.5),
  "turnEntryLatAccel": (0.5, 2.0),
  "turnEntryDecel": (0.2, 2.0),
  "turnMaxLatAccel": (0.5, 2.0),
  "lateralMaxAccel": (1.5, 3.0),
  "lateralMaxJerk": (1.0, 5.0),
  "followStopDistanceMeters": (1.0, 20.0),
  "laneCenterAssist": (0, 1),
  "laneCenterOffsetMeters": (-.2, .2),
  "modelStopAssist": (0, 1),
  "gasResponse": (0.5, 2.5),
  "launchAccelSlew": (0.5, 5.0),
  "followDistanceEnabled": (0, 1),
  "followStandardMeters": (5.0, 80.0),
  "followRelaxedMeters": (5.0, 80.0),
  "followAggressiveMeters": (5.0, 80.0),
  "turnResponseDelay": (.2, 1.5),
  "turnPreviewSeconds": (2.0, 6.0),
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


def normalize_control_values(raw):
  if not isinstance(raw, dict):
    raw = {}
  raw = dict(raw)
  try:
    migration_version = int(raw.get('_blinkerIntentPatternMigrationVersion', 0))
  except (ValueError, TypeError, OverflowError):
    migration_version = 0
  if migration_version < 1:
    raw['blinkerIntentMode'] = 3
    raw['_blinkerIntentPatternMigrationVersion'] = 1
  # Candidate9 uses the displayed sensor distance directly. Preserve the old
  # model reference on first read, so removing the bumper offset does not
  # silently reduce the previous physical stopping target by two metres.
  if raw.get('distanceConventionVersion') != 3 and any(k in raw for k in
      ('followStopDistanceMeters', 'followStopRequestedMeters')):
    def number(key, default):
      try:
        value = float(raw.get(key, default))
        return value if math.isfinite(value) and not isinstance(raw.get(key), bool) else default
      except (ValueError, TypeError, OverflowError):
        return default
    if raw.get('distanceConventionVersion') == 2:
      legacy_raw = min(10., max(1., number('followStopDistanceMeters', 3.))) + 2.
    else:
      legacy_raw = number('followStopDistanceMeters', 5.)
      if raw.get('followStopCalibrationEnabled', True) is not False and 'followStopRequestedMeters' in raw:
        legacy_raw = min(10., max(1., number('followStopRequestedMeters', 7.))) - min(5., max(-5., number('followDistanceOffsetMeters', 2.)))
    raw['followStopDistanceMeters'] = min(12., max(3., legacy_raw))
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
      if isinstance(CONTROL_DEFAULTS[key], int) and not number.is_integer():
        continue
      values[key] = min(max(number, lower), upper)
  values['_blinkerIntentPatternMigrationVersion'] = 1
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
    # Read at most once per second even if size/mtime are unchanged. Same-size
    # edits with coarse timestamps must not leave an old configuration active.
    raw = json.loads(CONTROL_PARAM_FILE.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
      raise ValueError("control parameter file must be an object")
    values = normalize_control_values(raw)
    _cached_values = values
    _cached_signature = signature
  except (OSError, ValueError, TypeError, json.JSONDecodeError):
    _cached_values = dict(CONTROL_DEFAULTS)
    _cached_signature = None
  return _result(component)


_maneuver_last_write = -1.
_longitudinal_last_write = -1.


def report_maneuver_runtime(state):
  """Bounded model-process diagnostics; failures never interrupt planning."""
  global _maneuver_last_write
  now = time.monotonic()
  if 0. <= now - _maneuver_last_write < 1.:
    return
  _maneuver_last_write = now
  try:
    directory = CONTROL_PARAM_FILE.parent / 'applied'
    directory.mkdir(parents=True, exist_ok=True)
    data = dict(state, pid=os.getpid(), observedMono=now, version=1)
    temporary = directory / ('maneuver.' + str(os.getpid()) + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    os.replace(temporary, directory / 'maneuver.json')
  except (OSError, ValueError, TypeError):
    pass


def report_longitudinal_runtime(state):
  global _longitudinal_last_write
  now = time.monotonic()
  if 0. <= now - _longitudinal_last_write < 5.:
    return
  _longitudinal_last_write = now
  try:
    directory = CONTROL_PARAM_FILE.parent / 'applied'
    directory.mkdir(parents=True, exist_ok=True)
    data = dict(state, pid=os.getpid(), observedMono=now, version=1)
    temporary = directory / ('longitudinal.' + str(os.getpid()) + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    os.replace(temporary, directory / 'longitudinal.json')
  except (OSError, ValueError, TypeError):
    pass


def longitudinal_runtime_status():
  try:
    data = json.loads((CONTROL_PARAM_FILE.parent / 'applied/longitudinal.json').read_text(encoding='utf-8'))
    pid = int(data['pid'])
    if data['version'] != 1 or not 0. <= time.monotonic() - float(data['observedMono']) <= 12.:
      raise ValueError('stale longitudinal planner report')
    if 'plannerd' not in Path(f'/proc/{pid}/cmdline').read_text(errors='replace'):
      raise ValueError('report process is not plannerd')
    return dict(data, confirmed=True)
  except (OSError, ValueError, TypeError, KeyError):
    return dict(confirmed=False)


def maneuver_runtime_status():
  try:
    data = json.loads((CONTROL_PARAM_FILE.parent / 'applied/maneuver.json').read_text(encoding='utf-8'))
    pid = int(data['pid'])
    if data['version'] != 1 or not 0 <= time.monotonic() - float(data['observedMono']) <= 4.:
      raise ValueError('stale model maneuver report')
    if 'modeld' not in Path(f'/proc/{pid}/cmdline').read_text(errors='replace'):
      raise ValueError('report process is not modeld')
    return dict(data, confirmed=True)
  except (OSError, ValueError, TypeError, KeyError):
    return dict(confirmed=False)


def applied_status():
  desired=get_control_params()
  digest=revision(desired)
  result={}
  for component in ('controlsd','plannerd','vision','modeld'):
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
