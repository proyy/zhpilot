"""zhpilot big-screen design system — bright, clean, engineered.

Big-UI only (MainLayout path). Small screen (mici) untouched.
Function-first: no membership / pairing / upsell surfaces.
"""
import math
import pyray as rl
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets import Widget


class Zh:
  BG = rl.Color(246, 248, 251, 255)
  PANEL = rl.Color(255, 255, 255, 255)
  PANEL2 = rl.Color(238, 242, 247, 255)
  TILE = rl.Color(248, 250, 252, 255)
  LINE = rl.Color(16, 42, 67, 30)
  LINE_SOFT = rl.Color(16, 42, 67, 16)
  TXT = rl.Color(12, 26, 43, 255)
  TXT2 = rl.Color(67, 86, 107, 255)
  TXT3 = rl.Color(132, 150, 169, 255)
  ACC = rl.Color(8, 145, 178, 255)
  ACC2 = rl.Color(14, 116, 144, 255)
  ACC_DIM = rl.Color(8, 145, 178, 24)
  BLUE = rl.Color(37, 99, 235, 255)
  GREEN = rl.Color(5, 150, 105, 255)
  GREEN_DIM = rl.Color(5, 150, 105, 24)
  AMBER = rl.Color(217, 119, 6, 255)
  AMBER_DIM = rl.Color(217, 119, 6, 24)
  RED = rl.Color(225, 29, 72, 255)
  RED_DIM = rl.Color(225, 29, 72, 24)
  WHITE = rl.Color(255, 255, 255, 255)
  R = 0.16
  MARGIN = 48
  GAP = 26


def card(rect, fill=None, border=True, radius=Zh.R):
  rl.draw_rectangle_rounded(rect, radius, 16, fill or Zh.PANEL)
  if border:
    rl.draw_rectangle_rounded_lines_ex(rect, radius, 16, 2, Zh.LINE)


def chip(rect, text, fg, bg, font_size=26):
  rl.draw_rectangle_rounded(rect, 0.5, 12, bg)
  gui_label(rect, text, font_size, fg, FontWeight.SEMI_BOLD, alignment=rl.GuiTextAlignment.TEXT_ALIGN_CENTER)


def text(rect, s, size=32, color=Zh.TXT, weight=FontWeight.NORMAL, align=rl.GuiTextAlignment.TEXT_ALIGN_LEFT):
  gui_label(rect, s, size, color, weight, alignment=align)


def kicker(rect, s):
  text(rect, s, 25, Zh.ACC, FontWeight.SEMI_BOLD)


def title(rect, s, size=54):
  text(rect, s, size, Zh.TXT, FontWeight.BOLD)


def divider(rect):
  rl.draw_rectangle_rec(rect, Zh.LINE_SOFT)


def _w(s):
  return max(3.0, s * 0.085)


def icon(name, cx, cy, s, color):
  """Simple consistent line icons, centered at (cx,cy), nominal size s."""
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
      a = i * math.pi / 4
      rl.draw_line_ex(rl.Vector2(cx + math.cos(a) * h * 0.55, cy + math.sin(a) * h * 0.55),
                      rl.Vector2(cx + math.cos(a) * h * 0.85, cy + math.sin(a) * h * 0.85), w, color)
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
  rl.draw_rectangle_rounded(rect, 0.5, 12, Zh.ACC if on else Zh.PANEL2)
  if not on:
    rl.draw_rectangle_rounded_lines_ex(rect, 0.5, 12, 2, Zh.LINE)
  knob_r = rect.height * 0.36
  kx = rect.x + rect.width - rect.height * 0.5 if on else rect.x + rect.height * 0.5
  rl.draw_circle(int(kx), int(rect.y + rect.height / 2), knob_r, Zh.WHITE)


class ZhButton(Widget):
  def __init__(self, label, primary=False, font_size=34, icon_name=None):
    super().__init__()
    self._label = label
    self._primary = primary
    self._font_size = font_size
    self._icon = icon_name

  def set_label(self, label):
    self._label = label

  def _render(self, rect):
    pressed = self.is_pressed
    fill = (Zh.ACC2 if pressed else Zh.ACC) if self._primary else (Zh.PANEL2 if pressed else Zh.PANEL)
    fg = Zh.WHITE if self._primary else Zh.TXT
    rl.draw_rectangle_rounded(rect, 0.2, 16, fill)
    if not self._primary:
      rl.draw_rectangle_rounded_lines_ex(rect, 0.2, 16, 2, Zh.LINE)
    if self._icon:
      icon(self._icon, rect.x + 52, rect.y + rect.height / 2, 44, fg)
      gui_label(rl.Rectangle(rect.x + 96, rect.y, rect.width - 130, rect.height), self._label,
                self._font_size, fg, FontWeight.SEMI_BOLD)
    else:
      gui_label(rect, self._label, self._font_size, fg, FontWeight.SEMI_BOLD,
                alignment=rl.GuiTextAlignment.TEXT_ALIGN_CENTER)