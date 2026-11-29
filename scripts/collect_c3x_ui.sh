#!/usr/bin/env bash
# Run on the C3X after reproducing the UI issue, in the same boot.
set -eu
umask 077
work=$(mktemp -d /tmp/zhpilot-ui.XXXXXX)
pattern='weston|wayland|wl_touch|raylib|EGL|selfdrive[./]ui|system/ui|Traceback|segfault'
{
  date -Is
  cat /VERSION 2>/dev/null || true
  tr -d '\0' </sys/firmware/devicetree/base/model 2>/dev/null || true
  echo
  systemctl show weston.service -p ExecStart -p User -p ActiveState 2>/dev/null || true
  for pid in $(pgrep -f '[s]elfdrive.ui.ui|^ui$|[/]weston([[:space:]]|$)' || true); do
    echo "pid=$pid cwd=$(readlink "/proc/$pid/cwd" || true)"
    tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null | grep -E '^(XDG_RUNTIME_DIR|WAYLAND_DISPLAY|SDL_VIDEODRIVER|RAYLIB_BACKEND|EGL_PLATFORM)=' || true
    grep -Eo '/[^ ]*(_raylib[^ /]*|lib(EGL|GLESv2|wayland-client)[^ /]*)\.so[^ ]*' "/proc/$pid/maps" 2>/dev/null | sort -u || true
  done
  ls -ld /var/tmp/weston /var/tmp/weston/wayland-* /run/user/*/wayland-* 2>/dev/null || true
} >"$work/display-environment.txt" 2>&1
journalctl -b -u weston.service --no-pager -n 2000 >"$work/weston.txt" 2>&1 || true
journalctl -b --no-pager -o short-monotonic 2>/dev/null | grep -Ei -C 4 "$pattern" | tail -n 4000 >"$work/ui-journal.txt" || true
tmux capture-pane -p -S -3000 >"$work/tmux.txt" 2>&1 || true
if [[ -r /tmp/launch_log ]]; then tail -n 1500 /tmp/launch_log >"$work/launcher.txt"; fi
ls -t /data/log/swaglog* 2>/dev/null | head -n 15 | while IFS= read -r f; do
  grep -aiE -C 2 "$pattern" "$f" || true
done >"$work/ui-swaglog.txt"
for f in /data/community/crashes/*; do
  if [[ -f $f ]] && grep -aiEq 'raylib|selfdrive/ui|system/ui' "$f"; then tail -c 65536 "$f"; fi
done >"$work/ui-crashes.txt"
tar -czf "$work.tar.gz" -C "$work" .
echo "$work.tar.gz"
