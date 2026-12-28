"""Offroad driving model installer. Only pinned ONNX files cross the network."""
from collections.abc import Callable
from dataclasses import dataclass
import fcntl
import functools
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from openpilot.common.basedir import BASEDIR
from openpilot.common.hardware import AGNOS
from openpilot.common.hardware.hw import Paths
from openpilot.common.params import Params
from openpilot.common.utils import atomic_write
from openpilot.selfdrive.modeld.helpers import MODELS_DIR, local_device
from openpilot.selfdrive.modeld.prepare_models import SOURCES

TG = Path(BASEDIR) / "tinygrad_repo"
HF = "https://huggingface.co/commaai/openpilot_driving_models/resolve/"
# Bump for incompatible runtime or compile flag changes outside the ABI fingerprint.
CACHE_VERSION = 1
Progress = Callable[[str, float], None]


@dataclass(frozen=True)
class Model:
  key: str
  name: str
  size: int
  digest: str
  url: str
  big: bool = False


# Public, model-owned history exports. Never load a release pickle targeting another accelerator.
MODELS = (
  # Upstream's Scarab rename added only an empty ModelProto.doc_string to this graph.
  Model("standard", "Scarab  /  openpilot 1.0", *SOURCES["driving_supercombo.onnx"], ""),
  Model("impala", "Impala", 764143646, "1c0b59d6b9e5a499cf491bdd7020303f30bd2b022a5fba68ca57d42f4cb2627d",
        HF + "579406b426fe1f98066f27a5463522ea980f9087/0468a55e-bf03-45c9-a32e-e5d05f42b412/24576/big_driving_supercombo.onnx", True),
  Model("cinque", "Cinque Terre", 766354845, "404a18cfd86d29637d20c697dfde245bb47c666ae016730ab674c65f4d1e1aa4",
        HF + "81a9ad0139976653c041de50b60f1160a873869e/f78ed37d-afad-4dbc-8050-40ea885eedde/12864/big_driving_supercombo.onnx", True),
)
CATALOG = {model.key: model for model in MODELS}


def root() -> Path:
  base = Path("/data/zhpilot") / os.getenv("OPENPILOT_PREFIX", "") if AGNOS else Path(Paths.comma_home())
  return base / "driving_models"


@functools.cache
def _params():
  return Params()


def allowed() -> bool:
  return _params().get_bool("IsOffroad")


def _state() -> dict:
  try:
    data = json.loads((root() / "selection.json").read_text())
    if data["key"] in CATALOG and isinstance(data.get("error"), str):
      return data
  except (OSError, ValueError, TypeError, KeyError):
    pass
  return {"key": "standard", "error": ""}


def selected() -> str:
  return _state()["key"]


def last_error() -> str:
  return _state()["error"]


def _select(key: str, error: str = ""):
  with atomic_write(str(root() / "selection.json"), overwrite=True) as f:
    json.dump({"key": key, "error": error}, f)


def fallback(key: str, reason: str):
  # A storage failure must not prevent loading the bundled model.
  try:
    if selected() == key:
      _select("standard", f"{CATALOG[key].name} · {reason}")
  except OSError:
    pass


@functools.cache
def _abi() -> str:
  # Keep the source cache across upgrades, never reuse incompatible GPU programs.
  h = hashlib.sha256(str((CACHE_VERSION, local_device(), platform.machine(), platform.release(),
                          sys.implementation.cache_tag)).encode())
  for p in (TG / "examples/openpilot/compile_onnx.py", TG / "examples/openpilot/helpers.py", TG / "tinygrad/engine/jit.py",
            TG / "tinygrad/nn/onnx.py", TG / "tinygrad/codegen/compile.py", Path(__file__).with_name("modeld.py")):
    h.update(p.read_bytes())
  return h.hexdigest()[:20]


def artifact(key: str) -> Path:
  if key == "standard":
    return MODELS_DIR / "driving_tinygrad.pkl"
  return root() / CATALOG[key].digest / _abi() / "driving_tinygrad.pkl"


def _digest(path: Path) -> str:
  with path.open("rb") as f:
    return hashlib.file_digest(f, "sha256").hexdigest()


def cached(key: str, *, verify: bool = False) -> bool:
  if key == "standard":
    return True
  try:
    path = artifact(key)
    record = json.loads(path.with_suffix(".json").read_text())
    return (record["source"] == CATALOG[key].digest and record["device"] == local_device()
            and path.stat().st_size == record["size"] > 0 and len(record["sha256"]) == 64
            and (not verify or record["sha256"] == _digest(path)))
  except (OSError, TypeError, KeyError, ValueError):
    return False


def _fetch(model: Model, dest: Path, progress: Progress, check: Callable, source: Path | None):
  partial = dest.with_suffix(".part")
  for path in (dest, partial):
    if path.is_file() and path.stat().st_size >= model.size:
      progress("verifying", -1)
      check()
      if path.stat().st_size == model.size and _digest(path) == model.digest:
        path.replace(dest)
        return
      path.unlink()
  if source is not None:
    if source.stat().st_size != model.size or _digest(source) != model.digest:
      raise ValueError("Incorrect ONNX source")
    shutil.copyfile(source, partial)
  else:
    for attempt in range(3):
      check()
      offset = partial.stat().st_size if partial.exists() else 0
      progress("downloading", offset/model.size)
      request = urllib.request.Request(model.url, headers={"Range": f"bytes={offset}-"} if offset else {})
      try:
        with urllib.request.urlopen(request, timeout=30) as response:
          if response.status == 200:
            offset = 0  # Server ignored the range. Do not append duplicate bytes.
          elif response.status != 206 or response.headers.get("Content-Range") != f"bytes {offset}-{model.size-1}/{model.size}":
            raise ValueError("Incorrect download range")
          with partial.open("ab" if offset else "wb") as out:
            while chunk := response.read1(256*1024):
              check()
              if out.tell() + len(chunk) > model.size:
                raise ValueError("Oversized model")
              out.write(chunk)
              progress("downloading", out.tell()/model.size)
            if out.tell() != model.size:
              raise OSError("Incomplete model download")
          break
      except InterruptedError:
        raise
      except (HTTPException, OSError):
        if attempt == 2:
          raise
        time.sleep(1 + attempt)
  progress("verifying", -1)
  check()
  if partial.stat().st_size != model.size or _digest(partial) != model.digest:
    partial.unlink(missing_ok=True)
    raise ValueError("ONNX SHA-256 mismatch")
  partial.replace(dest)


def _run(command: list[str], work: Path, check: Callable, env: dict[str, str], stage: str):
  check()
  env["PWD"] = str(work)
  with (work.parent / "build.log").open("ab") as log:
    with subprocess.Popen(command, env=env, cwd=work, stdout=log, stderr=subprocess.STDOUT) as child:
      try:
        while child.poll() is None:
          check()
          time.sleep(.2)
      finally:
        if child.poll() is None:
          child.terminate()
          try:
            child.wait(timeout=2)
          except subprocess.TimeoutExpired:
            child.kill()
      if child.returncode == 2 and stage == "Validation":
        raise RuntimeError("Model too slow for 20 Hz")
      if child.returncode:
        raise RuntimeError(f"{stage} failed ({child.returncode})")


def _build(model: Model, path: Path, progress: Progress, check: Callable, source: Path | None):
  onnx = path.parent.parent / "model.onnx"
  path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
  _fetch(model, onnx, progress, check, source)
  check()
  if shutil.disk_usage(path.parent).free < 3*model.size:
    raise OSError("Insufficient space for compilation")
  env = dict(os.environ, DEV=local_device(), MODELD_DEVICE=local_device(),
             PYTHONPATH=os.pathsep.join([str(TG), *(os.path.abspath(p) for p in sys.path)]))
  if local_device() == "QCOM":
    env.update(IMAGE="1", FLOAT16="1", NOLOCALS="1", JIT_BATCH_SIZE="0", OPENPILOT_HACKS="1")
  elif local_device() != "CPU:LLVM":
    env.update(HCQ_RUNTIME_DEV="CPU:CLANG", JIT="2")
    if local_device() == "CL":
      env.update(IMAGE="1", FLOAT16="1", OPENPILOT_HACKS="1", MAX_KERNEL_BUFFERS="8")
  with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
    work = Path(tmp)
    out = work / path.name
    (path.parent / "build.log").write_text("")
    progress("compiling", -1)
    _run([sys.executable, str(TG / "examples/openpilot/compile_onnx.py"), str(onnx), str(out), "--out-of-band", "--benchmark-runs", "1"],
         work, check, env, "Compile")
    progress("testing", -1)
    _run([sys.executable, "-m", "openpilot.selfdrive.modeld.validate_model", str(out)], work, check, env, "Validation")
    record = {"source": model.digest, "device": local_device(), "size": out.stat().st_size, "sha256": _digest(out)}
    check()
    out.replace(path)
    with atomic_write(str(path.with_suffix(".json")), overwrite=True) as f:
      json.dump(record, f)


def install(key: str, progress: Progress, cancelled: Callable[[], bool], *, source: Path | None = None):
  """One writer per installation. Never write a selection until the candidate is ready."""
  model = CATALOG[key]

  def check():
    if cancelled() or not allowed():
      raise InterruptedError("Stopped or vehicle onroad")

  check()
  root().mkdir(mode=0o700, parents=True, exist_ok=True)
  with (root() / "install.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    progress("verifying", -1)
    if not cached(key, verify=True):
      _build(model, artifact(key), progress, check, source)
    progress("switching", -1)
    check()
    _select(key)
