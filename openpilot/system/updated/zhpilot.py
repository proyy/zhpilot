"""User-initiated GitHub upgrades. The checkout and the running build are never updated in place."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

REPO = "https://github.com/proyy/zhpilot.git"
BRANCH = "openpilot-1.0"
REF = f"refs/heads/{BRANCH}"
REQUEST = "ZHPilotUpdateRequest"
BUSY = ("checking", "preparing", "restarting")
SHA = re.compile("[0-9a-f]{40}")
SOURCE = Path(__file__).resolve().parents[3]


def git(*args, cwd=None):
  # No interactive credentials for this public repository.
  env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https")
  return subprocess.check_output(["git", "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null",
                                  "-c", "http.sslVerify=true", *args], cwd=cwd, env=env, text=True).strip()


def check_remote():
  sha, ref = git("ls-remote", "--exit-code", REPO, REF).split()
  if ref != REF or not SHA.fullmatch(sha):
    raise ValueError("Unexpected GitHub response")
  return sha


class Installation:
  def __init__(self, root: Path, target: str):
    if target not in ("macos", "pad5", "c3x"):
      raise ValueError("Invalid platform")
    self.root = root.resolve()
    self.target = target
    self.directory = self.root / "build" / "zhpilot" / "updates" / target
    self.state = self.directory / "versions.json"

  def versions(self):
    return json.loads(self.state.read_text()) if self.state.exists() else {"active": "", "previous": None}

  def path(self, sha):
    if sha == "":
      return self.root
    if not isinstance(sha, str) or not SHA.fullmatch(sha) or (self.directory / sha).is_symlink():
      raise ValueError("Invalid release directory")
    return self.directory / sha

  @contextlib.contextmanager
  def locked(self):
    self.directory.mkdir(parents=True, exist_ok=True)
    with (self.directory / ".lock").open("a") as fd:
      fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
      yield

  def switch(self, sha, *, rollback=False):
    with self.locked():
      self._switch(sha, rollback=rollback)

  def _switch(self, sha, *, rollback):
    versions = self.versions()
    if rollback:
      sha = versions["previous"]
      if sha is None:
        raise ValueError("No previous installation")
    elif not sha:
      raise ValueError("Missing version")
    target = self.path(sha)
    if sha and not rollback:
      self.verify(sha)
    if not (target / "start_zhpilot.sh").is_file():
      raise ValueError("Missing launcher")
    if sha != versions["active"]:
      temp = self.state.with_suffix(".tmp")
      temp.write_text(json.dumps({"active": sha, "previous": versions["active"]}))
      temp.replace(self.state)

  def verify(self, sha):
    path = self.path(sha)
    if not sha or (path / ".ready").read_text().strip() != sha or git("rev-parse", "HEAD", cwd=path) != sha:
      raise ValueError("Incomplete update")
    if git("status", "--porcelain", "--untracked-files=no", cwd=path):
      raise ValueError("Modified update checkout")
    runtime = path / "build" / "zhpilot" / self.target / "src"
    if (runtime / ".zhpilot-built").read_text().strip() != self.target + "/" + os.environ["MODELD_DEVICE"]:
      raise ValueError("Wrong model backend")
    from openpilot.selfdrive.pandad.firmware import verify_firmware
    verify_firmware(runtime, runtime / "panda/board/obj", expected_commit=sha)

  def prepare(self, sha):
    with self.locked():
      self._prepare(sha)

  def _prepare(self, sha):
    if not SHA.fullmatch(sha):
      raise ValueError("Bad commit")
    path = self.path(sha)
    if (path / ".ready").is_file():
      self.verify(sha)
      return
    if path.exists():
      # Only discard an interrupted download created by this installer.
      if not (path / ".partial").is_file() or sha in self.versions().values():
        raise ValueError("Refusing to overwrite existing files")
      shutil.rmtree(path)
    path.mkdir()
    (path / ".partial").touch()
    git("init", "-q", cwd=path)
    git("remote", "add", "origin", REPO, cwd=path)
    git("fetch", "--no-tags", "--depth=1", "origin", REF, cwd=path)
    if git("rev-parse", "FETCH_HEAD", cwd=path) != sha:
      raise ValueError("Branch changed during download. Check for updates again.")
    git("checkout", "-q", "-B", BRANCH, sha, cwd=path)
    env = os.environ.copy()
    for name in ("ZHPILOT_INSTALL_ROOT", "ZHPILOT_RESTART", "PYTHONPATH", "UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV"):
      env.pop(name, None)
    if self.target != "c3x" and "MODELD_ONNX_DIR" not in env:
      # Reuse matching model inputs. The new build checks their size and digest.
      models = SOURCE / "openpilot/selfdrive/modeld/models"
      for model in ("driving_supercombo.onnx", "dmonitoring_model.onnx"):
        # The candidate validates these cached copies or downloads new ones.
        if (models / model).is_file():
          cache = path / "build" / "zhpilot" / self.target / "src/openpilot/selfdrive/modeld/models"
          cache.mkdir(parents=True, exist_ok=True)
          shutil.copyfile(models / model, cache / model)
    subprocess.run([str(path / "start_zhpilot.sh"), "--build-only"], cwd=path, env=env, stdout=sys.stderr, check=True)
    (path / ".ready").write_text(sha)
    try:
      self.verify(sha)
    except Exception:
      (path / ".ready").unlink()
      raise
    (path / ".partial").unlink()


def installation():
  return Installation(Path(os.environ["ZHPILOT_INSTALL_ROOT"]), os.environ["ZHPILOT_TARGET"])


class ManualUpdater:
  """Poll from manager. Network and compilation run in a cancellable process group."""
  def __init__(self, params):
    self.params = params
    self.worker = None
    self.job = ""
    self.deadline = 0.
    self.sha = ""
    self.state = "idle"
    self.install = installation() if os.getenv("ZHPILOT_INSTALL_ROOT") else None
    self.params.put("UpdaterTargetBranch", BRANCH, block=True)
    self.set_state("idle" if self.install else "unavailable")

  def set_state(self, state):
    self.state = state
    self.params.put("UpdaterNewDescription", self.sha, block=True)
    self.params.put("UpdaterState", state, block=True)

  def stop(self):
    if self.worker:
      if self.worker.poll() is None:
        with contextlib.suppress(ProcessLookupError):
          os.killpg(self.worker.pid, signal.SIGKILL)
      self.worker.wait()
      self.worker.stdout.close()
      self.worker = None

  def start(self, job):
    self.install.directory.mkdir(parents=True, exist_ok=True)
    self.job = job
    self.deadline = time.monotonic() + (45 if job == "check" else 3600)
    with (self.install.directory / "update.log").open("w") as log:
      self.worker = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), job, self.sha], stdout=subprocess.PIPE, stderr=log,
                                     stdin=subprocess.DEVNULL, start_new_session=True, text=True)
    self.set_state("checking" if job == "check" else "preparing")

  def tick(self, parked: bool) -> bool:
    """Only a confirmed, verified install may ask manager for a restart."""
    request = self.params.get(REQUEST)
    if request:
      self.params.remove(REQUEST)
    if not self.install:
      return False
    if not parked or (self.worker and time.monotonic() >= self.deadline):
      if self.worker or request:
        self.stop()
        self.set_state("interrupted" if not parked else "timeout")
      return False
    try:
      if self.worker:
        if self.worker.poll() is not None:
          code = self.worker.returncode
          result = self.worker.stdout.read().strip()
          self.stop()
          if code or not SHA.fullmatch(result):
            self.set_state("check_failed" if self.job == "check" else "build_failed")
          elif self.job == "check":
            self.sha = result
            self.set_state("current" if result == self.params.get("GitCommit") else "available")
          elif result == self.sha:
            self.set_state("ready")
          else:
            self.set_state("build_failed")
      elif request == "check":
        self.sha = ""
        self.start("check")
      elif request == f"prepare:{self.sha}" and self.state == "available":
        self.start("prepare")
      elif request == f"install:{self.sha}" and self.state == "ready":
        self.install.switch(self.sha)
        self.set_state("restarting")
        return True
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
      self.stop()
      self.set_state("failed")
    return False


if __name__ == "__main__":
  action = sys.argv[1]
  if action == "check":
    print(check_remote())
  elif action == "prepare":
    installation().prepare(sys.argv[2])
    print(sys.argv[2])
  elif action == "resolve":
    site = installation()
    print(site.path(site.versions()["active"]))
  elif action == "rollback":
    installation().switch("", rollback=True)
  else:
    raise SystemExit("Invalid action")
