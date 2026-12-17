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
fi

# An external USB CAN adapter (红熊 USB / Red Panda) is the only panda on
# macOS/Pad: let pandad accept it when no internal SPI panda exists.
export ZHPILOT_ALLOW_USB_PANDA="${ZHPILOT_ALLOW_USB_PANDA:-1}"

export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1

# Keep outbound telemetry off and the recordings local, same as the C3X env.
export DISABLE_DATA_UPLOADS="${DISABLE_DATA_UPLOADS:-1}"
export LOGGERD_MIN_FREE_PERCENT="${LOGGERD_MIN_FREE_PERCENT:-0}"
if [[ "${DISABLE_DATA_UPLOADS}" == 1 ]]; then
  export BLOCK="${BLOCK:+$BLOCK,}manage_athenad,uploader,cweb_push,feedbackd,statsd"
fi
