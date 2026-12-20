import io
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from openpilot.common.params import Params
from openpilot.system.updated import zhpilot as z

A, B = "a"*40, "b"*40


class TestManualUpdate(unittest.TestCase):
  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.root = Path(tmp.name)
    self.params = Params(str(self.root / "params"))
    self.params.put("GitCommit", A, block=True)
    self.env = patch.dict(os.environ, ZHPILOT_INSTALL_ROOT=tmp.name, ZHPILOT_TARGET="macos", MODELD_DEVICE="METAL")
    self.env.start()
    self.addCleanup(self.env.stop)
    self.app = z.ManualUpdater(self.params)
    self.addCleanup(self.app.stop)
    self.site = self.app.install

  def request(self, command, parked=True):
    self.params.put(z.REQUEST, command, block=True)
    return self.app.tick(parked)

  def complete(self, result, code=0):
    self.app.worker = Mock(returncode=code, stdout=io.StringIO(result))
    self.app.worker.poll.return_value = code
    self.app.deadline = time.monotonic() + 10
    self.app.tick(True)

  def test_source_and_no_polling(self):
    with patch.object(z, "git", return_value=f"{B}\trefs/heads/openpilot-1.0") as git:
      with patch.object(subprocess, "Popen") as popen:
        self.app.tick(True)
        self.assertFalse(self.request("check", parked=False))
        popen.assert_not_called()
      self.assertEqual(z.check_remote(), B)
      git.assert_called_once_with("ls-remote", "--exit-code", "https://github.com/proyy/zhpilot.git", "refs/heads/openpilot-1.0")
      git.return_value = f"{B}\trefs/heads/master"
      self.assertRaises(ValueError, z.check_remote)

  def test_check_prepare_confirm_and_rollback(self):
    (self.root / "start_zhpilot.sh").touch()
    with patch.object(subprocess, "Popen"):
      self.request("check")
      self.complete(A)
      self.assertEqual(self.app.state, "current")
      self.request("check")
      self.complete(B)
      self.assertEqual(self.app.state, "available")
      self.assertFalse(self.request("install:" + B))
      self.request("prepare:" + B)
      self.complete(B)
      self.assertEqual(self.app.state, "ready")
    self.site.path(B).mkdir()
    (self.site.path(B) / "start_zhpilot.sh").touch()
    self.assertFalse(self.request("install:" + A))
    self.assertFalse(self.request("install:" + B, parked=False))
    self.assertFalse(self.site.state.exists())
    self.app.set_state("ready")
    with patch.object(self.site, "verify") as verify:
      self.assertTrue(self.request("install:" + B))
      verify.assert_called_once_with(B)
    self.assertEqual(self.site.versions()["active"], B)
    self.site.switch("", rollback=True)
    self.assertEqual(self.site.versions(), {"active": "", "previous": B})

  def test_network_failure_and_wrong_sha(self):
    self.app.job = "check"
    self.complete("", 128)
    self.assertEqual(self.app.state, "check_failed")
    self.complete("bad")
    self.assertEqual(self.app.state, "check_failed")
    self.app.job = "prepare"
    self.app.sha = B
    self.complete(A)
    self.assertEqual(self.app.state, "build_failed")
    self.assertFalse(self.site.state.exists())

  def test_interruption_and_timeout(self):
    for parked in (True, False):
      self.app.deadline = 0
      self.app.worker = Mock(pid=88)
      self.app.worker.poll.return_value = None
      with patch.object(os, "killpg") as kill:
        self.assertFalse(self.app.tick(parked))
        kill.assert_called_once_with(88, z.signal.SIGKILL)
      self.assertEqual(self.app.state, "timeout" if parked else "interrupted")
      self.assertIsNone(self.app.worker)
      self.assertFalse(self.site.state.exists())

  def test_reject_changed_branch_and_unknown_directory(self):
    with patch.object(z, "git", return_value=A), patch.object(subprocess, "run") as build:
      self.assertRaises(ValueError, self.site.prepare, B)
      build.assert_not_called()
    self.site.path(A).mkdir()
    self.assertRaises(ValueError, self.site.prepare, A)
    self.assertTrue(self.site.path(A).is_dir())
    self.assertFalse(self.site.state.exists())
    self.assertRaises(ValueError, self.site.path, "../other")

  def test_mismatched_firmware_and_wrong_backend(self):
    release = self.site.path(B)
    runtime = release / "build/zhpilot/macos/src"
    runtime.mkdir(parents=True)
    (release / "start_zhpilot.sh").touch()
    (release / ".ready").write_text(B)
    marker = runtime / ".zhpilot-built"
    for backend in ("CL", "METAL"):
      marker.write_text("macos/" + backend)
      self.app.sha = B
      self.app.set_state("ready")
      with patch.object(z, "git", side_effect=[B, ""]), patch("openpilot.selfdrive.pandad.firmware.verify_firmware", side_effect=ValueError) as verify:
        self.assertFalse(self.request("install:" + B))
        self.assertEqual(verify.called, backend == "METAL")
      self.assertEqual(self.app.state, "failed")
      self.assertFalse(self.site.state.exists())
