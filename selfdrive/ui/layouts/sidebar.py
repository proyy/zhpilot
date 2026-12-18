import pyray as rl
import time
from dataclasses import dataclass
from collections.abc import Callable
from cereal import log
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.athena import ZHPILOT_OFFLINE
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos, FONT_SCALE
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

from openpilot.selfdrive.ui.sunnypilot.layouts.sidebar import SidebarSP
from openpilot.selfdrive.ui.layouts.zh_theme import Zh, a, icon

# Slim icon rail (big UI only). The small screen (mici) has its own sidebar.
SIDEBAR_WIDTH = 112
SETTINGS_BTN = rl.Rectangle(22, 34, 68, 68)
HOME_BTN = rl.Rectangle(22, 906, 68, 68)
MIC_RECT = rl.Rectangle(22, 812, 68, 42)

ThermalStatus = log.DeviceState.ThermalStatus
NetworkType = log.DeviceState.NetworkType


class Colors:
  WHITE = Zh.TXT
  WHITE_DIM = Zh.TXT3
  GRAY = rl.Color(16, 42, 67, 40)
  GOOD = Zh.GREEN
  WARNING = Zh.AMBER
  DANGER = Zh.RED
  METRIC_BORDER = Zh.LINE
  BUTTON_NORMAL = Zh.TXT
  BUTTON_PRESSED = Zh.ACC


NETWORK_TYPES = {
  NetworkType.none: tr_noop("--"),
  NetworkType.wifi: tr_noop("Wi-Fi"),
  NetworkType.ethernet: tr_noop("ETH"),
  NetworkType.cell2G: tr_noop("2G"),
  NetworkType.cell3G: tr_noop("3G"),
  NetworkType.cell4G: tr_noop("LTE"),
  NetworkType.cell5G: tr_noop("5G"),
}


@dataclass(slots=True)
class MetricData:
  label: str
  value: str
  color: rl.Color

  def update(self, label: str, value: str, color: rl.Color):
    self.label = label
    self.value = value
    self.color = color


class Sidebar(Widget, SidebarSP):
  def __init__(self):
    Widget.__init__(self)
    SidebarSP.__init__(self)
    self._net_type = NETWORK_TYPES.get(NetworkType.none)
    self._net_strength = 0

    self._temp_status = MetricData(tr_noop("TEMP"), tr_noop("GOOD"), Colors.GOOD)
    self._panda_status = MetricData(tr_noop("VEHICLE"), tr_noop("ONLINE"), Colors.GOOD)
    self._connect_status = MetricData(tr_noop("CLOUD"), tr_noop("OFFLINE"), Colors.WARNING)
    self._recording_audio = False

    self._mic_img = gui_app.texture("icons/microphone.png", 30, 30)
    self._font_regular = gui_app.font(FontWeight.NORMAL)
    self._font_bold = gui_app.font(FontWeight.SEMI_BOLD)

    self._on_settings_click: Callable | None = None
    self._on_flag_click: Callable | None = None
    self._open_settings_callback: Callable | None = None

  def set_callbacks(self, on_settings: Callable | None = None, on_flag: Callable | None = None,
                    open_settings: Callable | None = None):
    self._on_settings_click = on_settings
    self._on_flag_click = on_flag
    self._open_settings_callback = open_settings

  def _render(self, rect: rl.Rectangle):
    rl.draw_rectangle_rec(rect, Zh.PANEL)
    rl.draw_rectangle_rec(rl.Rectangle(rect.x + rect.width - 1, rect.y, 1, rect.height), Zh.LINE_SOFT)

    mouse_pos = gui_app.last_mouse_event.pos
    mouse_down = self.is_pressed and gui_app.last_mouse_event.left_down

    # settings
    pressed = mouse_down and rl.check_collision_point_rec(mouse_pos, SETTINGS_BTN)
    rl.draw_rectangle_rounded(SETTINGS_BTN, 0.30, 14, Zh.PANEL2 if pressed else Zh.TILE)
    rl.draw_rectangle_rounded_lines_ex(SETTINGS_BTN, 0.30, 14, 2, Zh.LINE_SOFT)
    icon("gear", SETTINGS_BTN.x + SETTINGS_BTN.width / 2, SETTINGS_BTN.y + SETTINGS_BTN.height / 2,
         40, Zh.ACC if pressed else Zh.TXT)

    # small network indicator (icon + text) near the bottom
    ny = rect.y + 760
    icon("wifi", rect.x + rect.width / 2, ny, 34, Zh.ACC if self._net_strength > 0 else Zh.TXT3)
    net_text = tr(self._net_type)
    tw = measure_text_cached(self._font_regular, net_text, 18).x
    rl.draw_text_ex(self._font_regular, net_text, rl.Vector2(rect.x + (rect.width - tw) / 2, ny + 24),
                    18, 0, Zh.TXT3)
    # signal dots
    for i in range(5):
      col = Zh.ACC if i < self._net_strength else rl.Color(16, 42, 67, 28)
      rl.draw_circle(int(rect.x + 32 + i * 12), int(ny + 54), 3, col)

    # recording mic indicator
    if self._recording_audio:
      rl.draw_rectangle_rounded(MIC_RECT, 0.5, 10, Zh.RED)
      rl.draw_texture_ex(self._mic_img, rl.Vector2(MIC_RECT.x + (MIC_RECT.width - 30) / 2,
                                                     MIC_RECT.y + (MIC_RECT.height - 30) / 2),
                         0.0, 1.0, Zh.WHITE)

    # home / flag
    flag = ui_state.started
    pressed = mouse_down and rl.check_collision_point_rec(mouse_pos, HOME_BTN)
    rl.draw_rectangle_rounded(HOME_BTN, 0.30, 14, Zh.PANEL2 if pressed else Zh.TILE)
    rl.draw_rectangle_rounded_lines_ex(HOME_BTN, 0.30, 14, 2, Zh.LINE_SOFT)
    icon("flag" if flag else "home", HOME_BTN.x + HOME_BTN.width / 2,
         HOME_BTN.y + HOME_BTN.height / 2, 40, Zh.ACC if (flag and pressed) else Zh.TXT)

  def _update_state(self):
    sm = ui_state.sm
    if not sm.updated['deviceState']:
      return

    device_state = sm['deviceState']

    self._recording_audio = ui_state.recording_audio
    self._update_network_status(device_state)
    self._update_temperature_status(device_state)
    self._update_connection_status(device_state)
    self._update_panda_status()
    SidebarSP._update_sunnylink_status(self)

  def _update_network_status(self, device_state):
    self._net_type = NETWORK_TYPES.get(device_state.networkType.raw, tr_noop("Unknown"))
    strength = device_state.networkStrength
    self._net_strength = max(0, min(5, strength.raw + 1)) if strength.raw > 0 else 0

  def _update_temperature_status(self, device_state):
    if device_state.thermalStatus == ThermalStatus.ok:
      self._temp_status.update(tr_noop("TEMP"), tr_noop("GOOD"), Colors.GOOD)
    else:
      self._temp_status.update(tr_noop("TEMP"), tr_noop("HIGH"), Colors.DANGER)

  def _update_connection_status(self, device_state):
    if ZHPILOT_OFFLINE:
      self._connect_status.update(tr_noop("CLOUD"), tr_noop("OFFLINE"), Colors.WHITE)
      return
    last_ping = device_state.lastAthenaPingTime
    if last_ping == 0:
      self._connect_status.update(tr_noop("CLOUD"), tr_noop("OFFLINE"), Colors.WARNING)
    elif time.monotonic_ns() - last_ping < 80_000_000_000:
      self._connect_status.update(tr_noop("CLOUD"), tr_noop("ONLINE"), Colors.GOOD)
    else:
      self._connect_status.update(tr_noop("CLOUD"), tr_noop("ERROR"), Colors.DANGER)

  def _update_panda_status(self):
    if ui_state.panda_type == log.PandaState.PandaType.unknown:
      self._panda_status.update(tr_noop("NO"), tr_noop("PANDA"), Colors.DANGER)
    else:
      self._panda_status.update(tr_noop("VEHICLE"), tr_noop("ONLINE"), Colors.GOOD)

  def _handle_mouse_release(self, mouse_pos: MousePos):
    if rl.check_collision_point_rec(mouse_pos, SETTINGS_BTN):
      if self._on_settings_click:
        self._on_settings_click()
    elif rl.check_collision_point_rec(mouse_pos, HOME_BTN) and ui_state.started:
      if self._on_flag_click:
        self._on_flag_click()
    elif self._recording_audio and rl.check_collision_point_rec(mouse_pos, MIC_RECT):
      if self._open_settings_callback:
        self._open_settings_callback()