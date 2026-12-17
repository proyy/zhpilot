#!/usr/bin/env bash
# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

# zhpilot on Xiaomi Pad 5 (Linux aarch64, no AGNOS): host webcam + USB CAN.
# Refuses to run on comma hardware (that path stays launch_openpilot.sh).
set -euo pipefail
ROOT="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$ROOT"
[[ "$(uname -s)" == Linux && "$(uname -m)" == aarch64 ]] || { echo 'launch_pad5.sh 需要 Linux aarch64 (小米 Pad 5)' >&2; exit 1; }
[[ ! -e /TICI && ! -e /AGNOS ]] || { echo 'Pad 启动器不适用于 comma 硬件' >&2; exit 1; }
ZHPILOT_ENV_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/zhpilot/environment"
if [[ -f "$ZHPILOT_ENV_FILE" ]]; then set -a; source "$ZHPILOT_ENV_FILE"; set +a; fi
export ZHPILOT_ROOT="$ROOT"
source "$ROOT/scripts/zhpilot_platform_env.sh"
# 依赖安装 + 原生编译（首次自动完成；已就绪时是 no-op）
source "$ROOT/scripts/zhpilot_platform_bootstrap.sh"
zhpilot_platform_bootstrap
mkdir -p "/dev/shm/msgq_${OPENPILOT_PREFIX}" 2>/dev/null || true
cd "$ROOT/system/manager"
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  exec "$ROOT/.venv/bin/python" ./manager.py "$@"
fi
exec python3 ./manager.py "$@"
