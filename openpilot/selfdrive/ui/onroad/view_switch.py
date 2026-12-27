"""Touch targets and vector icons for the four driving views."""
from enum import IntEnum
import math

import raylib_nb as rl
from openpilot.selfdrive.ui.onroad.hud_renderer import GLASS, HAIRLINE, SKY, STEEL, label, line
from openpilot.system.ui.lib.application import FontWeight
from openpilot.system.ui.lib.multilang import tr


class Layout(IntEnum):
  CHASE = 0
  SPLIT = 1
  FRONT = 2
  PANORAMA = 3


def _icon(view, x, y, s, color):
  if view == Layout.CHASE:
    for side in (-1, 1):
      line(x+side*9*s, y-17*s, x+side*22*s, y+17*s, 4*s, color)
    for dy in (-16, -3, 10):
      line(x, y+dy*s, x, y+(dy+7)*s, 3*s, color)
  elif view == Layout.PANORAMA:
    orbit = [rl.Vector2(x + 23*s*math.cos(i*math.pi/12), y + 11*s*math.sin(i*math.pi/12)) for i in range(25)]
    rl.draw_spline_linear(orbit, len(orbit), 3*s, color)
    rl.draw_circle_v(rl.Vector2(x+19*s, y-6*s), 5*s, color)
    rl.draw_circle_v(rl.Vector2(x, y), 4*s, color)
  else:
    box = rl.Rectangle(x-21*s, y-16*s, 42*s, 32*s)
    rl.draw_rectangle_rounded_lines_ex(box, 0.32, 8, 3*s, color)
    if view == Layout.SPLIT:
      line(x, y-15*s, x, y+15*s, 3*s, color)
    else:
      rl.draw_ring(rl.Vector2(x, y), 6*s, 10*s, 0, 360, 24, color)


def draw_switch(rect, selected: Layout, left_dm: bool) -> list[rl.Rectangle]:
  # Reserve the vehicle footprint relative to the visible road, not the full
  # display. The driver indicator keeps its fixed diameter when a sidebar opens.
  s = rect.height / 1080
  left = max(235, 240*s) if left_dm else max(42, 42*s)
  available = rect.width/2 - 196*s - left
  if available <= 0 or s <= 0:
    return []
  # Keep full-height touch targets. On a particularly narrow road, wrap the
  # icons into two rows before reducing their size.
  columns = 4 if available >= 400*s else 2
  s = min(s, available / (96*columns + 16))
  cell = (available - 16*s) / columns
  show_titles = columns == 4 and cell >= 168*s
  cell = min(cell, (197 if show_titles else 136)*s)
  height = (16 + 96*(len(Layout)//columns))*s
  x = rect.x + left
  y = rect.y + rect.height - height - 33*s
  panel = rl.Rectangle(x, y, columns*cell + 16*s, height)
  rl.draw_rectangle_rounded(panel, 0.52, 16, GLASS)
  rl.draw_rectangle_rounded_lines_ex(panel, 0.52, 16, 1.5*s, HAIRLINE)
  buttons = []
  for view, title in zip(Layout, (tr("Chase"), tr("Split"), tr("Front"), "AI 360°"), strict=True):
    row, col = divmod(view, columns)
    box = rl.Rectangle(x+8*s+col*cell, y+(8+96*row)*s, cell, 96*s)
    buttons.append(box)
    active = view == selected
    if active:
      rl.draw_rectangle_rounded(box, 0.5, 12, rl.Color(31, 88, 139, 245))
      line(box.x+0.3*cell, box.y+93*s, box.x+0.7*cell, box.y+93*s, 4*s, SKY)
    _icon(view, box.x+(37*s if show_titles else cell/2), box.y+47*s, s, SKY if active else STEEL)
    if show_titles:
      label(box.x+62*s, box.y, cell-66*s, box.height, title, 30*s, rl.WHITE if active else STEEL, FontWeight.SEMI_BOLD)
  return buttons
