"""Local synthesis and lifecycle tests. No external models, vehicle or network."""
from dataclasses import replace
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import numpy as np

from openpilot.selfdrive.ui.panorama import weights
from openpilot.selfdrive.ui.panorama.live import Preview, copy_nv12, mark_synthetic
from openpilot.selfdrive.ui.panorama.reconstruction import CURRENT, GENERATED, HISTORY, MISSING, Reconstructor, Sample


class TestReconstruction(unittest.TestCase):
  def setUp(self):
    self.scene = Reconstructor(self.generate, NS(detect=lambda rgb: []))
    matrix = np.array([[0.5, 0.9, 0.], [0.5, 0., 1.6], [1., 0., 0.]])
    rgb = np.random.default_rng(1).integers(48, 200, (360, 640, 3), dtype=np.uint8)
    self.sample = Sample(1., 12., 0., 1.3, matrix, rgb)

  def generate(self, canvas, known):
    self.assertEqual(known.shape, canvas.shape[:2])
    self.assertTrue(np.all(canvas[known == 0] == 0))
    self.assertEqual(set(np.unique(known)), {0, 255})
    return np.full_like(canvas, 223)

  def test_generator_only_fills_unknown_pixels(self):
    for i in range(28):
      self.scene.observe(replace(self.sample, timestamp=1+i/12))
    raw = self.scene.project()
    view = self.scene.render()
    self.assertEqual(set(np.unique(view.source)), {CURRENT, HISTORY, GENERATED})
    known = raw.source != MISSING
    np.testing.assert_array_equal(view.rgb[known], raw.rgb[known])
    self.assertTrue(np.all(view.rgb[~known] == 223))
    marked = mark_synthetic(view.rgb, ~known)
    np.testing.assert_array_equal(marked[known], raw.rgb[known])
    self.assertFalse(np.array_equal(marked[~known], view.rgb[~known]))
    # A previous synthesis must never fill a projected pixel in the source atlas.
    self.assertTrue(np.all(self.scene.project().rgb[~known] == 0))

  def test_masks_occluders_and_invalidates_history(self):
    self.scene.foreground.detect = lambda rgb: [(20, 60, 115, 207)]
    self.scene.observe(self.sample)
    row = self.scene.poses[0][-1]
    self.assertFalse(self.scene.valid[row+60:row+207, 20:115].any())
    self.assertTrue(self.scene.valid[row+55, 20])
    self.scene.observe(replace(self.sample, timestamp=1.2, yaw_rate=0.2))
    self.assertLess(self.scene.heading, 0)
    for t in (2., 1., 1.):
      self.scene.observe(replace(self.sample, timestamp=t))
      self.assertEqual(len(self.scene.poses), 1)
      self.assertEqual(self.scene.distance, 0)
    self.scene.observe(replace(self.sample, timestamp=1.2, rgb=np.zeros_like(self.sample.rgb)))
    self.assertTrue(self.scene.blocked)
    for prop in ({'speed': -1.}, {'height': np.nan}, {'matrix': np.zeros((3, 3))}, {'yaw_rate': np.inf}):
      with self.assertRaises(ValueError):
        self.scene.observe(replace(self.sample, **prop))
      self.assertFalse(self.scene.poses)


class TestCamera(unittest.TestCase):
  def test_padded_frame_owned_after_capture(self):
    frame = NS(width=4, height=2, stride=8, uv_offset=32, data=bytearray(range(40)))
    y, uv = copy_nv12(frame)
    frame.data[:] = bytes(40)
    np.testing.assert_array_equal(y, [[0, 1, 2, 3], [8, 9, 10, 11]])
    np.testing.assert_array_equal(uv, [[[32, 33], [34, 35]]])
    for offset in (8, 40):
      frame.uv_offset = offset
      with self.assertRaises(ValueError):
        copy_nv12(frame)

  def test_preview_requires_both_clocks(self):
    preview = Preview(20., 10., np.empty(0), 50, 25)
    self.assertTrue(preview.fresh(20.1, 10.4))
    for clocks in ((19., 10.1), (20., 9.), (20.7, 10.), (20.1, 10.7)):
      self.assertFalse(preview.fresh(*clocks))


class TestInstall(unittest.TestCase):
  def test_rejects_corruption_and_cancel_before_publish(self):
    with TemporaryDirectory() as tmp:
      folder = Path(tmp)
      src, dest = folder/'model', folder/'cache'/'model'
      spec = {'model': ('unused', 2, hashlib.sha256(b'ok').hexdigest())}
      with patch.object(weights, 'WEIGHTS', spec), patch.object(weights, 'model_path', return_value=dest):
        src.write_bytes(b'no')
        with self.assertRaises(ValueError):
          weights.install(folder)
        src.write_bytes(b'ok')
        with self.assertRaises(InterruptedError):
          weights.install(folder, allowed=iter([True, True, False]).__next__)
        self.assertFalse(dest.exists())
        weights.install(folder)
        self.assertTrue(weights.verified(dest))
