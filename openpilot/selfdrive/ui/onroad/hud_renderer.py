"""Large-screen driving instruments. Geometry is shared by the classic and Reality cameras."""
import math
import time

import raylib_nb as rl
from openpilot.common.constants import CV
from openpilot.selfdrive.ui.onroad.driving_state import DriveState
from openpilot.selfdrive.ui.ui_state import UIStatus, ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets.label import gui_label

MINT = rl.Color(80, 245, 194, 255)
AMBER = rl.Color(255, 194, 89, 255)
STEEL = rl.Color(202, 217, 231, 255)
GLASS = rl.Color(7, 16, 28, 222)
HAIRLINE = rl.Color(200, 224, 255, 77)
SKY = rl.Color(120, 210, 255, 255)


def label(x, y, width, height, text, size, color=rl.WHITE, weight=FontWeight.MEDIUM, align=TextAlignment.CENTER):
  # The width of three-digit speeds and translated captions depends on the face.
  size = round(size)
  measured = measure_text_cached(gui_app.font(weight), text, size).x
  if measured > width:
    size = max(1, int(size * width / measured))
  gui_label(rl.Rectangle(x, y, width, height), text, size, color, weight, align)


def line(x, y, x2, y2, thickness, color):
  rl.draw_line_ex(rl.Vector2(x, y), rl.Vector2(x2, y2), thickness, color)


def _wheel(x, y, s, color):
  rl.draw_ring(rl.Vector2(x, y), 28*s, 34*s, 0, 360, 48, color)
  for dx, dy in ((-30, -6), (30, -6), (0, 30)):
    line(x, y, x + dx*s, y + dy*s, 6*s, color)
  rl.draw_circle_v(rl.Vector2(x, y), 11*s, color)


def _status(drive: DriveState, override: bool):
  if drive.car is None or drive.state is None:
    return tr("Unavailable"), AMBER
  if drive.car.steerFaultPermanent or drive.car.steerFaultTemporary:
    return tr("Steering unavailable"), AMBER
  if override or drive.car.steeringDisengage:
    return tr("Override"), AMBER
  if drive.stock and not drive.state.enabled:
    return tr("Stock ACC active"), AMBER
  if drive.steering or drive.speed_control:
    return tr("Assist active"), MINT
  if drive.state.enabled:
    return tr("Unavailable"), AMBER
  return tr("Manual"), rl.WHITE


def _assistance(cx, y, s, drive):
  title, color = _status(drive, ui_state.status == UIStatus.OVERRIDE)
  # One instrument, with independent lateral and longitudinal indicators.
  panel = rl.Rectangle(cx - 241*s, y + 26*s, 482*s, 126*s)
  rl.draw_rectangle_rounded(panel, 0.48, 16, GLASS)
  _wheel(cx - 172*s, y + 89*s, s, color)
  label(cx - 112*s, y + 33*s, 338*s, 58*s, title, 38*s, color, FontWeight.SEMI_BOLD, TextAlignment.LEFT)
  long_text = tr("Stock ACC") if drive.stock else tr("Speed")
  for dx, text, on, width in ((-105, tr("Steering"), drive.steering, 133), (57, long_text, drive.stock or drive.speed_control, 150)):
    axis_color = (SKY if drive.stock and dx > 0 else MINT) if on else STEEL
    center = rl.Vector2(cx + dx*s, y + 115*s)
    if on:
      rl.draw_circle_v(center, 6*s, axis_color)
    else:
      rl.draw_ring(center, 4*s, 6*s, 0, 360, 16, axis_color)
    label(cx + (dx+15)*s, y + 94*s, width*s, 42*s, text, 28*s, axis_color, align=TextAlignment.LEFT)

  if drive.car and rl.get_time() % 0.8 < 0.45:
    for side, on in ((-1, drive.car.leftBlinker), (1, drive.car.rightBlinker)):
      if on:
        x, cy = cx + side*304*s, y + 89*s
        line(x-22*side*s, cy, x+22*side*s, cy, 10*s, MINT)
        for sign in (-1, 1):
          line(x+24*side*s, cy, x, cy+23*sign*s, 10*s, MINT)


def _following(right, bottom, s, drive, metric):
  level, count = drive.gap
  if count:
    caption = (tr("Aggressive"), tr("Standard"), tr("Relaxed"))[level-1] if count == 3 else tr("Stock gap")
    label(right-312*s, bottom-60*s, 240*s, 54*s, caption, 34*s, rl.WHITE, align=TextAlignment.RIGHT)
    for i in range(count):
      w = (46-i*6)*s
      bar = rl.Rectangle(right - 24*s - w/2, bottom-(17+i*13)*s, w, 8*s)
      rl.draw_rectangle_rounded(bar, 0.8, 6, (MINT if count == 3 else SKY) if i < level else rl.Color(103, 121, 138, 255))
  if drive.distance is not None:
    value = f"{round(drive.distance)} m" if metric else f"{round(drive.distance * CV.METER_TO_FOOT)} ft"
    y = bottom - (136 if count else 84)*s
    left = right - measure_text_cached(gui_app.font(FontWeight.SEMI_BOLD), value, round(52*s)).x
    label(left-143*s, y+8*s, 126*s, 64*s, tr("Lead"), 31*s, STEEL, align=TextAlignment.RIGHT)
    label(right-196*s, y, 196*s, 74*s, value, 52*s, rl.WHITE, FontWeight.SEMI_BOLD, TextAlignment.RIGHT)


def draw_speed(x, y, s, speed, target, gear, number, metric, color):
  # Keep the units and selector fixed through a change in digit count.
  label(x+16*s, y+2*s, 292*s, 174*s, speed, 150*s, weight=FontWeight.BOLD, align=TextAlignment.RIGHT)
  gx = x + 332*s
  label(gx, y+29*s, 58*s, 69*s, gear, 54*s, weight=FontWeight.SEMI_BOLD, align=TextAlignment.LEFT)
  if gear in ("D", "M") and 1 <= number <= 7:
    label(gx+55*s, y+41*s, 50*s, 54*s, str(number), 35*s, SKY, align=TextAlignment.LEFT)
  label(gx, y+98*s, 112*s, 50*s, "km/h" if metric else "mph", 33*s, STEEL, align=TextAlignment.LEFT)
  if target is not None:
    line(x+460*s, y+43*s, x+460*s, y+139*s, 2*s, HAIRLINE)
    label(x+484*s, y+25*s, 140*s, 47*s, tr("SET"), 28*s, STEEL)
    label(x+484*s, y+63*s, 140*s, 86*s, target, 66*s, color,
          FontWeight.SEMI_BOLD)


def _sr_header(rect, drive, s, speed, target, wide, dark):
  x, y, w = rect.x, rect.y, rect.width
  ink = rl.WHITE if dark else rl.Color(19, 38, 61, 255)
  sub = STEEL if dark else rl.Color(57, 79, 104, 255)
  blue = SKY if dark else rl.Color(0, 92, 197, 255)
  accent = MINT if dark else rl.Color(0, 109, 88, 255)
  glass = GLASS if dark else rl.Color(247, 252, 255, 201)
  # Align the selector with the last digit. Reserve space for speeds above 99.
  left = x+44*s
  digits = min(294*s, measure_text_cached(gui_app.font(FontWeight.SEMI_BOLD), speed, round(151*s)).x + 8*s)
  label(left, y+6*s, digits, 168*s, speed, 151*s, ink, FontWeight.SEMI_BOLD, TextAlignment.LEFT)
  gx = left+digits+14*s
  label(gx, y+35*s, 54*s, 58*s, drive.gear, 46*s, ink, FontWeight.SEMI_BOLD, TextAlignment.LEFT)
  if drive.gear in ("D", "M") and 1 <= drive.car.gwmGearNumber <= 7:
    label(gx+47*s, y+43*s, 41*s, 44*s, str(drive.car.gwmGearNumber), 32*s, blue, FontWeight.SEMI_BOLD, TextAlignment.LEFT)
  label(gx, y+94*s, 108*s, 50*s, "km/h" if ui_state.is_metric else "mph", 32*s, sub, align=TextAlignment.LEFT)
  if target != "-":
    sx = gx + 126*s
    line(sx, y+50*s, sx, y+132*s, 2*s, rl.Color(sub.r, sub.g, sub.b, 80))
    label(sx+18*s, y+36*s, 118*s, 38*s, tr("SET"), 25*s, sub)
    label(sx+18*s, y+68*s, 118*s, 73*s, target, 58*s, blue if drive.stock or drive.speed_control else ink, FontWeight.SEMI_BOLD)

  cx = x+w/2
  title, tint = _status(drive, ui_state.status == UIStatus.OVERRIDE)
  color = accent if tint is MINT else (AMBER if dark else rl.Color(163, 74, 4, 255)) if tint is AMBER else ink
  cy = y+79*s
  rl.draw_rectangle_rounded(rl.Rectangle(cx-222*s, cy-49*s, 444*s, 98*s), 1, 20, glass)
  _wheel(cx-160*s, cy, .84*s, color)
  label(cx-107*s, cy-44*s, 288*s, 48*s, title, 35*s, color, FontWeight.SEMI_BOLD, TextAlignment.LEFT)
  for dx, text, on, active in ((-101, tr("Steering"), drive.steering, accent),
                               (29, tr("Stock ACC") if drive.stock else tr("Speed"), drive.stock or drive.speed_control, blue)):
    ax = cx + dx*s
    rl.draw_circle_v(rl.Vector2(ax, cy+22*s), 5*s, active if on else rl.Color(126, 146, 163, 187))
    label(ax+14*s, cy+4*s, (150 if dx > 0 else 107)*s, 36*s, text, 25*s, active if on else sub, align=TextAlignment.LEFT)
  if rl.get_time() % .8 < .45:
    for side, on in ((-1, drive.car.leftBlinker), (1, drive.car.rightBlinker)):
      if on:
        mx = cx+side*268*s
        for sign in (-1, 1):
          line(mx+14*side*s, cy, mx-10*side*s, cy+sign*22*s, 10*s, accent)
  right = x+w-48*s
  label(right-245*s, y+22*s, 245*s, 78*s, time.strftime("%H:%M"), 55*s, ink, FontWeight.SEMI_BOLD, TextAlignment.RIGHT)
  source = tr("Wide camera") if wide else tr("Front camera")
  label(right-436*s, y+100*s, 436*s, 44*s, f'{tr("Perception view")}   /   {source}', 28*s, sub, align=TextAlignment.RIGHT)


class HudRenderer:
  def __init__(self):
    self.cluster_seen = False

  def render(self, rect, drive: DriveState, *, available, wide, alert, notice="", panorama=False, perception=False,
             chase=False, dark=False):
    x, y, w, h = rect.x, rect.y, rect.width, rect.height
    s = min(w / 1760, h / 1080)
    right = x + w - 48*s
    rl.draw_rectangle_gradient_v(int(x), int(y+h-226*s), int(w), int(226*s)+1, rl.BLANK, rl.Color(2, 9, 19, 225))
    if drive.car is None:
      self.cluster_seen = False
    elif math.isfinite(drive.car.vEgoCluster) and drive.car.vEgoCluster > 0:
      self.cluster_seen = True
    speed, target = drive.speeds(ui_state.is_metric, self.cluster_seen)
    if chase:
      _sr_header(rect, drive, s, speed, target, wide, dark)
    else:
      rl.draw_rectangle_gradient_v(int(x), int(y), int(w), int(125*s), rl.Color(2, 9, 19, 242), rl.Color(2, 9, 19, 184))
      rl.draw_rectangle_gradient_v(int(x), int(y)+int(125*s), int(w), int(164*s), rl.Color(2, 9, 19, 184), rl.BLANK)
      color = SKY if drive.stock else MINT if drive.speed_control else rl.WHITE
      draw_speed(x, y, s, speed, target if drive.forward else None, drive.gear, drive.car.gwmGearNumber if drive.car else 0,
                 ui_state.is_metric, color)
      _assistance(x+w/2, y, s, drive)
      label(right-250*s, y+22*s, 250*s, 74*s, time.strftime("%H:%M"), 54*s, weight=FontWeight.SEMI_BOLD, align=TextAlignment.RIGHT)
      if available:
        source = tr("Wide camera") if wide else tr("Front camera")
        if perception:
          source = f'{source}  ·  {tr("Perception view")}'
        label(right-562*s, y+95*s, 562*s, 46*s, source, 30*s, STEEL, align=TextAlignment.RIGHT)
    if alert is not None:
      return
    if notice:
      width = min(660*s, measure_text_cached(gui_app.font(FontWeight.MEDIUM), notice, round(33*s)).x + 56*s)
      box = rl.Rectangle(x+44*s, y+182*s, width, 66*s)
      rl.draw_rectangle_rounded(box, 0.5, 12, GLASS)
      label(box.x+14*s, box.y, width-28*s, box.height, notice, 33*s, AMBER if drive.gear == "R" or panorama else STEEL)
    if ui_state.received_since_started("driverStateV2") and ui_state.sm["driverMonitoringState"].isRHD:
      right -= 210*s
    _following(right, y+h-31*s, s, drive, ui_state.is_metric)
