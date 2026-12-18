"""zhpilot big-screen home — bright precision cockpit.

Layout: brand header → hero (big model type + live road scene) → hairline
system-status strip → experimental toggle. No membership / pairing / upsell.
Big-UI only; small screen (mici) untouched.
"""
import time
import pyray as rl
from collections.abc import Callable
from enum import IntEnum
from openpilot.common.params import Params
from openpilot.system.hardware import HARDWARE
from openpilot.selfdrive.ui.widgets.offroad_alerts import UpdateAlert, OffroadAlert
from openpilot.selfdrive.ui.layouts.zh_theme import (Zh, a, card, chip, text, spaced, icon, logo,
                                                     switch, ZhButton, measure)
from openpilot.selfdrive.ui.layouts.zh_scene import draw_road_scene
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.lib.multilang import tr, trn
from openpilot.system.ui.widgets import Widget
from openpilot.selfdrive.ui.ui_state import ui_state
from cereal import log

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


def _state():
  if ui_state.started:
    return tr("行驶中"), Zh.GREEN, Zh.GREEN_DIM
  if ui_state.ignition:
    return tr("待命"), Zh.ACC, Zh.ACC_DIM
  return tr("准备就绪"), Zh.ACC, Zh.ACC_DIM


class _ExpToggle(Widget):
  """Clean bright experimental / chill mode toggle."""
  def __init__(self):
    super().__init__()
    self.params = Params()

  def _render(self, rect):
    on = self.params.get_bool("ExperimentalMode")
    text(rl.Rectangle(rect.x, rect.y, rect.width - 120, rect.height),
         tr("实验模式") if on else tr("安稳模式"), 30, Zh.TXT, FontWeight.SEMI_BOLD)
    sw = rl.Rectangle(rect.x + rect.width - 88, rect.y + (rect.height - 46) / 2, 78, 46)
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

    # layout rects (kept for hit-testing)
    self.content_rect = rl.Rectangle(0, 0, 0, 0)
    self.update_notif_rect = rl.Rectangle(0, 0, 0, 0)
    self.alert_notif_rect = rl.Rectangle(0, 0, 0, 0)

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

  # ------------------------------------------------------------------ render
  def _render(self, rect):
    w, h = self._rect.width, self._rect.height
    x0, y0 = self._rect.x, self._rect.y
    rl.draw_rectangle_rec(self._rect, Zh.BG)
    # soft top-right light bloom
    rl.draw_circle_gradient(rl.Vector2(x0 + w * 0.86, y0 - h * 0.10), w * 0.42,
                            a(Zh.CYAN, 24), a(Zh.CYAN, 0))
    now = time.monotonic()
    if now - self.last_refresh >= REFRESH_INTERVAL:
      self._refresh()
      self.last_refresh = now

    self._render_header()
    if self.current_state == HomeLayoutState.HOME:
      self._render_hero()
      self._render_stats()
      self._render_footer()
    else:
      self.content_rect = rl.Rectangle(x0 + Zh.MARGIN, y0 + 130, w - 2 * Zh.MARGIN, h - 150)
      if self.current_state == HomeLayoutState.UPDATE:
        self.update_alert.render(self.content_rect)
      else:
        self.offroad_alert.render(self.content_rect)

  def _render_header(self):
    x0, y0 = self._rect.x, self._rect.y
    w = self._rect.width
    m = Zh.MARGIN
    logo(x0 + m + 18, y0 + 64, 42, Zh.ACC)
    text(rl.Rectangle(x0 + m + 52, y0 + 26, 320, 76), "zhpilot", 46, Zh.TXT, FontWeight.BOLD)
    bw = measure("zhpilot", 46, FontWeight.BOLD).x
    text(rl.Rectangle(x0 + m + 60 + bw, y0 + 46, w * 0.32, 36), self._version_text, 20, Zh.TXT3,
         FontWeight.MEDIUM)

    # right side: notification chips, state pill, clock
    ts = time.strftime("%H:%M")
    tw = measure(ts, 44, FontWeight.BOLD).x
    text(rl.Rectangle(x0 + w - m - tw, y0 + 34, tw, 60), ts, 44, Zh.TXT, FontWeight.BOLD,
         align=rl.GuiTextAlignment.TEXT_ALIGN_RIGHT)

    state, fg, bg = _state()
    pill_w = 196
    pill = rl.Rectangle(x0 + w - m - tw - 28 - pill_w, y0 + 38, pill_w, 52)
    rl.draw_rectangle_rounded(pill, 0.5, 14, bg)
    rl.draw_circle(int(pill.x + 30), int(pill.y + pill.height / 2), 6, fg)
    gui_label(rl.Rectangle(pill.x + 44, pill.y, pill.width - 54, pill.height), state, 24, fg,
              FontWeight.SEMI_BOLD)

    if self.update_available:
      self.update_notif_rect = rl.Rectangle(pill.x - 152, y0 + 38, 128, 52)
      chip(self.update_notif_rect, tr("UPDATE"), Zh.WHITE, Zh.ACC, 22)
    if self.alert_count > 0:
      self.alert_notif_rect = rl.Rectangle(pill.x - 300, y0 + 38, 132, 52)
      chip(self.alert_notif_rect, trn("{} ALERT", "{} ALERTS", self.alert_count).format(self.alert_count),
           Zh.WHITE, Zh.RED, 22)

    rl.draw_rectangle_rec(rl.Rectangle(x0 + m, y0 + 118, w - 2 * m, 1), Zh.LINE_SOFT)

  def _render_hero(self):
    x0, y0 = self._rect.x, self._rect.y
    w = self._rect.width
    m = Zh.MARGIN
    top = y0 + 150
    scene_w, scene_h = 820, 520
    scene = rl.Rectangle(x0 + w - m - scene_w, top, scene_w, scene_h)
    draw_road_scene(scene, rl.get_time())
    spaced(scene.x + 30, scene.y + 26, "LIVE SCENE", 17, a(Zh.ACC, 230), FontWeight.SEMI_BOLD, 2.4)
    mtw = measure("MODEL 20 Hz", 17, FontWeight.SEMI_BOLD).x + 12
    spaced(scene.x + scene.width - 84 - mtw, scene.y + scene.height - 38, "MODEL 20 Hz", 17,
           a(Zh.TXT2, 200), FontWeight.SEMI_BOLD, 2.0)

    lx = x0 + m
    spaced(lx, top + 4, "GWM  ×  OPENPILOT", 21, Zh.ACC, FontWeight.SEMI_BOLD, 2.2)
    name = _car_name()
    avail = scene.x - lx - 40
    nsize = 150
    while nsize > 60 and measure(name, nsize, FontWeight.BOLD).x > avail:
      nsize -= 8
    text(rl.Rectangle(lx, top + 34, avail, 180), name, nsize, Zh.TXT, FontWeight.BOLD)

    state, fg, _ = _state()
    sy = top + 232
    rl.draw_circle(int(lx + 10), int(sy + 27), 7, fg)
    text(rl.Rectangle(lx + 30, sy, 600, 60), state, 42, Zh.TXT, FontWeight.SEMI_BOLD)
    text(rl.Rectangle(lx, top + 304, scene.x - lx - 40, 32),
         "DBC · CarState · CarController · gwmcan · panda safety", 22, Zh.TXT3)

    by = top + 356
    bw = (avail - 40) // 3
    self._btn_settings.render(rl.Rectangle(lx, by, bw, 86))
    self._btn_update.render(rl.Rectangle(lx + bw + 20, by, bw, 86))
    self._btn_docs.render(rl.Rectangle(lx + 2 * (bw + 20), by, bw, 86))
    text(rl.Rectangle(lx, top + 462, avail, 30),
         "5 车型  ·  3 平台  ·  166 自动化测试  ·  5 安全 profile", 20, Zh.TXT3)

  def _stats(self):
    sm = ui_state.sm
    ds = sm["deviceState"] if sm.alive.get("deviceState") else None
    thermal_ok = (ds.thermalStatus == log.DeviceState.ThermalStatus.ok) if ds else True
    net = ds.networkType.raw if ds else 0
    panda_ok = ui_state.panda_type != log.PandaState.PandaType.unknown
    onroad = ui_state.started
    return [
      ("PLATFORM", _platform_name(), Zh.TXT, True),
      ("THERMAL", tr("良好") if thermal_ok else tr("偏高"), Zh.TXT, thermal_ok),
      ("NETWORK", {0: "--", 1: "Wi-Fi", 2: "ETH", 5: "LTE", 6: "5G"}.get(net, "--"), Zh.TXT, net > 0),
      ("CAMERA", tr("运行中") if onroad else tr("待启动"), Zh.TXT, onroad),
      ("CLOUD", tr("离线"), Zh.TXT, True),
    ]

  def _render_stats(self):
    x0, y0 = self._rect.x, self._rect.y
    w = self._rect.width
    m = Zh.MARGIN
    top = y0 + 720
    spaced(x0 + m, top, "SYSTEM STATUS", 18, Zh.TXT3, FontWeight.SEMI_BOLD, 2.4)
    cols = self._stats()
    cw = (w - 2 * m) / len(cols)
    for i, (label, value, col, ok) in enumerate(cols):
      cx = x0 + m + i * cw
      if i > 0:
        rl.draw_rectangle_rec(rl.Rectangle(cx - 22, top - 8, 1, 126), Zh.LINE_SOFT)
      rl.draw_circle(int(cx + 5), int(top + 60), 5, Zh.GREEN if ok else Zh.AMBER)
      spaced(cx + 20, top + 46, label, 17, Zh.TXT3, FontWeight.SEMI_BOLD, 1.8)
      text(rl.Rectangle(cx, top + 70, cw - 30, 60), value, 46, Zh.TXT, FontWeight.SEMI_BOLD)

  def _render_footer(self):
    x0, y0 = self._rect.x, self._rect.y
    w, h = self._rect.width, self._rect.height
    m = Zh.MARGIN
    rl.draw_rectangle_rec(rl.Rectangle(x0 + m, y0 + h - 150, w - 2 * m, 1), Zh.LINE_SOFT)
    self._exp.render(rl.Rectangle(x0 + m, y0 + h - 122, 300, 56))
    text(rl.Rectangle(x0 + m + 320, y0 + h - 116, w - 2 * m - 320, 44),
         "离线优先 · 社区开源 · 无会员 · 无配对 · 基于 openpilot / sunnypilot", 22, Zh.TXT3,
         FontWeight.MEDIUM, align=rl.GuiTextAlignment.TEXT_ALIGN_RIGHT)

  def _handle_mouse_release(self, mouse_pos):
    super()._handle_mouse_release(mouse_pos)
    if self.update_available and rl.check_collision_point_rec(mouse_pos, self.update_notif_rect):
      self._set_state(HomeLayoutState.UPDATE)
    elif self.alert_count > 0 and rl.check_collision_point_rec(mouse_pos, self.alert_notif_rect):
      self._set_state(HomeLayoutState.ALERTS)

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
