#!/usr/bin/env bash
# zhpilot 一键启动/编译脚本（GWM 坦克 500、哈弗猛龙）
#  - 独立数据/参数隔离（OPENPILOT_PREFIX=zhpilot + 独立 LOG_ROOT），不影响原 openpilot/sunnypilot 及其参数
#  - 按随包 uv.lock 安装 Python 依赖
#  - 按当前源码增量编译 H7
#  - 启动前清理其他 openpilot/sunnypilot 进程（释放 panda/摄像头），再启动 manager
# 用法:  ./start_zhpilot.sh [--setup-only] [--rebuild] [--no-launch] [--no-clean]
#   --no-clean  跳过启动前清理其他 op 进程
set -euo pipefail

ROOT="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$ROOT"

# manager.py ignores any daemon listed in $BLOCK (and pandad when $NOBOARD is set).
# A leftover BLOCK=pandad from a debug session silently disables panda detection,
# so clear them here to guarantee pandad (and thus the panda) always starts.
unset BLOCK NOBOARD

SETUP_ONLY=0; REBUILD=0; NO_LAUNCH=0; NO_CLEAN=0
for arg in "$@"; do
  case "$arg" in
    --setup-only) SETUP_ONLY=1 ;;
    --rebuild)    REBUILD=1 ;;
    --no-launch)  NO_LAUNCH=1 ;;
    --no-clean)   NO_CLEAN=1 ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

echo "==> zhpilot root: $ROOT"
if [ ! -f "$ROOT/SConstruct" ] && { [ "$REBUILD" -eq 1 ] || [ ! -f "$ROOT/prebuilt" ]; }; then
  echo "此包使用预编译模块。源码重编需要根目录 SConstruct。" >&2
  exit 1
fi

# 清理其他 openpilot/sunnypilot 实例的进程，释放 panda/摄像头等硬件（排除本 zhpilot 目录）。
# 按 cmdline 匹配进程名（setproctitle 后 cmdline 含该名；兼容 Python/native），先 TERM 再 KILL 残留。
cleanup_other_op() {
  local sig="$1"
  local names="manager.py modeld modeld_tinygrad modeld_snpe controlsd pandad camerad locationd paramsd ubloxd sensord loggerd encoderd stream_encoderd updated uploader statsd athenad sunnylinkd dmonitoringmodeld dmonitoringd soundd tombstoned deleter"
  local pid args n hit owner
  while read -r pid args; do
    case "$args" in *"$ROOT"*) continue ;; esac   # 跳过本 zhpilot 自身
    hit=0
    for n in $names; do
      case "$args" in
        "$n"|"$n "*|*" $n"|*" $n "*|*"/$n"|*"/$n "*) hit=1; break ;;
      esac
    done
    # ui 进程按路径匹配（避免裸 "ui" 误杀无关进程）
    case "$args" in *selfdrive/ui*|*selfdrive.ui.ui*) hit=1 ;; esac
    [ "$hit" -eq 1 ] || continue
    # Confirm checkout ownership even for child processes renamed by setproctitle.
    owner="$(readlink -f "/proc/$pid/cwd" 2>/dev/null)" || continue
    while [[ "$owner" == /data/* ]]; do
      if [ -f "$owner/launch_openpilot.sh" ] && [ -f "$owner/system/manager/manager.py" ]; then
        [ "$owner" = "$ROOT" ] || kill "$sig" "$pid" 2>/dev/null || true
        break
      fi
      owner="${owner%/*}"
    done
  done < <(ps -eo pid=,args=)
}

# 1) uv / venv 环境与依赖
if ! command -v uv >/dev/null 2>&1; then
  echo "!! 未找到 uv，请先安装: curl -LsSf https://astral.sh/uv/install.sh | sh"
  exit 1
fi
if [ -n "${ZHPILOT_UV_MIRROR:-}" ] && [ "$ZHPILOT_UV_MIRROR" != "off" ]; then
  export UV_DEFAULT_INDEX="$ZHPILOT_UV_MIRROR"
fi
export UV_PROJECT_ENVIRONMENT="$ROOT/.venv"
uv sync --frozen
# shellcheck disable=SC1091
source "$ROOT/.venv/bin/activate"
echo "==> venv python: $(command -v python)  ($(python --version 2>&1))"

# 2) 隔离 + AGNOS 锁定（OPENPILOT_PREFIX / LOG_ROOT / AGNOS_VERSION）
# shellcheck disable=SC1091
source "$ROOT/launch_env.sh"
echo "==> OPENPILOT_PREFIX=$OPENPILOT_PREFIX  AGNOS_VERSION=$AGNOS_VERSION  LOG_ROOT=${LOG_ROOT:-<default>}"
if [ -n "${LOG_ROOT:-}" ]; then
  mkdir -p "$LOG_ROOT" 2>/dev/null || echo "!! 无法创建 LOG_ROOT=$LOG_ROOT（权限/路径），请检查"
fi

if [ "$SETUP_ONLY" -eq 1 ]; then
  echo "==> --setup-only：环境与依赖就绪，未启动。"
  exit 0
fi

# 正常启动由 launch_chffrplus.sh 构建 H7。只编译模式在这里执行同一份 SConstruct。
if [ "$REBUILD" -eq 1 ]; then export ZHPILOT_REBUILD=1; fi
if [ "$NO_LAUNCH" -eq 1 ]; then
  if [ -f "$ROOT/SConstruct" ]; then scons; fi
  echo "==> --no-launch：编译/环境就绪，未启动。"
  exit 0
fi

# 4) 启动前清理其他 openpilot/sunnypilot 进程（释放 panda/摄像头），再走标准 launch_chffrplus.sh。
if [ "$NO_CLEAN" -eq 0 ]; then
  echo "==> 清理其他 openpilot/sunnypilot 进程 ..."
  cleanup_other_op -TERM
  sleep 2
  cleanup_other_op -KILL
else
  echo "==> --no-clean：跳过清理其他 op 进程"
fi

# C3X UI uses Weston on AGNOS 12. The raylib_weston wheel auto-configures the
# Wayland env on import, but it needs the compositor socket to exist. Start Weston
# and wait for the socket before launch so the UI does not hang on a missing display.
if [[ "${AGNOS_VERSION:-}" == 12.* ]]; then
  export XDG_RUNTIME_DIR="/var/tmp/weston"
  export WAYLAND_DISPLAY="wayland-0"

  if ! systemctl is-active --quiet weston.service; then
    echo "==> 启动 Weston ..."
    sudo -n systemctl reset-failed weston.service 2>/dev/null || true
    sudo -n systemctl start weston.service
  fi

  for _ in $(seq 1 50); do
    [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ] && break
    sleep 0.1
  done
  if ! systemctl is-active --quiet weston.service || [ ! -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]; then
    echo "!! Weston 启动失败，无法继续启动 UI" >&2
    exit 1
  fi

  # weston-ready fixes socket ownership, GPU permissions, and backlight.
  sudo -n systemctl restart weston-ready.service
  python - "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" <<'PY'
import socket
import sys

client = socket.socket(socket.AF_UNIX)
client.connect(sys.argv[1])
client.close()
PY
fi

#    venv 已激活、launch_env 隔离已生效；PC 无 /AGNOS 时自动跳过 agnos_init。
echo "==> 启动 zhpilot（launch_chffrplus.sh）..."
cd "$ROOT"
exec ./launch_openpilot.sh
