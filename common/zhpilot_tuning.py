"""Chinese tuning schema for the companion app. No process or startup changes."""
from __future__ import annotations

import fcntl
import json
import math
import os
import tempfile
import time
from pathlib import Path

from openpilot.common.zhpilot_app_params import CONTROL_KEYS, control_path, read_control_values

SCHEMA_VERSION = 1


def item(key, title, group, default, lower=0, upper=1, step=1, *, storage="params", unit="", choices=None, requires="", restart=False, description=""):
  return dict(key=key, title=title, group=group, default=default, min=lower, max=upper, step=step,
              type="bool" if isinstance(default, bool) else "number", storage=storage, unit=unit,
              choices=choices, requires=requires, restart=restart, description=description)


SCHEMA = [
  item("lateralMaxAccel", "横向加速度上限", "横向", 3.0, 1.5, 3.0, .05, storage="control", unit="米/秒²", description="只允许收紧原有上限；默认值与 V3.2.8 相同。"),
  item("lateralMaxJerk", "横向加加速度上限", "横向", 5.0, 1.0, 5.0, .1, storage="control", unit="米/秒³", description="限制转向曲率变化速度；较小值更平缓，也可能降低急弯跟踪能力。"),
  item("laneCenterAssist", "高置信度直行居中修正", "横向", True, storage="control", description="双侧车道线可靠时小幅修正偏置；转弯、打灯、变道、驾驶员转向或低速时退出修正。"),
  item("laneCenterOffsetMeters", "车道中心偏移（正值向左）", "横向", 0.0, -.2, .2, .01, storage="control", unit="米", description="零表示车道几何中心；仅在直行居中修正启用时有效。"),
  item("LagdToggle", "在线学习转向延迟", "横向", True),
  item("LagdToggleDelay", "固定软件转向延迟", "横向", .2, .05, .5, .01, unit="秒", description="关闭在线延迟学习后生效。"),
  item("EnforceTorqueControl", "强制扭矩横向控制", "横向", False, restart=True),
  item("TorqueControlTune", "扭矩控制调校版本", "横向", 0.0, 0, 1, choices={0:"第零版", 1:"第一版"}, restart=True),
  item("LiveTorqueParamsToggle", "转向扭矩自学习", "横向", False, restart=True),
  item("LiveTorqueParamsRelaxedToggle", "放宽扭矩自学习条件", "横向", False, restart=True),
  item("CustomTorqueParams", "启用自定义扭矩参数", "横向", False, restart=True),
  item("TorqueParamsOverrideEnabled", "使用固定扭矩参数", "横向", False, restart=True),
  item("TorqueParamsOverrideLatAccelFactor", "扭矩横向加速度因子", "横向", 2.5, .01, 5.0, .01, restart=True),
  item("TorqueParamsOverrideFriction", "转向摩擦补偿", "横向", .1, .01, 1.0, .01, restart=True),
  item("NeuralNetworkLateralControl", "神经网络横向控制", "横向", False, requires="nnlc", restart=True),
  item("Mads", "模块化辅助驾驶", "横向", True, restart=True),
  item("MadsMainCruiseAllowed", "主巡航键切换横向", "横向", True, requires="mads", restart=True),
  item("MadsUnifiedEngagementMode", "横纵向统一启用", "横向", True, requires="mads", restart=True),
  item("MadsSteeringMode", "踩刹车时横向行为", "横向", 0, 0, 2, choices={0: "保持", 1: "暂停", 2: "退出"}, requires="mads", restart=True),
  item("BlinkerPauseLateralControl", "打灯时暂停低速横向", "变道", 0, 0, 1, choices={0: "关闭", 1: "开启"}),
  item("BlinkerMinLateralControlSpeed", "打灯暂停横向的速度阈值", "变道", 20, 0, 255, 5, unit="随设备速度单位"),
  item("BlinkerLateralReengageDelay", "关灯后恢复横向延迟", "变道", 0, 0, 10, unit="秒"),
  item("AutoLaneChangeTimer", "打灯变道方式", "变道", 0, -1, 5, choices={-1:"关闭", 0:"轻推方向盘", 1:"无需轻推", 2:"延迟半秒", 3:"延迟一秒", 4:"延迟两秒", 5:"延迟三秒"}, description="检测到盲区车辆后，本次打灯周期禁止变道；关灯后重新申请。"),
  item("AutoLaneChangeBsmDelay", "盲区清空后附加等待", "变道", False, requires="bsm", description="此开关只控制附加等待，不关闭盲区阻断保护。"),
  item("accelResponse", "跟车加速响应", "纵向", 1.0, 1.0, 1.25, .01, storage="control", requires="long", unit="倍"),
  item("brakeResponse", "制动响应", "纵向", 1.0, 1.0, 1.15, .01, storage="control", requires="long", unit="倍"),
  item("followStopDistanceMeters", "跟车停车距离目标", "纵向", 5.0, 4.5, 8., .1, storage="control", requires="long", unit="米", description="低速时调整 MPC 跟停舒适目标；不移动障碍物、不放宽原碰撞约束。此数值是视觉前车参考距离，实际保险杠间距有误差。"),
  item("modelStopAssist", "视觉模型停车辅助", "纵向", False, storage="control", requires="long", description="允许模型的停车/减速意图参与普通跟车模式。默认关闭；它不是独立红灯识别器，不能保证每个红灯都会停车，必须由驾驶员判断。"),
  item("ExperimentalMode", "实验纵向模型控制", "纵向", False, requires="long", description="开启后复用原有混合模型纵向逻辑；动态实验控制也需要此总开关。"),
  item("LongitudinalPersonality", "跟车风格", "纵向", 1, 0, 2, choices={0:"积极", 1:"标准", 2:"舒缓"}, requires="long"),
  item("DynamicExperimentalControl", "动态实验纵向控制", "纵向", False, requires="long"),
  item("SpeedLimitMode", "道路限速辅助模式", "纵向", 1, 0, 3, choices={0:"关闭", 1:"显示信息", 2:"超速警告", 3:"巡航辅助"}, requires="long"),
  item("SpeedLimitOffsetType", "道路限速偏移方式", "纵向", 0, 0, 2, choices={0:"无偏移", 1:"固定数值", 2:"百分比"}, requires="long"),
  item("SpeedLimitValueOffset", "道路限速偏移量", "纵向", 0, -30, 30, requires="long", description="沿用设备中原有单位及偏移方式。"),
  item("SpeedLimitPolicy", "道路限速来源", "纵向", 3, 0, 4, choices={0:"仅车辆", 1:"仅地图", 2:"车辆优先", 3:"地图优先", 4:"综合"}, requires="long", description="选择地图来源需要有效地图数据；本次原车高德接入暂缓。"),
  item("CustomAccIncrementsEnabled", "自定义巡航速度步进", "纵向", False, requires="long"),
  item("CustomAccShortPressIncrement", "巡航短按速度步进", "纵向", 1, 1, 10, requires="long"),
  item("CustomAccLongPressIncrement", "巡航长按速度步进", "纵向", 5, 1, 10, choices={1:"一档", 5:"五档", 10:"十档"}, requires="long"),
  item("stopMarginMeters", "停止线前停车提前量", "纵向", 2.0, 0, 4, .1, storage="stop", unit="米", requires="long", description="使用 V3.2.8 已有停车提前量逻辑；零表示关闭。"),
  item("SmartCruiseControlVision", "视觉弯道预测控速", "转弯", False, requires="long"),
  item("SmartCruiseControlMap", "地图弯道预测控速", "转弯", False, requires="map", description="本次按要求暂缓原车高德接入；离线包不提供有效地图预测数据。"),
  item("turnEntryLatAccel", "入弯提前减速阈值", "转弯", 1.3, .8, 1.6, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnEntryDecel", "入弯准备减速度", "转弯", 1.0, .4, 1.3, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnMaxLatAccel", "弯道目标横向加速度", "转弯", 2.0, 1.4, 2.0, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnGuardEnabled", "转弯前车丢失加速保护", "转弯", False, storage="turn", requires="long", description="复用 V3.2.8 已有保护：转弯中前车丢失时限制加速。"),
  item("LaneTurnDesire", "低速打灯转弯意图", "转弯", False, description="只表达视觉模型的转弯意图，不代表已接入原车高德路线。"),
  item("LaneTurnValue", "低速转弯意图最高车速", "转弯", 19.0, 5, 20, .5, unit="英里/小时"),
]
SCHEMA_BY_KEY = {p["key"]: p for p in SCHEMA}
SPECIAL_FILES = {"stop": Path("/data/params/stop_margin_sp/Meters"), "turn": Path("/data/params/turn_guard_sp/Enabled")}


def atomic_write(path, text):
  path.parent.mkdir(parents=True, exist_ok=True)
  fd, name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
  try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
      f.write(text)
      f.flush()
      os.fsync(f.fileno())
    os.chmod(name, 0o664)
    os.replace(name, path)
    if os.name == 'posix':
      directory_fd = os.open(path.parent, os.O_RDONLY)
      try:
        os.fsync(directory_fd)
      finally:
        os.close(directory_fd)
  finally:
    if os.path.exists(name):
      os.unlink(name)


def validate(p, value):
  if p["type"] == "bool":
    if type(value) is not bool:
      raise ValueError(p["title"] + "必须为开关值")
    return value
  if isinstance(value, bool) or not isinstance(value, (int, float)):
    raise ValueError(p["title"] + "必须为数值")
  value = float(value)
  if not math.isfinite(value) or not p["min"] <= value <= p["max"]:
    raise ValueError(f'{p["title"]}超出范围 {p["min"]}～{p["max"]}')
  if p["choices"] and value not in p["choices"]:
    raise ValueError(p["title"] + "的选项无效")
  if isinstance(p["default"], int):
    if not value.is_integer():
      raise ValueError(p["title"] + "必须为整数")
    return int(value)
  return value


def write_control_values(params, changes):
  if not changes:
    return
  path = control_path(params)
  path.parent.mkdir(parents=True, exist_ok=True)
  with (path.parent / "control.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    values = read_control_values(params) | changes
    previous = {}
    try:
      for name, value in changes.items():
        if name in CONTROL_KEYS:
          key = CONTROL_KEYS[name]
          previous[key] = params.get(key)
          params.put(key, float(value), block=True)
      atomic_write(path, json.dumps(values, ensure_ascii=False, sort_keys=True) + "\n")
    except Exception:
      for key, value in previous.items():
        if value is None:
          params.remove(key)
        else:
          params.put(key, value, block=True)
      raise


def read_values(params):
  control = read_control_values(params)
  values = {}
  for p in SCHEMA:
    try:
      if p["storage"] == "control":
        value = control.get(p["key"], p["default"])
      elif p["storage"] in SPECIAL_FILES:
        raw = SPECIAL_FILES[p["storage"]].read_text().strip()
        value = raw == "1" if p["type"] == "bool" else float(raw)
      else:
        value = params.get(p["key"], return_default=True)
        if value is None:
          value = p["default"]
      values[p["key"]] = validate(p, value)
    except (OSError, ValueError, TypeError, OverflowError):
      values[p["key"]] = p["default"]
  return values


def capabilities(params):
  from cereal import car, custom, messaging
  cp_data = params.get("CarParams") or params.get("CarParamsPersistent")
  sp_data = params.get("CarParamsSP") or params.get("CarParamsSPPersistent")
  cp = messaging.log_from_bytes(cp_data, car.CarParams) if cp_data else None
  sp = messaging.log_from_bytes(sp_data, custom.CarParamsSP) if sp_data else None
  nn_path = sp.neuralNetworkLateralControl.model.path if sp else ""
  from openpilot.sunnypilot.mads.helpers import MADS_NO_ACC_MAIN_BUTTON
  return {"gwm": cp is not None and cp.brand == "gwm", "long": cp is not None and cp.openpilotLongitudinalControl,
          "bsm": cp is not None and cp.enableBsm,
          "nnlc": bool(nn_path and "mock" not in nn_path.lower() and Path(nn_path).is_file()),
          "mads": cp is not None and cp.brand not in MADS_NO_ACC_MAIN_BUTTON, "map": False}


def get_tuning(params):
  caps = capabilities(params)
  values = read_values(params)
  schema = []
  for p in SCHEMA:
    reason = ""
    if not caps["gwm"]:
      reason = "请先启动车辆，完成长城车型识别"
    elif p["requires"] and not caps.get(p["requires"], False):
      reason = {"long":"需要启用并重启长城纵向控制", "bsm":"未识别到盲区雷达报文", "nnlc":"缺少本车型神经网络转向模型", "mads":"本车型固定使用原有横向启用方式", "map":"等待原车高德接入与地图数据验证"}[p["requires"]]
    effective_note = ""
    if p['key'].startswith('TorqueParamsOverride') and p['key'] != 'TorqueParamsOverrideEnabled' and not values['TorqueParamsOverrideEnabled']:
      effective_note = "当前固定扭矩参数未启用；数值保存不代表已用于转向控制。"
    elif p['key'].startswith('turn') and p['storage']=='control' and not values['SmartCruiseControlVision']:
      effective_note = "当前视觉弯道控速关闭；开启后才使用此数值。"
    elif p['key']=='DynamicExperimentalControl' and not values['ExperimentalMode']:
      effective_note = "当前实验纵向总开关关闭，动态实验模式不会介入。"
    schema.append(p | {"editable": not reason, "reason": reason, "effectiveNote": effective_note})
  return {"ok": True, "schemaVersion": SCHEMA_VERSION, "schema": schema, "values": values, "capabilities": caps,
          "note": "参数保存后会核对持久值；读取实时状态可确认控制进程是否读到文件参数。标注下次启动的项目需手动重启。"}


def ensure_parked(params, request):
  if request.get("parkConfirmed") is not True:
    raise ValueError("请先确认车辆已停稳并挂入驻车档")
  if params.get_bool("IsEngaged"):
    raise ValueError("请先退出接管，再保存调试参数")
  # IsOnroad means the vehicle session is running, not that control is engaged.
  # Onroad saves require fresh vehicle AND actuator/engagement messages.
  from cereal import messaging
  services = ["carState", "selfdriveState", "selfdriveStateSP", "carControl"]
  try:
    sm = messaging.SubMaster(services, poll="carState")
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
      sm.update(100)
      if all(sm.seen[s] for s in services):
        break
  except (messaging.IpcError, OSError) as exc:
    raise ValueError("无法读取实时车辆与接管状态，请保持驻车并稍后重试") from exc
  check_parked_snapshot(params, sm, time.monotonic_ns())


def check_parked_snapshot(params, sm, now_ns):
  if params.get_bool("IsEngaged"):
    raise ValueError("请先退出接管，再保存调试参数")
  services = ("carState", "selfdriveState", "selfdriveStateSP", "carControl")
  if not any(sm.seen[s] for s in services):
    if params.get_bool("IsOffroad") and not params.get_bool("IsOnroad"):
      return
  if not all(sm.seen[s] and sm.alive[s] and sm.valid[s] and
             0 <= now_ns - sm.logMonoTime[s] <= 500_000_000 for s in services):
    raise ValueError("实时车辆或接管状态无效、缺失或过期，不能保存")
  cs = sm["carState"]
  if not cs.canValid or not cs.standstill or not math.isfinite(cs.vEgo) or abs(cs.vEgo) > .01 or cs.gearShifter != "park":
    raise ValueError("请先停稳并挂入 P 档，确认 CAN 状态正常后再保存")
  sd, mads, cc = sm["selfdriveState"], sm["selfdriveStateSP"].mads, sm["carControl"]
  if sd.enabled or sd.active or str(sd.state) != "disabled" or mads.enabled or mads.active or cc.enabled or cc.latActive or cc.longActive:
    raise ValueError("请先退出横向和纵向接管，再保存调试参数")


def set_tuning(params, request):
  ensure_parked(params, request)
  changes = request.get("values")
  if not isinstance(changes, dict) or not changes:
    raise ValueError("缺少参数对象")
  current = get_tuning(params)
  editable = {p["key"]: p for p in current["schema"]}
  checked = {}
  for key, value in changes.items():
    if key not in editable:
      raise ValueError("不允许修改参数：" + key)
    p = editable[key]
    if not p["editable"]:
      raise ValueError(p["title"] + "：" + p["reason"])
    checked[key] = validate(p, value)
  combined = current["values"] | checked
  if combined["EnforceTorqueControl"] and combined["NeuralNetworkLateralControl"]:
    raise ValueError("强制扭矩控制与神经网络横向控制不能同时启用")
  if combined["LiveTorqueParamsRelaxedToggle"] and not combined["LiveTorqueParamsToggle"]:
    raise ValueError("请先启用转向扭矩自学习")
  if combined["TorqueParamsOverrideEnabled"] and not (combined["CustomTorqueParams"] and combined["EnforceTorqueControl"]):
    raise ValueError("固定扭矩参数需要同时启用自定义扭矩参数和强制扭矩控制")
  # Validate the complete request before any write, so malformed batches change nothing.
  for key, value in checked.items():
    p = editable[key]
    if p["storage"] == "params":
      if p["type"] == "bool":
        params.put_bool(key, value, block=True)
      else:
        params.put(key, value, block=True)
    elif p["storage"] in SPECIAL_FILES:
      atomic_write(SPECIAL_FILES[p["storage"]], ("1" if value else "0") if p["type"] == "bool" else str(value))
  write_control_values(params, {k: v for k, v in checked.items() if editable[k]["storage"] == "control"})
  persisted = read_values(params)
  if any(persisted[k] != value for k,value in checked.items()):
    raise ValueError("写后读取核对失败，请重新读取设备参数")
  return {"ok": True, "applied": checked, "restartRequired": any(editable[k]["restart"] for k in checked),
          "values": persisted, "persistenceVerified": True,
          "message": "已保存并通过写后核对；请读取实时状态确认运行进程已读取。"}
