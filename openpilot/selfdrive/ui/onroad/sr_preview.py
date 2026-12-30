"""Parked, labelled simulation sharing the onroad materials and projection."""
import math
from types import SimpleNamespace

import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.onroad.hud_renderer import GLASS, label
from openpilot.selfdrive.ui.onroad.reality_scene import Lead, Projection, Scene
from openpilot.selfdrive.ui.onroad.render_backend import Motion
from openpilot.selfdrive.ui.onroad.road_surface import draw_ground, draw_objects
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets import Widget


def _boulevard(proj, t, dark):
  """Fictional city, confined to the labelled parked preview."""
  vertices, colors = [], []

  def quad(a, b, c, d, low, high, alpha):
    vertices.extend((a, b, c, a, c, d))
    opacity = int(alpha) << 24
    colors.extend((low | opacity, low | opacity, high | opacity, low | opacity, high | opacity, high | opacity))

  # Draw the simulated ground markings and then the architecture back to front.
  passage = 15*t
  cross = (58-passage) % 90 - 10
  for y in np.arange(-5.25, 5.3, .75):
    quad((cross, y, 0), (cross, y+.44, 0), (cross+3, y+.44, 0), (cross+3, y, 0), 0xfffaf5, 0xfffaf5, 195)
  for y in (-1.8, 1.8):
    for x in np.arange(-6-passage % 9, 112, 9):
      if x >= -6 and abs(x-cross) > 3.5:
        quad((x, y-.067, 0), (x, y+.067, 0), (x+3.5, y+.067, 0), (x+3.5, y-.067, 0), 0xfff9f2, 0xfff9f2, 218)
  for y in (-3.6, 3.6):
    for x in np.arange(-15-passage % 30, 95, 30):
      if x < -9:
        continue
      if abs(x-cross) < 5:
        continue
      quad((x, y-.1, 0), (x, y+.1, 0), (x+2.4, y+.1, 0), (x+2.4, y-.1, 0), 0xfffaf5, 0xfffaf5, 177)
      quad((x+2, y-.47, 0), (x+2, y+.47, 0), (x+3.7, y, 0), (x+3.7, y, 0), 0xfffaf5, 0xfffaf5, 177)

  for i in reversed(range(16)):
    x = 11*i - passage % 11
    for s in (-1, 1):
      k = int(passage//11+i)*7 + s*3
      depth, y = 7 + k%3, s*(10 + k%4)
      top = -float(4 + k%9)
      opacity = np.clip((165-x)*1.95, 0, 255)
      shadow, light, face = (0x382719, 0x7c5c40, 0x523c2b) if dark else (0xb29c86, 0xfff9ef, 0xe0cfbe)
      quad((x, y, 0), (x+depth, y, 0), (x+depth, y-s*2.8, 0), (x-1.4, y-s*2.8, 0), 0x342819, 0xbdb29f, opacity*.25)
      quad((x, y, 0), (x, y+9*s, 0), (x, y+9*s, top), (x, y, top), shadow, face, opacity)
      quad((x, y, 0), (x+depth, y, 0), (x+depth, y, top), (x, y, top), face, light, opacity)
      quad((x, y, top), (x+depth, y, top), (x+depth, y+9*s, top), (x, y+9*s, top), light, light, opacity)
      for floor in range(1, int(-top), 2):
        z = -float(floor)
        quad((x+.42, y, z), (x+depth-.42, y, z), (x+depth-.42, y, z-.71), (x+.42, y, z-.71),
             0xfcebcd if dark else shadow, light, opacity*(.37 if dark else .26))
      for offset in np.arange(1.6, depth-.5, 1.6):
        u = x+offset
        quad((u, y, 0), (u+.08, y, 0), (u+.08, y, top), (u, y, top), face, light, opacity*.8)
      quad((x, y, 0), (x+.12, y, 0), (x+.12, y, top), (x, y, top), light, light, opacity)
  rl.cpu.target_raylib()
  rl.cpu.triangles(proj.project(np.asarray(vertices), path=True).astype(np.float32), np.asarray(colors, np.uint32), rl.cpu.TRIANGLE_LIST)


def _signals(rect, proj, t):
  # Simulated through/right signals are never part of a live Scene.
  d = (58-15*t) % 90 - 10
  if d < -4:
    return
  s = min(rect.height/1080, rect.width/1800)
  r = s * min(50., 920./(d+18))
  x, y = proj.project(np.array([[d+8., 3.6, -4.9]]), path=True)[0]
  for i, color in enumerate((rl.Color(26, 203, 124, 255), rl.Color(249, 68, 74, 255))):
    cx = x + r * (i*2.6-1.3)
    rl.draw_rectangle_rounded(rl.Rectangle(cx-r, y-r, 2*r, 3.55*r), 1, 16, GLASS)
    rl.draw_circle_v(rl.Vector2(cx, y), r*.82, color)
    arrow = [(0, .44), (0, -.46), (-.39, -.07), (0, -.46), (.39, -.07)] if not i else [
      (-.36, .41), (-.36, -.12), (.43, -.12), (.06, -.48), (.43, -.12), (.06, .25)]
    pts = [rl.Vector2(cx+r*a, y+r*b) for a, b in arrow]
    rl.draw_spline_linear(pts, len(pts), r*.19, rl.WHITE)
    label(cx-r, y+r, 2*r, 1.26*r, str((24 if i else 33)-int(t % 6)), r*1.05)


def illustration(rect, t=0., dark=False, *, signals=False):
  x = np.linspace(0, 114, 55)
  bend = .00018*math.sin(t*.45)

  def curve(offset=0., height=1.3):
    return np.column_stack((x, bend*x*x + offset, np.full_like(x, height)))

  leads = []
  for offset, d in ((0, 26 + 6*math.sin(.75*t)), (-3.6, 13 + 10*math.cos(.51*t)), (3.6, 42 + 9*math.sin(.53*t))):
    leads.append(Lead(d, bend*d*d+offset))
  scene = Scene(curve(0., 0.), [(curve(y), .95) for y in (-5.4, 5.4)],
                [(curve(y), .98) for y in (-6., 6.)], leads)
  car = SimpleNamespace(standstill=False, yawRate=bend*400, steeringAngleDeg=bend*32000, leftBlindspot=False, rightBlindspot=False,
                        brakePressed=6 < t % 12 < 7.4, leftBlinker=8 < t % 12 < 11.5, rightBlinker=False)
  motion = Motion()
  motion.distance = t*15 % 120
  motion.dark = dark
  rl.begin_scissor_mode(int(rect.x), int(rect.y), int(rect.width), int(rect.height))
  proj = Projection(rect, 1.3, None)
  draw_ground(rect, proj, scene, motion)
  _boulevard(proj, t, dark)
  draw_objects(rect, proj, scene, car, True, 15., motion)
  if signals:
    _signals(rect, proj, t)
  rl.end_scissor_mode()


class SRPreview(Widget):
  def __init__(self):
    super().__init__()
    self.start = rl.get_time()
    self.set_click_callback(gui_app.pop_widget)

  def _render(self, rect):
    if ui_state.started or ui_state.ignition:
      gui_app.pop_widget()
      return
    t = rl.get_time() - self.start
    illustration(rect, t, t % 24 > 12, signals=True)
    for x, w, text in ((rect.x + 40, 340, tr("3D SR Preview")), (rect.x + rect.width - 230, 190, tr("Close"))):
      box = rl.Rectangle(x, rect.y + 40, w, 82)
      rl.draw_rectangle_rounded(box, 1., 16, GLASS)
      label(x, box.y, w, box.height, text, 34)
