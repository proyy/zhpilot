"""Offline projection and display-mode tests. No camera, network, Panda or driving commands."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

import numpy as np

from openpilot.cereal import log
from openpilot.selfdrive.ui.onroad.reality_scene import Lead, Projection, clipped_path, read_scene
from openpilot.selfdrive.ui.onroad import reality_view as rv


def line(y=0.):
  return NS(x=[0., 1., 5., 15., 30., 60.], y=[y]*6, z=[0.]*6)


def model():
  return NS(position=line(), laneLines=[line(-1.8), line(1.8)], laneLineProbs=[0.9, 0.2],
            roadEdges=[line(-4), line(5)], roadEdgeStds=[0.2, 1.1], timestampEof=1_000_000_000)


class TestGeometry(unittest.TestCase):
  def test_measurements_and_confidence(self):
    lead = NS(present=True, dRel=12., yRel=1.5)
    scene = read_scene(model(), NS(leadOne=lead, leadTwo=lead))
    self.assertEqual(scene.leads, [Lead(12., -1.5)])
    self.assertEqual((len(scene.lanes), len(scene.edges)), (1, 1))
    self.assertEqual(clipped_path(scene)[-1, 0], 11)
    self.assertEqual(scene.path[-1, 0], 60)
    scene.leads[0] = Lead(0.5, 0)
    self.assertEqual(len(clipped_path(scene)), 0)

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
        for pose in (matrix, None):
          p = Projection(rect, 1.3, pose)
          pts = np.array([[0., 0., 0.], [5., 0., 0.], [20., 0., 0.], [100., 0., 0.]])
          screen = p.project(pts, path=True)
          self.assertTrue((np.diff(screen[:, 1]) < 0).all())
          np.testing.assert_allclose(screen[:, 0], cx)
          strip = p.ribbon(pts, 0.9, path=True)
          self.assertTrue((strip[:4, 0] < cx).all() and (strip[4:, 0] > cx).all())
          if pose is not None:
            self.assertAlmostEqual(screen[-1, 1], 318 + 1.3*focal/100)


class SM(dict):
  def __init__(self):
    super().__init__(modelV2=model(), carState=NS(canValid=True, gearShifter="drive", standstill=False, vEgo=10.),
                     carControl=NS(latActive=True, longActive=False), selfdriveState=NS(enabled=True),
                     extrinsicsCalibration=NS(calStatus=log.ExtrinsicsCalibration.Status.calibrated,
                                              rpyCalib=[0., 0., 0.], height=[1.3], wideFromDeviceEuler=[]),
                     navInstruction=NS(), radarState=None)
    self.valid = dict.fromkeys(self, True)
    self.valid["navInstruction"] = False
    self.alive = self.valid.copy()
    self.logMonoTime = dict.fromkeys(self, 1_000_000_000)
    self.recv_time = dict.fromkeys(self, 1.0)


class TestComposition(unittest.TestCase):
  def setUp(self):
    self.view = rv.RealityView()
    self.sm = SM()
    self.ui = NS(sm=self.sm, received_since_started=lambda service: True, status=rv.UIStatus.ENGAGED)
    self.cam = NS(stream_type=rv.VisionStreamType.VISION_STREAM_NARROW_ROAD, client=NS(timestamp_sof=990_000_000),
                  frame_received_at=1.0, device_camera=True, camera_transform=np.eye(3), _acquire_frame=lambda: True,
                  _draw_frame=lambda rect: None)
    self.enterContext(patch.object(rv, "ui_state", self.ui))
    self.enterContext(patch.object(rv, "time", monotonic=lambda: 1.01))
    rl = self.enterContext(patch.object(rv, "rl"))
    rl.get_time.return_value = 1.01
    rl.Rectangle.side_effect = lambda x, y, w, h: NS(x=x, y=y, width=w, height=h)
    self.enterContext(patch.object(rv, "_label"))
    self.enterContext(patch.object(rv, "_scene"))
    self.hud = self.enterContext(patch.object(self.view, "_hud"))

  def render(self):
    self.view.render(NS(x=0, y=0, width=2160, height=1080), self.cam)
    return self.hud.call_args.args[7]

  def test_unavailable_video_and_model(self):
    self.assertEqual(self.render(), rv.Layout.CHASE)
    self.cam.frame_received_at = 0
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.assertFalse(self.hud.call_args.args[8])
    self.cam.frame_received_at = 1
    self.sm.recv_time["modelV2"] = 0.5
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.sm.recv_time["modelV2"] = 1
    self.sm["modelV2"].timestampEof = 1350000000
    self.assertEqual(self.render(), rv.Layout.FRONT)
    self.assertIsNone(self.hud.call_args.args[6])

  def test_gear_and_control_loss(self):
    for gear in ("reverse", "neutral", "park", "unknown"):
      self.sm["carState"].gearShifter = gear
      self.assertEqual(self.render(), rv.Layout.FRONT)
      self.assertFalse(self.hud.call_args.args[4])
    self.sm["carState"].gearShifter = "manumatic"
    self.assertEqual(self.render(), rv.Layout.CHASE)
    self.assertEqual(self.hud.call_args.args[2], "M")
    self.assertEqual(self.hud.call_args.args[4:6], (True, False))
    self.sm.valid["carControl"] = False
    self.render()
    self.assertEqual(self.hud.call_args.args[4:6], (False, False))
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
    self.assertIsNone(self.hud.call_args.args[6])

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
