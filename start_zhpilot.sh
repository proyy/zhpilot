#!/usr/bin/env bash
# Build separately from the release tree. Never load an ARM prebuilt on a host.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$root"
action="${1:---start}"
case "$action" in
  --start|--check-update|--rollback|--setup-only|--build-only|--no-launch|--run-only|--smoke|--devices|--ui-smoke|--camera-smoke|--gwm-smoke) ;;
  -h|--help) echo 'start_zhpilot.sh [--check-update|--rollback|--setup-only|--build-only|--run-only|--smoke|--ui-smoke|--camera-smoke|--gwm-smoke|--devices]'; exit 0 ;;
  *) echo "Unknown action: $action" >&2; exit 2 ;;
esac
if [[ -e /AGNOS ]]; then
  target=c3x
elif [[ "$(uname -sm)" == "Darwin arm64" ]]; then
  target=macos
elif [[ "$(uname -sm)" == "Linux aarch64" ]]; then
  target=pad5
else
  echo 'Expected C3X with AGNOS, Apple Silicon macOS or Linux aarch64' >&2; exit 2
fi
if [[ -n "${ZHPILOT_TARGET:-}" && "$target" != "$ZHPILOT_TARGET" ]]; then
  echo "Wrong launcher for $target" >&2; exit 2
fi
export ZHPILOT_TARGET="$target"
# Keep the original entry point stable. Never replace the running source tree.
if [[ -z "${ZHPILOT_INSTALL_ROOT:-}" ]]; then
  export ZHPILOT_INSTALL_ROOT="$root"
  updater="$root/openpilot/system/updated/zhpilot.py"
  if [[ "$action" == --check-update ]]; then
    exec python3 -I "$updater" check
  elif [[ "$action" == --rollback ]]; then
    exec python3 -I "$updater" rollback
  elif [[ -f "$root/build/zhpilot/updates/$target/versions.json" ]]; then
    active="$(python3 -I "$updater" resolve)"
    if [[ "$active" != "$root" ]]; then exec "$active/start_zhpilot.sh" "$@"; fi
  fi
fi
config="${XDG_CONFIG_HOME:-$HOME/.config}/zhpilot-1.0/environment"
if [[ -f "$config" ]]; then set -a; source "$config"; set +a; fi
export PATH="$HOME/.local/bin:$PATH"
expected_commit=""
if [[ -f .zhpilot-target ]]; then
  [[ "$(<.zhpilot-target)" == "$target" ]] || { echo "Mismatched runtime for $target" >&2; exit 1; }
  src="$root"
  venv="$src/.venv"
else
  src="$root/build/zhpilot/$target/src"
  venv="$root/build/zhpilot/$target/.venv"
  if [[ "$action" != --run-only ]]; then
    python3 scripts/zhpilot_stage.py "$target"
  else
    expected_commit="$(git rev-parse HEAD)"
  fi
fi
if [[ -n "${PANDA_FW_PATH:-}" && "$PANDA_FW_PATH" != /* ]]; then export PANDA_FW_PATH="$root/$PANDA_FW_PATH"; fi
cd "$src"
export ZHPILOT_TARGET="$target" UV_PROJECT_ENVIRONMENT="$venv" VIRTUAL_ENV="$venv"
export PATH="$venv/bin:$PATH" PYTHONUNBUFFERED=1
export PYTHONPATH="$src:$src/msgq_repo:$src/opendbc_repo:$src/rednose_repo:$src/teleoprtc_repo:$src/tinygrad_repo"
export OPENPILOT_PREFIX="${OPENPILOT_PREFIX:-zhpilot10}"
[[ "$OPENPILOT_PREFIX" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo 'Invalid OPENPILOT_PREFIX' >&2; exit 2; }
export BLOCK="${BLOCK:+$BLOCK,}manage_athenad,uploader,updated"
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
if [[ "$target" == c3x ]]; then
  [[ "$action" != --camera-smoke && "$action" != --gwm-smoke ]] || { echo 'Host test requires Mac or Pad' >&2; exit 2; }
  unset USE_WEBCAM
  # GWM retrofits have no cabin camera; allow override via the environment config.
  export ZHPILOT_NO_DM="${ZHPILOT_NO_DM:-1}"
  export LOG_ROOT="${LOG_ROOT:-/data/media/0/realdata_zhpilot10}"
  export MODELD_DEVICE=QCOM DEV=QCOM
else
  export USE_WEBCAM=1 ROAD_CAM="${ROAD_CAM:-usb:imx678}" WIDE_CAM="${WIDE_CAM-auto}"
  export BIG="${BIG:-1}" FPS="${FPS:-20}" HCQ_RUNTIME_DEV=CPU:CLANG JIT=2
  if [[ "$target" == macos ]]; then
    # The macOS desktop backend cannot reliably recreate its NSOpenGLContext
    # after closing the temporary window used for automatic sizing.
    export MODELD_DEVICE=METAL SCALE="${SCALE:-0.6}"
  else
    export MODELD_DEVICE="${MODELD_DEVICE:-CL}" SCALE="${SCALE:-1}"
    export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    # SSH sessions do not inherit the tablet's XWayland session.
    if [[ -z "${DISPLAY:-}" ]] && command -v systemctl >/dev/null; then
      while IFS= read -r setting; do
        case "$setting" in DISPLAY=*|XAUTHORITY=*|WAYLAND_DISPLAY=*) export "$setting" ;; esac
      done < <(systemctl --user show-environment 2>/dev/null || true)
    fi
  fi
  export DEV="$MODELD_DEVICE"
fi
if [[ "$action" != --run-only ]]; then
  uv sync --frozen --extra zhpilot --no-install-project
  if [[ "$action" == --setup-only ]]; then exit 0; fi
  if [[ "$action" == --devices ]]; then
    "$venv/bin/python" -c 'from panda import Panda; print("USB Panda", Panda.usb_list())'
    if [[ "$target" != c3x ]]; then "$venv/bin/python" -m openpilot.system.camerad.webcam.devices; fi
    exit 0
  fi
  rm -f .zhpilot-built
  if [[ "$target" != c3x ]]; then
    "$venv/bin/python" -m openpilot.selfdrive.modeld.prepare_models
  fi
  "$venv/bin/scons" --minimal -j"${ZHPILOT_JOBS:-2}" MODELD_DEVICE="$MODELD_DEVICE"
  "$venv/bin/python" -m openpilot.selfdrive.pandad.firmware
  printf '%s\n' "$target/$MODELD_DEVICE" >.zhpilot-built
fi
if [[ ! -f .zhpilot-built || "$(<.zhpilot-built)" != "$target/$MODELD_DEVICE" ]]; then
  echo 'Build for the selected platform and model backend first.' >&2; exit 1
fi
if [[ "$action" == --build-only || "$action" == --no-launch ]]; then exit 0; fi
if [[ "$action" == --run-only ]]; then
  "$venv/bin/python" -c 'import sys; from openpilot.selfdrive.pandad.firmware import verify_firmware; verify_firmware(expected_commit=sys.argv[1])' "$expected_commit"
fi
runtime=("$venv/bin/python" -m)
if [[ "$target" == pad5 && -z "${ZHPILOT_RESTART:-}" && "${ZHPILOT_PERFORMANCE:-1}" == 1 && -x /usr/bin/python3 ]]; then
  runtime=(/usr/bin/python3 -I scripts/zhpilot_pad.py "${runtime[@]}")
fi
if [[ "$action" == --gwm-smoke ]]; then
  unset LOG_ROOT REPLAY SIMULATION FINGERPRINT
  export NOBOARD=1 WIDE_CAM=auto DRIVER_CAM='' ZHPILOT_IMU=0 ZHPILOT_GPS=0
  exec "${runtime[@]}" scripts.zhpilot_gwm_smoke
fi
if [[ "$action" == --smoke || "$action" == --ui-smoke || "$action" == --camera-smoke ]]; then
  export OPENPILOT_PREFIX="${OPENPILOT_PREFIX}_check_$$" NOBOARD=1
  exec "${runtime[@]}" scripts.zhpilot_smoke "$action"
fi
if [[ "$target" == pad5 && -z "${DISPLAY:-}" && "${RAYLIB_BACKEND:-}" != headless ]]; then
  echo 'No X11/XWayland session. For a non-graphical bench set RAYLIB_BACKEND=headless.' >&2; exit 1
fi
if [[ "$target" == pad5 && -z "${ZHPILOT_RESTART:-}" && -x /usr/bin/flock ]]; then
  # A second desktop tap must not start another manager on the same bus.
  exec 9>"$src/.zhpilot-manager.lock"
  /usr/bin/flock -n 9 || { echo 'ZHPilot is already running on this Pad.' >&2; exit 1; }
fi
if [[ "${ZHPILOT_NO_DM:-0}" == 1 || ( "$target" != c3x && -z "${DRIVER_CAM:-}" ) ]]; then
  echo "No cabin camera. openpilot DM alerts are disabled; the vehicle's own driver monitoring applies." >&2
fi
if [[ "$target" != c3x ]]; then
  if [[ -z "${CAMERA_DIAGONAL_FOV:-}" || ( -n "$WIDE_CAM" && -z "${WIDE_CAMERA_DIAGONAL_FOV:-}" ) ]]; then
    echo "Using default camera geometry. Check each lens's diagonal field of view before calibration." >&2
  fi
fi
exec "${runtime[@]}" openpilot.system.manager.manager
