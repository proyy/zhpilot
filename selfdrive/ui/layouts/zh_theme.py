"""zhpilot big-screen design system — bright precision cockpit.

Big-UI only (MainLayout path). Small screen (mici) untouched.
Function-first: no membership / pairing / upsell surfaces.
"""
import math
import pyray as rl
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets import Widget


class Zh:
  # canvas
  BG = rl.Color(243, 247, 251, 255)
  PANEL = rl.Color(255, 255, 255, 255)
  PANEL2 = rl.Color(235, 242, 249, 255)
  TILE = rl.Color(247, 250, 253, 255)
  LINE = rl.Color(9, 30, 52, 28)
  LINE_SOFT = rl.Color(9, 30, 52, 14)
  # ink
  TXT = rl.Color(7, 21, 36, 255)
  TXT2 = rl.Color(63, 85, 108, 255)
  TXT3 = rl.Color(128, 148, 168, 255)
  # signal
  ACC = rl.Color(0, 112, 243, 255)        # electric azure
  ACC2 = rl.Color(0, 83, 184, 255)
  ACC_DIM = rl.Color(0, 112, 243, 22)
  CYAN = rl.Color(0, 190, 234, 255)
  BLUE = rl.Color(0, 112, 243, 255)
  GREEN = rl.Color(0, 158, 108, 255)
  GREEN_DIM = rl.Color(0, 158, 108, 22)
  AMBER = rl.Color(196, 120, 0, 255)
  AMBER_DIM = rl.Color(196, 120, 0, 22)
  RED = rl.Color(210, 44, 61, 255)
  RED_DIM = rl.Color(210, 44, 61, 22)
  WHITE = rl.Color(255, 255, 255, 255)
  R = 0.16
  MARGIN = 56
  GAP = 26


def a(c: rl.Color, alpha: int) -> rl.Color:
  return rl.Color(c.r, c.g, c.b, max(0, min(255, alpha)))


def card(rect, fill=None, border=True, radius=Zh.R):
  rl.draw_rectangle_rounded(rect, radius, 16, fill or Zh.PANEL)
  if border:
    rl.draw_rectangle_rounded_lines_ex(rect, radius, 16, 2, Zh.LINE)


def chip(rect, text, fg, bg, font_size=26):
  rl.draw_rectangle_rounded(rect, 0.5, 12, bg)
  gui_label(rect, text, font_size, fg, FontWeight.SEMI_BOLD, alignment=rl.GuiTextAlignment.TEXT_ALIGN_CENTER)


def text(rect, s, size=32, color=Zh.TXT, weight=FontWeight.NORMAL,
         align=rl.GuiTextAlignment.TEXT_ALIGN_LEFT):
  gui_label(rect, s, size, color, weight, alignment=align)


def spaced(x, y, s, size, color=Zh.ACC, weight=FontWeight.SEMI_BOLD, spacing=2.0):
  """Uppercase, letter-spaced micro label (drawn directly, no elide)."""
  f = gui_app.font(weight)
  rl.draw_text_ex(f, s, rl.Vector2(int(x), int(y)), size, spacing, color)


def kicker(rect, s):
  text(rect, s, 25, Zh.ACC, FontWeight.SEMI_BOLD)


def title(rect, s, size=54):
  text(rect, s, size, Zh.TXT, FontWeight.BOLD)


def divider(rect):
  rl.draw_rectangle_rec(rect, Zh.LINE_SOFT)


def measure(s, size, weight=FontWeight.NORMAL):
  from openpilot.system.ui.lib.text_measure import measure_text_cached
  return measure_text_cached(gui_app.font(weight), s, size)


def _w(s):
  return max(3.0, s * 0.085)


def icon(name, cx, cy, s, color):
  """Consistent line icons, centered at (cx, cy), nominal size s."""
  w = _w(s)
  h = s / 2
  if name == "chip":
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(cx - h * 0.7, cy - h * 0.7, s * 0.7, s * 0.7), 0.2, 8, w, color)
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(cx - h * 0.3, cy - h * 0.3, s * 0.3, s * 0.3), 0.2, 6, w * 0.8, color)
    for t in (-0.35, 0, 0.35):
      rl.draw_line_ex(rl.Vector2(cx + t * s, cy - h * 0.7), rl.Vector2(cx + t * s, cy - h), w * 0.8, color)
      rl.draw_line_ex(rl.Vector2(cx + t * s, cy + h * 0.7), rl.Vector2(cx + t * s, cy + h), w * 0.8, color)
  elif name == "car":
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(cx - h, cy - h * 0.15, s, s * 0.5), 0.3, 8, w, color)
    rl.draw_line_ex(rl.Vector2(cx - h * 0.6, cy - h * 0.15), rl.Vector2(cx - h * 0.35, cy - h * 0.6), w, color)
    rl.draw_line_ex(rl.Vector2(cx - h * 0.35, cy - h * 0.6), rl.Vector2(cx + h * 0.35, cy - h * 0.6), w, color)
    rl.draw_line_ex(rl.Vector2(cx + h * 0.35, cy - h * 0.6), rl.Vector2(cx + h * 0.6, cy - h * 0.15), w, color)
    rl.draw_circle_lines(int(cx - h * 0.55), int(cy + h * 0.4), h * 0.22, color)
    rl.draw_circle_lines(int(cx + h * 0.55), int(cy + h * 0.4), h * 0.22, color)
  elif name == "temp":
    rl.draw_line_ex(rl.Vector2(cx, cy - h * 0.7), rl.Vector2(cx, cy + h * 0.25), w, color)
    rl.draw_circle_lines(int(cx), int(cy + h * 0.5), h * 0.32, color)
    rl.draw_circle(int(cx), int(cy + h * 0.5), h * 0.16, color)
  elif name == "wifi":
    for r in (0.85, 0.55, 0.28):
      rl.draw_ring(rl.Vector2(cx, cy + h * 0.5), h * r * 0.8, h * r * 0.8 + w, 225, 315, 24, color)
    rl.draw_circle(int(cx), int(cy + h * 0.5), w * 0.7, color)
  elif name == "camera":
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(cx - h, cy - h * 0.6, s, s * 0.75), 0.2, 8, w, color)
    rl.draw_circle_lines(int(cx), int(cy - h * 0.2), h * 0.3, color)
  elif name == "cloud":
    rl.draw_circle_lines(int(cx - h * 0.35), int(cy), h * 0.4, color)
    rl.draw_circle_lines(int(cx + h * 0.3), int(cy - h * 0.1), h * 0.5, color)
    rl.draw_line_ex(rl.Vector2(cx - h * 0.35, cy + h * 0.4), rl.Vector2(cx + h * 0.3, cy + h * 0.4), w, color)
  elif name == "gear":
    rl.draw_circle_lines(int(cx), int(cy), h * 0.55, color)
    rl.draw_circle_lines(int(cx), int(cy), h * 0.2, color)
    for i in range(8):
      ang = i * math.pi / 4
      rl.draw_line_ex(rl.Vector2(cx + math.cos(ang) * h * 0.55, cy + math.sin(ang) * h * 0.55),
                      rl.Vector2(cx + math.cos(ang) * h * 0.85, cy + math.sin(ang) * h * 0.85), w, color)
  elif name == "update":
    rl.draw_ring(rl.Vector2(cx, cy), h * 0.6, h * 0.6 + w, 30, 300, 32, color)
    rl.draw_triangle(rl.Vector2(cx + h * 0.75, cy - h * 0.5), rl.Vector2(cx + h * 0.35, cy - h * 0.55),
                     rl.Vector2(cx + h * 0.6, cy - h * 0.95), color)
  elif name == "doc":
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(cx - h * 0.6, cy - h * 0.8, s * 0.6, s * 0.8), 0.12, 6, w, color)
    for t in (-0.3, 0, 0.3):
      rl.draw_line_ex(rl.Vector2(cx - h * 0.35, cy + t * s), rl.Vector2(cx + h * 0.35, cy + t * s), w * 0.7, color)
  elif name == "home":
    rl.draw_line_ex(rl.Vector2(cx - h, cy), rl.Vector2(cx, cy - h * 0.8), w, color)
    rl.draw_line_ex(rl.Vector2(cx, cy - h * 0.8), rl.Vector2(cx + h, cy), w, color)
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(cx - h * 0.6, cy, s * 0.6, s * 0.5), 0.1, 6, w, color)
  elif name == "flag":
    rl.draw_line_ex(rl.Vector2(cx - h * 0.4, cy - h * 0.8), rl.Vector2(cx - h * 0.4, cy + h * 0.8), w, color)
    rl.draw_triangle(rl.Vector2(cx - h * 0.4, cy - h * 0.8), rl.Vector2(cx + h * 0.7, cy - h * 0.45),
                     rl.Vector2(cx - h * 0.4, cy - h * 0.1), color)
  elif name == "chevron":
    rl.draw_line_ex(rl.Vector2(cx - h * 0.3, cy - h * 0.7), rl.Vector2(cx + h * 0.45, cy), w, color)
    rl.draw_line_ex(rl.Vector2(cx + h * 0.45, cy), rl.Vector2(cx - h * 0.3, cy + h * 0.7), w, color)


def logo(cx, cy, s, color):
  """zhpilot double-chevron mark."""
  w = _w(s)
  h = s / 2
  rl.draw_line_ex(rl.Vector2(cx - h, cy + h * 0.5), rl.Vector2(cx, cy - h * 0.7), w, color)
  rl.draw_line_ex(rl.Vector2(cx, cy - h * 0.7), rl.Vector2(cx + h, cy + h * 0.5), w, color)
  rl.draw_line_ex(rl.Vector2(cx - h * 0.5, cy + h * 0.5), rl.Vector2(cx, cy - h * 0.1), w * 0.8, color)
  rl.draw_line_ex(rl.Vector2(cx, cy - h * 0.1), rl.Vector2(cx + h * 0.5, cy + h * 0.5), w * 0.8, color)
  rl.draw_circle(int(cx), int(cy + h * 0.75), w * 0.7, color)


def switch(rect, on):
  rl.draw_rectangle_rounded(rect, 0.5, 12, Zh.ACC if on else rl.Color(205, 216, 228, 255))
  knob_r = rect.height * 0.36
  kx = rect.x + rect.width - rect.height * 0.5 if on else rect.x + rect.height * 0.5
  rl.draw_circle(int(kx), int(rect.y + rect.height / 2), knob_r, Zh.WHITE)


class ZhButton(Widget):
  def __init__(self, label, primary=False, font_size=30, icon_name=None):
    super().__init__()
    self._label = label
    self._primary = primary
    self._font_size = font_size
    self._icon = icon_name

  def set_label(self, label):
    self._label = label

  def _render(self, rect):
    pressed = self.is_pressed
    if self._primary:
      fill = Zh.ACC2 if pressed else Zh.ACC
      fg = Zh.WHITE
    else:
      fill = Zh.PANEL2 if pressed else Zh.PANEL
      fg = Zh.TXT
    rl.draw_rectangle_rounded(rect, 0.24, 16, fill)
    if not self._primary:
      rl.draw_rectangle_rounded_lines_ex(rect, 0.24, 16, 2, Zh.LINE)
    if self._icon:
      icon(self._icon, rect.x + 52, rect.y + rect.height / 2, 46, fg)
      gui_label(rl.Rectangle(rect.x + 92, rect.y, rect.width - 120, rect.height), self._label,
                self._font_size, fg, FontWeight.SEMI_BOLD)
    else:
      gui_label(rect, self._label, self._font_size, fg, FontWeight.SEMI_BOLD,
                alignment=rl.GuiTextAlignment.TEXT_ALIGN_CENTER)