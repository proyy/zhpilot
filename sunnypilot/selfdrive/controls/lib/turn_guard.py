"""
转弯中前车丢失保护（Turn Guard）

问题：路口转弯、匝道里前车突然消失（前车拐走 / 自己转弯雷达丢目标），ACC 只剩巡航速度约束，MPC 立刻给出最大加速度，车猛冲。

做法：大转角（路口、匝道）+ 前方没车或前车刚丢 → 限制加速；有前车照常跟车；只限制加速，不额外刹车。
  转弯判断：实际方向盘转角（扣零偏）和规划转角（模型未来 PLAN_T 秒内最急的曲率，按转向比和轴距换算成方向盘转角）
    - 进入：实际转角 >= ANGLE_ON 且最近 TREND_T 秒在持续扩大；或规划转角 >= ANGLE_ON
    - 退出：实际和规划都 < ANGLE_OFF，保持 OFF_T 秒
  限制（取最小）：
    - 转弯允许车速 v_allow = sqrt(AY_MAX / 曲率)，曲率取实际和规划里更急的；接近 v_allow 时加速度降到 0
    - 加速度爬坡：从生效时的加速度起按 JERK_ON 往上放，最多 A_TURN_MAX
  退出后按 JERK_OFF 把上限放开，不一下子放满。
开关：/data/params/turn_guard_sp/Enabled  1 开，其他或文件不存在 = 关（缺省关）；巡航页“转弯限速保护”
"""
import math
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld.constants import ModelConstants

PARAM_FILE = '/data/params/turn_guard_sp/Enabled'
ANGLE_ON = 30.0       # 度（方向盘）
ANGLE_OFF = 20.0
TREND_T = 0.3         # 秒，转角持续扩大判断窗
OFF_T = 0.5
PLAN_T = 2.0          # 规划看未来几秒
AY_MAX = 2.0          # 转弯允许横向加速度 m/s²
A_TURN_MAX = 1.0      # 转弯中加速度上限
JERK_ON = 0.8         # 生效时上限的爬坡 m/s³
JERK_OFF = 1.0        # 退出后上限放开的斜率
V_MAX = 20.0          # 车速 20 m/s 以上不处理
LEAD_D = 40.0         # 前车在这个距离内、跟了 LEAD_T 秒以上，消失才算“前车丢失”
LEAD_T = 1.0
LOSS_HOLD = 4.0       # 前车丢失后多少秒内算“前车刚丢”
LEAD_JUMP = 15.0      # 前车距离突然变远这么多也算丢失（换成远处目标）


class TurnGuard:
  def __init__(self, CP, dt=DT_MDL, param_file=PARAM_FILE):
    self.dt = dt
    self.param_file = param_file
    self.enabled = False
    self._param_cnt = 0
    self.steer_ratio = float(getattr(CP, 'steerRatio', 15.0) or 15.0)
    self.wheelbase = float(getattr(CP, 'wheelbase', 2.8) or 2.8)
    self.angle_on, self.angle_off = ANGLE_ON, ANGLE_OFF
    self.turn = False
    self.off_t = 0.0
    self.hist = []
    self.lead_t = 0.0
    self.lead_d = None
    self.loss_t = 99.0
    self.cap = None
    self.active = False
    self.reason = ''

  def _read_param(self):
    if self.param_file is None:
      return
    self._param_cnt -= 1
    if self._param_cnt > 0:
      return
    self._param_cnt = int(1.0 / self.dt)
    try:
      with open(self.param_file) as f:
        self.enabled = f.read().strip() == '1'
    except OSError:
      self.enabled = False

  def _curv_to_angle(self, k):
    return math.degrees(math.atan(k * self.wheelbase)) * self.steer_ratio

  def _angle_to_curv(self, a):
    return math.tan(math.radians(a / self.steer_ratio)) / self.wheelbase

  def planned_angle(self, model, v_ego):
    """模型未来 PLAN_T 秒内最急的转弯，换算成方向盘转角（度，取绝对值）"""
    if model is None:
      return 0.0, 0.0
    times = model.orientationRate.t if len(model.orientationRate.t) else ModelConstants.T_IDXS
    yaw, speed = model.orientationRate.z, model.velocity.x
    n = len(yaw)
    if (n < 2 or len(speed) != n or len(times) < n or
        not all(math.isfinite(v) for v in (*yaw, *speed, *times)) or
        any(times[i] <= times[i - 1] for i in range(1, n))):
      return 0.0, 0.0
    k = 0.0
    for t, yaw_rate, velocity in zip(times, yaw, speed, strict=False):
      if t > PLAN_T:
        break
      k = max(k, abs(yaw_rate) / max(velocity, 2.0))
    return self._curv_to_angle(k), k

  def update(self, v_ego, a_target, steer_deg, lead, model, long_active, gas_pressed):
    self._read_param()
    if not self.enabled or not long_active or gas_pressed:
      self._reset_soft()
      return a_target
    # 前车跟踪 / 丢失
    ls = bool(lead is not None and lead.status)
    d = float(lead.dRel) if ls else None
    if ls and d < LEAD_D and not (self.lead_d is not None and d > self.lead_d + LEAD_JUMP):
      self.lead_t += self.dt
      self.lead_d = d
      if self.loss_t < LOSS_HOLD and self.lead_t > LEAD_T:
        self.loss_t = 99.0
    else:
      if self.lead_t >= LEAD_T:
        self.loss_t = 0.0
      self.lead_t = 0.0
      self.lead_d = d if ls else None
      self.loss_t += self.dt
    no_lead = (not ls) or (d is not None and d >= LEAD_D)
    recent_loss = self.loss_t < LOSS_HOLD
    # 转弯判断
    ang = abs(float(steer_deg))
    self.hist.append(ang)
    nT = max(2, int(TREND_T / self.dt))
    self.hist = self.hist[-nT:]
    growing = len(self.hist) >= nT and all(self.hist[i + 1] >= self.hist[i] - 0.2 for i in range(len(self.hist) - 1)) and self.hist[-1] - self.hist[0] > 1.0
    pa, pk = self.planned_angle(model, v_ego)
    if not self.turn:
      if (ang >= self.angle_on and growing) or pa >= self.angle_on:
        self.turn = True
        self.off_t = 0.0
    else:
      if ang < self.angle_off and pa < self.angle_off:
        self.off_t += self.dt
        if self.off_t >= OFF_T:
          self.turn = False
      else:
        self.off_t = 0.0
    on = self.turn and v_ego < V_MAX and (no_lead or recent_loss)
    if on:
      k = max(self._angle_to_curv(ang), pk, 1e-4)
      v_allow = math.sqrt(AY_MAX / k)
      cap_v = max(0.0, min(A_TURN_MAX, (v_allow - v_ego) * 0.5))
      if self.cap is None:
        self.cap = max(0.0, min(a_target, cap_v))
      self.cap = min(cap_v, self.cap + JERK_ON * self.dt)
      self.reason = 'turn'
    elif self.cap is not None:
      self.cap += JERK_OFF * self.dt
      if self.cap >= max(a_target, A_TURN_MAX) + 0.5:
        self.cap = None
      self.reason = 'release'
    if self.cap is None:
      self.active = False
      return a_target
    out = min(a_target, max(self.cap, 0.0))
    self.active = out < a_target - 1e-3
    return out

  def _reset_soft(self):
    self.cap = None
    self.active = False
    self.turn = False
    self.hist = []
    self.off_t = self.lead_t = 0.
    self.lead_d = None
    self.loss_t = 99.
    self.reason = ''
