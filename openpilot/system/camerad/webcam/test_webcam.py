"""Offline UVC tests. No camera access, Panda or live camerad sockets."""
import os
import platform
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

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

  def test_pad_negotiation_and_timestamp(self):
    grab = 34_830_209_705_549
    props = {cv.CAP_PROP_FRAME_WIDTH: 1920, cv.CAP_PROP_FRAME_HEIGHT: 1080, cv.CAP_PROP_BUFFERSIZE: 2,
             cv.CAP_PROP_FOURCC: cv.VideoWriter_fourcc(*"MJPG"), cv.CAP_PROP_POS_MSEC: 34_830_156.942}
    with patch.dict(os.environ, {"ZHPILOT_TARGET": "pad5"}, clear=True), patch.object(platform, "system", return_value="Linux"), \
         patch.object(Camera, "current_device", return_value=ROAD), patch.object(cv, "VideoCapture") as mock, \
         patch("time.monotonic_ns", return_value=grab), patch("openpilot.system.camerad.webcam.camera.bgr_to_nv12", return_value=bytearray()):
      camera = Camera("ROAD", ROAD, (1344, 760))
      cap = mock.return_value
      cap.get.side_effect = props.get
      cap.retrieve.return_value = True, np.zeros((1080, 1920, 3), dtype=np.uint8)
      for fps, single in ((30., True), (0., True), (20., False), (20., True)):
        props[cv.CAP_PROP_FPS] = fps
        frames = camera.read_frames(threading.Event(), single_road=single)
        frame = next(frames)
        native = fps == 20. and single
        self.assertEqual(frame.native_20hz, native)
        self.assertEqual(frame.sof, 34_830_156_942_000 if native else grab)
        if native:
          for invalid in (0., float("nan"), grab / 1e6 + 1, 1000.):
            props[cv.CAP_PROP_POS_MSEC] = invalid
            self.assertEqual(next(frames).sof, grab)
        frames.close()

  def test_mac_single_imx_uses_negotiated_cadence_and_monotonic_sof(self):
    props = {cv.CAP_PROP_FRAME_WIDTH: 1920, cv.CAP_PROP_FRAME_HEIGHT: 1080, cv.CAP_PROP_FOURCC: 0}
    with patch.dict(os.environ, {"ZHPILOT_TARGET": "macos"}, clear=True), patch.object(platform, "system", return_value="Darwin"), \
         patch.object(Camera, "current_device", return_value=ROAD), patch.object(cv, "VideoCapture") as mock, \
         patch("time.monotonic_ns", return_value=123456789), patch("openpilot.system.camerad.webcam.camera.bgr_to_nv12", return_value=bytearray()):
      camera = Camera("ROAD", ROAD, (1344, 760))
      cap = mock.return_value
      cap.get.side_effect = props.__getitem__
      cap.retrieve.return_value = True, np.zeros((1080, 1920, 3), dtype=np.uint8)
      for fps, single in ((20., True), (20., False), (0., True), (30., True)):
        props[cv.CAP_PROP_FPS] = fps
        frames = camera.read_frames(threading.Event(), single_road=single)
        frame = next(frames)
        self.assertEqual(frame.native_20hz, single and fps == 20.)
        self.assertEqual(frame.sof, 123456789)
        frames.close()

  def test_single_native_timing(self):
    group = FrameGroup(["ROAD"])
    t = 1_000_000_000
    for sof_ms, ready_ms, expected in ((0, 10, 1), (50, 86, 2), (100, 110, 3), (100, 120, None),
                                       (150, 251, None), (250, 260, 6)):
      frame = Frame(t + sof_ms * 1_000_000, t + ready_ms * 1_000_000, bytearray(), native_20hz=True)
      group.push("ROAD", frame)
      self.assertEqual(group.take(frame.eof), (expected, {"ROAD": frame}) if expected else None)
      self.assertIsNone(group.take(frame.eof))

  def test_single_resampling(self):
    group = FrameGroup(["ROAD"])
    t = 1_000_000_000
    group.push("ROAD", Frame(t, t, bytearray()))
    self.assertEqual(group.take(t)[0], 1)
    group.push("ROAD", Frame(t + 33_000_000, t + 33_000_000, bytearray()))
    self.assertIsNone(group.take(t + 33_000_000))
    self.assertEqual(group.take(t + PERIOD_NS)[0], 2)

  def test_deadline_crossed_after_poll(self):
    # No real capture threads. A frame is already queued when the clock
    # crosses the deadline between take() and the wait calculation.
    server = Camerad.__new__(Camerad)
    server.cameras = {}
    server.stop = threading.Event()
    server.wake = Mock()
    server.wake.wait.side_effect = lambda _: server.stop.set()
    server.publish = Mock(side_effect=lambda *_: server.stop.set())
    group = FrameGroup(["ROAD"])
    server.groups = {"ROAD": group}
    due = 1_000_000_000
    group.push("ROAD", Frame(due-PERIOD_NS, due-PERIOD_NS, bytearray()))
    group.take(due-PERIOD_NS)
    queued = Frame(due-10_000_000, due-9_000_000, bytearray())
    group.push("ROAD", queued)
    with patch("time.monotonic_ns", side_effect=[due-2, due-1, due+1, due+2, due+3, due+4]):
      server.run()
    server.publish.assert_called_once_with(2, {"ROAD": queued})
    server.wake.wait.assert_called_once()

  def test_real_capture_gap_keeps_missing_id_and_reports_timing(self):
    server = Camerad.__new__(Camerad)
    server.cameras = {"ROAD": SimpleNamespace(device=ROAD)}
    server.last_road = None
    server.vipc_server = server.pm = Mock()
    group = FrameGroup(["ROAD"])
    start = 1_000_000_000
    with patch("openpilot.system.camerad.webcam.camerad.cloudlog.event") as log:
      for seq, delta, lag in ((1, 0, 10), (2, 99, 1)):
        sof = start + delta * 1_000_000
        now = sof + lag * 1_000_000
        group.push("ROAD", Frame(sof, sof, bytearray(), capture_id=seq, ready_ns=now))
        server.publish(*group.take(now))
      log.assert_called_once()
      self.assertEqual(log.call_args.kwargs["advance"], 2)
      self.assertEqual(log.call_args.kwargs["capture_delta"], 1)
      self.assertEqual(log.call_args.kwargs["sof_delta_ms"], 99.)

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
