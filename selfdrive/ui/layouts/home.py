"""zhpilot big-screen home — bright, polished, function-first dashboard.

No membership / pairing / upsell. Live system board + functional quick actions.
Big-UI only; small screen (mici) untouched.
"""
import time
import pyray as rl
from collections.abc import Callable
from enum import IntEnum
from openpilot.common.params import Params
from openpilot.system.hardware import HARDWARE
from openpilot.selfdrive.ui.widgets.offroad_alerts import UpdateAlert, OffroadAlert
from openpilot.selfdrive.ui.layouts.zh_theme import (Zh, card, chip, text, kicker, title, icon, logo,
                                                    switch, ZhButton)
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.lib.multilang import tr, trn
from openpilot.system.ui.widgets import Widget
from openpilot.selfdrive.ui.ui_state import ui_state
from cereal import log

HEADER_HEIGHT = 110
MARGIN = Zh.MARGIN
GAP = Zh.GAP
RIGHT_W = 600
REFRESH_INTERVAL = 5.0


class HomeLayoutState(IntEnum):
  HOME = 0
  UPDATE = 1
  ALERTS = 2


def _platform_name():
  return {"tici": "comma C3X", "tizi": "comma C3X", "pc": "macOS / PC"}.get(HARDWARE.get_device_type(), "PC")


def _car_name():
  cp = ui_state.CP
  if not cp:
    return tr("在线") if ui_state.panda_type != log.PandaState.PandaType.unknown else tr("未连接")
  return {"GWM_TANK_500": "TANK 500", "GWM_HAVAL_RAPTOR_23_24": "HAVAL RAPTOR",
          "GWM_HAVAL_DG": "HAVAL DG", "GWM_HAVAL_H6_PHEV_2024": "H6 PHEV",
          "GWM_HAVAL_H6_PHEV19_MK4": "H6 PHEV19"}.get(cp.carFingerprint, cp.carFingerprint)


class _ExpToggle(Widget):
  """Clean bright toggle for experimental / chill mode (replaces garish gradient)."""
  def __init__(self):
    super().__init__()
    self.params = Params()

  def _render(self, rect):
    on = self.params.get_bool("ExperimentalMode")
    card(rect, fill=Zh.PANEL)
    icon("car", rect.x + 56, rect.y + rect.height / 2, 48, Zh.ACC if on else Zh.TXT2)
    text(rl.Rectangle(rect.x + 104, rect.y + 22, rect.width - 260, 44),
         tr("实验模式") if on else tr("安稳模式"), 36, Zh.TXT, FontWeight.SEMI_BOLD)
    text(rl.Rectangle(rect.x + 104, rect.y + 66, rect.width - 260, 36),
         tr("更积极的驾驶风格") if on else tr("平稳舒适 · 推荐"), 25, Zh.TXT3)
    sw = rl.Rectangle(rect.x + rect.width - 130, rect.y + rect.height / 2 - 30, 96, 60)
    switch(sw, on)

  def _handle_mouse_release(self, mouse_pos):
    super()._handle_mouse_release(mouse_pos)
    self.params.put_bool("ExperimentalMode", not self.params.get_bool("ExperimentalMode"))


class HomeLayout(Widget):
  def __init__(self):
    super().__init__()
    self.params = Params()
    self.update_alert = UpdateAlert()
    self.offroad_alert = OffroadAlert()
    self._layout_widgets = {HomeLayoutState.UPDATE: self.update_alert, HomeLayoutState.ALERTS: self.offroad_alert}
    self.current_state = HomeLayoutState.HOME
    self.last_refresh = 0
    self.settings_callback: Callable[[], None] | None = None
    self.update_available = False
    self.alert_count = 0
    self._version_text = ""
    self._prev_update_available = False
    self._prev_alerts_present = False

    self.header_rect = rl.Rectangle(0, 0, 0, 0)
    self.content_rect = rl.Rectangle(0, 0, 0, 0)
    self.left_rect = rl.Rectangle(0, 0, 0, 0)
    self.right_rect = rl.Rectangle(0, 0, 0, 0)
    self.update_notif_rect = rl.Rectangle(0, 0, 200, 64)
    self.alert_notif_rect = rl.Rectangle(0, 0, 220, 64)

    self._exp = self._child(_ExpToggle())
    self._btn_settings = self._child(ZhButton(tr("设置"), primary=True, icon_name="gear"))
    self._btn_update = self._child(ZhButton(tr("检查更新"), icon_name="update"))
    self._btn_docs = self._child(ZhButton(tr("文档与反馈"), icon_name="doc"))
    self._setup_callbacks()

  def show_event(self):
    super().show_event()
    self.last_refresh = time.monotonic()
    self._refresh()

  def _setup_callbacks(self):
    self.update_alert.set_dismiss_callback(lambda: self._set_state(HomeLayoutState.HOME))
    self.offroad_alert.set_dismiss_callback(lambda: self._set_state(HomeLayoutState.HOME))
    self._btn_settings.set_click_callback(lambda: self.settings_callback() if self.settings_callback else None)
    self._btn_update.set_click_callback(lambda: self._set_state(HomeLayoutState.UPDATE))
    self._btn_docs.set_click_callback(lambda: self.settings_callback() if self.settings_callback else None)

  def set_settings_callback(self, callback):
    self.settings_callback = callback

  def _set_state(self, state):
    if state != self.current_state:
      if state in self._layout_widgets:
        self._layout_widgets[state].show_event()
      if self.current_state in self._layout_widgets:
        self._layout_widgets[self.current_state].hide_event()
    self.current_state = state

  def _render(self, rect):
    rl.draw_rectangle_rec(self._rect, Zh.BG)
    now = time.monotonic()
    if now - self.last_refresh >= REFRESH_INTERVAL:
      self._refresh()
      self.last_refresh = now
    self._render_header()
    if self.current_state == HomeLayoutState.HOME:
      self._render_board()
      self._render_rail()
    elif self.current_state == HomeLayoutState.UPDATE:
      self.update_alert.render(self.content_rect)
    else:
      self.offroad_alert.render(self.content_rect)

  def _update_state(self):
    self.header_rect = rl.Rectangle(self._rect.x + MARGIN, self._rect.y + MARGIN - 10,
                                    self._rect.width - 2 * MARGIN, HEADER_HEIGHT)
    cy = self._rect.y + MARGIN + HEADER_HEIGHT + GAP
    ch = self._rect.height - 2 * MARGIN - HEADER_HEIGHT - GAP
    self.content_rect = rl.Rectangle(self._rect.x + MARGIN, cy, self._rect.width - 2 * MARGIN, ch)
    lw = self.content_rect.width - RIGHT_W - GAP
    self.left_rect = rl.Rectangle(self.content_rect.x, self.content_rect.y, lw, self.content_rect.height)
    self.right_rect = rl.Rectangle(self.content_rect.x + lw + GAP, self.content_rect.y, RIGHT_W, self.content_rect.height)
    self.update_notif_rect.x = self.header_rect.x + self.header_rect.width - 200 - (220 + GAP if self.alert_count else 0)
    self.update_notif_rect.y = self.header_rect.y + 20
    self.alert_notif_rect.x = self.header_rect.x + self.header_rect.width - 220
    self.alert_notif_rect.y = self.header_rect.y + 20

  def _handle_mouse_release(self, mouse_pos):
    super()._handle_mouse_release(mouse_pos)
    if self.update_available and rl.check_collision_point_rec(mouse_pos, self.update_notif_rect):
      self._set_state(HomeLayoutState.UPDATE)
    elif self.alert_count > 0 and rl.check_collision_point_rec(mouse_pos, self.alert_notif_rect):
      self._set_state(HomeLayoutState.ALERTS)

  def _render_header(self):
    r = self.header_rect
    logo(r.x + 30, r.y + r.height / 2 - 6, 64, Zh.ACC)
    text(rl.Rectangle(r.x + 80, r.y, 300, r.height), "zhpilot", 62, Zh.TXT, FontWeight.BOLD)
    text(rl.Rectangle(r.x + 330, r.y, r.width - 700, r.height), self._version_text, 28, Zh.TXT3, FontWeight.MEDIUM)
    # right: status + clock
    state = tr("行驶中") if ui_state.started else (tr("点火待命") if ui_state.ignition else tr("准备就绪"))
    fg, bg = (Zh.GREEN, Zh.GREEN_DIM) if ui_state.started else (Zh.ACC, Zh.ACC_DIM)
    chip(rl.Rectangle(r.x + r.width - 470, r.y + 20, 200, 64), state, fg, bg, 28)
    text(rl.Rectangle(r.x + r.width - 250, r.y, 250, r.height), time.strftime("%H:%M"), 44, Zh.TXT2,
         FontWeight.SEMI_BOLD, align=rl.GuiTextAlignment.TEXT_ALIGN_RIGHT)
    if self.update_available:
      chip(self.update_notif_rect, tr("UPDATE"), Zh.WHITE, Zh.ACC, 28)
    if self.alert_count > 0:
      chip(self.alert_notif_rect, trn("{} ALERT", "{} ALERTS", self.alert_count).format(self.alert_count), Zh.WHITE, Zh.RED, 28)

  def _metrics(self):
    sm = ui_state.sm
    ds = sm["deviceState"] if sm.alive.get("deviceState") else None
    thermal_ok = (ds.thermalStatus == log.DeviceState.ThermalStatus.ok) if ds else True
    net = ds.networkType.raw if ds else 0
    panda_ok = ui_state.panda_type != log.PandaState.PandaType.unknown
    onroad = ui_state.started
    return [
      ("chip", tr("平台"), _platform_name(), Zh.ACC, Zh.ACC_DIM, True),
      ("car", tr("车辆"), _car_name(), Zh.GREEN if panda_ok else Zh.AMBER, Zh.GREEN_DIM if panda_ok else Zh.AMBER_DIM, panda_ok),
      ("temp", tr("温度"), tr("良好") if thermal_ok else tr("偏高"), Zh.GREEN if thermal_ok else Zh.RED, Zh.GREEN_DIM if thermal_ok else Zh.RED_DIM, thermal_ok),
      ("wifi", tr("网络"), {0: "--", 1: "Wi-Fi", 2: "ETH", 5: "LTE", 6: "5G"}.get(net, "--"), Zh.TXT2, Zh.PANEL2, net > 0),
      ("camera", tr("相机 / 模型"), tr("运行中") if onroad else tr("待启动"), Zh.GREEN if onroad else Zh.TXT3, Zh.GREEN_DIM if onroad else Zh.PANEL2, onroad),
      ("cloud", tr("云服务"), tr("离线 · 本地"), Zh.TXT2, Zh.PANEL2, True),
    ]

  def _render_board(self):
    card(self.left_rect)
    pad = 44
    ix = self.left_rect.x + pad
    iw = self.left_rect.width - 2 * pad
    kicker(rl.Rectangle(ix, self.left_rect.y + pad, iw, 36), "SYSTEM · LIVE")
    title(rl.Rectangle(ix, self.left_rect.y + pad + 40, iw, 72), tr("系统状态"), 56)
    gy = self.left_rect.y + pad + 140
    gh = self.left_rect.height - pad - 140 - pad
    rows, cols = 3, 2
    cw = (iw - GAP) / cols
    rh = (gh - GAP * (rows - 1)) / rows
    for i, (ic, label, value, fg, bg, ok) in enumerate(self._metrics()):
      r, c = divmod(i, cols)
      t = rl.Rectangle(ix + c * (cw + GAP), gy + r * (rh + GAP), cw, rh)
      rl.draw_rectangle_rounded(t, 0.12, 12, Zh.TILE)
      rl.draw_rectangle_rounded_lines_ex(t, 0.12, 12, 2, Zh.LINE_SOFT)
      it = rl.Rectangle(t.x + 26, t.y + (t.height - 84) / 2, 84, 84)
      rl.draw_rectangle_rounded(it, 0.24, 10, bg)
      icon(ic, it.x + 42, it.y + 42, 48, fg)
      tx = t.x + 134
      text(rl.Rectangle(tx, t.y + 26, t.width - 170, 34), label, 26, Zh.TXT3, FontWeight.MEDIUM)
      text(rl.Rectangle(tx, t.y + 62, t.width - 170, t.height - 84), value, 40, Zh.TXT, FontWeight.SEMI_BOLD)
      rl.draw_circle(int(t.x + t.width - 40), int(t.y + 40), 9, fg)

  def _render_rail(self):
    x, w = self.right_rect.x, self.right_rect.width
    y = self.right_rect.y
    kicker(rl.Rectangle(x, y, w, 36), "QUICK ACTIONS")
    y += 48
    bh = 108
    self._btn_settings.render(rl.Rectangle(x, y, w, bh)); y += bh + GAP
    self._btn_update.render(rl.Rectangle(x, y, w, bh)); y += bh + GAP
    self._btn_docs.render(rl.Rectangle(x, y, w, bh)); y += bh + GAP
    self._exp.render(rl.Rectangle(x, y, w, bh)); y += bh + GAP
    note = rl.Rectangle(x, y, w, self.right_rect.y + self.right_rect.height - y)
    card(note, fill=Zh.ACC_DIM, border=False)
    text(rl.Rectangle(note.x + 32, note.y + 26, note.width - 64, 44), tr("离线优先 · 社区开源"), 34, Zh.ACC2, FontWeight.SEMI_BOLD)
    text(rl.Rectangle(note.x + 32, note.y + 80, note.width - 64, 40), tr("无会员 · 无配对 · 数据本地"), 27, Zh.TXT2)
    text(rl.Rectangle(note.x + 32, note.y + 122, note.width - 64, 40), tr("基于 openpilot / sunnypilot"), 27, Zh.TXT2)

  def _refresh(self):
    self._version_text = self.params.get("UpdaterCurrentDescription") or ""
    ua = self.update_alert.refresh()
    ac = self.offroad_alert.refresh()
    ap = ac > 0
    if not ua and not ap:
      self._set_state(HomeLayoutState.HOME)
    elif ua and ((not self._prev_update_available) or (not ap and self.current_state == HomeLayoutState.ALERTS)):
      self._set_state(HomeLayoutState.UPDATE)
    elif ap and ((not self._prev_alerts_present) or (not ua and self.current_state == HomeLayoutState.UPDATE)):
      self._set_state(HomeLayoutState.ALERTS)
    self.update_available = ua
    self.alert_count = ac
    self._prev_update_available = ua
    self._prev_alerts_present = ap