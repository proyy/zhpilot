"""Fetch the exact ONNX sources used by openpilot 1.0, never a device-specific pickle."""
import argparse
import hashlib
import os
from pathlib import Path
import pickletools
import shutil
import tempfile
import urllib.request

# Git LFS pointers at git_src_commit 8773a6b3f7a92479638e2e97829a10d067f61e27
SOURCES = {
  'driving_supercombo.onnx': (69699272, '962396e7909556af6a9c7bfb7ad6db01a8d2c8da0760379eb71efda004cb3548'),
  'dmonitoring_model.onnx': (7844470, '107163fb8f7846310db4e4b1a2354dd9cd19ef707647463225c8049c3b5c2af0'),
}
DEFAULT_DIR = Path(__file__).resolve().parent / 'models'


def prepare_models(dest: Path, source: Path | None = None, *, offline: bool = False) -> None:
  dest.mkdir(parents=True, exist_ok=True)
  for name, (size, oid) in SOURCES.items():
    path = dest / name

    def verified(candidate: Path, size=size, oid=oid) -> bool:
      if not candidate.is_file() or candidate.stat().st_size != size:
        return False
      with candidate.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest() == oid

    if verified(path):
      continue
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
      staged = Path(tmp) / name
      if source is not None:
        shutil.copyfile(source / name, staged)
      elif offline:
        raise FileNotFoundError(f'Missing or incompatible {path}. Set MODELD_ONNX_DIR to the verified 1.0 sources.')
      else:
        url = f'https://huggingface.co/buckets/commaai/openpilot-lfs/resolve/sha256/{oid}'
        print(f'Downloading {name} ({size} bytes)', flush=True)
        with urllib.request.urlopen(url, timeout=90) as response, staged.open('wb') as f:
          shutil.copyfileobj(response, f)
      if not verified(staged):
        raise ValueError(f'Wrong size or SHA-256 for {name}')
      staged.replace(path)


def check_prebuilt(models: Path, device: str, camera_sizes: list[tuple[int, int]]) -> None:
  """Check the compiler target without unpickling executables during a build."""
  target = device.partition(':')[0]
  kinds = ('driving', 'dm', 'driving_single') if target == 'CL' else ('driving', 'dm')
  names = ['driving', 'dmonitoring_model'] + [f'{kind}_warp_{w}x{h}' for w, h in camera_sizes for kind in kinds]
  for name in names:
    path = models / f'{name}_tinygrad.pkl'
    with path.open('rb') as f:
      if '_warp_' not in name:
        # tinygrad out-of-band format stores byte count before the pickle, weights after it.
        nbytes = int.from_bytes(f.read(8), 'little')
        if not 0 < nbytes < path.stat().st_size - 8:
          raise ValueError(f'Invalid model header in {path}')
      devices = {val for _, val, _ in pickletools.genops(f) if isinstance(val, str) and val in ('CPU', 'METAL', 'QCOM', 'CL')}
    # GPU compilation can also generate CPU helper kernels.
    if (devices - {'CPU'} or devices) != {target}:
      raise ValueError(f'Model {path} was compiled for {devices}, expected {target}. Rebuild models for this platform.')


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--source', type=Path, default=os.getenv('MODELD_ONNX_DIR') or None)
  parser.add_argument('--offline', action='store_true')
  args = parser.parse_args()
  prepare_models(DEFAULT_DIR, args.source, offline=args.offline)
