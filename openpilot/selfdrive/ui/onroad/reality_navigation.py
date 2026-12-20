"""Compact read-only view of the existing local map stream and route."""
import raylib_nb as rl

from openpilot.selfdrive.navigation.helpers import latest_gps_source
from openpilot.selfdrive.navigation.renderer import SIZE
from openpilot.selfdrive.ui.mici.onroad.navigation import NavigationPanel, format_distance
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment
from openpilot.system.ui.widgets.label import gui_label


class RealityNavigation(NavigationPanel):
  def _render(self, rect):
    # Do not display a stale map or a diagnostic panel in place of missing GPS or map frames.
    if not self.routing or self._texture is None or not self._frame_time or not self.map_ready or not latest_gps_source(ui_state.sm):
      return
    instruction = ui_state.sm['navInstruction']
    x, y, w = rect.x, rect.y, rect.width
    rl.draw_rectangle_rounded(rect, 0.18, 14, rl.Color(9, 17, 27, 238))
    rl.draw_texture_pro(self._texture, rl.Rectangle(0, 0, SIZE, SIZE),
                        rl.Rectangle(x + 12, y + 16, w - 24, w - 24), rl.Vector2(0, 0), 0, rl.WHITE)
    direction = instruction.maneuverModifier
    if direction in ("left", "right", "straight"):
      d = {"left": -1, "straight": 0, "right": 1}[direction]
      pts = [(0, 13), (0, -11), (-8, -3), (0, -11), (8, -3)] if not d else [
        (-9*d, 13), (-9*d, -5), (10*d, -5), (2*d, -13), (10*d, -5), (2*d, 3)]
      arrow = [rl.Vector2(x + 42 + a*1.4, y + w + 29 + b*1.4) for a, b in pts]
      rl.draw_spline_linear(arrow, len(arrow), 6, self._accent)
    gui_label(rl.Rectangle(x + 76, y + w, w - 100, 60), format_distance(max(0, instruction.maneuverDistance)),
              36, rl.WHITE, FontWeight.SEMI_BOLD, TextAlignment.RIGHT)
