"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from dataclasses import dataclass
import os

import pyray as rl

from openpilot.system.hardware import HARDWARE

# Big screen (BIG=1 or tici/tizi hardware) uses the bright zhpilot theme; small screen stays dark.
_BIG = os.getenv("BIG", "0") == "1" or HARDWARE.get_device_type() in ("tici", "tizi")


@dataclass
class Base:
  # Widget/Control Base Dimensions
  ITEM_BASE_HEIGHT = 170
  ITEM_PADDING = 20
  ITEM_TEXT_FONT_SIZE = 50
  ITEM_DESC_FONT_SIZE = 40
  ITEM_DESC_V_OFFSET = 150
  ITEM_TEXT_VALUE_COLOR = rl.Color(170, 170, 170, 255)
  CLOSE_BTN_SIZE = 160

  TEXT_PADDING = 20

  # Toggle Control
  TOGGLE_HEIGHT = 120
  TOGGLE_WIDTH = int(TOGGLE_HEIGHT * 1.75)
  TOGGLE_BG_HEIGHT = TOGGLE_HEIGHT - 20

  # Button Control
  BUTTON_ACTION_WIDTH = 300
  BUTTON_HEIGHT = 120

  # Simple Button Control
  SIMPLE_BUTTON_WIDTH = 800
  SIMPLE_BUTTON_HEIGHT = 150


@dataclass
class DefaultStyleSP(Base):
  # Base Colors
  BASE_BG_COLOR = rl.Color(57, 57, 57, 255)  # Grey
  ON_BG_COLOR = rl.Color(28, 101, 186, 255)  # Blue
  OFF_BG_COLOR = BASE_BG_COLOR
  ON_HOVER_BG_COLOR = rl.Color(17, 78, 150, 255)  # Dark Blue
  OFF_HOVER_BG_COLOR = rl.Color(21, 21, 21, 255)  # Dark gray
  DISABLED_ON_BG_COLOR = rl.Color(37, 70, 107, 255)  # Dull Blue
  DISABLED_OFF_BG_COLOR = rl.Color(39, 39, 39, 255)  # Grey
  ITEM_TEXT_COLOR = rl.WHITE
  ITEM_DISABLED_TEXT_COLOR = rl.Color(88, 88, 88, 255)
  ITEM_DESC_TEXT_COLOR = rl.Color(128, 128, 128, 255)

  # Toggle Control
  TOGGLE_ON_COLOR = ON_BG_COLOR
  TOGGLE_OFF_COLOR = OFF_BG_COLOR
  TOGGLE_KNOB_COLOR = rl.WHITE
  TOGGLE_DISABLED_ON_COLOR = DISABLED_ON_BG_COLOR
  TOGGLE_DISABLED_OFF_COLOR = DISABLED_OFF_BG_COLOR
  TOGGLE_DISABLED_KNOB_COLOR = rl.Color(88, 88, 88, 255)  # Lighter Grey

  # Multi Button Control
  MBC_TRANSPARENT = rl.Color(255, 255, 255, 0)
  MBC_BG_CHECKED_ENABLED = rl.Color(0x69, 0x68, 0x68, 0xFF)
  MBC_DISABLED = rl.Color(0xFF, 0xFF, 0xFF, 0x33)

  # Option Control
  OPTION_CONTROL_CONTAINER_BG = OFF_BG_COLOR
  OPTION_CONTROL_BTN_ENABLED = rl.Color(88, 88, 88, 255)
  OPTION_CONTROL_BTN_PRESSED = rl.Color(0x69, 0x68, 0x68, 0xFF)
  OPTION_CONTROL_BTN_DISABLED = DISABLED_OFF_BG_COLOR
  OPTION_CONTROL_TEXT_ENABLED = rl.WHITE
  OPTION_CONTROL_TEXT_PRESSED = rl.WHITE
  OPTION_CONTROL_TEXT_DISABLED = ITEM_DISABLED_TEXT_COLOR

  # Tree Button Colors
  BUTTON_PRIMARY_COLOR = rl.Color(70, 91, 234, 255)  # Royal Blue
  BUTTON_NEUTRAL_GRAY = rl.Color(51, 51, 51, 255)
  BUTTON_DISABLED_BG_COLOR = rl.Color(30, 30, 30, 255)  # Very Dark Grey
  TREE_DIALOG_TRANSPARENT = rl.Color(0, 0, 0, 0)
  TREE_DIALOG_SEARCH_BUTTON_PRESSED = rl.Color(0x69, 0x68, 0x68, 0xFF)
  TREE_DIALOG_SEARCH_BUTTON_BORDER = rl.Color(150, 150, 150, 200)

  # Vehicle Description Colors
  GREEN = rl.Color(0, 241, 0, 255)
  BLUE = rl.Color(0, 134, 233, 255)
  YELLOW = rl.Color(255, 213, 0, 255)

  # Button Colors
  BUTTON_ENABLED_OFF = rl.Color(0x39, 0x39, 0x39, 0xFF)
  BUTTON_OFF_PRESSED = rl.Color(0x4A, 0x4A, 0x4A, 0xFF)
  BUTTON_DISABLED = rl.Color(0x12, 0x12, 0x12, 0xFF)
  BUTTON_TEXT_DISABLED = rl.Color(0x5C, 0x5C, 0x5C, 0xFF)


@dataclass
class BrightSP(Base):
  """Bright, clean, engineered palette for the big screen (zhpilot)."""
  BASE_BG_COLOR = rl.Color(238, 242, 247, 255)
  ON_BG_COLOR = rl.Color(8, 145, 178, 255)
  OFF_BG_COLOR = BASE_BG_COLOR
  ON_HOVER_BG_COLOR = rl.Color(14, 116, 144, 255)
  OFF_HOVER_BG_COLOR = rl.Color(225, 230, 236, 255)
  DISABLED_ON_BG_COLOR = rl.Color(150, 190, 200, 255)
  DISABLED_OFF_BG_COLOR = rl.Color(230, 233, 238, 255)
  ITEM_TEXT_COLOR = rl.Color(12, 26, 43, 255)
  ITEM_DISABLED_TEXT_COLOR = rl.Color(160, 170, 180, 255)
  ITEM_DESC_TEXT_COLOR = rl.Color(67, 86, 107, 255)
  ITEM_TEXT_VALUE_COLOR = rl.Color(110, 125, 140, 255)

  TOGGLE_ON_COLOR = ON_BG_COLOR
  TOGGLE_OFF_COLOR = OFF_BG_COLOR
  TOGGLE_KNOB_COLOR = rl.WHITE
  TOGGLE_DISABLED_ON_COLOR = DISABLED_ON_BG_COLOR
  TOGGLE_DISABLED_OFF_COLOR = DISABLED_OFF_BG_COLOR
  TOGGLE_DISABLED_KNOB_COLOR = rl.Color(200, 206, 214, 255)

  MBC_TRANSPARENT = rl.Color(255, 255, 255, 0)
  MBC_BG_CHECKED_ENABLED = rl.Color(200, 225, 232, 255)
  MBC_DISABLED = rl.Color(16, 42, 67, 40)

  OPTION_CONTROL_CONTAINER_BG = OFF_BG_COLOR
  OPTION_CONTROL_BTN_ENABLED = rl.Color(210, 216, 224, 255)
  OPTION_CONTROL_BTN_PRESSED = rl.Color(190, 198, 208, 255)
  OPTION_CONTROL_BTN_DISABLED = DISABLED_OFF_BG_COLOR
  OPTION_CONTROL_TEXT_ENABLED = ITEM_TEXT_COLOR
  OPTION_CONTROL_TEXT_PRESSED = ITEM_TEXT_COLOR
  OPTION_CONTROL_TEXT_DISABLED = ITEM_DISABLED_TEXT_COLOR

  BUTTON_PRIMARY_COLOR = rl.Color(8, 145, 178, 255)
  BUTTON_NEUTRAL_GRAY = rl.Color(230, 233, 238, 255)
  BUTTON_DISABLED_BG_COLOR = rl.Color(240, 242, 245, 255)
  TREE_DIALOG_TRANSPARENT = rl.Color(0, 0, 0, 0)
  TREE_DIALOG_SEARCH_BUTTON_PRESSED = rl.Color(200, 225, 232, 255)
  TREE_DIALOG_SEARCH_BUTTON_BORDER = rl.Color(16, 42, 67, 60)

  GREEN = rl.Color(5, 150, 105, 255)
  BLUE = rl.Color(37, 99, 235, 255)
  YELLOW = rl.Color(217, 119, 6, 255)

  BUTTON_ENABLED_OFF = rl.Color(238, 242, 247, 255)
  BUTTON_OFF_PRESSED = rl.Color(225, 230, 236, 255)
  BUTTON_DISABLED = rl.Color(245, 247, 250, 255)
  BUTTON_TEXT_DISABLED = rl.Color(160, 170, 180, 255)


style = BrightSP if _BIG else DefaultStyleSP
