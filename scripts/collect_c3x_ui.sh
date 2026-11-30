#!/usr/bin/env bash
# Run on the C3X after reproducing the UI issue, in the same boot.
set -eu
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d /tmp/zhpilot-ui.XXXXXX)
pattern='weston|wayland|wl_touch|raylib|EGL|selfdrive[./]ui|system/ui|pandad|pandaStates|PandaProtocol|fingerprint|Waiting for CAN|Traceback|segfault'
{
  date -Is
  cat /VERSION 2>/dev/null || true
  tr -d '\0' </sys/firmware/devicetree/base/model 2>/dev/null || true
  echo
  systemctl show weston.service -p ExecStart -p User -p ActiveState 2>/dev/null || true
  for pid in $(pgrep -f '[s]elfdrive.ui.ui|^ui$|[/]weston([[:space:]]|$)|[m]anager.py|^manager$|[p]andad|[s]elfdrive.car.card' || true); do
    echo "pid=$pid cwd=$(readlink "/proc/$pid/cwd" || true)"
    tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null | grep -E '^(XDG_RUNTIME_DIR|WAYLAND_DISPLAY|SDL_VIDEODRIVER|RAYLIB_BACKEND|EGL_PLATFORM|BLOCK|NOBOARD|OPENPILOT_PREFIX)=' || true
    grep -Eo '/[^ ]*(_raylib[^ /]*|lib(EGL|GLESv2|wayland-client)[^ /]*)\.so[^ ]*' "/proc/$pid/maps" 2>/dev/null | sort -u || true
  done
  ls -ld /var/tmp/weston /var/tmp/weston/wayland-* /run/user/*/wayland-* 2>/dev/null || true
} >"$work/display-environment.txt" 2>&1
{
  ls -l /dev/spidev* /sys/bus/spi/devices /dev/shm/msgq_zhpilot 2>/dev/null || true
  nmcli -t -f DEVICE,TYPE,STATE device status 2>/dev/null || true
  if [[ -r "$root/build.json" ]]; then
    cat "$root/build.json"
  else
    git -C "$root" rev-parse HEAD 2>/dev/null || true
  fi
} >"$work/device.txt" 2>&1
if [[ -x "$root/.venv/bin/python" && -d /dev/shm/msgq_zhpilot ]]; then
  (cd "$root" && OPENPILOT_PREFIX=zhpilot PYTHONPATH="$root" "$root/.venv/bin/python" - <<'PYTHON'
import json
import time
from collections import Counter
from cereal import car, messaging
from openpilot.common.params import Params

services = ["managerState", "deviceState", "uiDebug", "pandaStates", "can", "carState", "carParams"]
sm = messaging.SubMaster(services, poll="deviceState")
counts = Counter()
result = {}
deadline = time.monotonic() + 8
while time.monotonic() < deadline:
  sm.update(200)
  counts.update(k for k in services if sm.updated[k])
  if sm.updated["managerState"]:
    result["processes"] = {p.name: [p.running, p.shouldBeRunning, p.exitCode] for p in sm["managerState"].processes
                           if p.name in ("ui", "pandad", "card", "hardwared", "controlsd", "plannerd")}
  if sm.updated["deviceState"]:
    d = sm["deviceState"]
    result["device"] = {"started": d.started, "network": str(d.networkType), "athenaPing": bool(d.lastAthenaPingTime)}
  if sm.updated["pandaStates"]:
    result["pandas"] = [{"type": str(p.pandaType), "ignition": p.ignitionLine or p.ignitionCan,
                         "safety": str(p.safetyModel), "rxInvalid": p.safetyRxInvalid, "txBlocked": p.safetyTxBlocked}
                        for p in sm["pandaStates"]]
  if sm.updated["can"]:
    counts["sampledCanFrames"] += len(sm["can"])
  if sm.updated["carState"]:
    result["canValid"] = sm["carState"].canValid
  if sm.updated["carParams"]:
    cp = sm["carParams"]
    result["car"] = {"brand": cp.brand, "fingerprint": cp.carFingerprint, "dashcamOnly": cp.dashcamOnly}
cached = Params().get("CarParamsPersistent")
if cached:
  with car.CarParams.from_bytes(cached) as cp:
    result["lastStoredCar"] = {"brand": cp.brand, "fingerprint": cp.carFingerprint}
result["received"] = {k: counts[k] for k in services}
result["sampledCanFrames"] = counts["sampledCanFrames"]
print(json.dumps(result, indent=2))
PYTHON
  ) >"$work/live-state.json" 2>"$work/live-state-errors.txt" || true
fi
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
