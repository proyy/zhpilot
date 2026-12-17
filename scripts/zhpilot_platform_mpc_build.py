#!/usr/bin/env python3
# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.
"""Build the acados MPC Cython extensions (longitudinal + lateral) on macOS.

The snapshot ships Linux aarch64 .so files. On Darwin we re-generate the
acados code from the checked-in OCP json (long_mpc.py / lat_mpc.py) and build
the generated C solver + Cython wrapper with the acados wheel's native dylibs.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "selfdrive" / "controls" / "lib"

MODELS = (
  ("longitudinal_mpc_lib", "long_mpc.py", "long"),
  ("lateral_mpc_lib", "lat_mpc.py", "lat"),
)


def setup_acados_env() -> None:
  # long_mpc.py / lat_mpc.py import cereal & openpilot when run as a script.
  old = os.environ.get("PYTHONPATH", "")
  os.environ["PYTHONPATH"] = str(ROOT) + (os.pathsep + old if old else "")

  import acados

  pkg = Path(acados.__file__).resolve().parent
  os.environ.setdefault("ACADOS_SOURCE_DIR", str(pkg / "install"))
  os.environ.setdefault("ACADOS_PYTHON_INTERFACE_PATH", str(pkg / "acados_template"))
  os.environ.setdefault("TERA_PATH", str(pkg / "install" / "bin" / "t_renderer"))

  # The generated Makefile expects <install>/interfaces/acados_template/acados_template.
  # The uv wheel only ships acados/acados_template, so add the expected symlink.
  interface_dir = pkg / "install" / "interfaces" / "acados_template"
  link = interface_dir / "acados_template"
  if not link.exists():
    interface_dir.mkdir(parents=True, exist_ok=True)
    link.symlink_to(pkg / "acados_template", target_is_directory=True)


def build_model(lib_dirname: str, script: str, suffix: str) -> None:
  model_dir = LIB / lib_dirname
  gen = model_dir / "c_generated_code"
  acados_libdir = Path(os.environ["ACADOS_SOURCE_DIR"]) / "lib"
  solver = f"libacados_ocp_solver_{suffix}.dylib"

  subprocess.run([sys.executable, script], cwd=model_dir, check=True)
  # cython -> C, then compile the generated C to an object file
  subprocess.run(["make", "ocp_cython_o"], cwd=gen, check=True)

  # The generated macOS link line is wrong for Python extensions
  # (-shared, -Wl,-rpath=..., and a .dylib output name), so link ourselves:
  # a bundle with dynamic lookup + @loader_path install name.
  subprocess.run([
    "cc", "-bundle", "-undefined", "dynamic_lookup",
    "-o", "acados_ocp_solver_pyx.so",
    f"-Wl,-rpath,{acados_libdir}",
    "acados_ocp_solver_pyx.o",
    str(gen / solver),
    f"-L{acados_libdir}", "-lacados", "-lhpipm", "-lblasfeo", "-lm",
  ], cwd=gen, check=True)
  subprocess.run([
    "install_name_tool", "-change", solver,
    f"@loader_path/{solver}", str(gen / "acados_ocp_solver_pyx.so"),
  ], check=True)


def main() -> int:
  setup_acados_env()
  for name, script, suffix in MODELS:
    build_model(name, script, suffix)
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
