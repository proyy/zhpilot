import raylib_nb as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui.onroad.reality_car import draw_car
from openpilot.system.ui.lib.application import FontWeight, TextAlignment
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.label import gui_label

INK = rl.Color(16, 23, 32, 255)
ACCENT = rl.Color(50, 133, 255, 255)
SECONDARY = rl.Color(182, 197, 216, 255)


def _preview(rect: rl.Rectangle, reality: bool):
  # Static illustrations of the two views. No camera or model is started in Settings.
  x, y, w, h = rect.x, rect.y, rect.width, rect.height
  cx, horizon = x + w / 2, y + h * 0.36

  def trapezoid(top, bottom, half_top, half_bottom, color):
    pts = [(cx - half_top, top), (cx - half_bottom, bottom), (cx + half_bottom, bottom), (cx + half_top, top)]
    rl.draw_triangle_fan(pts, 4, color)

  def lane_point(side, t):
    return rl.Vector2(cx + side * w * (0.014 + t * 0.25), horizon + h * 0.64 * t)

  rl.draw_rectangle_gradient_v(int(x), int(y), int(w), int(h), rl.Color(44, 79, 119, 255), rl.Color(207, 231, 244, 255))
  for side in (-1, 1):
    left = x if side == -1 else x + w
    hill = [(left, horizon - h * 0.13), (left, horizon), (cx, horizon)]
    rl.draw_triangle_fan(hill if side < 0 else hill[::-1], 3, rl.Color(42, 76, 83, 255))
  rl.draw_rectangle_gradient_v(int(x), int(horizon), int(w), int(y + h - horizon), rl.Color(84, 103, 121, 255), INK)
  trapezoid(horizon, y + h, w * 0.036, w * 0.48, rl.Color(70, 82, 96, 255))
  for side in (-1, 1):
    for start, stop in ((0.02, 0.06), (0.11, 0.19), (0.27, 0.41), (0.55, 0.79)):
      rl.draw_line_ex(lane_point(side, start), lane_point(side, stop), 2 + start * 9, rl.Color(210, 223, 235, 255))

  if reality:
    trapezoid(horizon + h * 0.03, y + h * 0.83, w * 0.008, w * 0.08, ACCENT)
    draw_car(cx, y + h * 0.91, w * 0.17)
  else:
    trapezoid(horizon + h * 0.03, y + h, w * 0.008, w * 0.15, rl.Color(133, 231, 172, 170))

  speed_x = x + 22 if reality else cx - 70
  gui_label(rl.Rectangle(speed_x, y + 12, 140, 66), "80", 56, rl.WHITE, FontWeight.BOLD,
            TextAlignment.LEFT if reality else TextAlignment.CENTER)


class _ViewCard(Widget):
  def __init__(self, reality: bool):
    super().__init__()
    self.reality = reality
    self.set_click_callback(self._select)

  def _select(self):
    if self.reality != ui_state.reality_view:
      ui_state.params.put_bool("RealityView", self.reality, block=True)
      ui_state.reality_view = self.reality

  def _render(self, rect: rl.Rectangle):
    selected = self.reality == ui_state.reality_view
    x, y, w, h = rect.x, rect.y, rect.width, rect.height
    bg = rl.Color(28, 53, 86, 255) if selected or self.is_pressed else INK
    rl.draw_rectangle_rounded(rect, 0.09, 14, bg)
    rl.draw_rectangle_rounded_lines_ex(rect, 0.09, 14, 5 if selected else 2, ACCENT if selected else rl.Color(63, 79, 100, 255))
    _preview(rl.Rectangle(x + 28, y + 28, w - 56, h - 223), self.reality)

    title = "Reality View" if self.reality else tr("Classic")
    subtitle = tr("Front camera and 3D road view") if self.reality else tr("Full-screen front camera")
    gui_label(rl.Rectangle(x + 36, y + h - 171, w - 142, 80), title, 52, rl.WHITE, FontWeight.SEMI_BOLD)
    gui_label(rl.Rectangle(x + 36, y + h - 89, w - 72, 60), subtitle, 34, SECONDARY)
    cx, cy = x + w - 66, y + h - 131
    if selected:
      rl.draw_circle_v(rl.Vector2(cx, cy), 28, ACCENT)
      rl.draw_line_ex(rl.Vector2(cx - 14, cy), rl.Vector2(cx - 4, cy + 10), 6, rl.WHITE)
      rl.draw_line_ex(rl.Vector2(cx - 6, cy + 10), rl.Vector2(cx + 14, cy - 10), 6, rl.WHITE)
    else:
      rl.draw_ring(rl.Vector2(cx, cy), 23, 27, 0, 360, 40, SECONDARY)


class DisplayLayout(Widget):
  def __init__(self):
    super().__init__()
    self._cards = [self._child(_ViewCard(reality)) for reality in (False, True)]

  def _render(self, rect: rl.Rectangle):
    x, y, w = rect.x + 18, rect.y, rect.width - 36
    gui_label(rl.Rectangle(x, y + 40, w, 98), tr("Driving view"), 66, rl.WHITE, FontWeight.SEMI_BOLD)
    card_w = (w - 40) / 2
    for i, card in enumerate(self._cards):
      card.render(rl.Rectangle(x + i * (card_w + 40), y + 192, card_w, rect.height - 444))
    note = tr("The 3D view estimates the road ahead. No 360° camera view is available.")
    gui_label(rl.Rectangle(x, y + rect.height - 188, w, 64), note, 34, SECONDARY)
    gui_label(rl.Rectangle(x, y + rect.height - 122, w, 64),
              tr("Changing the view does not change driving assistance."), 34, SECONDARY)
