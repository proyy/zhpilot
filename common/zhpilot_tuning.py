"""Chinese tuning schema for the companion app. No process or startup changes."""
from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import time
from pathlib import Path

from openpilot.common.zhpilot_app_params import CONTROL_DEFAULTS, CONTROL_LIMITS, normalize_control_values

SCHEMA_VERSION = 1
FIXED_CONTROL_VALUES = {'leadDistanceOffsetMeters': 0.0}


def item(key, title, group, default, lower=0, upper=1, step=1, *, storage="params", unit="", choices=None, requires="", restart=False, description=""):
  return dict(key=key, title=title, group=group, default=default, min=lower, max=upper, step=step,
              type="bool" if isinstance(default, bool) else "number", storage=storage, unit=unit,
              choices=choices, requires=requires, restart=restart, description=description)


SCHEMA = [
  item('uphillCompensationGain', '上坡负载补偿标定系数', '纵向', 0., 0., 1., .05, storage='control', requires='long', description='默认0只观察。需在封闭场地验证动力映射后标定；大于0才允许在正向规划、有效姿态及原油门上限内加补偿。不能替代坡道保持，也不能保证防溜。'),
  item('uphillMaxLoadAccel', '上坡额外负载补偿上限', '纵向', .6, 0., 1., .05, storage='control', requires='long', unit='等效米/秒²', description='等效驱动负载标定量，不是车身实际加速度上限；仍受原43.6%油门编码上限限制。补偿系数为0时不执行。'),
  item('uphillCompensationSlew', '上坡补偿平缓增加速度', '纵向', .2, .1, .5, .05, storage='control', requires='long', unit='等效米/秒³', description='只改变额外负载补偿，不解除停车、减速、驾驶员覆盖或故障保护。'),
  item('laneCenterReentrySeconds', '变道后居中修正恢复时间', '横向', 1.0, .3, 2., .1, storage='control', unit='秒', description='打灯或变道结束后，先等待车道稳定，再平缓恢复附加居中修正；不延迟基础模型转向，不强制方向盘回正。'),
  item('rampEntrySpeedKph', '入匝道目标速度', '匝道', 60., 30., 60., 1., storage='control', unit='公里/小时', description='预存参数。等待原车高德路线、车道拓扑和原车灯控接口接入；当前不触发减速或变道，目标不超过巡航与有效限速。'),
  item('rampCruiseSpeedKph', '匝道内最高速度', '匝道', 60., 30., 60., 1., storage='control', unit='公里/小时', description='预存参数，尚未接入地图匝道事件；不代表此功能正在控制车辆。'),
  item('rampMergeSpeedKph', '汇入主道准备速度', '匝道', 80., 40., 80., 1., storage='control', unit='公里/小时', description='预存参数。未来仅在有效汇入路线、车道与间距检查通过后使用，不能覆盖前车、巡航或限速约束。'),
  item('rampComfortDecel', '匝道准备舒适减速度', '匝道', 1.0, .5, 1.5, .1, storage='control', unit='米/秒²', description='预存参数，等待有效地图输入；紧急制动优先。'),
  item('rampPreviewSeconds', '匝道减速预留时间', '匝道', 6.0, 3., 10., .5, storage='control', unit='秒', description='预存参数；未来按距离和当前车速计算减速准备，当前尚未执行。'),
  item('cruiseClearRoadAssist', '可信直行场景巡航恢复', '纵向', True, storage='control', requires='long', description='持续未识别前车、视觉可信且模型允许加速时，平缓恢复巡航。未检测到目标不代表前方无障碍；不覆盖模型减速、停车及弯道限制，也不触发自动起步。'),
  item('cruiseUseMapSpeed', '有效地图提示速度作为上限', '纵向', True, storage='control', requires='long', description='取巡航设定与有效地图提示速度的较小值。无有效地图数据时使用巡航；没有接入原车高德路线。'),
  item('blinkerIntentMode', '转向灯意图模式', '变道', 0, 0, 2, storage='control', choices={0:'按低速阈值自动选择',1:'明确变道',2:'明确转弯'}, description='依据持续的左右转向灯状态和当前选择识别意图，不再按闪烁次数分类。变道/转弯仍受原有车速、方向盘确认、盲区、制动与接管保护约束。'),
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
  item("AutoLaneChangeTimer", "打灯变道方式", "变道", 0, -1, 5, choices={-1:"关闭", 0:"轻推方向盘确认", 1:"自动（无附加延时）", 2:"自动（延时0.5秒）", 3:"自动（延时1秒）", 4:"自动（延时2秒）", 5:"自动（延时3秒）"}, description="车速达到10公里/小时且横向接管、有效CAN和盲区检查通过后，自动档按设定延时申请变道，不再要求轻推。驾驶员反向转向、制动、数据失效或盲区占用会阻断本轮；转弯确认独立保留。"),
  item("AutoLaneChangeBsmDelay", "盲区清空后附加等待", "变道", False, requires="bsm", description="此开关只控制附加等待，不关闭盲区阻断保护。"),
  item("accelResponse", "跟车加速响应", "纵向", CONTROL_DEFAULTS["accelResponse"], CONTROL_LIMITS["accelResponse"][0], CONTROL_LIMITS["accelResponse"][1], .1, storage="control", requires="long", unit="倍", description="调节规划加速响应，范围1～10倍；最终加速度仍受原车辆上限、MPC停车、弯道和Panda安全约束，较大值可能更快达到原上限。"),
  item("opOnlyActivation", "OP独立激活（原车ACC不启动）", "纵向", True, storage="control", requires="long", restart=True, description="开启时，AP激活键只激活openpilot；Panda向原车摄像头转发的拨杆帧会清除ACC激活位，原车ACC不会先启动再退出。关闭后恢复共用按键，OP接管纵向时原车ACC仍可能退出。修改需重新进入行车或重启生效。"),
  item("radarVisionFallback", "OEM雷达无目标时使用视觉前车", "纵向", True, storage="control", requires="long", description="OEM摄像头报告清晰道路或前车超出其约119米量程时，用模型视觉前车回退；OEM目标存在时仍以OEM目标为主。关闭后只使用OEM目标。视觉距离与OEM距离引用不同，需封闭场地确认。"),
  item("gasResponse", "正向油门输出补偿", "纵向", 1.0, .8, 1.3, .01, storage="control", requires="long", unit="倍", description="对正向加速控制输出作标定补偿；默认保持原值，原油门及加速度上限保留。不能替代坡道驻车，也不保证防溜车。"),
  item("launchAccelSlew", "起步正向加速爬升速度", "纵向", 2.0, .5, 5., .05, storage="control", requires="long", unit="米/秒³", description="调节原生停车释放后的加速度爬升；仍须等规划器撤销停车请求，不能跨越停车/制动限制或增加制动与油门重叠。"),
  item("brakeResponse", "制动响应", "纵向", 1.0, 1.0, 1.15, .01, storage="control", requires="long", unit="倍"),
  item("followStopDistanceMeters", "跟车停车距离参考", "纵向", 3.0, 3., 10., .1, storage="control", requires="long", unit="米", description="默认3米，APP可调3～10米；以原车视觉雷达测距为目标距离且不作偏移。它是舒适规划参考，危险区仍随车速和跟车时距增加，不能保证实际停车距离等于设置值。"),
  item("leadDistanceOffsetMeters", "原车测距补偿（已取消）", "纵向", 0.0, -5., 0., .1, storage="control", requires="gwm", unit="米", description="固定为0米。纵向和显示直接使用原车解码测距，旧的负补偿不再执行。"),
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
  item("GreenLightAlert", "绿灯模型通行意图与自动起步", "纵向", True, description="默认开启模型停车后的通行意图起步许可。需模型持续给出通行预测和正向规划加速度、有效车辆/CAN数据、检测到的雷达与模型前车均不在车前5米内、车辆静止且驾驶员未踩踏板，并由原生MPC确认不再停车；还需实验纵向模式、巡航目标和路径有效。只释放原生规划停车保持，不发送固定油门值，也不是独立灯色/行人分类器。"),
  item("greenLightResponseSeconds", "绿灯通行意图确认时间", "纵向", CONTROL_DEFAULTS["greenLightResponseSeconds"], CONTROL_LIMITS["greenLightResponseSeconds"][0], CONTROL_LIMITS["greenLightResponseSeconds"][1], .1, storage="control", requires="long", unit="秒", description="模型持续给出通行意图的确认时间，1～3秒；确认后只释放原生规划停车保持，不写入固定油门命令。"),
  item("LeadDepartAlert", "前车起步提醒", "纵向", False, description="沿用原生前车驶离提醒；提醒和实际纵向起步分别判断。"),
  item("SmartCruiseControlVision", "视觉弯道预测控速", "转弯", False, requires="long"),
  item("SmartCruiseControlMap", "地图弯道预测控速", "转弯", False, requires="map", description="本次按要求暂缓原车高德接入；离线包不提供有效地图预测数据。"),
  item("turnEntryLatAccel", "入弯提前减速阈值", "转弯", 1.3, .8, 1.6, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnEntryDecel", "入弯准备减速度", "转弯", 1.0, .4, 1.3, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnMaxLatAccel", "弯道目标横向加速度", "转弯", 2.0, 1.4, 2.0, .05, storage="control", unit="米/秒²", requires="long"),
  item("turnResponseDelay", "弯前减速响应预留时间", "转弯", .5, .2, 1.5, .05, storage="control", requires="long", unit="秒", description="增加预留时间可提前减速；不改变方向盘响应或硬件转向能力。"),
  item("turnPreviewSeconds", "弯道预测前视时间", "转弯", 4.0, 2., 6., .1, storage="control", requires="long", unit="秒"),
  item("turnGuardEnabled", "转弯前车丢失加速保护", "转弯", False, storage="turn", requires="long", description="复用 V3.2.8 已有保护：转弯中前车丢失时限制加速。"),
  item("LaneTurnDesire", "低速打灯转弯意图", "转弯", False, description="依据持续转向灯状态及当前意图模式识别转弯，不再依据闪烁次数。仍需原有车速、同向确认和盲区保护；回正、反向接管、关灯或退出横向后清除。"),
  item("LaneTurnValue", "低速转弯意图最高车速", "转弯", 19.0, 5, 20, .5, unit="英里/小时"),
]
for _p in SCHEMA:
  if _p["storage"] == "control":
    # Keep non-degenerate slider ranges for APP 2.3.0; the offset remains fixed.
    if _p['key'] not in FIXED_CONTROL_VALUES:
      _p["min"], _p["max"] = CONTROL_LIMITS[_p["key"]]
    _p["default"] = CONTROL_DEFAULTS[_p["key"]]

SCHEMA_BY_KEY = {p["key"]: p for p in SCHEMA}
SPECIAL_FILES = {"stop": Path("/data/params/stop_margin_sp/Meters"), "turn": Path("/data/params/turn_guard_sp/Enabled")}


def control_path(params):
  return Path(params.get_param_path()).parent / "zhpilot_app/control.json"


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


def read_values(params):
  try:
    control = json.loads(control_path(params).read_text(encoding="utf-8"))
    if not isinstance(control, dict):
      control = {}
  except (OSError, ValueError):
    control = {}
  control = normalize_control_values(control)
  values = {}
  for p in SCHEMA:
    try:
      if p["storage"] == "control":
        value = control.get(p["key"], p["default"])
      elif p["storage"] in SPECIAL_FILES:
        raw = SPECIAL_FILES[p["storage"]].read_text().strip()
        value = raw == "1" if p["type"] == "bool" else float(raw)
      else:
        if p["key"] == "GreenLightAlert":
          from openpilot.common.zhpilot_green_start import defaulted_bool
          value = defaulted_bool(params.get(p["key"]), p["default"])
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
    if p['key'] in FIXED_CONTROL_VALUES:
      reason = '测距补偿固定为0米；跟停距离使用上方可调参考值'
    effective_note = ""
    if p['key'].startswith('TorqueParamsOverride') and p['key'] != 'TorqueParamsOverrideEnabled' and not values['TorqueParamsOverrideEnabled']:
      effective_note = "当前固定扭矩参数未启用；数值保存不代表已用于转向控制。"
    elif p['key'].startswith('turn') and p['storage']=='control' and not values['SmartCruiseControlVision']:
      effective_note = "当前视觉弯道控速关闭；开启后才使用此数值。"
    elif p['key']=='DynamicExperimentalControl' and not values['ExperimentalMode']:
      effective_note = "当前实验纵向总开关关闭，动态实验模式不会介入。"
    if p["key"] in ("followStandardMeters", "followRelaxedMeters", "followAggressiveMeters"):
      effective_note = "偏好值；不会缩短高速原有时距。实时状态显示当前同速前车的舒适目标。" if values["followDistanceEnabled"] else "当前间距偏好开关关闭，继续使用原有跟车时距。"
    if p['key']=='followStopDistanceMeters':
      from openpilot.common.zhpilot_candidate4 import stop_distance_policy
      policy=stop_distance_policy(values)
      effective_note=f"APP设定 {policy['requestedStopGapMeters']:.1f} 米；MPC舒适参考 {policy['rawStopTargetMeters']:.1f} 米。"+policy['stopCalibrationNote']
    if p['key']=='leadDistanceOffsetMeters':
      effective_note='测距补偿已取消：显示和纵向跟车使用同一原车原始距离；旧负补偿不执行。'
    if p['key']=='blinkerIntentMode' and int(values['blinkerIntentMode']) == 2:
      effective_note='已启用转弯意图。变道按“打灯变道方式”执行；选择延时自动变道不再要求轻推。转弯仍需同向确认、车速达标且盲区无阻挡。'
    if p['key'] in ('AutoLaneChangeTimer','blinkerIntentMode') and values['BlinkerPauseLateralControl']:
      effective_note += ' 当前“打灯时暂停低速横向”开启，低于其阈值会暂停横向并阻断变道/转弯。'
    schema.append(p | {"editable": not reason, "reason": reason, "effectiveNote": effective_note})
  return {"ok": True, "schemaVersion": SCHEMA_VERSION, "schema": schema, "values": values, "capabilities": caps,
          "candidateProfile": candidate5_profile(),
          "note": "参数保存后会核对持久值；读取实时状态可确认控制进程是否读到文件参数。标注下次启动的项目需手动重启。"}


def candidate5_profile():
  profile = json.loads(Path(__file__).with_name('zhpilot_candidate5_profile.json').read_text(encoding='utf-8'))
  return {"name": profile['name'], "note": profile['note'],
          "values": {key: validate(SCHEMA_BY_KEY[key], value) for key, value in profile['values'].items()}}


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
    fixed_unchanged = key in FIXED_CONTROL_VALUES and value == FIXED_CONTROL_VALUES[key] and not isinstance(value, bool)
    if not p["editable"] and not fixed_unchanged:
      raise ValueError(p["title"] + "：" + p["reason"])
    checked[key] = validate(p, value)
  combined = current["values"] | checked
  # Explicit turn intent needs the existing low-speed turn feature enabled.
  if combined.get("blinkerIntentMode") == 2 and not combined.get("LaneTurnDesire"):
    p = editable["LaneTurnDesire"]
    if not p["editable"]:
      raise ValueError("低速转弯功能不可用：" + p["reason"])
    checked["LaneTurnDesire"] = True
    combined["LaneTurnDesire"] = True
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
  if any(editable[k]["storage"] == "control" for k in checked):
    controls = {k: combined[k] for k in CONTROL_DEFAULTS if k in combined}
    controls['distanceConventionVersion'] = 3
    controls['_blinkerIntentPatternMigrationVersion'] = 2
    atomic_write(control_path(params), json.dumps(normalize_control_values(controls), ensure_ascii=False) + "\n")
  persisted = read_values(params)
  if any(persisted[k] != value for k,value in checked.items()):
    raise ValueError("写后读取核对失败，请重新读取设备参数")
  return {"ok": True, "applied": checked, "restartRequired": any(editable[k]["restart"] for k in checked),
          "values": persisted, "persistenceVerified": True,
          "message": "已保存并通过写后核对；请读取实时状态确认运行进程已读取。"}
