import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from openpilot.selfdrive.modeld import model_store as store
from openpilot.selfdrive.modeld import modeld


class Response(io.BytesIO):
  def __init__(self, data, offset=0):
    super().__init__(data[offset:])
    self.status = 206 if offset else 200
    self.headers = {"Content-Range": f"bytes {offset}-{len(data)-1}/{len(data)}"}


class TestModelStore(unittest.TestCase):
  def setUp(self):
    self.root = Path(self.enterContext(TemporaryDirectory()))
    self.enterContext(patch.object(store, "root", return_value=self.root))
    self.parked = self.enterContext(patch.object(store, "allowed", return_value=True))
    self.fetch = self.enterContext(patch.object(store.urllib.request, "urlopen"))
    self.data = b"sample onnx data"
    self.fetch.return_value = Response(self.data)
    self.model = store.Model("impala", "Impala", len(self.data), hashlib.sha256(self.data).hexdigest(), "https://example.com/impala.onnx", True)
    self.enterContext(patch.dict(store.CATALOG, {"impala": self.model}))
    self.abi = self.enterContext(patch.object(store, "_abi", return_value="build1"))
    self.run = self.enterContext(patch.object(store, "_run", side_effect=self._run))
    self.src = self.root / self.model.digest / "model.onnx"
    self.path = store.artifact("impala")
    self.progress = []

  def _run(self, cmd, work, check, env, stage):
    check()
    if stage == "Compile":
      self.assertTrue(self.src.is_file())
      self.assertIn(str(self.src), cmd)
      self.assertIn("--out-of-band", cmd)
      (work / self.path.name).write_bytes(b"compiled")
    else:
      self.assertEqual(Path(cmd[-1]).read_bytes(), b"compiled")

  def install(self, key="impala", **kwargs):
    store.install(key, lambda status, _: self.progress.append(status), lambda: False, **kwargs)

  def test_cold_then_offline_switch_and_rebuild(self):
    self.assertEqual(store.selected(), "standard")
    self.install()
    self.assertEqual(store.selected(), "impala")
    self.assertEqual(self.progress[-3:], ["compiling", "testing", "switching"])
    self.assertTrue(store.cached("impala", verify=True))
    self.install("standard")
    self.install()
    self.fetch.assert_called_once()
    self.assertEqual(self.run.call_count, 2)
    self.path.write_bytes(b"corrupt!")
    self.assertFalse(store.cached("impala", verify=True))
    self.install()
    self.assertEqual(self.run.call_count, 4)
    self.abi.return_value = "build2"
    self.assertFalse(store.cached("impala"))
    self.install()
    self.assertEqual(self.run.call_count, 6)
    self.fetch.assert_called_once()
    self.assertTrue(self.path.is_file())

  def test_partial_download_and_server_ignoring_range(self):
    for offset in (4, 0):
      self.src.parent.mkdir(exist_ok=True)
      self.src.with_suffix(".part").write_bytes(self.data[:4])
      self.fetch.return_value = Response(self.data, offset)
      store._fetch(self.model, self.src, Mock(), Mock(), None)
      self.assertEqual(self.fetch.call_args.args[0].get_header("Range"), "bytes=4-")
      self.assertEqual(self.src.read_bytes(), self.data)
      self.src.unlink()

  def test_bad_source_never_reaches_compiler(self):
    for data in (b"x"*len(self.data), self.data + b"x"):
      self.fetch.return_value = Response(data)
      with self.assertRaises(ValueError):
        self.install()
      self.run.assert_not_called()
      self.assertFalse(self.src.exists())
      self.assertEqual(store.selected(), "standard")

  def test_ignition_and_validation_failure_keep_old_model(self):
    store._select("cinque")
    self.parked.return_value = False
    with self.assertRaises(InterruptedError):
      self.install()
    self.fetch.assert_not_called()
    self.parked.return_value = True
    self.run.side_effect = [None, RuntimeError("validation failed")]
    with self.assertRaises(RuntimeError):
      self.install()
    self.assertFalse(self.path.exists())
    self.run.side_effect = self._run
    with self.assertRaises(InterruptedError):
      store.install("impala", lambda stage, _: setattr(self.parked, "return_value", stage != "switching"), lambda: False)
    self.assertEqual(store.selected(), "cinque")
    self.assertTrue(store.cached("impala"))

  def test_load_fallback_and_corrupt_manifest(self):
    self.install()
    bundled = Mock()
    with patch.object(modeld, "ModelState") as ctor, patch.object(modeld, "cloudlog"):
      self.assertEqual(modeld.load_selected(bundled, 1344, 760, True), (ctor.return_value, "impala"))
      ctor.return_value.warmup.assert_called_once()
      ctor.return_value.warmup.side_effect = ValueError()
      self.assertEqual(modeld.load_selected(bundled, 1344, 760, True), (bundled, "standard"))
      self.assertEqual(store.selected(), "standard")
      self.assertIn("Impala", store.last_error())
      self.install()
      self.path.with_suffix(".json").write_text("{")
      ctor.reset_mock()
      self.assertEqual(modeld.load_selected(bundled, 1344, 760, True), (bundled, "standard"))
      ctor.assert_not_called()
      self.fetch.assert_called_once()

  def test_unknown_selection(self):
    (self.root / "selection.json").write_text('{"key": "../untrusted", "error": ""}')
    self.assertEqual(store.selected(), "standard")
    with self.assertRaises(KeyError):
      self.install("../untrusted")
    self.fetch.assert_not_called()
