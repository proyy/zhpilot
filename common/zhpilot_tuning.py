"""Chinese tuning schema for the companion app. No process or startup changes."""
from __future__ import annotations

import fcntl
import json
import math
import os
import shutil
import tempfile
import time
from pathlib import Path

from openpilot.common.zhpilot_app_params import CONTROL_DEFAULTS, CONTROL_KEYS, CONTROL_LIMITS, control_path, read_control_values

SCHEMA_VERSION = 1


def item(key, title, group, default, lower=0, upper=1, step=1, *, storage="params", unit="", choices=None, requires="", restart=False, description=""):
  return dict(key=key, title=title, group=group, default=default, min=lower, max=upper, step=step,
              type="bool" if isinstance(default, bool) else "number", storage=storage, unit=unit,
              choices=choices, requires=requires, restart=restart, description=description)


SCHEMA = [
  item('stopLineRedLightOnly', '停止线提前量仅在确认红灯时启用', '纵向', False, storage='control', requires='long', description='默认关闭以保留原行为。当前没有独立且已验证的红灯信号源：开启后，红灯未知时停止新增提前量补偿，已有补偿平缓退出；不取消模型停车、跟车或其他制动。它不是红绿灯识别开关。'),
  item('followStopCalibrationEnabled', '使用实测校准跟停距离', '纵向', True, storage='control', requires='long'),
  item('followStopRequestedMeters', '跟停请求距离（校准后）', '纵向', 7.0, 1., 10., .1, storage='control', unit='米', requires='long', description='可请求1～10米。原有约束优先；请查看下方实际控制目标，不会把受限请求显示成已执行。'),
  item('followDistanceOffsetMeters', '实测距离校准偏移', '纵向', 2.0, -5., 5., .1, storage='control', unit='米', requires='long', description='校准距离＝视觉参考距离＋偏移。默认按实测关系：显示6米、前杠实测8米，偏移＋2米。'),
  item('cruiseClearRoadAssist', '可信直行场景巡航恢复', '纵向', True, storage='control', requires='long', description='持续未识别前车、视觉可信且模型允许加速时，平缓恢复巡航。未检测到目标不代表前方无障碍；不覆盖模型减速、停车及弯道限制，也不触发自动起步。'),
  item('cruiseUseMapSpeed', '有效地图提示速度作为上限', '纵向', True, storage='control', requires='long', description='取巡航设定与有效地图提示速度的较小值。无有效地图数据时使用巡航；没有接入原车高德路线。'),
  item('blinkerIntentMode', '本次打灯意图选择', '变道', 0, 0, 2, storage='control', choices={0:'按低速阈值自动选择',1:'明确变道',2:'明确转弯'}, description='10公里/小时起允许申请。每次打灯只选一种意图；变更选项后需关灯重新申请。保留同向方向盘确认和盲区阻断。明确转弯还需开启低速转弯意图功能，并受转弯最高速度约束。'),
  item('objectLeadReferenceBoxes', '实时前车定位参考框与距离', '横向', True, storage='control', description='显示现有模型的最多两个独立前车目标。参考框并非物体轮廓检测，原始与校准距离分别标注，不增加模型识别能力。'),
  item('objectDetectionEnabled', '驻车车辆及行人检测框', '横向', False, storage='control', requires='objects', description='独立CPU检测，仅P档、静止且退出接管时工作；行驶自动停止。尚未通过行驶实时性验收，显示带时间标记的静态参考结果，不参与控车或路线规划。'),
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
  item("AutoLaneChangeTimer", "打灯变道方式", "变道", 0, -1, 5, choices={-1:"关闭", 0:"轻推方向盘", 1:"无需轻推", 2:"延迟半秒", 3:"延迟一秒", 4:"延迟两秒", 5:"延迟三秒"}, description="盲区有车时本次打灯禁止变道。10～32公里/小时或明确意图模式始终需同向方向盘确认；自动模式较高车速保留原变道选项。"),
  item("AutoLaneChangeBsmDelay", "盲区清空后附加等待", "变道", False, requires="bsm", description="此开关只控制附加等待，不关闭盲区阻断保护。"),
  item("accelResponse", "跟车加速响应", "纵向", 1.0, .5, 2., .01, storage="control", requires="long", unit="倍", description="调节规划加速响应，仍受车速、前车、弯道及原有输出上限约束。达到上限后继续加大数值不会继续增加输出。"),
  item("gasResponse", "正向油门输出补偿", "纵向", 1.0, .8, 1.3, .01, storage="control", requires="long", unit="倍", description="对正向加速控制输出作标定补偿；默认保持原值，原油门及加速度上限保留。不能替代坡道驻车，也不保证防溜车。"),
  item("launchAccelSlew", "起步正向加速爬升速度", "纵向", 1.0, .5, 2., .05, storage="control", requires="long", unit="米/秒³", description="仅调节松开制动后的正向加速爬升，不能超过规划请求；不加快制动释放，不提供坡道保持。"),
  item("brakeResponse", "制动响应", "纵向", 1.0, 1.0, 1.15, .01, storage="control", requires="long", unit="倍"),
  item("followStopDistanceMeters", "原跟停参考目标（兼容旧配置）", "纵向", 5.0, 4.5, 12., .1, storage="control", requires="long", unit="米", description="当前版本最低可设 4.5 米；不支持 1～2 米自动跟停。此数值为视觉前车参考距离，实际保险杠间距有误差。"),
  item("followDistanceEnabled", "按驾驶风格设置行驶间距偏好", "纵向", True, storage="control", requires="long", description="标准 40 米、从容 30 米、激进 15 米为偏好值。高速保留原时距下限，低速平滑转为跟停距离；实际目标见实时状态。"),
  item("followStandardMeters", "标准模式间距偏好", "纵向", 40.0, 5., 80., 1., storage="control", requires="long", unit="米"),
  item("followRelaxedMeters", "从容模式间距偏好", "纵向", 30.0, 5., 80., 1., storage="control", requires="long", unit="米"),
  item("followAggressiveMeters", "激进模式间距偏好", "纵向", 15.0, 5., 80., 1., storage="control", requires="long", unit="米"),
  item("modelStopAssist", "视觉模型停车辅助", "纵向", False, storage="control", requires="long", description="允许模型的停车/减速意图参与普通跟车模式。默认关闭；它不是独立红灯识别器，不能保证每个红灯都会停车，必须由驾驶员判断。"),
  item("ExperimentalMode", "实验纵向模型控制", "纵向", False, requires="long", description="开启后复用原有混合模型纵向逻辑；动态实验控制也需要此总开关。"),
  item("LongitudinalPersonality", "跟车风格", "纵向", 1, 0, 2, choices={0:"激进", 1:"标准", 2:"从容"}, requires="long"),
  item("DynamicExperimentalControl", "动态实验纵向控制", "纵向", False, requires="long"),
  item("SpeedLimitMode", "道路限速辅助模式", "纵向", 1, 0, 3, choices={0:"关闭", 1:"显示信息", 2:"超速警告", 3:"巡航辅助"}, requires="long"),
  item("SpeedLimitOffsetType", "道路限速偏移方式", "纵向", 0, 0, 2, choices={0:"无偏移", 1:"固定数值", 2:"百分比"}, requires="long"),
  item("SpeedLimitValueOffset", "道路限速偏移量", "纵向", 0, -30, 30, requires="long", description="沿用设备中原有单位及偏移方式。"),
  item("SpeedLimitPolicy", "道路限速来源", "纵向", 3, 0, 4, choices={0:"仅车辆", 1:"仅地图", 2:"车辆优先", 3:"地图优先", 4:"综合"}, requires="long", description="选择地图来源需要有效地图数据；本次原车高德接入暂缓。"),
  item("CustomAccIncrementsEnabled", "自定义巡航速度步进", "纵向", False, requires="long", description="关闭时长城车型默认短按及长按均为 5；开启后使用下面的步长。步长为 5 或 10 时，按设定巡航速度向对应档位取整。"),
  item("CustomAccShortPressIncrement", "巡航短按速度步进", "纵向", 1, 1, 10, requires="long"),
  item("CustomAccLongPressIncrement", "巡航长按速度步进", "纵向", 5, 1, 10, choices={1:"一档", 5:"五档", 10:"十档"}, requires="long"),
  item("stopMarginMeters", "停止线前停车提前量", "纵向", 2.0, 0, 4, .1, storage="stop", unit="米", requires="long", description="使用 V3.2.8 已有停车提前量逻辑；零表示关闭。"),
  item("SmartCruiseControlVision", "视觉弯道预测控速", "转弯", False, requires="long"),
  item("SmartCruiseControlMap", "地图弯道预测控速", "转弯", False, requires="map", description="本次按要求暂缓原车高德接入；离线包不提供有效地图预测数据。"),
  item("turnEntryLatAccel", "入弯提前减速阈值", "转弯", 1.3, .8, 1.6, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnEntryDecel", "入弯准备减速度", "转弯", 1.0, .4, 1.3, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnMaxLatAccel", "弯道目标横向加速度", "转弯", 2.0, 1.4, 2.0, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnResponseDelay", "弯前减速响应预留时间", "转弯", .5, .2, 1.5, .05, storage="control", requires="long", unit="秒", description="增加预留时间可提前减速；不改变方向盘响应或硬件转向能力。"),
  item("turnPreviewSeconds", "弯道预测前视时间", "转弯", 4.0, 2., 6., .1, storage="control", requires="long", unit="秒"),
  item("turnGuardEnabled", "转弯前车丢失加速保护", "转弯", False, storage="turn", requires="long", description="复用 V3.2.8 已有保护：转弯中前车丢失时限制加速。"),
  item("LaneTurnDesire", "低速打灯转弯意图", "转弯", False, description="低速单侧打灯后，需要同向轻推方向盘确认。每次打灯只选择一种意图，变道减速不会转成转弯；回正、反向接管、关灯或退出横向后清除意图。它不生成路口路线，未接入原车高德。"),
  item("LaneTurnValue", "低速转弯意图最高车速", "转弯", 19.0, 5, 20, .5, unit="英里/小时"),
]
for _p in SCHEMA:
  if _p["storage"] == "control":
    _p["min"], _p["max"] = CONTROL_LIMITS[_p["key"]]
    _p["default"] = CONTROL_DEFAULTS[_p["key"]]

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
          "objects": Path(__file__).resolve().parents[1].joinpath("selfdrive/ui/object_detection/yolov8n_f32.safetensors").is_file() and bool(shutil.which('chrt')), "mads": cp is not None and cp.brand not in MADS_NO_ACC_MAIN_BUTTON, "map": False}


def get_tuning(params):
  caps = capabilities(params)
  values = read_values(params)
  schema = []
  for p in SCHEMA:
    reason = ""
    if not caps["gwm"]:
      reason = "请先启动车辆，完成长城车型识别"
    elif p["requires"] and not caps.get(p["requires"], False):
      reason = {"long":"需要启用并重启长城纵向控制", "bsm":"未识别到盲区雷达报文", "nnlc":"缺少本车型神经网络转向模型", "mads":"本车型固定使用原有横向启用方式", "objects":"缺少配套目标模型或普通调度启动工具", "map":"等待原车高德接入与地图数据验证"}[p["requires"]]
    effective_note = ""
    if p['key'].startswith('TorqueParamsOverride') and p['key'] != 'TorqueParamsOverrideEnabled' and not values['TorqueParamsOverrideEnabled']:
      effective_note = "当前固定扭矩参数未启用；数值保存不代表已用于转向控制。"
    elif p['key'].startswith('turn') and p['storage']=='control' and not values['SmartCruiseControlVision']:
      effective_note = "当前视觉弯道控速关闭；开启后才使用此数值。"
    elif p['key']=='DynamicExperimentalControl' and not values['ExperimentalMode']:
      effective_note = "当前实验纵向总开关关闭，动态实验模式不会介入。"
    if p["key"] in ("followStandardMeters", "followRelaxedMeters", "followAggressiveMeters"):
      effective_note = "偏好值；不会缩短高速原有时距。实时状态显示当前同速前车的舒适目标。" if values["followDistanceEnabled"] else "当前间距偏好开关关闭，继续使用原有跟车时距。"
    if p['key'] in ('followStopRequestedMeters','followDistanceOffsetMeters','followStopDistanceMeters'):
      from openpilot.common.zhpilot_candidate4 import stop_distance_policy
      policy=stop_distance_policy(values)
      effective_note=f"当前请求 {policy['requestedStopGapMeters']:.1f} 米；实际参考目标 {policy['rawStopTargetMeters']:.1f} 米，校准后 {policy['calibratedStopTargetMeters']:.1f} 米。"+policy['stopCalibrationNote']
      if p['key']=='followStopDistanceMeters' and values['followStopCalibrationEnabled']:
        effective_note='校准模式已启用，本项保留旧配置；执行使用校准请求与偏移。'+effective_note
    if p['key']=='blinkerIntentMode' and int(values['blinkerIntentMode'])==2 and not values['LaneTurnDesire']:
      effective_note='低速打灯转弯意图开关关闭；明确转弯不会退化为变道。请开启转弯意图后关灯重新申请。'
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
