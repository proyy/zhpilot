import time

import numpy as np
import raylib_nb as rl
from openpilot.cereal import log
from openpilot.cereal.visionipc import VisionStreamType
from openpilot.selfdrive.ui import UI_BORDER_SIZE
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.selfdrive.ui.onroad.alert_renderer import AlertRenderer, get_alert
from openpilot.selfdrive.ui.onroad.driver_state import DriverStateRenderer
from openpilot.selfdrive.ui.onroad.driving_state import DriveState, fresh
from openpilot.selfdrive.ui.onroad.hud_renderer import AMBER, label
from openpilot.selfdrive.ui.onroad.model_renderer import ModelRenderer
from openpilot.selfdrive.ui.onroad.cameraview import CameraView
from openpilot.selfdrive.ui.onroad.reality_car import prepare_vehicles
from openpilot.selfdrive.ui.onroad.reality_view import RealityView
from openpilot.selfdrive.ui.onroad.reality_scene import centered_zoom
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.common.transformations.camera import DEVICE_CAMERAS, DeviceCameraConfig, view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler

OpState = log.SelfdriveState.OpenpilotState
CALIBRATED = log.ExtrinsicsCalibration.Status.calibrated
NARROW_ROAD_CAM = VisionStreamType.VISION_STREAM_NARROW_ROAD
WIDE_CAM = VisionStreamType.VISION_STREAM_WIDE_ROAD
DEFAULT_DEVICE_CAMERA = DEVICE_CAMERAS["tici", "ar0231"]

BORDER_COLORS = {
  UIStatus.DISENGAGED: rl.Color(0x12, 0x28, 0x39, 0xFF),  # Blue for disengaged state
  UIStatus.OVERRIDE: rl.Color(0x89, 0x92, 0x8D, 0xFF),  # Gray for override state
  UIStatus.ENGAGED: rl.Color(0x16, 0x7F, 0x40, 0xFF),  # Green for engaged state
}

WIDE_CAM_MAX_SPEED = 5.0  # m/s (11 mph)
ROAD_CAM_MIN_SPEED = 10.0  # m/s (22 mph)
INF_POINT = np.array([1000.0, 0.0, 0.0])


class AugmentedRoadView(CameraView):
  def __init__(self, stream_type: VisionStreamType = VisionStreamType.VISION_STREAM_NARROW_ROAD):
    super().__init__("camerad", stream_type)
    self._set_placeholder_color(BORDER_COLORS[UIStatus.DISENGAGED])

    self.device_camera: DeviceCameraConfig | None = None
    self.view_from_calib = view_frame_from_device_frame.copy()
    self.view_from_wide_calib = view_frame_from_device_frame.copy()

    self._matrix_cache_key: tuple | None = None
    self._calibration_frame = -1
    self._cached_matrix: np.ndarray | None = None
    self._content_rect = rl.Rectangle()
    self.camera_transform = np.eye(3)
    prepare_vehicles()
    self.reality = RealityView()

    self.model_renderer = ModelRenderer()
    self.alert_renderer = AlertRenderer()
    self.driver_state_renderer = DriverStateRenderer()

  def _offroad_transition(self):
    self.reality.hud.cluster_seen = False
    self.reality.buttons.clear()
    self.reality.stop_panorama()
    self.reality.reset_scene()
    super()._offroad_transition()

  def hide_event(self):
    self.reality.buttons.clear()
    self.reality.stop_panorama()
    self.reality.reset_scene()
    super().hide_event()

  def close(self):
    if hasattr(self, 'reality'):
      self.reality.stop_panorama()
      self.reality.reset_scene()
    super().close()

  def _render(self, rect):
    # Only render when system is started to avoid invalid data access
    if not ui_state.started or not ui_state.reality_view:
      self.reality.stop_panorama()
      self.reality.reset_scene()
    if not ui_state.started:
      return

    self._switch_stream_if_needed(ui_state.sm)

    # Update calibration before rendering
    self._update_calibration()

    if ui_state.reality_view:
      self.reality.render(rect, self)
      # Always draw the original attention indicator and takeover alerts above the scene.
      self.driver_state_renderer.render(rect)
      self.alert_renderer.render(rect)
      return

    # Create inner content area with border padding
    self._content_rect = rl.Rectangle(
      rect.x + UI_BORDER_SIZE,
      rect.y + UI_BORDER_SIZE,
      rect.width - 2 * UI_BORDER_SIZE,
      rect.height - 2 * UI_BORDER_SIZE,
    )

    # Enable scissor mode to clip all rendering within content rectangle boundaries
    # This creates a rendering viewport that prevents graphics from drawing outside the border
    rl.begin_scissor_mode(
      int(self._content_rect.x),
      int(self._content_rect.y),
      int(self._content_rect.width),
      int(self._content_rect.height)
    )

    # Never leave a frozen frame or a projected path over a disconnected camera.
    now = time.monotonic()
    drive = DriveState.read(ui_state, now)
    available = self._acquire_frame() and 0 <= rl.get_time() - self.frame_received_at < 0.4
    if available:
      self._draw_frame(self._content_rect)
      if drive.forward and fresh(ui_state, "modelV2", now):
        self.model_renderer.render(self._content_rect)
    else:
      self._draw_placeholder(self._content_rect)
      area = self._content_rect
      label(area.x, area.y, area.width, area.height, tr("Front camera unavailable"), 58, AMBER)
    self.reality.hud.render(self._content_rect, drive, available=available, wide=self.stream_type == WIDE_CAM,
                            alert=get_alert(ui_state.sm), notice=tr("Reverse · front only") if available and drive.gear == "R" else "")
    self.driver_state_renderer.render(self._content_rect)
    self.alert_renderer.render(self._content_rect)

    # End clipping region
    rl.end_scissor_mode()

    # Draw colored border based on driving state
    self._draw_border(rect)

  def _handle_mouse_press(self, pos):
    alert = get_alert(ui_state.sm)
    if alert and (alert.status == log.SelfdriveState.AlertStatus.critical or alert.size == log.SelfdriveState.AlertSize.full):
      return
    if ui_state.reality_view and alert is None and self.reality.select(pos):
      return
    if self._click_callback is not None:
      self._click_callback()

  def _handle_mouse_release(self, _):
    # We only call click callback on press
    pass

  def _draw_border(self, rect: rl.Rectangle):
    rl.draw_rectangle_lines_ex(rect, UI_BORDER_SIZE, rl.BLACK)
    border_roundness = 0.12
    border_color = BORDER_COLORS.get(ui_state.status, BORDER_COLORS[UIStatus.DISENGAGED])
    border_rect = rl.Rectangle(rect.x + UI_BORDER_SIZE, rect.y + UI_BORDER_SIZE,
                               rect.width - 2 * UI_BORDER_SIZE, rect.height - 2 * UI_BORDER_SIZE)
    rl.draw_rectangle_rounded_lines_ex(border_rect, border_roundness, 10, UI_BORDER_SIZE, border_color)

  def _switch_stream_if_needed(self, sm):
    if sm['carParams'].openpilotLongitudinalControl and WIDE_CAM in self.available_streams:
      v_ego = sm['carState'].vEgo
      if v_ego < WIDE_CAM_MAX_SPEED:
        target = WIDE_CAM
      elif v_ego > ROAD_CAM_MIN_SPEED:
        target = NARROW_ROAD_CAM
      else:
        # Hysteresis zone - keep current stream
        target = self.stream_type
    else:
      target = NARROW_ROAD_CAM

    if self.stream_type != target:
      self.switch_stream(target)
    elif self._switching:
      # The speed may cross back before a newly connected camera produces its first frame.
      self._target_client = None
      self._target_stream_type = None
      self._switching = False

  def _update_calibration(self):
    # Re-evaluate the camera after a disconnect or a switch between device types.
    sm = ui_state.sm
    if sm.seen['narrowRoadCameraState'] and sm.seen['deviceState']:
      self.device_camera = DEVICE_CAMERAS.get((str(sm['deviceState'].deviceType), str(sm['narrowRoadCameraState'].sensor)))

    # Calibration can arrive while a settings page covers this widget.
    if not sm.valid['extrinsicsCalibration'] or self._calibration_frame == sm.recv_frame['extrinsicsCalibration']:
      return
    self._calibration_frame = sm.recv_frame['extrinsicsCalibration']

    calib = sm['extrinsicsCalibration']
    if len(calib.rpyCalib) != 3 or calib.calStatus != CALIBRATED or not np.isfinite(calib.rpyCalib).all():
      return

    # Update view_from_calib matrix
    device_from_calib = rot_from_euler(calib.rpyCalib)
    self.view_from_calib = view_frame_from_device_frame @ device_from_calib

    # Update wide calibration if available
    if len(calib.wideFromDeviceEuler) == 3 and np.isfinite(calib.wideFromDeviceEuler).all():
      wide_from_device = rot_from_euler(calib.wideFromDeviceEuler)
      self.view_from_wide_calib = view_frame_from_device_frame @ wide_from_device @ device_from_calib

  def _calc_frame_matrix(self, rect: rl.Rectangle) -> np.ndarray:
    # Check if we can use cached matrix
    align_forward = ui_state.reality_view and self.reality.align_forward
    correction = self.reality.video_offset if ui_state.reality_view else None
    cache_key = (
      ui_state.sm.recv_frame['extrinsicsCalibration'],
      rect.x, rect.y, rect.width, rect.height, self.device_camera,
      self.stream_type, align_forward, correction
    )
    if cache_key == self._matrix_cache_key and self._cached_matrix is not None:
      return self._cached_matrix

    # Get camera configuration
    device_camera = self.device_camera or DEFAULT_DEVICE_CAMERA
    is_wide_camera = self.stream_type == WIDE_CAM
    intrinsic = device_camera.wide_road.intrinsics if is_wide_camera else device_camera.narrow_road.intrinsics
    calibration = self.view_from_wide_calib if is_wide_camera else self.view_from_calib
    zoom = 2.0 if is_wide_camera else 1.1

    # Calculate transforms for vanishing point
    calib_transform = intrinsic @ calibration
    kep = calib_transform @ INF_POINT

    # Calculate center points and dimensions
    x, y = rect.x, rect.y
    w, h = rect.width, rect.height
    cx, cy = intrinsic[0, 2], intrinsic[1, 2]

    # Ensure zoom views the whole area
    # The inset is much smaller than the native frame. A full-screen
    # minimum zoom here would crop away most of the front camera.
    zoom = max(0. if align_forward else zoom, w / (2 * cx), h / (2 * cy))
    if align_forward and abs(kep[2]) > 1e-6:
      zoom = centered_zoom(zoom, w, cx, kep[0] / kep[2])

    # Calculate max allowed offsets with margins
    margin = 5
    max_x_offset = max(0.0, cx * zoom - w / 2 - margin)
    max_y_offset = max(0.0, cy * zoom - h / 2 - margin)

    # Calculate and clamp offsets to prevent out-of-bounds issues
    try:
      if abs(kep[2]) > 1e-6:
        x_offset = np.clip((kep[0] / kep[2] - cx) * zoom, -max_x_offset, max_x_offset)
        y_offset = np.clip((kep[1] / kep[2] - cy) * zoom, -max_y_offset, max_y_offset)
      else:
        x_offset, y_offset = 0, 0
    except (ZeroDivisionError, OverflowError):
      x_offset, y_offset = 0, 0

    if correction is not None:
      # Move the video viewport only. Keep the full front view, source
      # pixels and calibrated projection used by perception untouched.
      zoom *= 1.035
      limit_x, limit_y = max(0., cx*zoom-w/2), max(0., cy*zoom-h/2)
      x_offset = np.clip(x_offset*1.035 + correction[0]*2*cx*zoom, -limit_x, limit_x)
      y_offset = np.clip(y_offset*1.035 + correction[1]*2*cy*zoom, -limit_y, limit_y)

    # Cache the computed transformation matrix to avoid recalculations
    self._matrix_cache_key = cache_key
    self._cached_matrix = np.array([
      [zoom * 2 * cx / w, 0, -x_offset / w * 2],
      [0, zoom * 2 * cy / h, -y_offset / h * 2],
      [0, 0, 1.0]
    ])

    video_transform = np.array([
      [zoom, 0.0, (w / 2 + x - x_offset) - (cx * zoom)],
      [0.0, zoom, (h / 2 + y - y_offset) - (cy * zoom)],
      [0.0, 0.0, 1.0]
    ])
    self.camera_transform = video_transform @ calib_transform
    self.model_renderer.set_transform(self.camera_transform)

    return self._cached_matrix


if __name__ == "__main__":
  gui_app.init_window("OnRoad Camera View")
  road_camera_view = AugmentedRoadView(NARROW_ROAD_CAM)
  gui_app.push_widget(road_camera_view)
  print("***press space to switch camera view***")
  try:
    for _ in gui_app.render():
      ui_state.update()
      if rl.is_key_released(rl.KeyboardKey.KEY_SPACE):
        if WIDE_CAM in road_camera_view.available_streams:
          stream = NARROW_ROAD_CAM if road_camera_view.stream_type == WIDE_CAM else WIDE_CAM
          road_camera_view.switch_stream(stream)
  finally:
    road_camera_view.close()
