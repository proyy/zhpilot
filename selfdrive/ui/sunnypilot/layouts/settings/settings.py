"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from dataclasses import dataclass
from enum import IntEnum

import pyray as rl
from openpilot.selfdrive.ui.layouts.settings import settings as OP
from openpilot.selfdrive.ui.layouts.settings.toggles import TogglesLayout
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.cruise import CruiseLayout
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.developer import DeveloperLayoutSP
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.device import DeviceLayoutSP
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.display import DisplayLayout
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.models import ModelsLayout
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.network import NetworkUISP
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.osm import OSMLayout
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.software import SoftwareLayoutSP
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.steering import SteeringLayout
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.trips import TripsLayout
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.vehicle import VehicleLayout
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.visuals import VisualsLayout
from openpilot.system.ui.lib.application import gui_app, MousePos, FontWeight
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.lib.wifi_manager import WifiManager
from openpilot.system.ui.sunnypilot.lib.styles import style
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.scroller_tici import Scroller
from openpilot.selfdrive.ui.layouts.zh_theme import Zh, logo, text

# from openpilot.selfdrive.ui.sunnypilot.layouts.settings.navigation import NavigationLayout

# Bright zhpilot settings shell (big screen)
OP.PANEL_COLOR = Zh.PANEL
OP.SIDEBAR_COLOR = Zh.PANEL
OP.CLOSE_BTN_COLOR = Zh.PANEL2
OP.CLOSE_BTN_PRESSED = rl.Color(225, 230, 236, 255)
OP.TEXT_NORMAL = Zh.TXT3
OP.TEXT_SELECTED = Zh.ACC
ICON_SIZE = 44
NAV_TEXT_SIZE = 36
NAV_BTN_HEIGHT = 84

OP.PanelType = IntEnum(
  "PanelType",
  [es.name for es in OP.PanelType] + [
    "SUNNYLINK",
    "MODELS",
    "STEERING",
    "CRUISE",
    "VISUALS",
    "DISPLAY",
    "OSM",
    "NAVIGATION",
    "TRIPS",
    "VEHICLE",
  ],
  start=0,
)


@dataclass
class PanelInfo(OP.PanelInfo):
  icon: str = ""


class NavButton(Widget):
  def __init__(self, parent, p_type, p_info):
    super().__init__()
    self.parent = parent
    self.panel_type = p_type
    self.panel_info = p_info

  def _render(self, rect):
    is_selected = self.panel_type == self.parent._current_panel
    pill = rl.Rectangle(rect.x + 16, rect.y + 4, rect.width - 32, rect.height - 8)
    if is_selected:
      rl.draw_rectangle_rounded(pill, 0.34, 12, Zh.ACC_DIM)
      rl.draw_rectangle_rounded(rl.Rectangle(pill.x, pill.y + 20, 4, pill.height - 40), 0.5, 4, Zh.ACC)

    text_color = Zh.ACC if is_selected else Zh.TXT2
    icon_color = Zh.ACC if is_selected else Zh.TXT3
    panel_name = tr(self.panel_info.name)
    tx = pill.x + 26
    if self.panel_info.icon:
      icon_texture = gui_app.texture(self.panel_info.icon, ICON_SIZE, ICON_SIZE, keep_aspect_ratio=True)
      rl.draw_texture_ex(icon_texture, rl.Vector2(tx, rect.y + (rect.height - ICON_SIZE) / 2), 0.0, 1.0, icon_color)
      tx += ICON_SIZE + 18
    text_size = measure_text_cached(self.parent._font_medium, panel_name, NAV_TEXT_SIZE)
    rl.draw_text_ex(self.parent._font_medium, panel_name,
                    rl.Vector2(tx, rect.y + (rect.height - text_size.y) / 2), NAV_TEXT_SIZE, 0, text_color)
    self.panel_info.button_rect = rect


class SettingsLayoutSP(OP.SettingsLayout):
  def __init__(self):
    OP.SettingsLayout.__init__(self)
    self._nav_items: list[Widget] = []

    # Create sidebar scroller
    self._sidebar_scroller = Scroller([], spacing=0, line_separator=False, pad_end=False)

    # Panel configuration
    wifi_manager = WifiManager()
    wifi_manager.set_active(False)

    self._panels = {
      OP.PanelType.DEVICE: PanelInfo(tr_noop("Device"), DeviceLayoutSP(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_home.png"),
      OP.PanelType.NETWORK: PanelInfo(tr_noop("Network"), NetworkUISP(wifi_manager), icon="icons/network.png"),
      OP.PanelType.TOGGLES: PanelInfo(tr_noop("Toggles"), TogglesLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_toggle.png"),
      OP.PanelType.SOFTWARE: PanelInfo(tr_noop("Software"), SoftwareLayoutSP(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_software.png"),
      OP.PanelType.MODELS: PanelInfo(tr_noop("Models"), ModelsLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_models.png"),
      OP.PanelType.STEERING: PanelInfo(tr_noop("Steering"), SteeringLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_lateral.png"),
      OP.PanelType.CRUISE: PanelInfo(tr_noop("Cruise"), CruiseLayout(), icon="icons/speed_limit.png"),
      OP.PanelType.VISUALS: PanelInfo(tr_noop("Visuals"), VisualsLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_visuals.png"),
      OP.PanelType.DISPLAY: PanelInfo(tr_noop("Display"), DisplayLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_display.png"),
      OP.PanelType.OSM: PanelInfo(tr_noop("OSM"), OSMLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_map.png"),
      # OP.PanelType.NAVIGATION: PanelInfo(tr_noop("Navigation"), NavigationLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_map.png"),
      OP.PanelType.TRIPS: PanelInfo(tr_noop("Trips"), TripsLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_trips.png"),
      OP.PanelType.VEHICLE: PanelInfo(tr_noop("Vehicle"), VehicleLayout(), icon="../../sunnypilot/selfdrive/assets/offroad/icon_vehicle.png"),
      OP.PanelType.DEVELOPER: PanelInfo(tr_noop("Developer"), DeveloperLayoutSP(), icon="icons/shell.png"),
    }

  def _draw_sidebar(self, rect: rl.Rectangle):
    rl.draw_rectangle_rec(rect, Zh.PANEL)
    rl.draw_rectangle_rec(rl.Rectangle(rect.x + rect.width - 1, rect.y, 1, rect.height), Zh.LINE_SOFT)

    # brand header
    logo(rect.x + 48, rect.y + 58, 34, Zh.ACC)
    text(rl.Rectangle(rect.x + 76, rect.y + 26, 220, 64), tr("设置"), 42, Zh.TXT, FontWeight.BOLD)

    # circular close button (drawn X)
    close_btn_rect = rl.Rectangle(rect.x + rect.width - 76, rect.y + 30, 52, 52)
    pressed = (rl.is_mouse_button_down(rl.MouseButton.MOUSE_BUTTON_LEFT) and
               rl.check_collision_point_rec(rl.get_mouse_position(), close_btn_rect))
    rl.draw_rectangle_rounded(close_btn_rect, 0.5, 16, Zh.PANEL2 if pressed else Zh.TILE)
    rl.draw_rectangle_rounded_lines_ex(close_btn_rect, 0.5, 16, 2, Zh.LINE_SOFT)
    cx, cy = close_btn_rect.x + 26, close_btn_rect.y + 26
    c = Zh.ACC if pressed else Zh.TXT2
    rl.draw_line_ex(rl.Vector2(cx - 9, cy - 9), rl.Vector2(cx + 9, cy + 9), 3, c)
    rl.draw_line_ex(rl.Vector2(cx + 9, cy - 9), rl.Vector2(cx - 9, cy + 9), 3, c)
    self._close_btn_rect = close_btn_rect

    # navigation buttons with scroller
    if not self._nav_items:
      for panel_type, panel_info in self._panels.items():
        nav_button = NavButton(self, panel_type, panel_info)
        nav_button.rect.width = rect.width - 20
        nav_button.rect.height = NAV_BTN_HEIGHT
        self._nav_items.append(nav_button)
        self._sidebar_scroller.add_widget(nav_button)

    nav_top = rect.y + 108
    nav_rect = rl.Rectangle(rect.x, nav_top, rect.width, rect.height - nav_top - 12)
    if self._nav_items:
      self._sidebar_scroller.render(nav_rect)
      return

  def _draw_current_panel(self, rect: rl.Rectangle):
    rl.draw_rectangle_rec(rect, Zh.BG)
    content_rect = rl.Rectangle(rect.x + 36, rect.y + 22, rect.width - 72, rect.height - 44)
    panel = self._panels[self._current_panel]
    if panel.instance:
      panel.instance.render(content_rect)

  def _handle_mouse_release(self, mouse_pos: MousePos) -> bool:
    # Check close button
    if rl.check_collision_point_rec(mouse_pos, self._close_btn_rect):
      if self._close_callback:
        self._close_callback()
      return True

    # Check navigation buttons
    for panel_type, panel_info in self._panels.items():
      if rl.check_collision_point_rec(mouse_pos, panel_info.button_rect) and self._sidebar_scroller.scroll_panel.is_touch_valid():
        self.set_current_panel(panel_type)
        return True

    return False

  def show_event(self):
    super().show_event()
    self._panels[self._current_panel].instance.show_event()
    self._sidebar_scroller.show_event()
