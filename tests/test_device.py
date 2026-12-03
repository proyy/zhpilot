import hashlib
import io
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/src/main/assets"))
import phone_upgrade as upgrade
import remote_control as remote


class FirmwareParams:
  def __init__(self, **values):
    self.values = values
    self.writes = []

  def all_keys(self):
    return [name.encode() for name in self.values]

  def get(self, name, return_default=False):
    return self.values[name]

  def get_bool(self, name):
    return self.values[name]

  def put(self, name, value, block=False):
    assert block
    self.writes.append(name)
    self.values[name] = value


class ParameterTests(unittest.TestCase):
  def test_release_only_exposes_registered_settings(self):
    db = FirmwareParams(SmartCruiseControlVision=False)
    with patch.object(remote, "vision_available", return_value=True):
      self.assertEqual(remote.read_params(db)["values"], {"smartCruiseVision": False})
      self.assertEqual(remote.set_params(db, {"smartCruiseVision": True})["values"], {"smartCruiseVision": True})

  def test_reject_entire_invalid_batch_before_writing(self):
    db = FirmwareParams(SmartCruiseControlVision=False, ZhPilotAccelResponseScale=1.0)
    with patch.object(remote, "vision_available", return_value=True):
      for error in ({"brakeResponse": 1.08}, {"accelResponse": True}, {"accelResponse": float("nan")}):
        with self.subTest(error=error), self.assertRaises(ValueError):
          remote.set_params(db, {"smartCruiseVision": True, **error})
      self.assertEqual(db.writes, [])
      self.assertEqual(remote.set_params(db, {"accelResponse": 1.2})["values"]["accelResponse"], 1.2)

  def test_failed_write_restores_earlier_changes(self):
    db = FirmwareParams(SmartCruiseControlVision=False, ZhPilotAccelResponseScale=1.0)
    write = db.put
    def fail(key, value, block=False):
      if key == "ZhPilotAccelResponseScale":
        raise OSError("temporary write failure")
      write(key, value, block)
    with patch.object(remote, "vision_available", return_value=True), patch.object(db, "put", side_effect=fail):
      with self.assertRaises(OSError):
        remote.set_params(db, {"smartCruiseVision": True, "accelResponse": 1.2})
    self.assertEqual(db.values, {"SmartCruiseControlVision": False, "ZhPilotAccelResponseScale": 1.0})

  def test_firmware_range_applies_to_whole_batch(self):
    db = FirmwareParams(ZhPilotAccelResponseScale=1.0, ZhPilotTurnMaxLatAccel=1.8)
    limits = {"ZhPilotAccelResponseScale": (1.0, 1.25), "ZhPilotTurnMaxLatAccel": (1.4, 2.0)}
    with patch.object(db, "get_float_bounds", side_effect=limits.get, create=True):
      self.assertEqual(remote.read_params(db)["ranges"]["turnMaxLatAccel"], (1.4, 2.0))
      with self.assertRaises(ValueError):
        remote.set_params(db, {"accelResponse": 1.2, "turnMaxLatAccel": 2.05})
      self.assertEqual(db.writes, [])
      self.assertEqual(remote.set_params(db, {"turnMaxLatAccel": 2.0})["values"]["turnMaxLatAccel"], 2.0)

  def test_vehicle_capability_and_park_confirmation(self):
    db = FirmwareParams(SmartCruiseControlVision=False)
    with patch.object(remote, "vision_available", return_value=False), self.assertRaises(ValueError):
      remote.set_params(db, {"smartCruiseVision": True})
    with self.assertRaises(ValueError):
      remote.handle({"action": "set", "values": {"smartCruiseVision": True}})
    self.assertEqual(db.writes, [])


@unittest.skipUnless(shutil.which("ssh-keygen") and shutil.which("git") and os.geteuid() != 0, "needs user git/ssh-keygen")
class GitTests(unittest.TestCase):
  def test_key_reuse_staged_clone_and_fast_forward(self):
    with tempfile.TemporaryDirectory() as tmp:
      base = Path(tmp)
      live, clone, upstream = (base / name for name in ("live", "download", "upstream"))
      live.mkdir()
      subprocess.run(["git", "init", "-q", "-b", "release-tizi-staging", str(upstream)], check=True)
      def commit(value):
        (upstream / "version").write_text(value)
        subprocess.run(["git", "-C", str(upstream), "add", "version"], check=True)
        subprocess.run(["git", "-C", str(upstream), "-c", "user.name=fixture", "-c", "user.email=fixture@localhost",
                        "commit", "-qm", value], check=True)
      commit("initial")
      url = "git@fixture.invalid:owner/zhpilot.git"
      env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url." + upstream.as_uri() + ".insteadOf",
             "GIT_CONFIG_VALUE_0": url, "GIT_ALLOW_PROTOCOL": "file"}
      user = pwd.getpwuid(os.geteuid())
      with patch.object(remote, "ROOT", live), patch.object(remote, "CLONE", clone), patch.dict(os.environ, env), \
           patch("pwd.getpwnam", return_value=user):
        key = remote.handle({"action": "registerGitKey", "parkConfirmed": True})["publicKey"]
        self.assertTrue(key.startswith("ssh-ed25519 "))
        self.assertEqual(remote.handle({"action": "registerGitKey", "parkConfirmed": True})["publicKey"], key)
        request = {"action": "gitPull", "parkConfirmed": True, "remote": url}
        self.assertEqual(remote.handle(request)["mode"], "clone")
        commit("next")
        self.assertEqual(remote.handle(request)["path"], str(clone))
        self.assertEqual((clone / "version").read_text(), "next")
        self.assertFalse((live / "version").exists())


class InstallTests(unittest.TestCase):
  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.data = Path(tmp.name).resolve()
    self.live = self.data / "zhpilot"
    self.live.mkdir()
    for name in (".venv", ".c3x-compat", ".ssh"):
      (self.live / name).mkdir()
      (self.live / name / "local").write_text(name)
    (self.live / "old").touch()
    self.boot = self.data / "continue.sh"
    self.boot.write_text("original boot")
    self.archive = self.data / "package.tgz"
    self.user = pwd.getpwuid(os.geteuid())

  def make_package(self, prefix="", link="source"):
    with tarfile.open(self.archive, "w:gz") as tar:
      for name in ("start_zhpilot.sh", "install_default_startup.sh", "source"):
        entry = tarfile.TarInfo(prefix + name)
        entry.mode = 0o755
        tar.addfile(entry, io.BytesIO())
      entry = tarfile.TarInfo(prefix + "relative")
      entry.type, entry.linkname = tarfile.SYMTYPE, link
      tar.addfile(entry)
    return hashlib.sha256(self.archive.read_bytes()).hexdigest()

  def test_flat_prefixed_and_dot_archive(self):
    for prefix in ("", "./", "zhpilot/", "zhpilot-release-tizi-staging/"):
      with self.subTest(prefix):
        backup = upgrade.install(self.archive, self.make_package(prefix), self.data, self.user, lambda p: None)
        self.assertEqual((self.live / "relative").resolve(), self.live / "source")
        self.assertTrue(backup.is_dir())
        for target in (".venv", ".c3x-compat", ".ssh"):
          self.assertEqual((self.live / target / "local").read_text(), target)

  def test_hash_mismatch_and_outside_links_leave_live_intact(self):
    self.make_package()
    with self.assertRaises(ValueError):
      upgrade.install(self.archive, "0" * 64, self.data, self.user, lambda p: None)
    for prefix, link in (("zhpilot/", "../sibling"), ("", "../../elsewhere")):
      with self.subTest(link=link), self.assertRaises((ValueError, tarfile.FilterError)):
        upgrade.install(self.archive, self.make_package(prefix, link), self.data, self.user, lambda p: None)
      self.assertTrue((self.live / "old").exists())
      self.assertEqual(self.boot.read_text(), "original boot")

  def test_restore_boot_and_source_after_installer_failure(self):
    def fail(script):
      self.boot.write_text("replacement boot")
      raise RuntimeError("installer failed")
    with self.assertRaisesRegex(RuntimeError, "installer failed"):
      upgrade.install(self.archive, self.make_package(), self.data, self.user, fail)
    self.assertTrue((self.live / "old").is_file())
    self.assertEqual(self.boot.read_text(), "original boot")
    self.assertFalse(list(self.data.glob(".zhpilot-phone-*")))


if __name__ == "__main__":
  unittest.main()
