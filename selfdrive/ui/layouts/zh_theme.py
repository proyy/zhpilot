"""zhpilot big-screen design system — bright, clean, engineered.

Big-UI only (MainLayout path). The small screen (mici) is untouched.
Function-first: no membership / pairing / upsell surfaces.
"""
import pyray as rl
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets import Widget


class Zh:
  # surfaces
  BG = rl.Color(246, 248, 251, 255)
  PANEL = rl.Color(255, 255, 255, 255)
  PANEL2 = rl.Color(238, 242, 247, 255)
  LINE = rl.Color(16, 42, 67, 30)
  LINE_SOFT = rl.Color(16, 42, 67, 18)
  # ink
  TXT = rl.Color(12, 26, 43, 255)
  TXT2 = rl.Color(67, 86, 107, 255)
  TXT3 = rl.Color(132, 150, 169, 255)
  # accent
  ACC = rl.Color(8, 145, 178, 255)
  ACC2 = rl.Color(14, 116, 144, 255)
  ACC_DIM = rl.Color(8, 145, 178, 26)
  BLUE = rl.Color(37, 99, 235, 255)
  GREEN = rl.Color(5, 150, 105, 255)
  GREEN_DIM = rl.Color(5, 150, 105, 26)
  AMBER = rl.Color(217, 119, 6, 255)
  AMBER_DIM = rl.Color(217, 119, 6, 26)
  RED = rl.Color(225, 29, 72, 255)
  RED_DIM = rl.Color(225, 29, 72, 26)
  VISION = rl.Color(99, 102, 241, 255)
  WHITE = rl.Color(255, 255, 255, 255)

  R = 0.18          # corner roundness
  MARGIN = 48
  GAP = 28


def card(rect: rl.Rectangle, fill=None, border=True, radius=Zh.R):
  rl.draw_rectangle_rounded(rect, radius, 12, fill or Zh.PANEL)
  if border:
    rl.draw_rectangle_rounded_lines_ex(rect, radius, 12, 2, Zh.LINE)


def chip(rect: rl.Rectangle, text: str, fg, bg, font_size=26):
  rl.draw_rectangle_rounded(rect, 0.5, 10, bg)
  gui_label(rect, text, font_size, fg, FontWeight.SEMI_BOLD,
            alignment=rl.GuiTextAlignment.TEXT_ALIGN_CENTER)


def text(rect: rl.Rectangle, s: str, size=32, color=Zh.TXT, weight=FontWeight.NORMAL,
         align=rl.GuiTextAlignment.TEXT_ALIGN_LEFT):
  gui_label(rect, s, size, color, weight, alignment=align)


def kicker(rect: rl.Rectangle, s: str):
  text(rect, s, 26, Zh.ACC, FontWeight.SEMI_BOLD)


def title(rect: rl.Rectangle, s: str, size=56):
  text(rect, s, size, Zh.TXT, FontWeight.BOLD)


def stat(rect: rl.Rectangle, value: str, label: str, value_color=Zh.TXT):
  # big mono-ish value + small label
  vr = rl.Rectangle(rect.x, rect.y, rect.width, rect.height * 0.55)
  lr = rl.Rectangle(rect.x, rect.y + rect.height * 0.55, rect.width, rect.height * 0.45)
  text(vr, value, 64, value_color, FontWeight.BOLD)
  text(lr, label, 26, Zh.TXT3, FontWeight.MEDIUM)


def divider(rect: rl.Rectangle):
  rl.draw_rectangle_rec(rect, Zh.LINE_SOFT)


class ZhButton(Widget):
  """Rounded, bright, function-first button with optional accent fill."""
  def __init__(self, label: str, primary: bool = False, font_size: int = 34):
    super().__init__()
    self._label = label
    self._primary = primary
    self._font_size = font_size

  def set_label(self, label: str):
    self._label = label

  def _render(self, rect: rl.Rectangle):
    pressed = self.is_pressed
    if self._primary:
      fill = Zh.ACC2 if pressed else Zh.ACC
      fg = Zh.WHITE
    else:
      fill = Zh.PANEL2 if pressed else Zh.PANEL
      fg = Zh.TXT
    rl.draw_rectangle_rounded(rect, 0.22, 12, fill)
    if not self._primary:
      rl.draw_rectangle_rounded_lines_ex(rect, 0.22, 12, 2, Zh.LINE)
    gui_label(rect, self._label, self._font_size, fg, FontWeight.SEMI_BOLD,
              alignment=rl.GuiTextAlignment.TEXT_ALIGN_CENTER)