#!/usr/bin/env bash
set -euo pipefail

BOOT=/data/continue.sh
BACKUP=/data/continue.sh.pre-zhpilot-v3.2.4
MARKER="# zhpilot-default-start-v3.2.5-c3x-panda-fix1"

if [ ! -f "$BOOT" ] || ! grep -Fq "$MARKER" "$BOOT"; then
  echo "$BOOT 当前不是 V3.2.5 管理的启动入口；未修改。" >&2
  exit 1
fi
if [ ! -f "$BACKUP" ]; then
  echo "找不到原启动入口备份：$BACKUP；未修改。" >&2
  exit 1
fi

tmp="$(mktemp /data/.continue.sh.restore.XXXXXX)"
trap 'rm -f "$tmp"' EXIT
cp -a "$BACKUP" "$tmp"
sudo -n chown --reference="$BACKUP" "$tmp"
sudo -n mv -f "$tmp" "$BOOT"
trap - EXIT
echo "已恢复原开机启动入口。"
