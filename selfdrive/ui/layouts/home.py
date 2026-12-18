"""zhpilot big-screen home — bright, function-first dashboard.

Replaces the comma-prime / pairing upsell with a live system board and
functional quick actions. Update / alert panels are retained.
Big-UI only; small screen (mici) untouched.
"""
import time
import pyray as rl
from collections.abc import Callable
from enum import IntEnum
from openpilot.common.params import Params
from openpilot.system.hardware import HARDWARE
from openpilot.selfdrive.ui.widgets.offroad_alerts import UpdateAlert, OffroadAlert
from openpilot.selfdrive.ui.widgets.exp_mode_button import ExperimentalModeButton
from openpilot.selfdrive.ui.layouts.zh_theme import Zh, card, chip, text, kicker, title, ZhButton
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.lib.multilang import tr, trn
from openpilot.system.ui.widgets import Widget
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.athena import ZHPILOT_OFFLINE
from cereal import log

HEADER_HEIGHT = 96
CONTENT_MARGIN = Zh.MARGIN
SPACING = Zh.GAP
RIGHT_COLUMN_WIDTH = 620
REFRESH_INTERVAL = 5.0


class HomeLayoutState(IntEnum):
  HOME = 0
  UPDATE = 1
  ALERTS = 2


def _platform_name() -> str:
  t = HARDWARE.get_device_type()
  return {"tici": "comma C3X", "tizi": "comma C3X", "pc": "PC / macOS"}.get(t, t.upper())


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
    self.update_notif_rect = rl.Rectangle(0, 0, 220, HEADER_HEIGHT - 20)
    self.alert_notif_rect = rl.Rectangle(0, 0, 240, HEADER_HEIGHT - 20)

    self._exp_mode_button = ExperimentalModeButton()
    self._btn_settings = ZhButton(tr("设置"), primary=True)
    self._btn_update = ZhButton(tr("检查更新"))
    self._btn_docs = ZhButton(tr("文档与反馈"))
    self._child(self._exp_mode_button)
    self._child(self._btn_settings)
    self._child(self._btn_update)
    self._child(self._btn_docs)
    self._setup_callbacks()

  def show_event(self):
    super().show_event()
    self._exp_mode_button.show_event()
    self.last_refresh = time.monotonic()
    self._refresh()

  def _setup_callbacks(self):
    self.update_alert.set_dismiss_callback(lambda: self._set_state(HomeLayoutState.HOME))
    self.offroad_alert.set_dismiss_callback(lambda: self._set_state(HomeLayoutState.HOME))
    self._exp_mode_button.set_click_callback(lambda: self.settings_callback() if self.settings_callback else None)
    self._btn_settings.set_click_callback(lambda: self.settings_callback() if self.settings_callback else None)
    self._btn_update.set_click_callback(lambda: self._set_state(HomeLayoutState.UPDATE))
    self._btn_docs.set_click_callback(lambda: self.settings_callback() if self.settings_callback else None)

  def set_settings_callback(self, callback: Callable):
    self.settings_callback = callback

  def _set_state(self, state: HomeLayoutState):
    if state != self.current_state:
      if state == HomeLayoutState.HOME:
        self._exp_mode_button.show_event()
      if state in self._layout_widgets:
        self._layout_widgets[state].show_event()
      if self.current_state in self._layout_widgets:
        self._layout_widgets[self.current_state].hide_event()
    self.current_state = state

  def _render(self, rect: rl.Rectangle):
    rl.draw_rectangle_rec(self._rect, Zh.BG)
    now = time.monotonic()
    if now - self.last_refresh >= REFRESH_INTERVAL:
      self._refresh()
      self.last_refresh = now
    self._render_header()
    if self.current_state == HomeLayoutState.HOME:
      self._render_home_content()
    elif self.current_state == HomeLayoutState.UPDATE:
      self.update_alert.render(self.content_rect)
    elif self.current_state == HomeLayoutState.ALERTS:
      self.offroad_alert.render(self.content_rect)

  def _update_state(self):
    self.header_rect = rl.Rectangle(self._rect.x + CONTENT_MARGIN, self._rect.y + CONTENT_MARGIN,
                                    self._rect.width - 2 * CONTENT_MARGIN, HEADER_HEIGHT)
    cy = self._rect.y + CONTENT_MARGIN + HEADER_HEIGHT + SPACING
    ch = self._rect.height - 2 * CONTENT_MARGIN - HEADER_HEIGHT - SPACING
    self.content_rect = rl.Rectangle(self._rect.x + CONTENT_MARGIN, cy, self._rect.width - 2 * CONTENT_MARGIN, ch)
    lw = self.content_rect.width - RIGHT_COLUMN_WIDTH - SPACING
    self.left_rect = rl.Rectangle(self.content_rect.x, self.content_rect.y, lw, self.content_rect.height)
    self.right_rect = rl.Rectangle(self.content_rect.x + lw + SPACING, self.content_rect.y,
                                   RIGHT_COLUMN_WIDTH, self.content_rect.height)
    self.update_notif_rect.x = self.header_rect.x + self.header_rect.width - self.update_notif_rect.width - (self.alert_notif_rect.width + SPACING if self.alert_count else 0)
    self.update_notif_rect.y = self.header_rect.y + 10
    self.alert_notif_rect.x = self.header_rect.x + self.header_rect.width - self.alert_notif_rect.width
    self.alert_notif_rect.y = self.header_rect.y + 10

  def _handle_mouse_release(self, mouse_pos: MousePos):
    super()._handle_mouse_release(mouse_pos)
    if self.update_available and rl.check_collision_point_rec(mouse_pos, self.update_notif_rect):
      self._set_state(HomeLayoutState.UPDATE)
    elif self.alert_count > 0 and rl.check_collision_point_rec(mouse_pos, self.alert_notif_rect):
      self._set_state(HomeLayoutState.ALERTS)

  def _render_header(self):
    # brand + version (left)
    br = rl.Rectangle(self.header_rect.x, self.header_rect.y, self.header_rect.width, self.header_rect.height)
    title(br, "zhpilot", 60)
    vr = rl.Rectangle(self.header_rect.x + 260, self.header_rect.y, self.header_rect.width - 260, self.header_rect.height)
    text(vr, self._version_text, 30, Zh.TXT3, FontWeight.MEDIUM)
    if self.update_available:
      chip(self.update_notif_rect, tr("UPDATE"), Zh.WHITE, Zh.ACC if self.current_state != HomeLayoutState.UPDATE else Zh.ACC2, 30)
    if self.alert_count > 0:
      chip(self.alert_notif_rect, trn("{} ALERT", "{} ALERTS", self.alert_count).format(self.alert_count), Zh.WHITE, Zh.RED, 30)

  def _render_home_content(self):
    self._render_system_board()
    self._render_actions()

  def _metrics(self):
    sm = ui_state.sm
    ds = sm["deviceState"] if sm.alive.get("deviceState") else None
    thermal = ds.thermalStatus if ds else log.DeviceState.ThermalStatus.ok
    net = ds.networkType.raw if ds else log.DeviceState.NetworkType.none
    panda_ok = ui_state.panda_type != log.PandaState.PandaType.unknown
    car = ui_state.CP.carFingerprint if ui_state.CP else None
    onroad = ui_state.started
    return [
      (tr("平台"), _platform_name(), Zh.ACC, Zh.ACC_DIM),
      (tr("车辆"), (car or (tr("在线") if panda_ok else tr("未连接"))), Zh.GREEN if panda_ok else Zh.AMBER, Zh.GREEN_DIM if panda_ok else Zh.AMBER_DIM),
      (tr("温度"), tr("良好") if thermal == log.DeviceState.ThermalStatus.ok else tr("偏高"), Zh.GREEN if thermal == log.DeviceState.ThermalStatus.ok else Zh.RED, Zh.GREEN_DIM if thermal == log.DeviceState.ThermalStatus.ok else Zh.RED_DIM),
      (tr("网络"), {0: "--", 1: "Wi-Fi", 2: "ETH", 3: "2G", 4: "3G", 5: "LTE", 6: "5G"}.get(net, "--"), Zh.TXT2, Zh.PANEL2),
      (tr("相机 / 模型"), tr("运行中") if onroad else tr("待启动"), Zh.GREEN if onroad else Zh.TXT3, Zh.GREEN_DIM if onroad else Zh.PANEL2),
      (tr("云服务"), tr("离线"), Zh.TXT2, Zh.PANEL2),
    ]

  def _render_system_board(self):
    card(self.left_rect)
    pad = 40
    inner = rl.Rectangle(self.left_rect.x + pad, self.left_rect.y + pad, self.left_rect.width - 2 * pad, self.left_rect.height - 2 * pad)
    kicker(rl.Rectangle(inner.x, inner.y, inner.width, 40), "SYSTEM · LIVE")
    title(rl.Rectangle(inner.x, inner.y + 44, inner.width, 70), tr("系统状态"), 52)
    sub = tr("行驶中") if ui_state.started else (tr("点火 · 待命") if ui_state.ignition else tr("准备就绪"))
    chip(rl.Rectangle(inner.x, inner.y + 130, 240, 56), sub, Zh.GREEN if ui_state.started else Zh.ACC, Zh.GREEN_DIM if ui_state.started else Zh.ACC_DIM, 30)

    # metric grid 2 cols x 3 rows
    gy = inner.y + 220
    gh = inner.height - 220
    rows, cols = 3, 2
    cw = (inner.width - SPACING) / cols
    rh = (gh - SPACING * (rows - 1)) / rows
    for i, (label, value, fg, bg) in enumerate(self._metrics()):
      r, c = divmod(i, cols)
      tile = rl.Rectangle(inner.x + c * (cw + SPACING), gy + r * (rh + SPACING), cw, rh)
      rl.draw_rectangle_rounded(tile, 0.12, 10, Zh.BG)
      rl.draw_rectangle_rounded_lines_ex(tile, 0.12, 10, 2, Zh.LINE_SOFT)
      text(rl.Rectangle(tile.x + 28, tile.y + 20, tile.width - 56, 36), label, 26, Zh.TXT3, FontWeight.MEDIUM)
      text(rl.Rectangle(tile.x + 28, tile.y + 56, tile.width - 56, tile.height - 76), value, 40, Zh.TXT, FontWeight.SEMI_BOLD)
      dot = rl.Rectangle(tile.x + tile.width - 44, tile.y + 26, 18, 18)
      rl.draw_rectangle_rounded(dot, 0.5, 8, fg)

  def _render_actions(self):
    x, y, w = self.right_rect.x, self.right_rect.y, self.right_rect.width
    bh = 110
    self._btn_settings.render(rl.Rectangle(x, y, w, bh)); y += bh + SPACING
    self._btn_update.render(rl.Rectangle(x, y, w, bh)); y += bh + SPACING
    self._exp_mode_button.render(rl.Rectangle(x, y, w, bh)); y += bh + SPACING
    self._btn_docs.render(rl.Rectangle(x, y, w, bh)); y += bh + SPACING
    note_h = self.right_rect.bottom - y if hasattr(self.right_rect, 'bottom') else self.right_rect.y + self.right_rect.height - y
    note = rl.Rectangle(x, y, w, max(note_h, 120))
    card(note, fill=Zh.ACC_DIM, border=False)
    text(rl.Rectangle(note.x + 32, note.y + 24, note.width - 64, 40), tr("离线优先 · 社区开源"), 32, Zh.ACC2, FontWeight.SEMI_BOLD)
    text(rl.Rectangle(note.x + 32, note.y + 72, note.width - 64, note.height - 96),
         tr("无会员 · 无配对 · 数据本地。基于 openpilot / sunnypilot。"), 26, Zh.TXT2, FontWeight.NORMAL)

  def _refresh(self):
    self._version_text = self._get_version_text()
    update_available = self.update_alert.refresh()
    alert_count = self.offroad_alert.refresh()
    alerts_present = alert_count > 0
    if not update_available and not alerts_present:
      self._set_state(HomeLayoutState.HOME)
    elif update_available and ((not self._prev_update_available) or (not alerts_present and self.current_state == HomeLayoutState.ALERTS)):
      self._set_state(HomeLayoutState.UPDATE)
    elif alerts_present and ((not self._prev_alerts_present) or (not update_available and self.current_state == HomeLayoutState.UPDATE)):
      self._set_state(HomeLayoutState.ALERTS)
    self.update_available = update_available
    self.alert_count = alert_count
    self._prev_update_available = update_available
    self._prev_alerts_present = alerts_present

  def _get_version_text(self) -> str:
    description = self.params.get("UpdaterCurrentDescription")
    return description or ""