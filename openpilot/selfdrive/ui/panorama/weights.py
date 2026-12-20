"""Explicit install. No device, route, camera or account information in these requests."""
from collections.abc import Callable
import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request

WEIGHTS = {
  "migan.onnx": ("https://huggingface.co/andraniksargsyan/migan/resolve/406830d0fa60666da0071c342ad2fbc8f30c5c64/migan.onnx",
                 29546882, "593eba0b7e04730f1b61c0a3cbca68d97d8d6a7ff5c6a44a7b9d7fcd880fc5ae"),
  "yolox_s.onnx": ("https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx",
                   35858002, "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"),
}


def model_path(name: str) -> Path:
  default = Path('/data/zhpilot') if Path('/AGNOS').exists() else Path(os.getenv("XDG_CACHE_HOME", Path.home() / '.cache')) / "zhpilot"
  return Path(os.getenv('ZHPILOT_PANORAMA_DIR', default)) / WEIGHTS[name][2][:8] / name


def verified(path: Path) -> bool:
  _, size, digest = WEIGHTS[path.name]
  try:
    with path.open('rb') as f:
      return os.fstat(f.fileno()).st_size == size and hashlib.file_digest(f, 'sha256').hexdigest() == digest
  except OSError:
    return False


def install(source: Path | None = None, *, allowed: Callable[[], bool] = lambda: True):
  def check():
    if not allowed():
      raise InterruptedError("Panorama installation interrupted")

  for name, (url, _, _) in WEIGHTS.items():
    check()
    dest = model_path(name)
    if verified(dest):
      continue
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
      stage = Path(tmp) / name
      with ((source/name).open('rb') if source else urllib.request.urlopen(url, timeout=90)) as src, stage.open('wb') as out:
        while chunk := src.read(256 * 1024):
          check()
          out.write(chunk)
          if out.tell() > WEIGHTS[name][1]:
            raise ValueError(f"Oversize panorama model: {name}")
      if not verified(stage):
        raise ValueError(f"Panorama model failed verification: {name}")
      check()
      stage.replace(dest)


if __name__ == '__main__':
  import argparse
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--source', type=Path)
  install(parser.parse_args().source)
  print("Panorama models verified.")
