#!/usr/bin/env bash
# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

# zhpilot macOS / Xiaomi Pad 5 bootstrap — called by launch_macos.sh / launch_pad5.sh.
#
# Automates what start_zhpilot.sh does on C3X:
#   1. install uv if missing, then `uv sync --frozen --extra dev`
#      (dev extra provides opencv-python-headless for tools/webcam/camera.py)
#   2. build the native pieces this snapshot can build from source on this host:
#        msgq_repo (ipc_pyx, visionipc_pyx) — own Darwin-aware SConstruct
#        root SConstruct (panda H7 firmware embedding the GWM safety model)
#   3. report any native Python module that is still not usable on this host
#
# Set ZHPILOT_PLATFORM_SKIP_DEPS=1 / ZHPILOT_PLATFORM_SKIP_BUILD=1 to skip a step.
# The C3X path never sources this (launch_env.sh / start_zhpilot.sh unchanged).

zhpilot_platform_bootstrap() {
  if [ -z "${ZHPILOT_ROOT:-}" ]; then
    echo "zhpilot_platform_bootstrap: ZHPILOT_ROOT is not set" >&2
    return 1
  fi
  cd "$ZHPILOT_ROOT" || return 1

  # Update source default: the updater reads the "origin" remote. A checkout
  # cloned from sunnypilot upstream would otherwise check/update there.
  if command -v git >/dev/null 2>&1 && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    if git remote get-url origin 2>/dev/null | grep -q 'sunnypilot'; then
      git remote set-url origin https://github.com/proyy/zhpilot.git
    fi
  fi

  if [ "${ZHPILOT_PLATFORM_SKIP_DEPS:-0}" != "1" ]; then
    if ! command -v uv >/dev/null 2>&1; then
      echo "==> uv 未找到，自动安装（astral.sh/uv）..."
      if command -v curl >/dev/null 2>&1; then
        curl -LsSf https://astral.sh/uv/install.sh | sh || { echo "!! uv 安装失败" >&2; return 1; }
      else
        echo "!! 需要 curl 安装 uv（请先安装 uv 再启动）" >&2
        return 1
      fi
      export PATH="$HOME/.local/bin:$PATH"
    fi
    command -v uv >/dev/null 2>&1 || { echo "!! uv 不可用" >&2; return 1; }

    echo "==> 同步 Python 依赖: uv sync --frozen --extra dev --extra testing ..."
    if ! uv sync --frozen --extra dev --extra testing; then
      echo "!! uv sync 失败（检查网络 / uv.lock / pyproject.toml）" >&2
      return 1
    fi
  fi

  export PATH="$ZHPILOT_ROOT/.venv/bin:$PATH"
  export PYTHONPATH="$ZHPILOT_ROOT${PYTHONPATH:+:$PYTHONPATH}"
  local py="$ZHPILOT_ROOT/.venv/bin/python"

  # Pad 5 (Linux aarch64, not comma hardware): uv sync installs the upstream
  # raylib wheel (X11/comma only). Install the bundled Weston/Wayland wheel so
  # the big UI can open its window on the Pad's Weston session (like zpilot's
  # Wayland display path).
  if [[ "$(uname -s)" == "Linux" && "$(uname -m)" == "aarch64" && ! -e /TICI ]]; then
    if ! "$py" -c 'import raylib._backend as b; assert "weston" in b.BACKENDS' >/dev/null 2>&1; then
      echo "==> 安装 Pad5 weston raylib wheel ..."
      local wheel="$ZHPILOT_ROOT/third_party/raylib_weston/raylib-6.0.0.0+zhpilot.1-py3-none-linux_aarch64.whl"
      uv pip install --python "$py" --no-deps "$wheel" || {
        echo "!! Pad5 weston raylib wheel 安装失败" >&2
        return 1
      }
    fi
  fi
  local scons="$ZHPILOT_ROOT/.venv/bin/scons"
  if [ ! -x "$py" ]; then
    echo "!! .venv 不存在（ZHPILOT_PLATFORM_SKIP_DEPS=1 但依赖没装过？）" >&2
    return 1
  fi

  if [ "${ZHPILOT_PLATFORM_SKIP_BUILD:-0}" != "1" ]; then
    # Cython 3 + Python 3.12: `cythonize` starts before setuptools registers
    # the distutils shim, so give the scons subprocesses a sitecustomize that
    # imports setuptools at interpreter start.
    local site_dir
    site_dir="$(mktemp -d "${TMPDIR:-/tmp}/zhpilot-sitecustomize.XXXXXX")" || site_dir=""
    if [ -n "$site_dir" ]; then
      printf 'import setuptools\n' > "$site_dir/sitecustomize.py"
      export PYTHONPATH="$site_dir:$PYTHONPATH"
    fi

    # msgq: own SConstruct. Needs rebuilding on macOS (shipped .so is Linux
    # aarch64) and whenever the Python import is not usable.
    if ! "$py" -c 'import msgq.ipc_pyx, msgq.visionipc.visionipc_pyx' >/dev/null 2>&1; then
      echo "==> 编译 msgq (ipc_pyx / visionipc_pyx) ..."
      # 先删掉旧的 .so：SCons 只看源文件签名，不会发现目标被 git checkout 换回
      # 了 Linux 版（会误报 "'.' is up to date" 而不再重编）。
      rm -f msgq_repo/msgq/ipc_pyx.so msgq_repo/msgq/visionipc/visionipc_pyx.so
      ( cd msgq_repo && "$scons" -Q --minimal ) || {
        echo "!! msgq 编译失败" >&2
        return 1
      }
    fi

    # rednose EKF (own SConstruct, Darwin link flags included). Its examples
    # step needs pytest, hence the testing extra above.
    if ! "$py" -c 'import rednose.helpers.ekf_sym_pyx' >/dev/null 2>&1; then
      echo "==> 编译 rednose EKF (ekf_sym_pyx) ..."
      rm -f rednose_repo/rednose/helpers/ekf_sym_pyx.so
      ( cd rednose_repo && "$scons" -Q ) || {
        echo "!! rednose 编译失败" >&2
        return 1
      }
    fi

    # common/params_pyx: the snapshot has no common SConscript; use the
    # minimal standalone SConstruct in scripts/.
    if ! "$py" -c 'import common.params_pyx' >/dev/null 2>&1; then
      echo "==> 编译 common/params_pyx ..."
      rm -f common/params_pyx.so
      "$scons" -f scripts/zhpilot_platform_common_sconstruct.py -Q || {
        echo "!! common/params_pyx 编译失败" >&2
        return 1
      }
    fi

    # Driving model: compile the supercombo ONNX for this host's tinygrad
    # backend (macOS METAL, Pad5 CL) so COMBINED_MODEL_PKL is loadable.
    if [ "${ZHPILOT_PLATFORM_SKIP_MODEL:-0}" != "1" ] && [ "$(uname -s)" != "Linux" -o "$(uname -m)" != "aarch64" -o ! -e /TICI ]; then
      echo "==> 编译 driving 模型 (tinygrad ${DEV:-CPU}) ..."
      "$py" scripts/zhpilot_platform_model_build.py || {
        echo "!! driving 模型编译失败" >&2
        return 1
      }
    fi

    # acados MPC Cython extensions (longitudinal / lateral): the snapshot's
    # .so files are Linux aarch64. On Darwin re-generate + build with acados.
    if [ "$(uname -s)" = "Darwin" ] && ! "$py" -c 'from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.c_generated_code.acados_ocp_solver_pyx import AcadosOcpSolverCython' >/dev/null 2>&1; then
      echo "==> 编译 acados MPC (longitudinal/lateral) ..."
      "$py" scripts/zhpilot_platform_mpc_build.py || {
        echo "!! acados MPC 编译失败" >&2
        return 1
      }
    fi

    # loggerd / encoderd / bootlog: Darwin binaries (the snapshot ships Linux
    # aarch64 only). Custom minimal SConstruct in scripts/ (no upstream
    # system/loggerd/SConscript in this snapshot).
    if [ "$(uname -s)" = "Darwin" ]; then
      echo "==> 编译 loggerd / encoderd / bootlog ..."
      if file system/loggerd/loggerd 2>/dev/null | grep -q ELF; then
        rm -f system/loggerd/loggerd system/loggerd/encoderd system/loggerd/bootlog
      fi
      "$scons" -f scripts/zhpilot_platform_loggerd_sconstruct.py -Q || {
        echo "!! loggerd 编译失败" >&2
        return 1
      }
    fi

    # pandad: the shipped C++ pandad is Linux aarch64 (and SPI-only). Build a
    # Darwin USB-capable one (panda_comms USB handle + spi_darwin stub).
    if [ "$(uname -s)" = "Darwin" ]; then
      echo "==> 编译 pandad (Darwin / USB panda) ..."
      if [ ! -x selfdrive/pandad/pandad ] || file selfdrive/pandad/pandad 2>/dev/null | grep -q ELF; then
        rm -f selfdrive/pandad/pandad
      fi
      "$scons" -f scripts/zhpilot_platform_pandad_sconstruct.py -Q || {
        echo "!! pandad 编译失败" >&2
        return 1
      }
    fi

    # root SConstruct: panda H7 firmware embedding the GWM safety code.
    if [ -f "$ZHPILOT_ROOT/SConstruct" ]; then
      echo "==> 编译 panda 固件（根 SConstruct）..."
      "$scons" -Q || echo "!! panda 固件编译失败（继续；外置 USB panda 可能仍用现有固件）" >&2
    fi

    if [ -n "$site_dir" ]; then
      rm -rf "$site_dir"
    fi
  fi

  # Report native Python modules that are still not importable on this host.
  # These are required by manager/cereal; fail loudly here so the user gets
  # this message instead of an import traceback from manager.py.
  if ! "$py" - <<'PY'
import importlib
mods = ('msgq.ipc_pyx', 'msgq.visionipc.visionipc_pyx', 'common.params_pyx',
        'rednose.helpers.ekf_sym_pyx')
missing = []
for m in mods:
  try:
    importlib.import_module(m)
  except Exception:
    missing.append(m)
if missing:
  print('!! 本机原生模块仍不可用: ' + ', '.join(missing))
  print('   （此 zhpilot 快照只带 Linux aarch64 预编译产物；macOS 需要完整原生构建）')
  raise SystemExit(1)
PY
  then
    return 1
  fi
  return 0
}
