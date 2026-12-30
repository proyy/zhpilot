"""Offline projection and display-mode tests. No camera, network, Panda or driving commands."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

import numpy as np

from openpilot.cereal import log
from openpilot.selfdrive.ui.ui_state import UIStatus
from openpilot.selfdrive.ui.onroad.driving_state import DriveState
from openpilot.selfdrive.ui.onroad.reality_car import Vehicle, pose
from openpilot.selfdrive.ui.onroad.reality_scene import Lead, Projection, centered_zoom, clipped_path, read_scene
from openpilot.selfdrive.ui.onroad import reality_car, road_surface
from openpilot.selfdrive.ui.onroad.render_backend import Motion, ambient_light, camera_samples
from openpilot.selfdrive.ui.onroad import reality_view as rv


def line(y=0.):
  return NS(x=[0., 1., 5., 15., 30., 60.], y=[y]*6, z=[0.]*6)


def model():
  return NS(position=line(), laneLines=[line(-1.8), line(1.8)], laneLineProbs=[0.9, 0.2],
            roadEdges=[line(-4), line(5)], roadEdgeStds=[0.2, 1.1], timestampEof=1_000_000_000)


class TestGeometry(unittest.TestCase):
  def test_centered_zoom(self):
    zoom = 2160/1344
    for vp in (735, 609):
      self.assertAlmostEqual(centered_zoom(zoom, 2160, 672, vp), 1085/609)
    self.assertEqual(centered_zoom(zoom, 2160, 672, 1050), zoom*1.12)
    for vp in (0, 1344, np.nan, np.inf):
      self.assertEqual(centered_zoom(zoom, 2160, 672, vp), zoom)

  def test_painted_line_stays_straight_through_fades(self):
    rect = NS(x=120, y=20, width=1920, height=1020)
    eye = Projection(rect, 1.34, None)
    road = np.array([[0., -1.8, 1.34], [12., -1.8, 1.34], [95., -1.8, 1.34]])
    strips = []
    with patch.object(road_surface, "rl") as rl:
      rl.cpu.triangles.side_effect = lambda xy, colors, _: strips.append((xy.copy(), colors.copy()))
      road_surface._marking(rect, eye, road, .9, [.28, .4, .74, .966])
    self.assertEqual(len(strips), 3)
    xy, colors = strips[1]
    x, y = xy.reshape((-1, 2, 2)).mean(axis=1).T
    np.testing.assert_allclose(x, np.polyval(np.polyfit(y, x, 1), y), atol=1e-3)
    self.assertGreater((colors >> 24).max(), 180)
    self.assertFalse((strips[0][1][::2] >> 24).any())
    self.assertFalse((strips[2][1][1::2] >> 24).any())

  def test_route_stops_at_lead_and_preserves_center(self):
    rect = NS(x=0, y=0, width=2160, height=1080)
    eye = Projection(rect, 1.34, None)
    scene = read_scene(model(), None)
    scene.leads.append(Lead(16., 0.))
    with patch.object(road_surface, "_bands") as draw:
      road_surface._route(rect, eye, scene, True)
      y, xs, _ = draw.call_args.args
      self.assertAlmostEqual(y[0], eye.project(np.array([[15., 0., 0.]]), path=True)[0, 1])
      np.testing.assert_allclose(xs[3], eye.cx)
      self.assertTrue((np.diff(xs, axis=0) >= 0).all())
      draw.reset_mock()
      scene.leads[0] = Lead(.9, 0.)
      road_surface._route(rect, eye, scene, True)
      draw.assert_not_called()

  def test_measurements_and_confidence(self):
    lead = NS(present=True, dRel=12., yRel=1.5)
    scene = read_scene(model(), NS(leadOne=lead, leadTwo=lead))
    self.assertEqual(scene.leads, [Lead(12., -1.5)])
    self.assertEqual((len(scene.lanes), len(scene.edges)), (1, 1))
    self.assertEqual(clipped_path(scene)[-1, 0], 11)
    self.assertEqual(scene.path[-1, 0], 60)
    scene.leads[0] = Lead(0.5, 0)
    self.assertEqual(len(clipped_path(scene)), 0)

  def test_camera_bearing_requires_fresh_matching_model(self):
    m = model()
    m.leadsV3 = [NS(prob=.84, x=[40.], y=[-.5])]
    lead = NS(present=True, dRel=36., yRel=1.9, modelProb=.79, radar=True)
    radar = NS(leadOne=lead, leadTwo=NS(present=False), mdMonoTime=1_000_000_000)
    def primary():
      return read_scene(m, radar, model_time=1_000_000_000).leads[0]
    self.assertEqual(primary(), Lead(36., -1.9, (40., -.5)))
    radar.mdMonoTime -= 100_000_000
    self.assertEqual(primary(), Lead(36., -1.9))
    radar.mdMonoTime = 1_000_000_000
    for value in ([], [np.nan], [86.]):
      m.leadsV3[0].x = value
      self.assertIsNone(primary().vision)

  def test_missing_and_invalid_geometry(self):
    for x in ([], [1], [1, 0, 2, 3, 4, 5], [0, 1, np.nan, 3, 4, 5]):
      m = model()
      m.position.x = x
      self.assertIsNone(read_scene(m, None))
    m = model()
    m.laneLines[0].y[0] = np.inf
    bad = NS(present=True, dRel=10, yRel=np.nan)
    scene = read_scene(m, NS(leadOne=bad, leadTwo=bad))
    self.assertFalse(scene.lanes)
    self.assertFalse(scene.leads)
    self.assertTrue(np.isfinite(clipped_path(scene)).all())

  def test_standstill_keeps_detections_without_creating_motion(self):
    m = model()
    m.position.x = [0., -0.001, 0., 0., 0., 0.4]
    lead = NS(present=True, dRel=3., yRel=0.)
    scene = read_scene(m, NS(leadOne=lead, leadTwo=lead), stationary=True)
    self.assertEqual(scene.leads, [Lead(3., 0.)])
    self.assertTrue(scene.lanes)
    self.assertEqual(clipped_path(scene).shape, (0, 3))
    m.laneLineProbs, m.roadEdgeStds = [0., 0.], [3., 3.]
    stopped = read_scene(m, None, stationary=True)
    self.assertFalse(stopped.lanes or stopped.edges or stopped.leads or len(stopped.path))
    m.position.x = []
    self.assertIsNone(read_scene(m, None, stationary=True))

  def test_projection_and_sidebar(self):
    for left in (0, 300):
      rect = NS(x=left, y=0, width=2160-left, height=1080)
      cx = rect.x + rect.width / 2
      for focal in (960, 2200, 3150):
        matrix = np.array([[cx, focal, 0.], [318., 0., focal], [1., 0., 0.]])
        for transform in (matrix, None):
          p = Projection(rect, 1.3, transform)
          pts = np.array([[0., 0., 0.], [5., 0., 0.], [20., 0., 0.], [100., 0., 0.]])
          screen = p.project(pts, path=True)
          self.assertTrue((np.diff(screen[:, 1]) < 0).all())
          np.testing.assert_allclose(screen[:, 0], cx)
          strip = p.ribbon(pts, 0.9, path=True)
          self.assertTrue((strip[:4, 0] < cx).all() and (strip[4:, 0] > cx).all())
          if transform is not None:
            self.assertAlmostEqual(p.horizon, 318.)
            self.assertAlmostEqual(screen[-1, 1], 318 + (.96*rect.height-318)*p.back/(100+p.back))

  def test_straight_road_is_not_bowed_by_chase_camera(self):
    rect = NS(x=0, y=0, width=2160, height=1080)
    # IMX678 calibration from DG, including the off-centre vanishing point.
    camera = np.array([[1181., 2194., -91.87], [426., -11.69, 2221.], [1., -.05, -.08]])
    d = np.linspace(0, 100, 101)
    for matrix in (camera, None):
      eye = Projection(rect, 1.34, matrix)
      for offset in (-5.4, -1.8, 0., 1.8, 5.4):
        road = np.column_stack((d, offset+.012*d, 1.34+.025*d))
        pixels = eye.project(road)
        u, v = pixels.T
        np.testing.assert_allclose(np.polyval(np.polyfit(v, u, 1), v), u, atol=1e-7, rtol=0)
        np.testing.assert_allclose(pixels, eye.project(road - [0, 0, 1.34], path=True))
      bend = eye.project(np.column_stack((d, .001*d**2, d*0)), path=True)
      self.assertGreater(bend[-1, 0] - bend[0, 0], 70.)


  def test_near_lead_clear_of_ego_and_secondary_cut_in(self):
    rect = NS(x=0, y=0, width=2160, height=1080)
    eye = Projection(rect, 1.3, None)
    xy = eye.project(np.array([[.8, 0., 0.]]), path=True)
    self.assertLess(xy[0, 1], .67*rect.height)
    scene = read_scene(model(), None)
    scene.leads = [Lead(30., 0.), Lead(9., 3.5)]
    self.assertEqual(clipped_path(scene)[-1, 0], 29.)
    scene.leads[1] = Lead(9., .3)
    self.assertEqual(clipped_path(scene)[-1, 0], 8.)

  def test_verge_preserves_measured_tangent_and_does_not_extend_path(self):
    d = np.linspace(0., 70., 51)
    points = np.column_stack((d, .017*d-1.8, 1.3+.03*d))
    verge = road_surface._verge(points)
    np.testing.assert_allclose(verge[0], [-6., -1.902, 1.12])
    np.testing.assert_array_equal(verge[1:], points)
    self.assertEqual(points[0, 0], 0.)
    short = points[1:]
    self.assertIs(road_surface._verge(short), short)


class TestMaterials(unittest.TestCase):
  def test_dropped_frames_and_standstill(self):
    m = Motion()
    m.update(5., 20., 42.)
    m.update(5.1, 20., 42.)
    self.assertAlmostEqual(m.distance, 2.)
    for t, speed in ((5.2, 0.), (5.3, -1.), (5.4, np.nan)):
      m.update(t, speed, 42.)
      self.assertAlmostEqual(m.distance, 2.)
    m.update(6., 15., 3.)
    self.assertEqual(m.distance, 0.)
    self.assertTrue(m.dark)
    m.update(6.1, 0., 23.)
    self.assertTrue(m.dark)
    m.update(8., 0., 25.)
    self.assertFalse(m.dark)

  def test_nv12_plane_respects_stride_and_camera(self):
    plane = np.full((16, 48), 255, np.uint8)
    plane[:, :16] = 18
    frame = NS(width=16, height=16, stride=48, data=plane)
    camera = NS(frame=frame, device_camera=NS(narrow_road=NS(intrinsics=np.eye(3)), wide_road=NS(intrinsics=np.eye(3)*2)),
                view_from_calib=np.eye(3), view_from_wide_calib=np.eye(3))
    self.assertLess(ambient_light(camera, -1), 1)
    self.assertEqual(ambient_light(camera, 25), 25)
    img, matrix = camera_samples(camera, True)
    self.assertEqual(img.shape, (16, 16))
    self.assertEqual(img.max(), 18)
    np.testing.assert_allclose(matrix, np.eye(3)*2)
    frame.data = b""
    self.assertIsNone(camera_samples(camera, False))
    self.assertEqual(ambient_light(camera, -1), -1)


class TestVehicle(unittest.TestCase):
  def test_missing_native_renderer_keeps_lamps(self):
    car = NS(steeringAngleDeg=0., yawRate=0., standstill=True, brakePressed=True, leftBlinker=True, rightBlinker=False)
    with (patch.object(reality_car, "_rasterizer", return_value=None), patch.object(reality_car, "gui_app"),
          patch.object(reality_car, "rl") as rl):
      rl.get_time.return_value = 0.
      reality_car.draw_car(100., 180., 90., car=car)
      self.assertEqual(rl.draw_texture_pro.call_count, 4)

  def test_native_assets_and_traffic(self):
    car = Vehicle(320)
    for traffic in (False, True):
      vertices, faces, paint = reality_car._mesh(traffic)
      self.assertGreater(len(faces), 19000)
      self.assertLess(faces.max(), len(vertices))
      self.assertEqual(paint.shape, (768, 768))
    ego = car.pixels(0., 0., 0).copy()
    other = car.pixels(.05, 0., 8).copy()
    self.assertFalse(np.array_equal(ego, other))
    np.testing.assert_array_equal(other, car.pixels(.05, 0., 15))

  def test_commercial_mesh_silhouettes(self):
    v = Vehicle(192, tall=True)
    for yaw in (-.275, 0., .275):
      bus = v.pixels(yaw, 0., 72).copy()
      truck = v.pixels(yaw, 0., 136).copy()
      self.assertFalse(np.array_equal(bus, truck))
      for body in (bus, truck):
        self.assertFalse(body[0, :, 3].any())
        self.assertFalse(body[:, [0, -1], 3].any())
        self.assertGreater((body[:, :, 3] == 255).sum(), 4000)

  def test_pose(self):
    car = NS(steeringAngleDeg=90., yawRate=.2, standstill=False)
    self.assertEqual(pose(car, 15), (.09, .10))
    car.standstill = True
    self.assertEqual(pose(car, 0), (0., 0.))
    car.standstill, car.yawRate, car.steeringAngleDeg = False, np.nan, np.inf
    self.assertEqual(pose(car, 15), (0., 0.))

  def test_lamps_and_turn(self):
    vehicle = Vehicle(320)
    base = vehicle.pixels(0., 0., 0).copy()
    self.assertEqual(base.shape, (240, 320, 4))
    self.assertTrue((base[:, :, 3] == 255).any())
    self.assertEqual(base[0, 0, 3], 0)
    for lamps, sides in ((1, (True, True)), (2, (True, False)), (4, (False, True))):
      diff = vehicle.pixels(0., 0., lamps) != base
      self.assertEqual((diff[:, :160].any(), diff[:, 160:].any()), sides)
    self.assertFalse(np.array_equal(vehicle.pixels(.16, .25, 0)[:, :, 3], base[:, :, 3]))
    np.testing.assert_array_equal(vehicle.pixels(0., 0., 0), base)


class SM(dict):
  def __init__(self):
    super().__init__(modelV2=model(), carState=NS(canValid=True, gearShifter="drive", standstill=False, vEgo=10., vEgoCluster=0.,
                                                steeringDisengage=False, steerFaultPermanent=False, steerFaultTemporary=False,
                                                cruiseState=NS(enabled=True), vCruiseCluster=70., gwmCruiseGap=3),
                     carControl=NS(latActive=True, longActive=False), selfdriveState=NS(enabled=True),
                     extrinsicsCalibration=NS(calStatus=log.ExtrinsicsCalibration.Status.calibrated,
                                              rpyCalib=[0., 0., 0.], height=[1.3], wideFromDeviceEuler=[]),
                     carParams=NS(pcmCruise=True, openpilotLongitudinalControl=False, steerRatio=15.), navInstruction=NS(), radarState=None)
    self.valid = dict.fromkeys(self, True)
    self.valid["radarState"] = self.valid["navInstruction"] = False
    self.alive = self.valid.copy()
    self.logMonoTime = dict.fromkeys(self, 1_000_000_000)
    self.recv_time = dict.fromkeys(self, 1.0)


class TestComposition(unittest.TestCase):
  def setUp(self):
    self.view = rv.RealityView()
    self.sm = SM()
    self.ui = NS(sm=self.sm, received_since_started=lambda service: True, status=UIStatus.ENGAGED)
    self.cam = NS(stream_type=rv.VisionStreamType.VISION_STREAM_NARROW_ROAD, client=NS(timestamp_sof=990_000_000),
                  frame_received_at=1.0, device_camera=True, camera_transform=np.eye(3), _acquire_frame=lambda: True,
                  _draw_frame=lambda rect: None)
    self.enterContext(patch.object(rv, "ui_state", self.ui))
    self.enterContext(patch.object(rv, "time", monotonic=lambda: 1.01))
    rl = self.enterContext(patch.object(rv, "rl"))
    self.rl = rl
    rl.get_time.return_value = 1.01
    rl.Rectangle.side_effect = lambda x, y, w, h: NS(x=x, y=y, width=w, height=h)
    self.enterContext(patch.object(rv, "_label"))
    self.scene = self.enterContext(patch.object(rv, "_scene"))
    self.hud = self.enterContext(patch.object(self.view, "_hud"))

  def render(self):
    self.scene.reset_mock()
    self.view.render(NS(x=0, y=0, width=2160, height=1080), self.cam)
    self.drive = self.hud.call_args.args[1]
    return self.hud.call_args.args[2]

  def test_tap_live_inset_and_clear_stale_target(self):
    lead = NS(present=True, dRel=14., yRel=0.)
    self.sm["radarState"] = NS(leadOne=lead, leadTwo=lead)
    self.sm.alive["radarState"] = self.sm.valid["radarState"] = True
    self.render()
    self.assertEqual(self.drive.distance, 14.)
    self.sm.logMonoTime["radarState"] += 250_000_000
    self.render()
    self.assertIsNone(self.drive.distance)
    self.assertFalse(self.scene.call_args.args[2].leads)
    self.assertIsNotNone(self.view.inset)
    self.rl.check_collision_point_rec.return_value = True
    self.assertFalse(self.view.select(NS(x=1, y=2)))
    self.view.buttons = [NS()]
    self.assertTrue(self.view.select(NS(x=1, y=2)))
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.assertIsNone(self.view.inset)

  def test_live_instruments(self):
    drive = DriveState.read(self.ui, 1.01)
    self.assertEqual(drive.speeds(True, False), ("36", "70"))
    self.assertEqual(drive.speeds(False, False), ("22", "43"))
    self.assertTrue(drive.steering and drive.stock)
    self.assertFalse(drive.speed_control)
    self.assertEqual(drive.gap, (3, 4))
    self.sm["carState"].steeringDisengage = True
    self.sm["selfdriveState"].enabled = False
    # The car may keep cruising after OP has disengaged.
    drive = DriveState.read(self.ui, 1.01)
    self.assertFalse(drive.steering)
    self.assertTrue(drive.stock)
    self.sm["carParams"] = NS(pcmCruise=False, openpilotLongitudinalControl=True)
    for i in range(3):
      self.sm["selfdriveState"].personality = NS(raw=i)
      drive = DriveState.read(self.ui, 1.01)
      self.assertEqual(drive.gap, (i+1, 3))
      self.assertFalse(drive.stock)
    stale = DriveState.read(self.ui, 2.)
    self.assertEqual(stale.speeds(True, True), ("-", "-"))
    self.assertEqual(stale.gap, (0, 0))
    self.assertFalse(stale.steering or stale.stock or stale.speed_control)

  def test_unavailable_video_and_model(self):
    self.assertEqual(self.render(), rv.Layout.CHASE)
    self.cam.frame_received_at = 0
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.assertFalse(self.hud.call_args.args[3])
    self.cam.frame_received_at = 1
    self.sm.recv_time["modelV2"] = 0.5
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.sm.recv_time["modelV2"] = 1
    self.sm["modelV2"].timestampEof = 1350000000
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.scene.assert_not_called()

  def test_gear_and_control_loss(self):
    for gear in ("reverse", "neutral", "park", "unknown"):
      self.sm["carState"].gearShifter = gear
      self.assertEqual(self.render(), rv.Layout.FRONT)
      self.assertFalse(self.drive.steering)
    self.sm["carState"].gearShifter = "manumatic"
    self.assertEqual(self.render(), rv.Layout.CHASE)
    self.assertEqual(self.drive.gear, "M")
    self.assertEqual((self.drive.steering, self.drive.speed_control), (True, False))
    self.sm.valid["carControl"] = False
    self.render()
    self.assertEqual((self.drive.steering, self.drive.speed_control), (False, False))
    self.sm["carState"].canValid = False
    self.assertEqual(self.render(), rv.Layout.FRONT)

  def test_wide_calibration_and_manual_selection(self):
    self.cam.stream_type = rv.VisionStreamType.VISION_STREAM_WIDE_ROAD
    self.assertEqual(self.render(), rv.Layout.SPLIT)
    self.sm["extrinsicsCalibration"].wideFromDeviceEuler = [0., 0., 0.]
    self.assertEqual(self.render(), rv.Layout.CHASE)
    self.sm["extrinsicsCalibration"].height[0] = np.nan
    self.assertEqual(self.render(), rv.Layout.SPLIT)
    self.view.layout = rv.Layout.FRONT
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.scene.assert_not_called()

  def test_camera_disconnect_and_rewind_discard_traffic(self):
    self.cam.frame = NS(height=760, width=1344)
    self.sm['carState'].yawRate = 0.
    with patch.object(rv, 'LiveTraffic') as worker, patch.object(rv, 'ambient_light', return_value=24.), \
         patch.object(rv, 'camera_samples', return_value=(np.zeros((20, 20)), np.eye(3))):
      worker.return_value.read.return_value = []
      self.render()
      self.view.layout = rv.Layout.SPLIT
      self.render()
      worker.assert_called_once()
      self.cam.client.timestamp_sof -= 50_000_000
      self.render()
      self.assertEqual(worker.call_count, 2)
      worker.return_value.close.assert_called_once()
      self.cam._acquire_frame = lambda: False
      self.assertEqual(self.render(), rv.Layout.FRONT)
      self.assertIsNone(self.view.traffic)
      self.assertIsNone(self.view.video_offset)
      self.assertEqual(worker.return_value.close.call_count, 2)

  def test_previous_drive_not_reused(self):
    self.ui.received_since_started = lambda service: service != 'modelV2'
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.ui.received_since_started = lambda service: service != 'extrinsicsCalibration'
    self.assertEqual(self.render(), rv.Layout.SPLIT)

  def test_panorama_only_while_inputs_align(self):
    self.view.layout = rv.Layout.PANORAMA
    self.cam.frame = NS(height=760, width=1344)
    with patch.object(self.view, "_reconstruct", return_value=NS()) as run, patch.object(self.view, "_draw_panorama") as draw:
      self.assertEqual(self.render(), rv.Layout.PANORAMA)
      draw.assert_called_once()
      for key in ("carState", "extrinsicsCalibration", "modelV2"):
        with patch.dict(self.sm.valid, {key: False}):
          self.assertEqual(self.render(), rv.Layout.FRONT)
      self.sm.logMonoTime["carState"] = 400_000_000
      self.assertEqual(self.render(), rv.Layout.FRONT)
      self.sm.logMonoTime["carState"] = 1_000_000_000
      self.sm["carState"].gearShifter = "reverse"
      self.assertEqual(self.render(), rv.Layout.FRONT)
      run.assert_called_once()
      draw.assert_called_once()

  def test_failed_worker_does_not_relaunch_on_each_frame(self):
    self.view.layout = rv.Layout.PANORAMA
    with patch.object(rv, "LivePanorama") as worker:
      worker.return_value.stream = self.cam.stream_type
      worker.return_value.failed = True
      worker.return_value.latest = None
      for _ in range(3):
        self.assertEqual(self.render(), rv.Layout.FRONT)
      worker.assert_called_once()
      self.view.layout = rv.Layout.FRONT
      self.render()
      worker.return_value.close.assert_called_once()
