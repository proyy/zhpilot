"""Exercise privacy with stale settings and an available internet connection."""
import hashlib
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from openpilot.common.api import Api, api_get
from openpilot.common.params import Params
from openpilot.common.privacy import configure_privacy
from openpilot.selfdrive.modeld import prepare_models
from openpilot.system.athena.registration import register, UNREGISTERED_DONGLE_ID
from openpilot.system.manager.process_config import managed_processes


class TestPrivacy(unittest.TestCase):
  def test_no_remote_services(self):
    forbidden = {"manage_athenad", "athenad", "uploader", "updated", "tombstoned", "webrtcd", "stream_encoderd", "navd", "mapsd"}
    self.assertFalse(forbidden.intersection(managed_processes))
    self.assertTrue({"loggerd", "encoderd", "modeld", "dmonitoringd", "pandad", "controlsd"} <= managed_processes.keys())

  def test_stale_settings(self):
    with TemporaryDirectory() as tmp:
      params = Params(tmp)
      params.put("DongleId", "prior-device", block=True)
      params.put("AthenadUploadQueue", [{"path": "test-route"}], block=True)
      params.put("ApiCache_FirehoseStats", {"firehose": 3}, block=True)
      params.put_bool("RecordFrontLock", True, block=True)
      toggles = ("IsLiveStreaming", "NavigationEnabled", "RecordFront", "RecordAudio")
      for toggle in toggles:
        params.put_bool(toggle, True, block=True)
      configure_privacy(params)
      configure_privacy(params)
      self.assertFalse(any(params.get_bool(toggle) for toggle in toggles))
      self.assertIsNone(params.get("AthenadUploadQueue"))
      self.assertIsNone(params.get("ApiCache_FirehoseStats"))
      self.assertEqual(params.get("DongleId"), "prior-device")
      self.assertTrue(params.get_bool("DisableUpdates"))

  def test_no_registration_or_api_traffic(self):
    session = Mock()
    with patch("openpilot.common.api.get_key_pair") as keys, patch.dict(os.environ, BLOCK=""):
      self.assertEqual(register(), UNREGISTERED_DONGLE_ID)
      with self.assertRaises(PermissionError):
        Api("prior-device")
      with self.assertRaises(PermissionError):
        api_get("v1/test", method="POST", session=session)
      keys.assert_not_called()
      session.request.assert_not_called()

  def test_direct_upload_is_blocked_before_reading_data(self):
    from openpilot.system.athena import athenad
    from openpilot.system.loggerd import uploader

    with patch.object(athenad, "get_upload_stream") as read, patch.object(athenad.UPLOAD_SESS, "put") as send:
      with self.assertRaises(PermissionError):
        athenad._do_upload(Mock())
      read.assert_not_called()
      send.assert_not_called()
    worker = Mock()
    with patch.object(uploader, "get_upload_stream") as read, patch.object(uploader.requests, "put") as send:
      with self.assertRaises(PermissionError):
        uploader.Uploader.do_upload(worker, "route", "qlog")
      worker.api.get.assert_not_called()
      read.assert_not_called()
      send.assert_not_called()

  def test_model_fetch_and_verified_cache(self):
    content = b"model fixture"
    digest = hashlib.sha256(content).hexdigest()
    with TemporaryDirectory() as tmp, patch.object(prepare_models, "SOURCES", {"test.onnx": (len(content), digest)}), \
         patch("urllib.request.urlopen", return_value=io.BytesIO(content)) as download:
      prepare_models.prepare_models(Path(tmp))
      prepare_models.prepare_models(Path(tmp))
      download.assert_called_once_with(f"https://huggingface.co/buckets/commaai/openpilot-lfs/resolve/sha256/{digest}", timeout=90)
      self.assertEqual((Path(tmp) / "test.onnx").read_bytes(), content)
