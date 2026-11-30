#!/usr/bin/env bash
set -euo pipefail

ROOT="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
BOOT=/data/continue.sh
BACKUP=/data/continue.sh.pre-zhpilot-v3.2.4
MARKER="# zhpilot-default-start-v3.2.5-c3x-panda-fix1"

if [ "$ROOT" != /data/zhpilot ]; then
  echo "请先将本包安装到 /data/zhpilot（当前路径：$ROOT）" >&2
  exit 1
fi
if [ ! -x "$ROOT/start_zhpilot.sh" ]; then
  echo "找不到可执行的 $ROOT/start_zhpilot.sh" >&2
  exit 1
fi
for service in selfdrive/pandad/pandad system/camerad/camerad system/loggerd/loggerd sunnypilot/modeld_v2/modeld; do
  if [ ! -f "$ROOT/$service" ] || [ ! -x "$ROOT/$service" ]; then
    echo "C3X install: missing or non-executable $service" >&2
    exit 1
  fi
done
for target in "$ROOT" "$ROOT/panda/board/obj" "$ROOT/.sconsign.dblite"; do
  if [ -e "$target" ] && ! sudo -n -u comma test -w "$target"; then
    echo "C3X install: the runtime user comma cannot write $target; check staging ownership" >&2
    exit 1
  fi
done
if [ -f "$BOOT" ] && grep -Fq "$MARKER" "$BOOT"; then
  echo "V3.2.5 已设为默认开机启动，无需重复安装。"
  exit 0
fi

if [ -e "$BOOT" ] && [ ! -e "$BACKUP" ]; then
  sudo -n cp -a "$BOOT" "$BACKUP"
fi

tmp="$(mktemp /data/.continue.sh.zhpilot.XXXXXX)"
trap 'rm -f "$tmp"' EXIT
cat >"$tmp" <<'BOOT_SCRIPT'
#!/usr/bin/env bash
set -euo pipefail
# zhpilot-default-start-v3.2.5-c3x-panda-fix1
(sh /data/ssh-discovery/start.sh) || true
exec /data/zhpilot/start_zhpilot.sh
BOOT_SCRIPT
chmod 755 "$tmp"
if [ -e "$BOOT" ]; then
  sudo -n chown --reference="$BOOT" "$tmp"
fi
sudo -n mv -f "$tmp" "$BOOT"
trap - EXIT

echo "已将 V3.2.5 设为默认开机启动。"
if [ -e "$BACKUP" ]; then
  echo "原启动入口已备份到 $BACKUP"
fi
