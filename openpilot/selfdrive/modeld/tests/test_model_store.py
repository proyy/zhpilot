import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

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
      self.assertIn("--standalone", cmd)
      (work / self.path.name).write_bytes(b"compiled")
    else:
      self.assertEqual(Path(cmd[-1]).read_bytes(), b"compiled")
      (work / "p95_ms").write_text("12.5")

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

  def test_switch_back_and_performance(self):
    self.assertFalse(store.previous())
    self.assertIsNone(store.benchmark_ms("standard"))
    self.install()
    self.assertEqual(store.benchmark_ms("impala"), 12.5)
    self.assertEqual(store.previous(), "standard")
    self.install()
    self.install(store.previous())
    self.assertEqual(store.selected(), "standard")
    self.assertEqual(store.previous(), "impala")
    self.install(store.previous())
    self.assertEqual(store.selected(), "impala")
    self.fetch.assert_called_once()
    store.fallback("impala", "test")
    self.assertFalse(store.previous())
    self.assertEqual(store.selected(), "standard")

  def test_downloaded_version_gets_a_bundled_name(self):
    key = "hf_" + store.lookup("cinque").digest
    (self.root / "selection.json").write_text(json.dumps({"key": key, "previous": "standard", "error": ""}))
    self.assertEqual(store.selected(), "cinque")
    self.assertEqual(store.previous(), "standard")
    self.fetch.assert_not_called()

  def test_unsupported_model_and_unknown_layout(self):
    self.assertEqual(len({m.digest for m in store.MODELS}), len(store.MODELS))
    self.assertTrue(store.lookup("n16_nav").reason)
    with self.assertRaisesRegex(ValueError, "Navigation"):
      self.install("n16_nav")
    self.fetch.assert_not_called()
    self.run.assert_not_called()
    with self.assertRaisesRegex(ValueError, "output layout"):
      modeld.check_model_contract({}, b"unrecognized metadata")

  def index(self, digest="b"*64, size=766000000, path=None, revision="a"*40):
    path = path or "fee1face-abcd-1234-1234-aaaaaaaaaaaa/16384/big_driving_supercombo.onnx"
    row = {"rfilename": path, "size": size, "lfs": {"size": size, "sha256": digest}}
    data = {"id": store.model_catalog.REPO, "sha": revision, "lastModified": "2026-12-20T10:00:00Z", "siblings": [row]}
    self.fetch.return_value = Response(json.dumps(data).encode())

  def test_sync_and_keep_previous_versions_offline(self):
    self.index()
    entries = store.sync_catalog(lambda: False)
    self.fetch.assert_called_once_with(store.model_catalog.INDEX, timeout=15)
    self.assertGreater(store.last_sync(), 0)
    self.assertEqual(len(entries), len(store.MODELS) + 1)
    extra = entries[1]
    self.assertIn("/resolve/" + "a"*40 + "/fee1face", extra.url)
    self.assertEqual(store.lookup(extra.key), extra)
    store._select(extra.key)
    self.assertEqual(store.sync_catalog(lambda: False), entries)
    self.fetch.assert_called_once()
    self.index(digest="c"*64)
    store.sync_catalog(lambda: False, force=True)
    store.model_catalog._read.cache_clear()
    self.assertEqual(store.selected(), extra.key)
    self.assertEqual(len(store.models()), len(entries)+1)
    self.assertEqual(store.lookup(extra.key), extra)
    self.fetch.side_effect = OSError("offline")
    with self.assertRaises(OSError):
      store.sync_catalog(lambda: False, force=True)
    self.assertEqual(store.selected(), extra.key)
    self.assertEqual(store.artifact(extra.key).parent.parent.name, extra.digest)

  def test_catalog_rejects_untrusted_or_corrupt_entries(self):
    self.index()
    entries = store.sync_catalog(lambda: False)
    for invalid in ({"digest": "../model"}, {"revision": "latest"}, {"path": "../bad.onnx"}, {"size": 5_000_000_000}):
      self.index(**invalid)
      with self.assertRaises(ValueError):
        store.sync_catalog(lambda: False, force=True)
      self.assertEqual(store.models(), entries)
    (self.root / "catalog.json").write_text('{"time": 12345, "extra": [[]]}')
    self.assertEqual(store.models(), store.MODELS)
    self.assertEqual(store.last_sync(), 0)

  def test_catalog_cancellation_and_ignition(self):
    self.parked.return_value = False
    with self.assertRaises(InterruptedError):
      store.sync_catalog(lambda: False)
    self.fetch.assert_not_called()
    self.parked.return_value = True
    self.index()
    with self.assertRaises(InterruptedError):
      store.sync_catalog(Mock(side_effect=[False, True]))
    self.assertFalse((self.root / "catalog.json").exists())


class TestDrivingModelInputs(unittest.TestCase):
  def test_behavior_default_is_uploaded_each_frame(self):
    model = modeld.ModelState.__new__(modeld.ModelState)
    model.vision_input_names = ()
    model.prev_desire = np.zeros(8)
    model.npy = {"desire": np.zeros(8), "action_t": np.zeros(2), "traffic_convention": np.zeros(2),
                 "behavior_cond": np.zeros((1, 1), dtype=np.float32)}
    model.copy_inputs = Mock(side_effect=StopIteration)
    for value in (0., -1.):
      model.npy["behavior_cond"].fill(value)
      with self.assertRaises(StopIteration):
        model.run({}, {}, {"desire_pulse": np.zeros(8), "action_t": np.zeros(2), "traffic_convention": np.zeros(2)})
      self.assertEqual(model.npy["behavior_cond"].item(), 1.)

  def test_validate_optional_input_and_state_feedback(self):
    state = {"state_img_q": ((2, 5, 6, 128, 256), "uint8", "CL"), "state_desire_q": ((132, 1, 8), "float32", "CL"),
             "state_feat_q": ((128, 1, 16384), "float32", "CL")}
    inputs = {**state, "new_img": ((2, 6, 128, 256), "uint8", "CL"), "desire": ((8,), "float32", "CL"),
              "traffic_convention": ((1, 2), "float32", "CL"), "action_t": ((1, 2), "float32", "CL")}
    outputs = {**{f"next_{k}": v for k, v in state.items()}, "outputs": ((1, 18452), "float32", "CL")}
    shapes = {k: v[0] for k, v in outputs.items()}
    jits = {"input_specs": inputs, "output_specs": outputs, "metadata": {"output_shapes": shapes}}
    with patch.dict(modeld.OUTPUT_LAYOUTS, {hashlib.sha256(b"test").hexdigest(): 16384}):
      modeld.check_model_contract(jits, b"test")
      inputs["behavior_cond"] = ((1, 1), "float32", "CL")
      modeld.check_model_contract(jits, b"test")
      for name in ("navigation", "behavior_cond"):
        inputs[name] = ((1, 2), "float32", "CL")
        with self.assertRaisesRegex(ValueError, "input_specs"):
          modeld.check_model_contract(jits, b"test")
        del inputs[name]
      del shapes["next_state_img_q"]
      with self.assertRaisesRegex(ValueError, "state outputs"):
        modeld.check_model_contract(jits, b"test")
