"""
停车提前量（Stop Margin）：红绿灯 / 停止线前，模型决定停车时把停车点往前挪一点。

问题：前方没有车时，blended（模型控制）停车由模型的 desiredAcceleration 决定，
用户实测在红绿灯前稳定越过停止线约半个车身。

第 3 版（修正第 1 版“快到点时一脚刹停”）：
- 按“停在模型停车点前 MARGIN 米”算所需减速度，但只允许比模型多减一点（EXTRA_MAX，低速更少），
  多减的量按 JERK 斜率慢慢加上、慢慢放掉；
- 提前发现停车时整段温和多减，能提前约 MARGIN 米；发现得晚就少提前一点，绝不为了凑够 2 米而急刹。
只调减速度：不改 shouldStop，不保持停车，不限制起步。

只在以下情况生效：纵向在控、blended 模式、模型轨迹以停车结束、停车点 90 m 内、
车速 70 km/h 以下、前方没有离停车点很近的前车（跟车停车交给原逻辑和拟人停车）。

开关：/data/params/stop_margin_sp/Meters  提前量（米），0 = 关；文件不存在时用缺省 2.0
"""
import math


PARAM_FILE = '/data/params/stop_margin_sp/Meters'
DEFAULT_MARGIN = 2.0
MAX_MARGIN = 4.0
V_STOP = 0.3            # 轨迹速度低于它算"停住"；车速低于它不处理
V_MAX = 70. / 3.6       # 以上不处理
D_MAX = 90.             # 模型停车点在这个距离内才处理
A_MIN = -2.5            # 最大减速
EXTRA_MAX = 0.6         # 最多比模型多减这么多 m/s²
EXTRA_LOW = 0.3         # 2 m/s 以下最多多减这么多
JERK = 1.0              # 多减量的变化斜率 m/s³（慢加慢放）
D_EFF_MIN = 0.3
LEAD_GAP = 8.           # 前车在停车点前方这么近以内 → 跟车停车，不处理
CONFIRM_T = 0.3         # 模型连续这么久都计划停车才生效


def planned_stop(vx, px):
  """模型计划的停车位置（米）。轨迹末端没停住返回 None。"""
  n = min(len(vx), len(px))
  if (n < 2 or len(vx) != len(px) or not all(math.isfinite(v) for v in (*vx, *px)) or
      any(px[i] < px[i - 1] for i in range(1, n)) or vx[n - 1] >= V_STOP):
    return None
  i = n - 1
  while i > 0 and vx[i - 1] < V_STOP:
    i -= 1
  if i == 0:
    return float(px[0])
  f = (vx[i - 1] - V_STOP) / max(vx[i - 1] - vx[i], 1e-3)
  return float(px[i - 1] + f * (px[i] - px[i - 1]))


def read_margin(path=PARAM_FILE):
  try:
    with open(path) as f:
      value = float(f.read().strip())
      return min(max(value, 0.), MAX_MARGIN) if math.isfinite(value) else DEFAULT_MARGIN
  except (OSError, ValueError):
    return DEFAULT_MARGIN


class StopMargin:
  def __init__(self, dt=.05, param_file=PARAM_FILE, margin=None):
    self.dt = dt
    self.param_file = param_file
    self.margin = read_margin(param_file) if margin is None else margin
    self._reread = 0.
    self._confirm = 0.
    self.active = False
    self.d_stop = None
    self.a_req = None
    self.extra = 0.

  def update(self, v_ego, model_vx, model_px, a_target, *, blended, long_active, lead_status=False, lead_d=None,
             red_light_only=False, red_light_confirmed=False):
    """返回调整后的 a_target：只会更小（多减速，且多减的量有上限、有斜率），其他一概不动。"""
    self._reread -= self.dt
    if self._reread <= 0. and self.param_file:
      self._reread = 5.
      self.margin = read_margin(self.param_file)
    self.active = False
    self.a_req = None
    if not long_active or not blended or self.margin <= 0.:
      self.d_stop = None
      self._confirm = self.extra = 0.
      return a_target
    signal_allowed = not red_light_only or red_light_confirmed is True
    self.d_stop = d = planned_stop(model_vx, model_px) if signal_allowed else None
    want = 0.
    if (d is None or not (0. <= d <= D_MAX) or not (V_STOP <= v_ego <= V_MAX) or
        (lead_status and lead_d is not None and lead_d < d + LEAD_GAP)):
      self._confirm = 0.
    else:
      self._confirm += self.dt
      if self._confirm >= CONFIRM_T:
        self.a_req = max(-v_ego * v_ego / (2. * max(d - self.margin, D_EFF_MIN)), A_MIN)
        cap = EXTRA_LOW if v_ego < 2. else EXTRA_MAX
        want = max(min(self.a_req - a_target, 0.), -cap)
    # 多减量慢加慢放（不在原逻辑上叠出急刹，也不突然松开）
    step = JERK * self.dt
    self.extra = min(max(want, self.extra - step), self.extra + step)
    # A_MIN bounds only this correction. Always preserve stronger MPC/model braking.
    adjusted = min(a_target, max(a_target + self.extra, A_MIN))
    self.active = adjusted < a_target - 1e-3
    return adjusted
