"""Immutable official driving model versions and a local, offline-first index."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, UTC
import functools
import json
from pathlib import Path
import re
import urllib.request

from openpilot.common.utils import atomic_write
from openpilot.selfdrive.modeld.prepare_models import SOURCES

REPO = "commaai/openpilot_driving_models"
INDEX = f"https://huggingface.co/api/models/{REPO}?blobs=true"
FILE = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}/[0-9]{1,9}/big_driving_supercombo\.onnx")
MAX_INDEX = 1024 * 1024


@dataclass(frozen=True)
class Model:
  key: str
  name: str
  size: int
  digest: str
  url: str
  big: bool = False
  version: str = "1.0"
  date: str = ""
  reason: str = ""


def _entry(revision: str, path: str, size: int, digest: str, released: str, *, key="", name="") -> Model:
  if not (re.fullmatch("[0-9a-f]{40}", revision) and FILE.fullmatch(path) and re.fullmatch("[0-9a-f]{64}", digest)
          and isinstance(size, int) and 1_000_000 <= size <= 2_000_000_000):
    raise ValueError("Invalid driving model metadata")
  version = path[:8]
  url = f"https://huggingface.co/{REPO}/resolve/{revision}/{path}"
  reason = "Navigation inputs unavailable" if key == "n16_nav" else ""
  return Model(key or "hf_" + digest, name or f"comma {version}", size, digest, url, size >= 200_000_000,
               version, date.fromisoformat(released).isoformat(), reason)


def _bundled() -> tuple[Model, ...]:
  # The Scarab rename added only an empty ModelProto.doc_string to the bundled graph.
  standard = Model("standard", "Scarab  /  openpilot 1.0", *SOURCES["driving_supercombo.onnx"], "", date="2026-12-14")
  snapshot = json.loads(Path(__file__).with_suffix(".json").read_text())
  pinned = tuple(_entry(snapshot["revision"], m["path"], m["size"], m["sha256"], m["date"], key=m["key"], name=m["name"])
                 for m in snapshot["models"])
  smoked = "1fde7dcba06458495ceefed58cc62757ffa236972eb38446540208704d4c3716"
  return (standard, *pinned, Model("smoked_cheddar", "Smoked Cheddar", 69700577, smoked,
                                  f"https://huggingface.co/buckets/commaai/openpilot-lfs/resolve/sha256/{smoked}",
                                  version="28909e66", date="2026-11-24"))


MODELS = _bundled()
PINNED = {m.digest for m in MODELS}


def _parse(data: dict) -> list[list]:
  if data["id"] != REPO or not isinstance(data["siblings"], list) or len(data["siblings"]) > 1024:
    raise ValueError("Unexpected model repository")
  rows = []
  for f in data["siblings"]:
    name = f["rfilename"]
    if not FILE.fullmatch(name):
      continue
    if f["size"] != f["lfs"]["size"]:
      raise ValueError("Conflicting model sizes")
    row = [data["sha"], name, f["size"], f["lfs"]["sha256"], data["lastModified"][:10]]
    _entry(*row)
    rows.append(row)
  if not rows:
    raise ValueError("Empty model catalog")
  return rows


@functools.lru_cache(maxsize=2)
def _read(path: Path, mtime: int) -> tuple[int, tuple[Model, ...], dict]:
  data = json.loads(path.read_text())
  if not isinstance(data["time"], int) or not 0 < data["time"] < 2**34:
    raise ValueError("Invalid catalog timestamp")
  extras = {}
  for row in data["extra"]:
    model = _entry(*row)
    if model.digest not in PINNED:
      extras[model.key] = model
  return data["time"], (MODELS[0], *extras.values(), *MODELS[1:]), extras


def read(root: Path):
  path = root / "catalog.json"
  try:
    return _read(path, path.stat().st_mtime_ns)
  except (OSError, KeyError, ValueError, TypeError):
    return 0, MODELS, {}


def sync(root: Path, check: Callable[[], None], *, force: bool) -> tuple[Model, ...]:
  check()
  last, current, extras = read(root)
  now = int(datetime.now(UTC).timestamp())
  if not force and last and 0 <= now - last < 86400:
    return current
  with urllib.request.urlopen(INDEX, timeout=15) as response:
    raw = response.read(MAX_INDEX+1)
  check()
  if len(raw) > MAX_INDEX:
    raise ValueError("Model catalog too large")
  rows = _parse(json.loads(raw))
  # A new version gets its own key. A later deletion cannot strand an installed model.
  merged = {row[3]: row for row in rows if row[3] not in PINNED}
  for model in extras.values():
    revision, path = model.url.split("/resolve/")[1].split("/", 1)
    merged[model.digest] = [revision, path, model.size, model.digest, model.date]
  check()
  root.mkdir(mode=0o700, parents=True, exist_ok=True)
  with atomic_write(str(root / "catalog.json"), overwrite=True) as out:
    json.dump({"time": now, "extra": list(merged.values())}, out)
  _read.cache_clear()
  return read(root)[1]
