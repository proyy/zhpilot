#!/usr/bin/env python3
# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.
"""Compile the driving supercombo ONNX to a tinygrad pickle for this host.

macOS = METAL, Xiaomi Pad 5 = CL (set via the platform env). The compiled
pickle is written next to the param/model directory and referenced by the
COMBINED_MODEL_PKL env (see zhpilot_platform_env.sh).
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ONNX = ROOT / "selfdrive" / "modeld" / "models" / "driving_supercombo.onnx"


def output_path() -> Path:
  from openpilot.system.hardware.hw import Paths

  backend = os.environ.get("DEV", "CPU").lower()
  return Path(Paths.model_root()) / f"driving_supercombo_{backend}.pkl"


def main() -> int:
  out = output_path()
  if out.exists() or Path(str(out) + ".chunkmanifest").exists():
    print(f"model already compiled: {out}")
    return 0
  out.parent.mkdir(parents=True, exist_ok=True)
  cmd = [
    sys.executable, "-m", "sunnypilot.modeld_v2.compile_modeld",
    "--model-type", "supercombo", "--model-size", "512x256",
    "--camera-resolutions", "3840x2160", "1920x1080", "1280x720",
    "--supercombo-onnx", str(ONNX), "--output", str(out),
  ]
  subprocess.run(cmd, cwd=ROOT, check=True)
  if not (out.exists() or Path(str(out) + ".chunkmanifest").exists()):
    raise SystemExit(f"model compile produced no artifact: {out}")
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
