#!/usr/bin/env bash
# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

# zhpilot on macOS: host webcam (USB IMX678 by default), external USB CAN adapter.
# The C3X device path is untouched (launch_openpilot.sh -> launch_chffrplus.sh).
set -euo pipefail
ROOT="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$ROOT"
[[ "$(uname -s)" == Darwin ]] || { echo 'launch_macos.sh 只能在 macOS 上运行（C3X 请用 start_zhpilot.sh）' >&2; exit 1; }
ZHPILOT_ENV_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/zhpilot/environment"
if [[ -f "$ZHPILOT_ENV_FILE" ]]; then set -a; source "$ZHPILOT_ENV_FILE"; set +a; fi
export ZHPILOT_ROOT="$ROOT"
source "$ROOT/scripts/zhpilot_platform_env.sh"
# 依赖安装 + 原生编译（首次自动完成；已就绪时是 no-op）
source "$ROOT/scripts/zhpilot_platform_bootstrap.sh"
zhpilot_platform_bootstrap
cd "$ROOT/system/manager"
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  exec "$ROOT/.venv/bin/python" ./manager.py "$@"
fi
exec python3 ./manager.py "$@"
