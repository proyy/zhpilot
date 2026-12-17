#!/usr/bin/env bash
# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

# Shared platform-adaptive environment for NON-C3X zhpilot hosts.
# Sourced only by launch_macos.sh / launch_pad5.sh. The C3X path keeps using
# launch_env.sh unchanged.

if [[ -z "${ZHPILOT_ROOT:-}" ]]; then
  echo "scripts/zhpilot_platform_env.sh: ZHPILOT_ROOT is not set" >&2
  return 1 2>/dev/null || exit 1
fi

export OPENPILOT_PREFIX="${OPENPILOT_PREFIX:-zhpilot}"
export PYTHONPATH="${ZHPILOT_ROOT}${PYTHONPATH:+:$PYTHONPATH}"
export PATH="${ZHPILOT_ROOT}/.venv/bin:$PATH"
export PYTHONUNBUFFERED=1

# Host webcam instead of the C3X native camera stack; no driver camera / IMU /
# GPS assumptions on a Pad or Mac. All can still be overridden per host via
# ~/.config/zhpilot/environment.
export USE_WEBCAM="${USE_WEBCAM:-1}"
# Same default as zpilot on the host platforms: the big (2160x1080) UI instead
# of the 536x240 mici layout, since PC/deviceType is not tici/tizi.
export BIG="${BIG:-1}"
export USE_IMU="${USE_IMU:-0}"
export USE_GPS="${USE_GPS:-0}"
export USE_LOCATION="${USE_LOCATION:-0}"
export USE_DM="${USE_DM:-0}"
export DISABLE_DRIVER="${DISABLE_DRIVER:-1}"
# GWM is fingerprinted from CAN only; never run the generic VIN/FW query that
# would remux Panda CAN2 on a GWM harness.
export SKIP_FW_QUERY="${SKIP_FW_QUERY:-1}"
export ROAD_CAM="${ROAD_CAM:-usb:imx678}"

# Adaptive IMX678 capture mode: macOS 4K / Pad 1080p (same as zpilot).
if [[ "$(printf '%s' "${ROAD_CAM}" | tr '[:upper:]' '[:lower:]')" == "usb:imx678" ]]; then
  case "$(uname -s)" in
    Darwin)
      export CAMERA_WIDTH="${CAMERA_WIDTH:-3840}"
      export CAMERA_HEIGHT="${CAMERA_HEIGHT:-2160}"
      export CAMERA_FPS="${CAMERA_FPS:-20}"
      ;;
    *)
      export CAMERA_WIDTH="${CAMERA_WIDTH:-1920}"
      export CAMERA_HEIGHT="${CAMERA_HEIGHT:-1080}"
      export CAMERA_FPS="${CAMERA_FPS:-20}"
      ;;
  esac
  export CAMERA_FOURCC="${CAMERA_FOURCC:-MJPG}"
  export ROAD_CAMERA_SENSOR="${ROAD_CAMERA_SENSOR:-imx678}"
fi

# An external USB CAN adapter (红熊 USB / Red Panda) is the only panda on
# macOS/Pad: let pandad accept it when no internal SPI panda exists.
export ZHPILOT_ALLOW_USB_PANDA="${ZHPILOT_ALLOW_USB_PANDA:-1}"

# macOS: cv2/AVFoundation initialise CoreFoundation before the manager forks
# its workers; allow the fork or ObjC aborts ("cannot use this CoreFoundation
# functionality safely"). Common Python-on-macOS workaround.
if [[ "$(uname -s)" == "Darwin" ]]; then
  export OBJC_DISABLE_INITIALIZE_FORK_SAFETY="${OBJC_DISABLE_INITIALIZE_FORK_SAFETY:-YES}"
  # zpilot's macOS model backend settings (tinygrad Metal device).
  export MODELD_TINYGRAD_BACKEND="${MODELD_TINYGRAD_BACKEND:-metal}"
  export DEV="${DEV:-METAL}" IMAGE="${IMAGE:-0}"
  export RAYLIB_BACKEND="${RAYLIB_BACKEND:-desktop}"
  # The mac IMX678 image is already upright (no 180-degree rotation).
  export CAMERA_FLIP="${CAMERA_FLIP:-none}"
fi

export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1

# Keep outbound telemetry off and the recordings local, same as the C3X env.
export DISABLE_DATA_UPLOADS="${DISABLE_DATA_UPLOADS:-1}"
export LOGGERD_MIN_FREE_PERCENT="${LOGGERD_MIN_FREE_PERCENT:-0}"
if [[ "${DISABLE_DATA_UPLOADS}" == 1 ]]; then
  export BLOCK="${BLOCK:+$BLOCK,}manage_athenad,uploader,cweb_push,feedbackd,statsd"
fi

# Xiaomi Pad 5 (Linux aarch64, no AGNOS): zpilot's CL model backend profile.
if [[ "$(uname -s)" == "Linux" && "$(uname -m)" == "aarch64" && ! -e /TICI ]]; then
  export MODELD_TINYGRAD_BACKEND="${MODELD_TINYGRAD_BACKEND:-cl}" DEV="${DEV:-CL}" CL_SYNC_COPYIN="${CL_SYNC_COPYIN:-0}"
  export CL_IMAGE="${CL_IMAGE:-1}" IMAGE="${IMAGE:-$CL_IMAGE}" FLOAT16="${FLOAT16:-1}" BEAM="${BEAM:-0}"
  export JIT="${JIT:-2}" JIT_BATCH_SIZE="${JIT_BATCH_SIZE:-0}" OPENPILOT_HACKS="${OPENPILOT_HACKS:-1}" MAX_KERNEL_BUFFERS="${MAX_KERNEL_BUFFERS:-8}"
  export ROAD_CAMERA_SENSOR="${ROAD_CAMERA_SENSOR:-imx678}"
  # The bundled zhpilot raylib wheel adds the Weston backend: without the
  # explicit value the backend auto-detect falls back to desktop (X11), which
  # the Pad has no display for (zpilot sets its desktop/wayland build).
  export RAYLIB_BACKEND="${RAYLIB_BACKEND:-weston}"
fi

# zhpilot local driving model compiled for this host (see zhpilot_platform_model_build.py).
if [[ -z "${COMBINED_MODEL_PKL:-}" ]]; then
  _zhpilot_model_backend="$(printf '%s' "${DEV:-CPU}" | tr '[:upper:]' '[:lower:]')"
  export COMBINED_MODEL_PKL="${HOME}/.comma${OPENPILOT_PREFIX:-}/media/0/models/driving_supercombo_${_zhpilot_model_backend}.pkl"
  unset _zhpilot_model_backend
fi
