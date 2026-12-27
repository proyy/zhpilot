"""Large-screen Reality View. Read-only composition of VisionIPC, perception and the driving HUD."""
import math
import time

import raylib_nb as rl

from openpilot.cereal import log
from openpilot.cereal.visionipc import VisionStreamType
from openpilot.selfdrive.ui.onroad.alert_renderer import get_alert
from openpilot.selfdrive.ui.onroad.driving_state import DriveState, fresh
from openpilot.selfdrive.ui.onroad.hud_renderer import AMBER, GLASS, HAIRLINE, STEEL, HudRenderer, label as _label
from openpilot.selfdrive.ui.onroad.reality_car import draw_car
from openpilot.selfdrive.ui.onroad.view_switch import Layout, draw_switch
from openpilot.selfdrive.ui.onroad.reality_scene import Projection, read_scene
from openpilot.selfdrive.ui.onroad.road_surface import draw_scene as _scene
from openpilot.selfdrive.ui.panorama.live import LivePanorama
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight
from openpilot.system.ui.lib.multilang import tr

INK = rl.Color(12, 19, 29, 255)


def calibrated(calib, wide: bool) -> bool:
  if calib.calStatus != log.ExtrinsicsCalibration.Status.calibrated or not calib.height or not 0.4 < calib.height[0] < 3:
    return False
  rotations = [calib.rpyCalib, calib.wideFromDeviceEuler] if wide else [calib.rpyCalib]
  return all(len(rpy) == 3 and all(abs(angle) < 0.5 for angle in rpy) for rpy in rotations)


def _pill(x, y, w, h, color=GLASS):
  rl.draw_rectangle_rounded(rl.Rectangle(x, y, w, h), 1, 16, color)


def _steer_ratio():
  return ui_state.sm["carParams"].steerRatio if ui_state.received_since_started("carParams") else 0.


class RealityView:
  def __init__(self):
    self.layout = Layout.CHASE
    self.align_forward = False
    self.buttons: list[rl.Rectangle] = []
    self.hud = HudRenderer()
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
    w = min(rect.width - 36, (rect.height - 360) * 4/3)
    x, y = rect.x + (rect.width-w)/2, rect.y + (rect.height - w*0.75)/2
    for top, height, gap in ((0, 320, 0), (320, 160, 10)):
      dst = rl.Rectangle(x, y + top*w/640 + gap, w, height*w/640)
      rl.draw_texture_pro(self.texture, rl.Rectangle(0, top, 640, height), dst, rl.Vector2(0, 0), 0, rl.WHITE)
    draw_car(x+w/2, y+w*0.455, w*0.158, car=car, ratio=_steer_ratio())
    _pill(x+14, y+w/2+22, 110, 46)
    _label(x+14, y+w/2+22, 110, 46, "360°", 28)
    _pill(x+w/2-80, y+w/2+22, 160, 46)
    _label(x+w/2-80, y+w/2+22, 160, 46, tr("Front"), 27)
    _pill(x+16, y+16, 460, 58)
    _label(x+24, y+16, 444, 58, tr("AI reconstruction · not live"), 32, AMBER, FontWeight.SEMI_BOLD)
    stats_y = y + 0.75*w - 54
    rl.draw_rectangle_rec(rl.Rectangle(x, stats_y, w, 64), GLASS)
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
    drive = DriveState.read(ui_state, now)
    car = drive.car
    scene = None
    mode = self.layout
    calib = sm["extrinsicsCalibration"]
    if available and drive.forward and mode != Layout.FRONT and fresh(ui_state, "modelV2", now):
      # Do not put a stale detection on a newer video frame, even after a subscriber stall.
      sof = camera.client.timestamp_sof
      model = sm["modelV2"]
      if not sof or not model.timestampEof or abs(sof - model.timestampEof) < 350_000_000:
        radar_ok = fresh(ui_state, "radarState", now) and abs(sm.logMonoTime["radarState"] - sm.logMonoTime["modelV2"]) < 250_000_000
        scene = read_scene(model, sm["radarState"] if radar_ok else None, stationary=car.standstill or abs(car.vEgo) < 0.1)
    if scene is None:
      mode = Layout.FRONT
    elif mode in (Layout.CHASE, Layout.PANORAMA) and not (camera.device_camera and fresh(ui_state, "extrinsicsCalibration", now, 2.5)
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
    self.align_forward = mode == Layout.CHASE
    video_y = y - int(0.205 * h) if self.align_forward else y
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
      _scene(road, proj, scene, car, drive.steering, _steer_ratio())
      rl.end_scissor_mode()

    if preview:
      self._draw_panorama(rl.Rectangle(x+video_w, y, w-video_w, h), preview, car, now)
    if mode in (Layout.SPLIT, Layout.PANORAMA):
      rl.draw_rectangle(int(x+video_w)-1, int(y), 2, int(h), HAIRLINE)
    self._hud(rect, drive, mode, available, wide)
    nav = sm["navInstruction"]
    if (self.layout != Layout.PANORAMA and fresh(ui_state, "navInstruction", now, 2.5) and drive.forward and
        all(math.isfinite(value) for value in (nav.maneuverDistance, nav.distanceRemaining, nav.timeRemaining))):
      # Subscribe only when the existing navigator already has a route. Never start a map download here.
      if self.navigation is None:
        from openpilot.selfdrive.ui.onroad.reality_navigation import RealityNavigation
        self.navigation = RealityNavigation()
      self.navigation.render(rl.Rectangle(x + video_w - 310, y + 196, 270, 352))

  def _hud(self, rect, drive, mode, available, wide):
    notice = ""
    if drive.gear == "R" and available:
      notice = tr("Reverse · front only")
    elif self.layout == Layout.PANORAMA and mode != Layout.PANORAMA and available and drive.forward:
      if self.panorama is not None and self.panorama.missing:
        notice = tr("Install models in Display")
      else:
        notice = tr("Preparing panorama") if self.panorama and not self.panorama.failed else tr("AI unavailable")
    elif available and mode == Layout.FRONT and self.layout != Layout.FRONT and drive.forward:
      notice = tr("Waiting for perception")
    elif self.layout == Layout.CHASE and mode == Layout.SPLIT:
      notice = tr("Waiting for calibration")

    alert = get_alert(ui_state.sm)
    self.hud.render(rect, drive, available=available, wide=wide, alert=alert, notice=notice,
                    panorama=self.layout == Layout.PANORAMA, perception=mode in (Layout.CHASE, Layout.SPLIT))
    self.buttons.clear()
    if alert is None:
      left_dm = ui_state.received_since_started("driverStateV2") and not ui_state.sm["driverMonitoringState"].isRHD
      self.buttons = draw_switch(rect, self.layout, left_dm)
