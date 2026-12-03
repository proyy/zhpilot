#!/usr/bin/env bash

export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1

# models get lower priority than ui
# - ui is ~5ms
# - modeld is 20ms
# - DM is 10ms
# in order to run ui at 60fps (16.67ms), we need to allow
# it to preempt the model workloads. we have enough
# headroom for this until ui is moved to the CPU.
export QCOM_PRIORITY=12

# C3X Weston uses a private runtime directory. A zhpilot process started over
# SSH does not inherit Weston's session environment unless we set it explicitly.
if [ -S /var/tmp/weston/wayland-0 ]; then
  export XDG_RUNTIME_DIR="/var/tmp/weston"
  export WAYLAND_DISPLAY="wayland-0"
fi

# zhpilot: GWM Tank 500 设备锁定 AGNOS 12.4，禁止升级设备系统。
# 强制固定为 12.4（忽略外部环境变量），与设备 /VERSION 一致，从而不触发 AGNOS 更新。
export AGNOS_VERSION="12.4"

# GWM on C3X is identified from its vehicle CAN fingerprint. The platform has
# no firmware-query requests, and the generic VIN/ECU probe remuxes Panda CAN2
# through the OBD pins. The 2026-12-02 capture shows that this path can trigger
# interruptRateCan2 before the GWM safety model is selected.
export SKIP_FW_QUERY="1"

# These GWM devices use the road and wide-road cameras.
# camerad reads this flag when constructing the native stream configuration.
export DISABLE_DRIVER=1

# zhpilot: 独立数据/参数隔离，绝不影响原 openpilot/sunnypilot 版本及其参数。
# OPENPILOT_PREFIX 使 params 存到 /data/params/zhpilot/（原版在 /d/），并隔离 msgq IPC、下载缓存、comma_home。
export OPENPILOT_PREFIX="zhpilot"
# 独立行车日志目录：仅设备(/data 存在)且外部未指定 LOG_ROOT 时启用；PC 端走 comma_home 前缀自动隔离。
if [ -d /data ] && [ -z "${LOG_ROOT:-}" ]; then
  export LOG_ROOT="/data/media/0/realdata_zhpilot"
fi

export STAGING_ROOT="/data/safe_staging_zhpilot"
export UPDATER_STAGING_ROOT="$STAGING_ROOT"
export UPDATER_LOCK_FILE="/tmp/safe_staging_zhpilot.lock"
