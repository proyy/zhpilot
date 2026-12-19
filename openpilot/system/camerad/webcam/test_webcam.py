"""Offline UVC tests. No camera access, Panda or live camerad sockets."""
import os
import platform
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import cv2 as cv
import numpy as np

from msgq.visionipc import VisionIpcClient
from openpilot.cereal import messaging
from openpilot.common.transformations.camera import imx678_camera
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from openpilot.system.camerad.webcam.camera import Camera, Frame, bgr_to_nv12
from openpilot.system.camerad.webcam.camerad import Camerad, FrameGroup, STREAMS, MAX_SKEW_NS, PERIOD_NS, camera_requests
from openpilot.system.camerad.webcam.devices import Device, linux_devices, list_devices, resolve_devices

ROAD = Device(2, "A", "USB 4KHD HBVCAM Camera")
WIDE = Device(1, "B", "IMX678 Wide")
CABIN = Device(0, "C", "Built-in Camera")
DUAL = {"ROAD": "usb:imx678", "WIDE": "usb:imx678"}


class TestWebcam(unittest.TestCase):
  def test_auto_wide(self):
    auto = {"ROAD": "usb:imx678", "WIDE": "auto"}
    with self.assertRaises(LookupError):
      resolve_devices(auto, [CABIN])
    self.assertEqual(resolve_devices(auto, [CABIN, ROAD]), {"ROAD": ROAD})
    self.assertEqual(resolve_devices(auto, [WIDE, CABIN, ROAD]), {"ROAD": ROAD, "WIDE": WIDE})
    self.assertEqual(resolve_devices(auto | {"DRIVER": "uid:B"}, [ROAD, WIDE]), {"ROAD": ROAD, "DRIVER": WIDE})
    self.assertEqual(resolve_devices(auto | {"ROAD": "uid:B"}, [ROAD, WIDE]), {"ROAD": WIDE, "WIDE": ROAD})
    with self.assertRaises(LookupError):
      resolve_devices(auto, [ROAD, WIDE, Device(3, "D", "IMX678")])
    with self.assertRaises(LookupError):
      resolve_devices(DUAL, [ROAD])
    with patch.dict(os.environ, {"ROAD_CAM": "uid:B", "WIDE_CAM": ""}, clear=True):
      self.assertEqual(resolve_devices(camera_requests(), [ROAD, WIDE]), {"ROAD": WIDE})

  def test_single_and_dual_requirements(self):
    from openpilot.selfdrive.selfdrived.selfdrived import SelfdriveD
    road, wide = STREAMS["ROAD"][1], STREAMS["WIDE"][1]
    for dual in (False, True):
      sd = SelfdriveD.__new__(SelfdriveD)
      sd.detect_wide = True
      sd.sm = SimpleNamespace(ignore_alive=[], ignore_valid=[])
      sd._resolve_webcam_streams(set())
      self.assertTrue(sd.detect_wide)
      sd._resolve_webcam_streams({road, wide} if dual else {road})
      self.assertFalse(sd.detect_wide)
      sd._resolve_webcam_streams({road})
      for ignored in (sd.sm.ignore_alive, sd.sm.ignore_valid):
        self.assertEqual(ignored, [] if dual else ["wideRoadCameraState"])

  def test_avfoundation_indices_match_opencv(self):
    def camera(dev):
      return SimpleNamespace(uniqueID=lambda: dev.uid, localizedName=lambda: dev.name)

    av = SimpleNamespace(AVMediaTypeVideo=0, AVMediaTypeMuxed=1,
                         AVCaptureDevice=SimpleNamespace(devicesWithMediaType_=lambda i: ([camera(CABIN), camera(ROAD)], [camera(WIDE)])[i]))
    with patch.dict("sys.modules", {"AVFoundation": av}), patch.object(platform, "system", return_value="Darwin"):
      self.assertEqual([(d.uid, d.source) for d in list_devices()], [("A", 0), ("B", 1), ("C", 2)])

  def test_identity(self):
    with patch.dict(os.environ, {"ROAD_CAM": "usb:imx678", "WIDE_CAM": "usb:imx678"}, clear=True):
      self.assertEqual(camera_requests(), DUAL)
    self.assertEqual(resolve_devices(DUAL, [CABIN, WIDE, ROAD]), {"ROAD": ROAD, "WIDE": WIDE})
    self.assertEqual(resolve_devices(DUAL | {"WIDE": "uid:A", "DRIVER": "0"}, [CABIN, WIDE, ROAD]),
                     {"ROAD": WIDE, "WIDE": ROAD, "DRIVER": CABIN})
    with self.assertRaises(ValueError):
      resolve_devices({"ROAD": "2", "WIDE": "uid:A"}, [ROAD, WIDE])
    with self.assertRaises(LookupError):
      resolve_devices(DUAL, [CABIN, ROAD, Device(1, "D", "HBVCAM")])
    with self.assertRaises(LookupError):
      resolve_devices({"ROAD": "usb:imx678"}, [ROAD, WIDE])

  def test_linux_excludes_metadata_and_binds_by_port(self):
    with TemporaryDirectory() as tmp:
      root = Path(tmp)
      port = root / "usb1" / "1-2"
      interface = port / "1-2:1.0"
      interface.mkdir(parents=True)
      (port / "idVendor").write_text("1234")
      for index in (0, 1):
        node = root / f"video{index}"
        node.mkdir()
        (node / "index").write_text(str(index))
        (node / "name").write_text(ROAD.name)
        (node / "device").symlink_to(interface)
      dev = Device("/dev/video0", str(port.resolve()), ROAD.name)
      self.assertEqual(linux_devices(root), [dev])
      self.assertEqual(resolve_devices({"ROAD": "0"}, [dev])["ROAD"], dev)

  def test_reconnect_and_release(self):
    camera = Camera("ROAD", ROAD, (1344, 760))
    rebound = Device(3, ROAD.uid, ROAD.name)
    with patch("openpilot.system.camerad.webcam.camera.list_devices", return_value=[WIDE, CABIN]), self.assertRaises(OSError):
      camera.current_device()
    with patch("openpilot.system.camerad.webcam.camera.list_devices", return_value=[WIDE, rebound]), patch.object(cv, "VideoCapture") as mock:
      cap = mock.return_value
      cap.grab.return_value = False
      with self.assertRaises(OSError):
        next(camera.read_frames(threading.Event()))
      self.assertEqual(mock.call_args.args[0], 3)
      cap.release.assert_called_once()

  def test_pairing(self):
    group = FrameGroup(["ROAD", "WIDE"])
    t = 1_000_000_000
    group.push("ROAD", Frame(t, t, bytearray()))
    group.push("WIDE", Frame(t+1, t+1, bytearray()))
    self.assertEqual(group.take(t + 2)[0], 1)
    self.assertIsNone(group.take(t + PERIOD_NS))
    t += PERIOD_NS
    group.push("ROAD", Frame(t, t, bytearray()))
    group.push("WIDE", Frame(t + MAX_SKEW_NS + 1, t + MAX_SKEW_NS + 1, bytearray()))
    self.assertIsNone(group.take(t + PERIOD_NS))
    group.push("ROAD", None)
    group.push("ROAD", Frame(t, t, bytearray()))
    self.assertIsNone(group.take(t + PERIOD_NS))
    t += 4 * PERIOD_NS
    for role in DUAL:
      group.push(role, Frame(t, t, bytearray()))
    self.assertEqual(group.take(t)[0], 6)

  def test_geometry(self):
    self.assertGreater(imx678_camera(58).focal_length, imx678_camera(100).focal_length)
    with self.assertRaises(ValueError):
      imx678_camera(180)

  def test_dual_transport(self):
    # Exercise actual 1.0 vision buffers and camera state topics under private names.
    root = "/tmp" if platform.system() == "Darwin" else "/dev/shm"
    with TemporaryDirectory(prefix="msgq_", dir=root) as tmp, patch.dict(os.environ, {"OPENPILOT_PREFIX": Path(tmp).name[5:]}):
      name = f"webcam{os.getpid()}"
      server = Camerad({"ROAD": ROAD, "WIDE": WIDE}, name)
      clients = {role: VisionIpcClient(name, STREAMS[role][1], False) for role in DUAL}
      sockets = {role: messaging.sub_sock(STREAMS[role][0], timeout=1000) for role in DUAL}
      frames = {}
      size = (1344, 760)
      stride, y_height, _, length = get_nv12_info(*size)
      for n, (role, client) in enumerate(clients.items()):
        self.assertTrue(client.connect(True))
        self.assertEqual((client.width, client.height, client.stride, client.uv_offset, client.buffer_len),
                         (*size, stride, stride * y_height, length))
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        image[:, :, 2*n] = 255
        frames[role] = Frame(500 + n, 510 + n, bgr_to_nv12(image, size, None))
      server.publish(42, frames)
      for n, (role, client) in enumerate(clients.items()):
        buf = client.recv()
        self.assertIsNotNone(buf)
        self.assertEqual((client.frame_id, client.timestamp_sof, client.timestamp_eof), (42, 500 + n, 510 + n))
        self.assertEqual(buf.data[0], (41, 82)[n])
        self.assertEqual(tuple(buf.data[client.uv_offset:client.uv_offset+2]), ((240, 110), (90, 240))[n])
        msg = messaging.recv_sock(sockets[role], wait=True)
        self.assertTrue(msg.valid)
        state = getattr(msg, STREAMS[role][0])
        self.assertEqual((state.frameId, state.timestampSof, state.timestampEof, str(state.sensor)), (42, 500 + n, 510 + n, "imx678"))
