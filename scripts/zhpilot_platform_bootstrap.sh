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
      ( cd msgq_repo && "$scons" -Q --minimal ) || {
        echo "!! msgq 编译失败" >&2
        return 1
      }
    fi

    # rednose EKF (own SConstruct, Darwin link flags included). Its examples
    # step needs pytest, hence the testing extra above.
    if ! "$py" -c 'import rednose.helpers.ekf_sym_pyx' >/dev/null 2>&1; then
      echo "==> 编译 rednose EKF (ekf_sym_pyx) ..."
      ( cd rednose_repo && "$scons" -Q ) || {
        echo "!! rednose 编译失败" >&2
        return 1
      }
    fi

    # common/params_pyx: the snapshot has no common SConscript; use the
    # minimal standalone SConstruct in scripts/.
    if ! "$py" -c 'import common.params_pyx' >/dev/null 2>&1; then
      echo "==> 编译 common/params_pyx ..."
      "$scons" -f scripts/zhpilot_platform_common_sconstruct.py -Q || {
        echo "!! common/params_pyx 编译失败" >&2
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
  "$py" - <<'PY' || true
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
PY
  return 0
}
