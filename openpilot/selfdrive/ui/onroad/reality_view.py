"""Large-screen Reality View. Read-only composition of VisionIPC, perception and the driving HUD."""
from enum import IntEnum
import math
import time

import numpy as np
import raylib_nb as rl

from openpilot.cereal import log
from openpilot.cereal.visionipc import VisionStreamType
from openpilot.common.constants import CV
from openpilot.selfdrive.ui.onroad.alert_renderer import get_alert
from openpilot.selfdrive.ui.onroad.reality_car import draw_car
from openpilot.selfdrive.ui.onroad.reality_scene import Projection, Scene, clipped_path, read_scene
from openpilot.selfdrive.ui.panorama.live import LivePanorama
from openpilot.selfdrive.ui.ui_state import UIStatus, ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.polygon import draw_polygon, Gradient
from openpilot.system.ui.widgets.label import gui_label

INK = rl.Color(12, 19, 29, 255)
GLASS = rl.Color(8, 15, 25, 215)
STEEL = rl.Color(191, 208, 224, 255)
BLUE = rl.Color(50, 133, 255, 255)
MINT = rl.Color(85, 235, 178, 255)
AMBER = rl.Color(255, 187, 77, 255)
GEARS = {"drive": "D", "manumatic": "M", "neutral": "N", "park": "P", "reverse": "R", "low": "L", "sport": "S", "brake": "B", "eco": "E"}


class Layout(IntEnum):
  CHASE = 0
  SPLIT = 1
  FRONT = 2
  PANORAMA = 3


def fresh(service: str, now: float, timeout: float = 0.4) -> bool:
  sm = ui_state.sm
  return (ui_state.received_since_started(service) and sm.valid[service] and sm.alive[service]
          and 0 <= now - sm.recv_time[service] <= timeout)


def calibrated(calib, wide: bool) -> bool:
  if calib.calStatus != log.ExtrinsicsCalibration.Status.calibrated or not calib.height or not 0.4 < calib.height[0] < 3:
    return False
  rotations = [calib.rpyCalib, calib.wideFromDeviceEuler] if wide else [calib.rpyCalib]
  return all(len(rpy) == 3 and all(abs(angle) < 0.5 for angle in rpy) for rpy in rotations)


def _label(x, y, width, height, text, size, color=rl.WHITE, weight=FontWeight.MEDIUM, align=TextAlignment.CENTER):
  gui_label(rl.Rectangle(x, y, width, height), text, size, color, weight, align)


def _pill(x, y, w, h, color=GLASS):
  rl.draw_rectangle_rounded(rl.Rectangle(x, y, w, h), 1, 16, color)


def _wheel(cx, cy, radius, color):
  rl.draw_ring(rl.Vector2(cx, cy), radius - 5, radius, 0, 360, 36, color)
  rl.draw_circle(int(cx), int(cy), radius * 0.36, color)
  for dx, dy in ((-1, -0.12), (1, -0.12), (0, 1)):
    rl.draw_line_ex(rl.Vector2(cx, cy), rl.Vector2(cx + dx * (radius - 2), cy + dy * (radius - 2)), 5, color)


def _background(rect, split):
  x, y, w, h = map(int, (rect.x, rect.y, rect.width, rect.height))
  if split:
    rl.draw_rectangle_gradient_v(x, y, w, h, rl.Color(15, 28, 44, 255), rl.Color(51, 67, 81, 255))
  else:
    # Keep the front video unwarped. Fade it out where the virtual road begins.
    rl.draw_rectangle_gradient_v(x, y + int(0.375*h), w, int(0.24*h) + 1, rl.Color(42, 53, 67, 0), rl.Color(42, 53, 67, 255))
    rl.draw_rectangle_gradient_v(x, y + int(0.615*h), w, int(0.385*h) + 1, rl.Color(42, 53, 67, 255), INK)
  rl.draw_rectangle_gradient_h(x, y, w // 5, h, rl.Color(4, 12, 22, 112), rl.BLANK)
  rl.draw_rectangle_gradient_h(x + w - w // 5, y, w // 5, h, rl.BLANK, rl.Color(4, 12, 22, 112))


def _scene(rect, proj: Projection, scene: Scene, car, lateral_active: bool):
  split = proj.transform is None
  _background(rect, split)

  # Boundaries continue only to the ego bumper. No invented lane count or dashed/solid classification.
  def boundary(points, half_width, intensity, rgb):
    # Quantize alpha so the gradient cache is effective across successive model updates.
    peak = 28 * round(intensity * 8)
    fade = Gradient((0, 0), (0, 1), [rl.Color(*rgb, alpha) for alpha in (0, peak, peak, 0)],
                    [0.18 if split else 0.29, 0.39 if split else 0.48, 0.61, 0.77])
    draw_polygon(rect, proj.ribbon(points, half_width), gradient=fade)

  for points, confidence in scene.edges:
    boundary(points, 0.17, 0.34 * confidence, (97, 142, 175))
    boundary(points, 0.045, 0.82 * confidence, (180, 205, 226))
  for points, confidence in scene.lanes:
    boundary(points, 0.048, confidence, (233, 243, 255))

  path = clipped_path(scene)
  if len(path) > 1:
    color = BLUE if lateral_active else STEEL
    gradient = Gradient((0, 0), (0, 1), [rl.Color(color.r, color.g, color.b, a) for a in
                                       ((0, 205, 102) if lateral_active else (0, 68, 38))], [0.16, 0.6, 0.88])
    if lateral_active:
      draw_polygon(rect, proj.ribbon(path, 0.98, path=True), rl.Color(54, 143, 255, 33))
    draw_polygon(rect, proj.ribbon(path, 0.82, path=True), gradient=gradient)
    for side in (-1, 1):
      line = path + [0, 0.82 * side, 0]
      draw_polygon(rect, proj.ribbon(line, 0.019, path=True), rl.Color(95, 204, 255, 235) if lateral_active else rl.Color(202, 220, 240, 97))

  for lead in reversed(scene.leads):
    z = np.interp(lead.distance, scene.path[:, 0], scene.path[:, 2]) if len(scene.path) else 0.
    px, py = proj.project(np.array([[lead.distance, lead.lateral, z]]), path=True)[0]
    if rect.x + 16 < px < rect.x + rect.width - 16 and rect.y < py < rect.y + rect.height:
      if split:
        # An abstract target, not a claim about the detected vehicle's class or orientation.
        w = max(28.0, 1.8 * proj.focal / (lead.distance + proj.focal / proj.near_scale))
        rl.draw_rectangle_rounded(rl.Rectangle(px - w/2, py - w*0.62, w, w*0.62), 0.4, 10, STEEL)
        rl.draw_rectangle_rounded(rl.Rectangle(px - w*0.39, py - w*0.52, w*0.78, w*0.25), 0.4, 10, INK)
      rl.draw_line_ex(rl.Vector2(px - 28, py), rl.Vector2(px, py + 12), 7, rl.WHITE)
      rl.draw_line_ex(rl.Vector2(px, py + 12), rl.Vector2(px + 28, py), 7, rl.WHITE)

  cx = proj.cx
  bottom = rect.y + rect.height * 0.91
  width = proj.near_scale * (1.7 if split else 2.1)
  blink = rl.get_time() % 0.8 < 0.45
  draw_car(cx, bottom, width, brake=car.brakePressed, left=car.leftBlinker and blink, right=car.rightBlinker and blink)
  for side, occupied in ((-1, car.leftBlindspot), (1, car.rightBlindspot)):
    if occupied:
      x = cx + side * (width * 0.55 + 100)
      _pill(x - 96, bottom - 139, 192, 64)
      _label(x - 92, bottom - 139, 184, 64, tr("Check left") if side < 0 else tr("Check right"), 30, AMBER)


class RealityView:
  def __init__(self):
    self.layout = Layout.CHASE
    self.buttons: list[rl.Rectangle] = []
    self.cluster_seen = False
    self.navigation = None
    self.panorama: LivePanorama | None = None
    self.texture = None
    self.preview = None

  def stop_panorama(self):
    if self.panorama is not None:
      self.panorama.close()
      self.panorama = None
    if self.texture is not None:
      rl.unload_texture(self.texture)
      self.texture = None
    self.preview = None

  def _reconstruct(self, camera, wide, car, height, now):
    timestamp = camera.client.timestamp_sof * 1e-9
    if self.panorama is not None:
      p = self.panorama
      if p.failed and p.stream == camera.stream_type:
        return None
      if p.stream != camera.stream_type or timestamp < p.last or (timestamp - p.last > 0.45 and p.last > 0) or p.closed.is_set():
        self.stop_panorama()
    if self.panorama is None:
      self.panorama = LivePanorama(camera.stream_type)
    try:
      self.panorama.submit(camera, wide, car, height, timestamp, now)
    except (TypeError, ValueError, BufferError):
      self.stop_panorama()
      return None
    preview = self.panorama.latest
    return preview if preview and preview.fresh(timestamp, now) else None

  def _draw_panorama(self, rect, preview, car, now):
    if self.texture is None:
      image = rl.Image(None, 640, 480, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8)
      self.texture = rl.load_texture_from_image(image)
      rl.set_texture_filter(self.texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
    if preview is not self.preview:
      rl.update_texture(self.texture, preview.rgb)
      self.preview = preview
    w = min(rect.width - 40, (rect.height - 355) * 4/3)
    x, y = rect.x + (rect.width-w)/2, rect.y + 248
    for top, height, gap in ((0, 320, 0), (320, 160, 10)):
      dst = rl.Rectangle(x, y + top*w/640 + gap, w, height*w/640)
      rl.draw_texture_pro(self.texture, rl.Rectangle(0, top, 640, height), dst, rl.Vector2(0, 0), 0, rl.WHITE)
    blink = rl.get_time() % 0.8 < 0.45
    draw_car(x+w/2, y+w*0.455, w*0.158, brake=car.brakePressed, left=car.leftBlinker and blink, right=car.rightBlinker and blink)
    _pill(x+14, y+w/2+22, 110, 46)
    _label(x+14, y+w/2+22, 110, 46, "360°", 28)
    _pill(x+w/2-80, y+w/2+22, 160, 46)
    _label(x+w/2-80, y+w/2+22, 160, 46, tr("Front"), 27)
    _label(x, y-63, w, 56, tr("AI reconstruction · not live"), 36, AMBER, FontWeight.SEMI_BOLD)
    stats_y = y + 0.75*w + 17
    _label(x, stats_y, w/3, 60, f'{tr("History")} {preview.history}%', 30, STEEL)
    _label(x+w/3, stats_y, w/3, 60, f'{tr("Generated")} {preview.generated}%', 30, AMBER)
    _label(x+2*w/3, stats_y, w/3, 60, f'{round((now-preview.received)*1000)} ms', 30, STEEL)

  def select(self, pos) -> bool:
    for i, button in enumerate(self.buttons):
      if rl.check_collision_point_rec(rl.Vector2(pos.x, pos.y), button):
        self.layout = Layout(i)
        return True
    return False

  def render(self, rect, camera):
    sm = ui_state.sm
    now = time.monotonic()
    available = camera._acquire_frame() and 0 <= rl.get_time() - camera.frame_received_at < 0.4
    wide = camera.stream_type == VisionStreamType.VISION_STREAM_WIDE_ROAD
    car = sm["carState"] if fresh("carState", now) and sm["carState"].canValid else None
    gear = GEARS.get(str(car.gearShifter), "-") if car else "-"
    controls = sm["carControl"] if fresh("carControl", now) else None
    state = sm["selfdriveState"] if fresh("selfdriveState", now) else None
    forward = gear in ("D", "M", "L", "S", "B", "E")
    active = forward and state is not None and state.enabled and controls is not None
    steering = bool(active and controls.latActive)
    speed_control = bool(active and controls.longActive)
    scene = None
    mode = self.layout
    calib = sm["extrinsicsCalibration"]
    if available and forward and mode != Layout.FRONT and fresh("modelV2", now):
      # Do not put a stale detection on a newer video frame, even after a subscriber stall.
      sof = camera.client.timestamp_sof
      model = sm["modelV2"]
      if not sof or not model.timestampEof or abs(sof - model.timestampEof) < 350_000_000:
        radar_ok = fresh("radarState", now) and abs(sm.logMonoTime["radarState"] - sm.logMonoTime["modelV2"]) < 250_000_000
        scene = read_scene(model, sm["radarState"] if radar_ok else None, stationary=car.standstill or abs(car.vEgo) < 0.1)
    if scene is None:
      mode = Layout.FRONT
    elif mode in (Layout.CHASE, Layout.PANORAMA) and not (camera.device_camera and fresh("extrinsicsCalibration", now, 2.5)
                                                         and calibrated(calib, wide)):
      mode = Layout.SPLIT if mode == Layout.CHASE else Layout.FRONT

    preview = None
    if mode == Layout.PANORAMA and camera.client.timestamp_sof and abs(camera.client.timestamp_sof - sm.logMonoTime["carState"]) < 250_000_000:
      preview = self._reconstruct(camera, wide, car, calib.height[0], now)
    else:
      self.stop_panorama()
    if self.layout == Layout.PANORAMA:
      scene = None
      if not preview:
        mode = Layout.FRONT

    x, y, w, h = rect.x, rect.y, rect.width, rect.height
    video_w = round(w * 0.58) if mode == Layout.SPLIT else round(w * 0.49) if preview else w
    video_y = y - int(0.205 * h) if mode == Layout.CHASE else y
    rl.draw_rectangle_rec(rect, INK)
    if available:
      rl.begin_scissor_mode(int(x), int(y), int(video_w), int(h))
      video_h = min(h, video_w * camera.frame.height / camera.frame.width) if preview else h
      camera._draw_frame(rl.Rectangle(x, video_y + (h-video_h)/2, video_w, video_h))
      rl.end_scissor_mode()
    else:
      _label(x, y + h/2 - 60, w, 120, tr("Front camera unavailable"), 58, AMBER)
    if scene:
      split = mode == Layout.SPLIT
      road = rl.Rectangle(x + video_w, y, w - video_w, h) if split else rect
      rl.begin_scissor_mode(int(road.x), int(y), int(road.width), int(h))
      proj = Projection(road, 1.3 if split else calib.height[0], None if split else camera.camera_transform)
      _scene(road, proj, scene, car, steering)
      rl.end_scissor_mode()

    self._hud(rect, car, gear, state, steering, speed_control, scene, mode, available, wide)
    if preview:
      self._draw_panorama(rl.Rectangle(x+video_w, y, w-video_w, h), preview, car, now)
    nav = sm["navInstruction"]
    if (self.layout != Layout.PANORAMA and fresh("navInstruction", now, 2.5) and gear not in ("P", "R") and
        all(math.isfinite(value) for value in (nav.maneuverDistance, nav.distanceRemaining, nav.timeRemaining))):
      # Subscribe only when the existing navigator already has a route. Never start a map download here.
      if self.navigation is None:
        from openpilot.selfdrive.ui.onroad.reality_navigation import RealityNavigation
        self.navigation = RealityNavigation()
      self.navigation.render(rl.Rectangle(x + video_w - 310, y + 155, 270, 352))

  def _hud(self, rect, car, gear, state, steering, speed_control, scene, mode, available, wide):
    x, y, w, h = rect.x, rect.y, rect.width, rect.height
    rl.draw_rectangle_gradient_v(int(x), int(y), int(w), 265, rl.Color(2, 8, 16, 222), rl.BLANK)
    rl.draw_rectangle_gradient_v(int(x), int(y + h - 165), int(w), 165, rl.BLANK, rl.Color(2, 8, 16, 190))

    metric = ui_state.is_metric
    speed, target = "-", "-"
    if car:
      self.cluster_seen |= car.vEgoCluster != 0
      v = car.vEgoCluster if self.cluster_seen else car.vEgo
      if math.isfinite(v):
        speed = str(round(max(0, v) * (CV.MS_TO_KPH if metric else CV.MS_TO_MPH)))
      if 0 < car.vCruiseCluster < 255:
        target = str(round(car.vCruiseCluster * (1 if metric else CV.KPH_TO_MPH)))
    else:
      self.cluster_seen = False
    _label(x + 23, y + 6, 280, 156, speed, 134, weight=FontWeight.BOLD)
    _label(x + 32, y + 157, 145, 54, "km/h" if metric else "mph", 34)
    _pill(x + 176, y + 155, 75, 58)
    _label(x + 176, y + 155, 75, 58, gear, 35, weight=FontWeight.BOLD)
    _pill(x + 312, y + 40, 136, 116)
    _label(x + 321, y + 48, 118, 38, tr("SET"), 25, STEEL)
    _label(x + 318, y + 83, 124, 64, target, 54, MINT if speed_control else rl.WHITE, FontWeight.SEMI_BOLD)

    if state is None or car is None or (state.enabled and ui_state.status != UIStatus.OVERRIDE and not (steering or speed_control)):
      status, color = tr("Unavailable"), AMBER
    elif ui_state.status == UIStatus.OVERRIDE:
      status, color = tr("Override"), AMBER
    elif state.enabled and ui_state.status == UIStatus.ENGAGED:
      status, color = tr("Assist active"), MINT
    else:
      status, color = tr("Manual"), rl.WHITE
    cx = x + (w * 0.79 if mode == Layout.SPLIT else w / 2)
    _pill(cx - 182, y + 39, 364, 84)
    _wheel(cx - 131, y + 81, 25, color)
    _label(cx - 97, y + 39, 252, 84, status, 36, color, FontWeight.SEMI_BOLD)
    for i, (name, on) in enumerate(((tr("Steering"), steering), (tr("Speed"), speed_control))):
      bx = cx - 182 + 184 * i
      _pill(bx, y + 132, 180, 51)
      rl.draw_circle(int(bx + 23), int(y + 158), 6, MINT if on else STEEL)
      _label(bx + 34, y + 132, 135, 51, name, 24, MINT if on else STEEL)

    _label(x + w - 231, y + 30, 185, 68, time.strftime("%H:%M"), 45, weight=FontWeight.SEMI_BOLD, align=TextAlignment.RIGHT)
    if available:
      source = tr("Wide camera") if wide else tr("Front camera")
      sx = x + (w * 0.58 if mode == Layout.SPLIT else w)
      if mode == Layout.PANORAMA:
        _pill(x+32, y+220, 226, 52)
        _label(x+32, y+220, 226, 52, source, 28)
      else:
        _label(sx - 358, y + (46 if mode == Layout.SPLIT else 94), 312, 46, source, 28, align=TextAlignment.RIGHT)
    if gear == "R":
      notice = tr("Reverse · front only")
    elif mode == Layout.PANORAMA:
      notice = ""
    elif self.layout == Layout.PANORAMA and available:
      if self.panorama is not None and self.panorama.missing:
        notice = tr("Install models in Display")
      else:
        notice = tr("Preparing panorama") if self.panorama and not self.panorama.failed else tr("AI unavailable")
    elif scene:
      notice = tr("Perception view")
    elif available and self.layout != Layout.FRONT and gear != "P":
      notice = tr("Waiting for perception")
    else:
      notice = tr("Camera only") if available else ""

    right_dm = ui_state.sm['driverMonitoringState'].isRHD and ui_state.received_since_started('driverStateV2')
    right = x + (w * 0.58 - 32 if mode == Layout.SPLIT else w - (245 if right_dm else 44))
    _label(right - 438, y + h - 107, 438, 65, notice, 32, AMBER if gear == "R" else STEEL, align=TextAlignment.RIGHT)
    if scene and scene.leads:
      lead = scene.leads[0].distance
      distance = f"{round(lead)} m" if metric else f"{round(lead * CV.METER_TO_FOOT)} ft"
      _pill(x + 46, y + 242, 240, 70)
      _label(x + 54, y + 242, 224, 70, f'{tr("Lead")}  {distance}', 32)
    if state and ui_state.has_longitudinal_control and gear not in ("R", "P", "-"):
      if mode == Layout.PANORAMA:
        right = x + w*0.49 - 28
      personality = (tr("Aggressive"), tr("Standard"), tr("Relaxed"))
      if state.personality.raw < len(personality):
        _label(right - 348, y + h - 164, 289, 62, personality[state.personality.raw], 36, align=TextAlignment.RIGHT)
        for i in range(3):
          width = 38 - 6 * i
          rl.draw_rectangle_rounded(rl.Rectangle(right - 19 - width/2, y + h - 123 - i * 14, width, 7), 1, 6,
                                    STEEL if i <= state.personality.raw else rl.Color(78, 92, 109, 255))

    self.buttons.clear()
    if get_alert(ui_state.sm) is not None:
      return
    offset = 235 if ui_state.received_since_started("driverStateV2") and not ui_state.sm['driverMonitoringState'].isRHD else 42
    bx, by = x + offset, y + h - 128
    _pill(bx, by, 636, 94)
    for i, name in enumerate((tr("Chase"), tr("Split"), tr("Front"), "AI 360°")):
      button = rl.Rectangle(bx + 8 + i * 156, by + 8, 152, 78)
      self.buttons.append(button)
      selected = i == (self.layout if self.layout == Layout.PANORAMA else mode)
      if selected:
        rl.draw_rectangle_rounded(button, 1, 12, BLUE)
      _label(button.x, button.y, button.width, button.height, name, 32, rl.WHITE if selected else STEEL)
