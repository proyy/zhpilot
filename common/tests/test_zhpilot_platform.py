# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

import tempfile
import unittest
from pathlib import Path

from openpilot.common.zhpilot_platform import (
  CameraNotFound, camera_device_selector, default_camera_profile, detect_platform, is_imx678_name,
  list_v4l2_capture_nodes, resolve_camera_request,
)


class TestZhpilotPlatform(unittest.TestCase):
  def test_detect_platform(self):
    self.assertEqual(detect_platform(sysname="Darwin", machine="arm64", agnos=False, model=""), "macos")
    self.assertEqual(detect_platform(sysname="Linux", machine="aarch64", agnos=False, model=""), "pad")
    self.assertEqual(detect_platform(sysname="Linux", machine="aarch64", agnos=True, model=""), "c3x")
    self.assertEqual(detect_platform(sysname="Linux", machine="x86_64", agnos=False, model=""), "linux")
    self.assertEqual(detect_platform(sysname="Linux", machine="aarch64", agnos=False, model="comma tizi"), "c3x")

  def test_adaptive_camera_profiles(self):
    self.assertEqual(default_camera_profile("macos"), (3840, 2160, 20))
    self.assertEqual(default_camera_profile("pad"), (1920, 1080, 20))

  def test_imx678_identity_is_strict(self):
    self.assertTrue(is_imx678_name("USB 4KHD HBVCAM Camera"))
    self.assertTrue(is_imx678_name("USB 4KHD HBVCAM Camera: USB 4KH"))
    self.assertTrue(is_imx678_name("imx678"))
    self.assertFalse(is_imx678_name("HBVCAM generic"))
    self.assertFalse(is_imx678_name("USB 2.0 Camera"))

  def test_v4l2_listing_and_resolution(self):
    with tempfile.TemporaryDirectory() as d:
      (Path(d) / "video0").mkdir()
      (Path(d) / "video0" / "name").write_text("USB 4KHD HBVCAM Camera: USB 4KH\n")
      (Path(d) / "video1").mkdir()
      (Path(d) / "video1" / "name").write_text("Built-in Camera\n")
      nodes = list_v4l2_capture_nodes(d)
      self.assertIn(("/dev/video0", "USB 4KHD HBVCAM Camera: USB 4KH"), nodes)
      nodes_for_resolve = [(f"/dev/{Path(p).name}", name) for p, name in nodes]
      self.assertEqual(resolve_camera_request("usb:imx678", kind="pad", v4l2_nodes=nodes_for_resolve), "/dev/video0")
      self.assertEqual(resolve_camera_request("0", kind="pad"), "0")
      self.assertEqual(resolve_camera_request("auto", kind="linux", v4l2_nodes=nodes_for_resolve), "/dev/video0")

  def test_camera_device_selector_paths(self):
    # Linux: a resolved /dev/videoN path must be passed through unchanged
    # (the old camerad code prefixed it again -> /dev/video/dev/videoN).
    self.assertEqual(camera_device_selector("/dev/video0", kind="pad"), "/dev/video0")
    self.assertEqual(camera_device_selector("0", kind="pad"), "/dev/video0")
    # macOS: numeric AVFoundation index is passed as-is.
    self.assertEqual(camera_device_selector("0", kind="macos"), "0")

  def test_uvc_metadata_node_is_not_a_second_camera(self):
    with tempfile.TemporaryDirectory() as d:
      for n, idx in (("video0", "0"), ("video1", "1")):
        (Path(d) / n).mkdir()
        (Path(d) / n / "index").write_text(idx + "\n")
        (Path(d) / n / "name").write_text("USB 4KHD HBVCAM Camera: USB 4KH\n")
      nodes = list_v4l2_capture_nodes(d)
      self.assertEqual(nodes, [("/dev/video0", "USB 4KHD HBVCAM Camera: USB 4KH")])
      self.assertEqual(resolve_camera_request("usb:imx678", kind="pad", v4l2_nodes=nodes), "/dev/video0")

  def test_missing_imx678_fails_loudly(self):
    with self.assertRaises(CameraNotFound):
      resolve_camera_request("usb:imx678", kind="pad", v4l2_nodes=[("/dev/video0", "Built-in Camera")])
    with self.assertRaises(CameraNotFound):
      resolve_camera_request("usb:imx678", kind="pad", v4l2_nodes=[])

  def test_ambiguous_imx678_fails_loudly(self):
    nodes = [("/dev/video0", "imx678"), ("/dev/video2", "IMX-678 camera")]
    with self.assertRaises(CameraNotFound):
      resolve_camera_request("usb:imx678", kind="pad", v4l2_nodes=nodes)


if __name__ == '__main__':
  unittest.main()
