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

from openpilot.common.time_helpers import boot_time_ns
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
  from openpilot.common.zhpilot_app_params import normalize_control_values
  try:
    raw=json.loads(control_file(params).read_text(encoding='utf-8'))
  except (OSError,ValueError,TypeError):
    raw={}
  return normalize_control_values(raw if isinstance(raw,dict) else {})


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
      raise ValueError("当前固件缺少新版调参接口，请先安装配套 V3.2.9 候选10固件") from exc
    return get_tuning(params) if action == "tuneGet" else set_tuning(params, request)

  if action == "tuneStatus":
    from openpilot.common.zhpilot_app_params import applied_status
    from cereal import messaging
    services=["roadCameraState", "wideRoadCameraState", "modelDataV2SP", "carState", "carStateSP", "carControlSP", "controlsState", "longitudinalPlan", "modelV2", "selfdriveState", "carControl", "pandaStates", "carOutput", "radarState", "liveTracks", "liveDelay", "longitudinalPlanSP"]
    sm = messaging.SubMaster(services, poll="carState")
    deadline=time.monotonic()+1.
    while time.monotonic()<deadline:
      sm.update(100)
      if all(sm.seen.values()):break
    def fresh(service):
      return sm.seen[service] and sm.alive[service] and sm.valid[service] and 0<=boot_time_ns()-sm.logMonoTime[service]<=500_000_000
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
      status['stopAccelerationNote']=('停车请求有效：本版本将正向目标加速度钳制为0，等待原生规划器解除停车。' if sm["longitudinalPlan"].shouldStop else '停车请求已解除，起步加速仍按规划目标和可调爬升速度释放。')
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
    status['leadDistanceOffsetMeters']=config['leadDistanceOffsetMeters']
    status['leadDistanceCompensationNote']='V3.3.9原车测距补偿固定0米，跟停参考默认3米且APP可调3～10米。'
    status['followStopDistanceMeters']=config['followStopDistanceMeters']
    cp_bytes=params.get('CarParams') or params.get('CarParamsPersistent')
    if cp_bytes:
      from cereal import car
      cp=messaging.log_from_bytes(cp_bytes, car.CarParams)
      if cp.carFingerprint == 'GWM_HAVAL_RAPTOR_23_24':
        status['leadDistanceSource']='原车前视目标：0x2B8距离/相对速度，0x2AB有效状态与距离回显；无C3X视觉测距回退'
        status['leadDistanceCompensationNote']='显示和纵向使用原车原始测距；旧−2米补偿不执行。跟停参考默认3米且APP可调3～10米；危险区随车速增长。300毫秒是接收器新鲜度上限，非已确认原车超时。'
        tracks=sm['liveTracks']
        status['oemTargetDataHealthy']=bool(fresh('liveTracks') and not any(tracks.errors.to_dict().values()))
        if status['oemTargetDataHealthy'] and len(tracks.points):
          status['leadRawDistanceMeters']=round(tracks.points[0].dRel, 3)
          status['leadRawRelativeSpeedMps']=round(tracks.points[0].vRel, 3)
          status['leadTrackGeneration']=tracks.points[0].trackId
    from openpilot.common.zhpilot_app_params import maneuver_runtime_status
    runtime=maneuver_runtime_status()
    try: requested_timer=int(params.get('AutoLaneChangeTimer',return_default=True))
    except (ValueError,TypeError): requested_timer=0
    requested_mode=int(config.get('blinkerIntentMode',0))
    status['maneuverRuntimeConfirmed']=runtime['confirmed']
    status['requestedLaneChangeMode']=requested_timer
    status['laneChangeTimerApplied']=bool(runtime['confirmed'] and runtime.get('laneChangeTimer')==requested_timer)
    status['blinkerIntentApplied']=bool(runtime['confirmed'] and runtime.get('intentSelection')==requested_mode)
    if runtime['confirmed']:
      status['loadedLaneChangeMode']=runtime.get('laneChangeTimer')
      status['loadedBlinkerIntentMode']=runtime.get('intentSelection')
      status['autoLaneChangeWaitSeconds']=round(runtime.get('autoWaitSeconds',0.),2)
      status['autoLaneChangeDelaySeconds']=runtime.get('autoDelaySeconds')
      status['modelManeuverState']=runtime.get('intentState')
      status['modelLaneChangeState']=runtime.get('laneChangeState')
    if fresh('carState'):
      cs=sm['carState']
      status['signalPattern']='闪烁次数分类已停用'
      status['turnSignalInput']='左转向灯' if cs.leftBlinker and not cs.rightBlinker else '右转向灯' if cs.rightBlinker and not cs.leftBlinker else '双灯/无单侧转向灯'
      if not runtime['confirmed']:
        maneuver='等待模型进程回传实际执行状态'
      elif not status['blinkerIntentApplied'] or not status['laneChangeTimerApplied']:
        maneuver='持久参数已读取，模型进程尚未确认当前设置，请稍后刷新'
      elif cs.brakePressed:
        maneuver='制动踏板已踩下，意图已撤销'
      elif runtime.get('blindspotLatched'):
        maneuver='盲区保护已阻断本轮；清空盲区后需关灯并重新打灯'
      elif not status.get('opLateralRequested'):
        maneuver='横向未激活：检查接管状态、停车抑制和打灯暂停横向设置'
      elif cs.leftBlinker == cs.rightBlinker:
        maneuver='等待单侧转向灯输入'
      elif runtime.get('intentState') == 'turn':
        maneuver='转弯意图已确认，实际轨迹由原生模型提供' if runtime.get('turnConfirmed') else '等待原有同向转向确认与转弯保护条件'
      elif runtime.get('laneChangeState') == 'laneChangeStarting':
        maneuver='变道请求已进入模型，继续受原有盲区与车辆保护约束'
      elif runtime.get('laneChangeState') == 'preLaneChange':
        maneuver='等待方向盘确认或自动延时及盲区保护通过'
      else:
        maneuver='按当前转向灯意图和原有横向控制保护判断'
      status['maneuverStatus']=maneuver
    status['blinkerIntentSelection']={0:'按低速阈值自动选择',1:'明确变道',2:'明确转弯'}[int(config.get('blinkerIntentMode',0))]
    status['rampFeatureState']='未执行：等待原车高德路线、车道拓扑和原车灯控接口'
    status['stalkStageState']='已停用闪烁次数与拨杆档位推断'
    status['objectDetectionStatus']='关闭'
    if config.get('objectDetectionEnabled',False):
      status['objectDetectionStatus']='驻车检测准备中'
      try:
        state=json.loads((CONTROL_PARAM_FILE.parent/'object_detection/status.json').read_text())
        status['objectDetectionStatus']={'error':'模块暂不可用','park_required':'仅驻车可用','warming':'模型准备中','parked_reference':'驻车静态参考'}.get(state.get('status'),'未确认模块状态')
      except (OSError,ValueError,TypeError):pass
      if status.get('gear')!='park' or status.get('opEnabled'):
        status['objectDetectionStatus']='行驶或接管时暂停，仅显示实时前车参考框'
    from openpilot.common.zhpilot_camera_view import camera_view_request
    from msgq.visionipc import VisionIpcClient, VisionStreamType
    available = VisionIpcClient.available_streams('camerad', block=False)
    camera_request = camera_view_request(sm, available, VisionStreamType.VISION_STREAM_ROAD,
                                         VisionStreamType.VISION_STREAM_WIDE_ROAD)
    status['cameraViewPolicy'] = '默认窄角；确认变道或转弯期间广角，结束或取消后恢复窄角'
    status['cameraViewRequest'] = '广角' if camera_request['stream'] == VisionStreamType.VISION_STREAM_WIDE_ROAD else '窄角'
    status['cameraViewReason'] = camera_request['reason']
    status['cameraModelInputPolicy'] = '模型按声明持续接收相机输入；画面策略不切断或互换模型输入'
    status['factoryAccCancelPolicy'] = '沿用候选9；未加入接管时自动取消原厂ACC的试验动作'
    if status['modelValid']:
      status['nativeModelStopRequest'] = bool(sm['modelV2'].action.shouldStop)
      status['nativeModelAccelRequest'] = round(sm['modelV2'].action.desiredAcceleration, 3)
    status['trafficSignalState']='未知：未接入独立且已验证的红灯信号源'
    status['stopLineGateStatus']='沿用原生模型实验纵向停车逻辑和原有停止线补偿；APP不再提供提前量设置'
    status['trafficLightNote']='无独立灯色分类器；绿灯起步使用原生模型通行意图和设定确认时间，要求有效数据、无目标/驾驶员覆盖且MPC已放行，不覆盖停车请求。'
    from openpilot.common.zhpilot_app_params import longitudinal_runtime_status
    planner_runtime=longitudinal_runtime_status()
    status['longitudinalRuntimeConfirmed']=planner_runtime.get('confirmed',False)
    if planner_runtime.get('confirmed'):
      status['greenModelAlert']=planner_runtime.get('greenModelAlert',False)
      status['greenLaunchPermit']=planner_runtime.get('greenLaunchPermit',False)
      status['greenLaunchGateSatisfied']=planner_runtime.get('greenGateSatisfied',False)
      status['greenLaunchReleaseReason']=planner_runtime.get('releaseReason','状态未提供')
      status['leadFollowRelease']=planner_runtime.get('leadFollowRelease',False)
      status['stopBrakeGuardActive']=planner_runtime.get('stopBrakeGuardActive',False)
      status['stopBrakeRequiredDecel']=planner_runtime.get('stopBrakeRequiredDecel',0.0)
      status['stopMarginMeters']=1.0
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
      lower, upper = CONTROL_LIMITS[key]
      if isinstance(value, bool):
        raise ValueError(f"{key} 必须为数值")
      number = float(value)
      if not math.isfinite(number) or not lower <= number <= upper:
        raise ValueError(f"{key} 超出允许范围 {lower}–{upper}")
      updated[key] = number
      applied[key] = number
    write_control_values(params, updated)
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
