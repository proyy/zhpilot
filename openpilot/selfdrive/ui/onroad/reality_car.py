"""Draw the local vehicle and its independent lamps from one cached texture atlas."""

import raylib_nb as rl

from openpilot.system.ui.lib.application import gui_app


def draw_car(cx: float, bottom: float, width: float, *, brake: bool = False, left: bool = False, right: bool = False) -> None:
  """Width includes mirrors. The roof is 0.88 widths above the tyre contact line."""
  if width <= 0:
    return

  atlas = gui_app.texture("images/reality_car.png")
  scale = width / 1000
  origin = rl.Vector2(0, 0)

  # The SVG anchors the car at (600, 895). Lamp strips are packed beneath the body
  # with a vertical offset, keeping their exact horizontal position.
  def layer(x: int, y: int, w: int, h: int, offset: int = 0):
    dest = rl.Rectangle(cx + (x - 600) * scale, bottom + (y - offset - 895) * scale, w * scale, h * scale)
    rl.draw_texture_pro(atlas, rl.Rectangle(x, y, w, h), dest, origin, 0, rl.WHITE)

  layer(0, 0, 1200, 970)
  if brake:
    layer(350, 970, 500, 110, 756)
    layer(20, 1080, 1160, 170, 667)
  if left:
    layer(95, 1250, 380, 140, 808)
  if right:
    layer(725, 1250, 380, 140, 808)
