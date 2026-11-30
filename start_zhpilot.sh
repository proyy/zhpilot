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

# C3X runs from a read-only AGNOS rootfs. Keep uv's interpreter, cache, and
# temporary build files on the writable data partition.
if [ -f /AGNOS ]; then
  export UV_PYTHON="${UV_PYTHON:-/usr/bin/python3.12}"
  export UV_CACHE_DIR="${UV_CACHE_DIR:-/data/.cache/uv}"
  export TMPDIR="${TMPDIR:-/data/.tmp/zhpilot}"
  mkdir -p "$UV_CACHE_DIR" "$TMPDIR"
fi
C3X_DEVICE=0
if [ -r /sys/firmware/devicetree/base/model ] && [ "$(tr -d '\0' </sys/firmware/devicetree/base/model)" = "comma tizi" ]; then
  C3X_DEVICE=1
fi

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
if [[ "$C3X_DEVICE" == 1 && "$ROOT" == /data/zhpilot && -f /AGNOS ]]; then
  pyray="$ROOT/.venv/lib/python3.12/site-packages/pyray"
  if [[ -d "$pyray" && ! -w "$pyray" && "$(realpath -e -- "$pyray")" == "$pyray" ]]; then
    sudo -n chown --no-dereference comma:comma "$pyray"
  fi
fi
uv sync --frozen
# shellcheck disable=SC1091
source "$ROOT/.venv/bin/activate"
echo "==> venv python: $(command -v python)  ($(python --version 2>&1))"

# 2) 隔离 + AGNOS 锁定（OPENPILOT_PREFIX / LOG_ROOT / AGNOS_VERSION）
# shellcheck disable=SC1091
source "$ROOT/launch_env.sh"
echo "==> OPENPILOT_PREFIX=$OPENPILOT_PREFIX  AGNOS_VERSION=$AGNOS_VERSION  LOG_ROOT=${LOG_ROOT:-<default>}"

# AGNOS 12's C3X Weston display crashes with the bundled Raylib 6 backend.
# Reuse the device's tested Raylib 5.5.0.2 build for this device generation.
if [[ "$C3X_DEVICE" == 1 && "${AGNOS_VERSION:-}" == 12.* ]]; then
  SITE_PACKAGES="$("$ROOT/.venv/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
  SYSTEM_SITE_PACKAGES="/usr/local/venv/lib/python3.12/site-packages"
  RAYLIB_COMPAT="$ROOT/.c3x-compat/raylib-5.5.0.2"

  if { [ ! -d "$RAYLIB_COMPAT/raylib" ] || [ ! -f "$RAYLIB_COMPAT/raylib-5.5.0.2.dist-info/METADATA" ]; } && \
     [ -d "$SYSTEM_SITE_PACKAGES/raylib" ] && [ -f "$SYSTEM_SITE_PACKAGES/raylib-5.5.0.2.dist-info/METADATA" ]; then
    echo "==> 缓存 C3X 系统 Raylib 5.5.0.2 ..."
    mkdir -p "$RAYLIB_COMPAT"
    rm -rf -- "$RAYLIB_COMPAT/raylib" "$RAYLIB_COMPAT/raylib-5.5.0.2.dist-info"
    cp -a "$SYSTEM_SITE_PACKAGES/raylib" "$RAYLIB_COMPAT/"
    cp -a "$SYSTEM_SITE_PACKAGES/raylib-5.5.0.2.dist-info" "$RAYLIB_COMPAT/"
  fi

  if [ ! -d "$RAYLIB_COMPAT/raylib" ] || [ ! -f "$RAYLIB_COMPAT/raylib-5.5.0.2.dist-info/METADATA" ]; then
    echo "!! 找不到 C3X 系统 Raylib 5.5.0.2，停止启动以避免 UI 崩溃循环" >&2
    exit 1
  fi

  if [ ! -d "$SITE_PACKAGES/raylib" ] || [ ! -d "$SITE_PACKAGES/raylib-5.5.0.2.dist-info" ] || \
     [ -e "$SITE_PACKAGES/raylib/_raylib_cffi_weston.abi3.so" ]; then
    echo "==> 将项目 venv 的 Raylib 切换为 C3X 兼容版本 ..."
    # uv may recreate Raylib files as root on device startup; normalize both
    # package trees before replacing the venv copy so the comma user can remove it.
    sudo -n chown -R comma:comma "$SITE_PACKAGES/raylib" "$SITE_PACKAGES"/raylib-*.dist-info 2>/dev/null || true
    sudo -n chown -R comma:comma "$RAYLIB_COMPAT/raylib" "$RAYLIB_COMPAT/raylib-5.5.0.2.dist-info"
    rm -rf -- "$SITE_PACKAGES/raylib" "$SITE_PACKAGES"/raylib-6*.dist-info "$SITE_PACKAGES/raylib-5.5.0.2.dist-info"
    cp -a "$RAYLIB_COMPAT/raylib" "$SITE_PACKAGES/"
    cp -a "$RAYLIB_COMPAT/raylib-5.5.0.2.dist-info" "$SITE_PACKAGES/"
  fi

  if ! "$ROOT/.venv/bin/python" -c 'import importlib.metadata as m; assert m.version("raylib") == "5.5.0.2"'; then
    echo "!! C3X Raylib 5.5.0.2 未能加载，停止启动 UI" >&2
    exit 1
  fi
fi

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

# On AGNOS 12, start Weston before the manager so the UI inherits its socket.
if [[ "$C3X_DEVICE" == 1 && "${AGNOS_VERSION:-}" == 12.* ]]; then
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
    echo "!! Weston 启动失败，无法启动 C3X UI" >&2
    exit 1
  fi
  sudo -n systemctl restart weston-ready.service
  python - "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" <<'PYTHON'
import socket
import sys

with socket.socket(socket.AF_UNIX) as client:
  client.connect(sys.argv[1])
PYTHON
fi

#    venv 已激活、launch_env 隔离已生效；PC 无 /AGNOS 时自动跳过 agnos_init。
echo "==> 启动 zhpilot（launch_chffrplus.sh）..."
cd "$ROOT"
exec ./launch_openpilot.sh
