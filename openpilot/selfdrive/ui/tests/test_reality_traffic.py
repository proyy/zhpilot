"""Display-only traffic, freshness, projection and image stabilization."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from openpilot.selfdrive.ui.onroad import reality_traffic as traffic
from openpilot.selfdrive.ui.onroad import render_backend as backend
from openpilot.selfdrive.ui.onroad.reality_scene import Lead, Projection, RoadFilter, Scene, clipped_path
from openpilot.selfdrive.ui.onroad.road_surface import _traffic

CAMERA = np.array([[192., 200., 0.], [108., 0., 200.], [1., 0., 0.]])
RECT = SimpleNamespace(x=0, y=0, width=2160, height=1080)


def road(y=0.):
  return np.array([[0., 0., 0.], [25., y, .1], [80., 2*y, .2]])


class TestTraffic(unittest.TestCase):
  def test_contact_and_horizon(self):
    inverse = np.linalg.inv(CAMERA)
    v = traffic.locate([206., 104., 12., 13.], .91, False, inverse, 1.35)
    self.assertAlmostEqual(v.distance, 30., delta=1.)
    self.assertAlmostEqual(v.lateral, 3., delta=.15)
    self.assertIsNone(traffic.locate([206., 80., 12., 13.], .91, False, inverse, 1.35))
    self.assertIsNone(traffic.locate([206., 104., 12., 13.], .91, False, inverse, np.nan))

  def test_distinct_boxes_and_lead_priority(self):
    tr = traffic.Tracker()
    cars = [traffic.Vehicle(x, y, large, .9, (u, 30, 12, 13)) for x, y, large, u in (
      (30., -.4, False, 120), (47., 3.3, True, 165), (94., -5., False, 80),
      (90., 3.1, False, 150), (97., 2.5, True, 137))]
    self.assertFalse(tr.update(cars, 1.))
    tracks = tr.update(cars[::-1], 1.1)
    leads = [Lead(28., -.4)]
    _, shown = traffic.place_vehicles(traffic.visible(tracks, 1.2), leads)
    self.assertEqual(len(shown), 4)
    self.assertEqual(sum(car.lateral > 0 for car in shown), 3)
    scene = Scene(road(), [], [], leads, shown)
    with patch('openpilot.selfdrive.ui.onroad.road_surface.draw_car') as draw, patch('openpilot.selfdrive.ui.onroad.road_surface.line'):
      _traffic(RECT, Projection(RECT, 1.35, None), scene)
    self.assertEqual(draw.call_count, 5)
    self.assertEqual(draw.call_args.kwargs['kind'], 'lead')
    scene.traffic.append(traffic.Vehicle(6., 0., False, .8))
    self.assertEqual(clipped_path(scene)[-1, 0], 27.)
    scene.leads.clear()
    np.testing.assert_array_equal(clipped_path(scene), scene.path)

  def test_associate_by_footprint_before_score(self):
    def car(u, y):
      return traffic.Vehicle(102., y, False, .8, (u, 470, 20, 21))
    for reverse in (False, True):
      tr = traffic.Tracker()
      initial = [car(720., .6), car(737., 2.)]
      tr.update(initial, 1.)
      current = [car(721., 1.5), car(738., 2.1)]
      tracks = tr.update(current[::-1] if reverse else current, 1.1)
      self.assertEqual(len(tracks), 2)
      positions = {t.vehicle.box[0]: t.vehicle.lateral for t in tracks}
      self.assertLess(positions[721], 1.1)
      self.assertGreater(positions[738], 1.9)

  def test_duplicate_fragment_cannot_reappear_as_an_extra_car(self):
    full = traffic.Vehicle(40., 0., False, .9, (705, 490, 60, 58))
    fragment = traffic.Vehicle(62., -.3, False, .5, (713, 490, 39, 37))
    tracks = [traffic.Track(c, 1., 2) for c in (fragment, full)]
    cars = traffic.visible(tracks, 1.1)
    self.assertEqual(cars, [full])
    self.assertFalse(traffic.place_vehicles(cars, [Lead(36., 0.)])[1])

  def test_only_one_actor_per_lead_and_no_range_change(self):
    lead = Lead(99., -3.5, (124., -.1))
    car = traffic.Vehicle(133., .1, False, .9)
    extra = traffic.Vehicle(68., 3.9, True, .9)
    markers, other = traffic.place_vehicles([extra, car], [lead, Lead(122., -.1, vision_only=True)])
    self.assertEqual(markers, [Lead(99., -.1, lead.vision)])
    self.assertEqual(other, [extra])
    self.assertEqual(lead.lateral, -3.5)
    self.assertEqual(traffic.place_vehicles([extra], [lead]), ([lead], [extra]))
    # Two candidates in the same gate make the bearing ambiguous.
    near = traffic.Vehicle(114., .8, False, .78)
    self.assertEqual(traffic.place_vehicles([car, near], [lead]), ([lead], [car, near]))
    self.assertEqual(len(traffic.place_vehicles([car], [lead, Lead(122., -.1)])[0]), 2)
    self.assertEqual(traffic.place_vehicles([car, near], [Lead(113., .8)])[1], [car])

  def test_vehicle_body_requires_confirmation(self):
    tr = traffic.Tracker()
    def obs(kind):
      return traffic.Vehicle(50., 3.6, True, .96, body=kind)
    tr.update([obs('bus')], 1.)
    self.assertEqual(tr.update([obs('truck')], 1.1)[0].vehicle.body, '')
    self.assertEqual(tr.update([obs('truck')], 1.2)[0].vehicle.body, 'truck')
    self.assertEqual(tr.update([obs('bus')], 1.3)[0].vehicle.body, 'truck')

  def test_bad_projection_does_not_kill_detector(self):
    detector = traffic.Detector.__new__(traffic.Detector)
    detector.cv = None
    singular = np.ones((3, 3))
    self.assertEqual(detector.detect(np.zeros((128, 128)), None, singular, 1.3), [])
    self.assertIsNone(traffic.locate((2, 5, -5, 8), .7, False, CAMERA, 1.35))

  def test_detection_dropout_discontinuity_and_expiry(self):
    tr = traffic.Tracker()
    car = traffic.Vehicle(45., 3., False, .95)
    self.assertFalse(tr.update([car], 1.))
    self.assertTrue(tr.update([car], 1.1))
    held = tr.update([], 1.2)
    self.assertEqual(traffic.visible(held, 1.25), [car])
    self.assertFalse(traffic.visible(held, 1.))
    self.assertFalse(traffic.visible(held, 1.41))
    self.assertFalse(tr.update([car], 1.5))
    self.assertFalse(tr.update([car], .2))
    self.assertTrue(tr.update([car], .3))

  def test_partial_dropout_keeps_original_receipt_time(self):
    tr = traffic.Tracker()
    a = traffic.Vehicle(38., 3., False, .9)
    b = traffic.Vehicle(44., -3., False, .9)
    tr.update([a, b], 1., 12.)
    tr.update([a, b], 1.1, 12.1)
    tracks = tr.update([b], 1.2, 12.3)
    self.assertEqual(traffic.visible(tracks, 1.25, 12.41), [b])
    self.assertFalse(traffic.visible(tracks, 1.25, 12.61))
    self.assertFalse(tr.update([a, b], 1.28, 12.7))

  def test_worker_fails_closed_without_weights(self):
    with patch.object(traffic, 'Detector', side_effect=FileNotFoundError), patch.object(traffic, 'drop_realtime'):
      worker = traffic.LiveTraffic(0)
      self.addCleanup(worker.close)
      worker.thread.join(timeout=3.)
      self.assertTrue(worker.failed and worker.missing)
      self.assertEqual(worker.read(None, None, 1., 1., 1.), [])

  def test_wall_clock_expiry_even_when_sensor_time_stalls(self):
    worker = traffic.LiveTraffic.__new__(traffic.LiveTraffic)
    worker.failed, worker.closed, worker.last = False, traffic.Event(), 1.
    worker.latest = (10., [traffic.Track(traffic.Vehicle(45., 3., False, .95), 1., 2)])
    self.assertTrue(worker.read(None, CAMERA, 1., 1., 10.1))
    self.assertFalse(worker.read(None, CAMERA, 1., 1., 10.31))
    worker.close()
    self.assertFalse(worker.read(None, CAMERA, 1., 1., 10.1))


class TestStability(unittest.TestCase):
  def test_new_radar_packet_does_not_move_road(self):
    filt = RoadFilter()
    filt.update(Scene(road(), [], [], []), 1.)
    first = filt.update(Scene(road(.1), [], [], []), 1.05)
    self.assertTrue(0 < first.path[1, 1] < .1)
    repeat = filt.update(Scene(road(.1), [], [], [Lead(28., 0.)]), 1.05)
    np.testing.assert_array_equal(first.path, repeat.path)
    self.assertEqual(repeat.leads, [Lead(28., 0.)])
    for stamp in (2., .5):
      expected = road(stamp)
      np.testing.assert_array_equal(filt.update(Scene(expected, [], [], []), stamp).path, expected)

  def test_no_lane_invention_or_stationary_path(self):
    filt = RoadFilter()
    filt.update(Scene(road(), [(road(2.), .9)], [(road(5.), .8)], []), 1.)
    stopped = filt.update(Scene(road()[:0], [], [], []), 1.05)
    self.assertFalse(len(stopped.path) or stopped.lanes or stopped.edges)

  def test_bending_edge_and_expired_history(self):
    m = backend.Motion()
    m.update(1., 20., 50.)
    edge = np.array([[0., 4., 1.35], [12., 3., 1.35], [40., -4., 1.35]])
    image = np.full((216, 384), 48, np.uint8)
    image[:80] = 214
    with patch.object(backend, 'rl') as rl:
      m.roadside.draw(Projection(RECT, 1.35, None), edge, .8, (image, CAMERA), m)
      vertices, colors, _ = rl.cpu.triangles.call_args.args
      self.assertTrue(np.isfinite(vertices).all())
      self.assertTrue((colors >> 24).any())
    self.assertIn(1., m.roadside.history)
    m.update(2., 20., 50.)
    self.assertFalse(m.roadside.history)

  def test_video_offset_removes_impulses_and_resets(self):
    v = backend.VideoStabilizer()
    img = np.random.default_rng(47).integers(10, 230, (216, 384), dtype=np.uint8)
    shifted = np.roll(img, (2, -3), axis=(0, 1))
    self.assertEqual(v.update((img, CAMERA), 1., 0.), (0., 0.))
    dx, dy = v.update((shifted, CAMERA), 1.05, 0.)
    self.assertLess(abs(-3-dx*384), 1.5)
    self.assertLess(abs(2-dy*216), 1.)
    self.assertEqual(v.update((shifted, CAMERA), 1.05, 0.), (dx, dy))
    self.assertEqual(v.update((img, CAMERA), 2., 0.), (0., 0.))
    self.assertEqual(v.update((shifted, CAMERA), 2.05, .14)[0], 0.)
    self.assertIsNone(v.update(None, 2.1, 0.))
    self.assertEqual(v.update((img, CAMERA), 2.15, 0.), (0., 0.))
