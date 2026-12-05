#!/usr/bin/env python3
"""Narrow SSH control API used by the optional Android companion app."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/data/zhpilot")
os.environ.setdefault("OPENPILOT_PREFIX", "zhpilot")
sys.path.insert(0, str(ROOT))

from openpilot.common.params import Params  # noqa: E402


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
try:
  from openpilot.common.zhpilot_app_params import CONTROL_DEFAULTS, CONTROL_LIMITS
except ImportError:
  pass  # Older firmware retains its original five-parameter API.
LOG_ROOT = Path(os.environ.get("LOG_ROOT", "/data/media/0/realdata_zhpilot"))
LOG_EXTENSIONS = {".zst", ".hevc", ".ts", ".json", ".txt", ".log"}
GIT_REMOTE_RE = re.compile(r"(?:git@[A-Za-z0-9.-]+:[A-Za-z0-9_./-]+|ssh://git@[A-Za-z0-9.-]+/[A-Za-z0-9_./-]+)(?:\.git)?\Z")


def emit(**values):
  print(json.dumps(values, ensure_ascii=False))


def ensure_park_confirmed(request):
  if request.get("parkConfirmed") is not True:
    raise ValueError("请先确认车辆已停稳并挂入 P 档")


def control_file(params):
  return Path(params.get_param_path()).parent / "zhpilot_app" / "control.json"


def read_control_values(params):
  if read_firmware_control_values is not None:
    return read_firmware_control_values(params)
  values = dict(CONTROL_DEFAULTS)
  try:
    raw = json.loads(control_file(params).read_text(encoding="utf-8"))
    if isinstance(raw, dict):
      for key, bounds in CONTROL_LIMITS.items():
        value = raw.get(key, values[key])
        if isinstance(CONTROL_DEFAULTS[key], bool):
          if type(value) is bool:
            values[key] = value
          continue
        if isinstance(value, bool):
          continue
        try:
          number = float(value)
        except (ValueError,TypeError,OverflowError):
          continue
        if math.isfinite(number):
          values[key] = min(max(number, bounds[0]), bounds[1])
  except (OSError, ValueError, TypeError, json.JSONDecodeError):
    pass
  return values


def write_control_values(params, values):
  path = control_file(params)
  path.parent.mkdir(mode=0o775, parents=True, exist_ok=True)
  temp = path.with_suffix(".json.tmp")
  with temp.open("w", encoding="utf-8") as stream:
    json.dump(values, stream, ensure_ascii=False, sort_keys=True)
    stream.write("\n")
    stream.flush()
    os.fsync(stream.fileno())
  os.chmod(temp, 0o664)
  os.replace(temp, path)
  if os.name == 'posix':
    directory_fd = os.open(path.parent, os.O_RDONLY)
    try:
      os.fsync(directory_fd)
    finally:
      os.close(directory_fd)


# A running device may use a newer companion script against an older checkout.
try:
  from openpilot.common.zhpilot_app_params import read_control_values as read_firmware_control_values
  from openpilot.common.zhpilot_tuning import write_control_values as write_firmware_control_values
except ImportError:
  read_firmware_control_values = write_firmware_control_values = None


def list_logs():
  if not LOG_ROOT.is_dir():
    return []
  root = LOG_ROOT.resolve()
  segments = []
  for segment in root.iterdir():
    if not segment.is_dir():
      continue
    try:
      resolved = segment.resolve(strict=True)
      if root not in resolved.parents:
        continue
      active = (resolved / "rlog.lock").exists()
      files = []
      total = 0
      for item in resolved.iterdir():
        if not item.is_file() or item.suffix not in LOG_EXTENSIONS or item.name.endswith(".lock"):
          continue
        stat = item.stat()
        files.append({"name": item.name, "sizeBytes": stat.st_size})
        total += stat.st_size
      if files:
        files.sort(key=lambda item: item["name"])
        segments.append({
          "id": segment.name,
          "path": str(resolved),
          "active": active,
          "modified": int(resolved.stat().st_mtime),
          "sizeBytes": total,
          "fileCount": len(files),
          "files": files,
        })
    except OSError:
      continue
  segments.sort(key=lambda item: item["modified"], reverse=True)
  return segments[:50]


def handle(request):
  action = request.get("action")
  params = Params()
  if action in ("tuneGet", "tuneSet"):
    try:
      from openpilot.common.zhpilot_tuning import get_tuning, set_tuning
    except ImportError as exc:
      raise ValueError("当前固件缺少新版调参接口，请先安装配套 V3.2.9 候选4固件") from exc
    return get_tuning(params) if action == "tuneGet" else set_tuning(params, request)

  if action == "tuneStatus":
    from openpilot.common.zhpilot_app_params import applied_status
    from cereal import messaging
    services=["carState", "controlsState", "longitudinalPlan", "modelV2", "selfdriveState", "carControl", "pandaStates", "carOutput", "radarState", "liveDelay", "longitudinalPlanSP"]
    sm = messaging.SubMaster(services, poll="carState")
    deadline=time.monotonic()+1.
    while time.monotonic()<deadline:
      sm.update(100)
      if all(sm.seen.values()):break
    def fresh(service):
      return sm.seen[service] and sm.alive[service] and sm.valid[service] and 0<=time.monotonic_ns()-sm.logMonoTime[service]<=500_000_000
    status = {"carStateValid": bool(fresh("carState")), "modelValid": bool(fresh("modelV2"))}
    if status["carStateValid"]:
      cs = sm["carState"]
      status.update(speedKph=round(cs.vEgo * 3.6, 2), gear=str(cs.gearShifter), leftBlindspot=cs.leftBlindspot,
                    rightBlindspot=cs.rightBlindspot, canValid=cs.canValid, factoryAccEnabled=cs.cruiseState.enabled)
    if fresh("selfdriveState"):
      status['opEnabled']=sm['selfdriveState'].enabled
    if fresh("carControl"):
      status.update(opLateralRequested=sm['carControl'].latActive,opLongitudinalRequested=sm['carControl'].longActive)
    if fresh("pandaStates"):
      status['pandaControlsAllowed']=any(p.controlsAllowed for p in sm['pandaStates'])
    status['accStateNote']='原车ACC状态与OP主机接管状态独立；原车ACC退出不会单独触发OP退出，也不会自动发送重新激活请求。实际输出仍受Panda许可和安全限制。'
    if fresh("controlsState"):
      status.update(curvature=sm["controlsState"].curvature, desiredCurvature=sm["controlsState"].desiredCurvature)
    if fresh("longitudinalPlan"):
      status.update(targetAccel=sm["longitudinalPlan"].aTarget, shouldStop=sm["longitudinalPlan"].shouldStop)
    if status['carStateValid'] and fresh('selfdriveState'):
      from openpilot.common.zhpilot_app_params import get_control_params
      from openpilot.common.zhpilot_driving import follow_policy_status
      status.update(follow_policy_status(sm['carState'].vEgo, sm['selfdriveState'].personality.raw, get_control_params()))
    if fresh('carOutput'):
      status.update(gasOutputPercent=round(sm['carOutput'].actuatorsOutput.gas * 100., 2),
                    brakeOutputPercent=round(sm['carOutput'].actuatorsOutput.brake * 100., 2))
    if fresh('radarState'):
      status.update(hasLead=sm['radarState'].leadOne.status, leadDistanceMeters=round(sm['radarState'].leadOne.dRel, 2))
    if fresh('longitudinalPlanSP'):
      vision=sm['longitudinalPlanSP'].smartCruiseControl.vision
      status.update(visionCurveEnabled=vision.enabled, visionCurveActive=vision.active)
      if vision.active:
        status['visionCurveTargetKph']=round(vision.vTarget * 3.6, 2)
    if fresh('liveDelay'):
      status['learnedLateralDelay']=round(sm['liveDelay'].lateralDelay, 3)
      status['lateralDelayMode']='在线学习' if params.get_bool('LagdToggle') else '固定延迟'
      cp_bytes=params.get('CarParams') or params.get('CarParamsPersistent')
      if cp_bytes:
        from cereal import car
        from openpilot.sunnypilot.livedelay.helpers import get_lat_delay
        cp=messaging.log_from_bytes(cp_bytes, car.CarParams)
        status['selectedLateralDelay']=round(get_lat_delay(params, sm['liveDelay'].lateralDelay, cp.steerActuatorDelay), 3)
    from openpilot.common.zhpilot_app_params import get_control_params, CONTROL_PARAM_FILE
    config=get_control_params()
    status['blinkerIntentSelection']={0:'按阈值自动选择',1:'明确变道',2:'明确转弯'}[int(config.get('blinkerIntentMode',0))]
    if fresh('radarState') and sm['radarState'].leadOne.status:
      status['leadCalibratedDistanceMeters']=round(max(0.,sm['radarState'].leadOne.dRel+config.get('followDistanceOffsetMeters',0.)),2)
    status['objectDetectionStatus']='关闭'
    if config.get('objectDetectionEnabled',False):
      status['objectDetectionStatus']='驻车检测准备中'
      try:
        state=json.loads((CONTROL_PARAM_FILE.parent/'object_detection/status.json').read_text())
        status['objectDetectionStatus']={'error':'模块暂不可用','park_required':'仅驻车可用','warming':'模型准备中','parked_reference':'驻车静态参考'}.get(state.get('status'),'未确认模块状态')
      except (OSError,ValueError,TypeError):pass
      if status.get('gear')!='park' or status.get('opEnabled'):
        status['objectDetectionStatus']='行驶或接管时暂停，仅显示实时前车参考框'
    status['stopLineRedLightOnly']=config.get('stopLineRedLightOnly',False)
    status['trafficSignalState']='未知：未接入独立且已验证的红灯信号源'
    status['stopLineGateStatus']='红灯未知：提前量补偿暂停，原模型和跟车制动保留' if status['stopLineRedLightOnly'] else '沿用原模型停止线提前量'
    status['trafficLightNote']='当前模型未验证独立红绿灯识别，不能保证红灯停车或绿灯自动起步。视觉模型停车开关不代表识别到信号灯。'
    status['tuningApplied'] = applied_status()
    return {"ok": True, "status": status}
  if action == "get":
    return {"ok": True, "values": read_control_values(params) | {
      "smartCruiseVision": params.get_bool("SmartCruiseControlVision")}}

  if action == "set":
    ensure_park_confirmed(request)
    try:
      from openpilot.common.zhpilot_tuning import ensure_parked
    except ImportError:
      pass
    else:
      ensure_parked(params, request)
    values = request.get("values")
    if not isinstance(values, dict):
      raise ValueError("缺少参数对象")
    updated = read_control_values(params)
    applied = {}
    for key, value in values.items():
      if key == "smartCruiseVision":
        if not isinstance(value, bool):
          raise ValueError("弯道视觉控制必须为开关值")
        applied[key] = value
        continue
      if key not in CONTROL_LIMITS:
        raise ValueError(f"不允许修改参数：{key}")
      if isinstance(CONTROL_DEFAULTS[key], bool):
        if type(value) is not bool:
          raise ValueError(f"{key} 必须为开关值")
        updated[key] = applied[key] = value
        continue
      lower, upper = CONTROL_LIMITS[key]
      if isinstance(value, bool):
        raise ValueError(f"{key} 必须为数值")
      number = float(value)
      if not math.isfinite(number) or not lower <= number <= upper:
        raise ValueError(f"{key} 超出允许范围 {lower}–{upper}")
      updated[key] = number
      applied[key] = number
    if write_firmware_control_values is None:
      write_control_values(params, updated)
    else:
      write_firmware_control_values(params, {k: v for k, v in applied.items() if k in CONTROL_DEFAULTS})
    if "smartCruiseVision" in applied:
      params.put_bool("SmartCruiseControlVision", applied["smartCruiseVision"], block=True)
    return {"ok": True, "applied": applied}

  if action == "listLogs":
    return {"ok": True, "logRoot": str(LOG_ROOT), "segments": list_logs()}

  if action == "registerGitKey":
    ensure_park_confirmed(request)
    key_dir = ROOT / ".ssh"
    private_key = key_dir / "id_ed25519"
    public_key = key_dir / "id_ed25519.pub"
    key_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(key_dir, 0o700)
    if not private_key.exists():
      subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(private_key)],
                     check=True, timeout=15)
      os.chmod(private_key, 0o600)
    return {"ok": True, "publicKey": public_key.read_text(encoding="utf-8").strip()}

  if action == "gitPull":
    ensure_park_confirmed(request)
    remote = str(request.get("remote", "")).strip()
    if not GIT_REMOTE_RE.fullmatch(remote):
      raise ValueError("Git 地址只接受 git@host:owner/repo.git 或 ssh://git@host/owner/repo.git")
    params.put("GitRemote", remote, block=True)
    key = ROOT / ".ssh" / "id_ed25519"
    if not key.exists():
      raise ValueError("请先生成并登记设备 SSH 公钥")
    env = os.environ.copy()
    env["GIT_SSH_COMMAND"] = f"ssh -i {key} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
    repo = ROOT
    if (repo / ".git").exists():
      subprocess.run(["git", "-C", str(repo), "remote", "set-url", "origin", remote],
                     check=True, timeout=15, env=env)
      result = subprocess.run(["git", "-C", str(repo), "pull", "--ff-only"],
                              check=True, timeout=120, capture_output=True, text=True, env=env)
      return {"ok": True, "mode": "pull", "output": result.stdout[-4000:]}
    clone = Path("/data/zhpilot-git")
    if clone.exists() and (clone / ".git").exists():
      subprocess.run(["git", "-C", str(clone), "remote", "set-url", "origin", remote],
                     check=True, timeout=15, env=env)
      result = subprocess.run(["git", "-C", str(clone), "pull", "--ff-only"],
                              check=True, timeout=120, capture_output=True, text=True, env=env)
      return {"ok": True, "mode": "pull", "path": str(clone), "output": result.stdout[-4000:]}
    result = subprocess.run(["git", "clone", "--depth", "1", remote, str(clone)],
                            check=True, timeout=120, capture_output=True, text=True, env=env)
    return {"ok": True, "mode": "clone", "path": str(clone), "output": result.stdout[-4000:]}

  raise ValueError("不支持的远程操作")


def main():
  try:
    request = json.load(sys.stdin)
    response = handle(request)
    emit(**response)
  except Exception as exc:
    emit(ok=False, error=str(exc))
    raise SystemExit(1)


if __name__ == "__main__":
  main()
