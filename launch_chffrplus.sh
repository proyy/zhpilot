#!/usr/bin/env bash

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null && pwd )"

source "$DIR/launch_env.sh"

function c3x_session {
  # This GWM harness uses passive CAN fingerprinting without OBD pin multiplexing.
  export SKIP_FW_QUERY=1
  # Both normal device launchers come here. Keep unrelated debug process exclusions.
  local proc filtered= socket
  local -a blocked
  IFS=, read -ra blocked <<< "${BLOCK:-}"
  for proc in "${blocked[@]}"; do
    if [[ "$proc" != pandad && -n "$proc" ]]; then filtered="${filtered:+$filtered,}$proc"; fi
  done
  if [[ "$filtered" != "${BLOCK:-}" || -n ${NOBOARD+x} ]]; then
    echo "zhpilot: enabling internal Panda for the C3X device session"
    export BLOCK="$filtered"
    unset NOBOARD
  fi

  if ! systemctl cat weston.service >/dev/null 2>&1; then unset XDG_RUNTIME_DIR WAYLAND_DISPLAY; return 0; fi
  export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
  if [[ "$WAYLAND_DISPLAY" == /* ]]; then
    socket="$WAYLAND_DISPLAY"
    export XDG_RUNTIME_DIR="${socket%/*}"
  else
    if [[ ! -S "${XDG_RUNTIME_DIR:-}/$WAYLAND_DISPLAY" ]]; then export XDG_RUNTIME_DIR=/var/tmp/weston; fi
    socket="$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY"
  fi
  if [[ ! -S "$socket" ]] || ! systemctl is-active --quiet weston.service; then
    sudo -n systemctl start weston.service || echo "zhpilot: could not start weston.service" >&2
  fi
  if ! [[ -w "$socket" && -x "$XDG_RUNTIME_DIR" ]]; then
    if systemctl cat weston-ready.service >/dev/null 2>&1; then
      sudo -n systemctl restart weston-ready.service || echo "zhpilot: Weston session preparation failed" >&2
    fi
  fi
  python - "$socket" <<'PYTHON'
import socket
import sys
import time

deadline = time.monotonic() + 5
while True:
  try:
    with socket.socket(socket.AF_UNIX) as client:
      client.settimeout(0.25)
      client.connect(sys.argv[1])
    break
  except OSError as err:
    if time.monotonic() >= deadline:
      print(f"zhpilot: Weston display {sys.argv[1]} is unavailable: {err}", file=sys.stderr)
      break
    time.sleep(0.1)
PYTHON
}

function agnos_init {
  # TODO: move this to agnos
  sudo rm -f /data/etc/NetworkManager/system-connections/*.nmmeta

  # set success flag for current boot slot
  sudo abctl --set_success

  # TODO: do this without udev in AGNOS
  # udev does this, but sometimes we startup faster
  sudo chgrp gpu /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0
  sudo chmod 660 /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0

  if [[ -r /sys/firmware/devicetree/base/model ]] && [[ "$(tr -d '\0' </sys/firmware/devicetree/base/model)" == "comma tizi" ]]; then
    c3x_session
  fi

  # zhpilot: 禁止 AGNOS 升级（设备锁定 12.4）。无论 /VERSION 为何，都不触发更新/重启。
  if [ "$(< /VERSION)" != "$AGNOS_VERSION" ]; then
    echo "zhpilot: AGNOS upgrade DISABLED (device=$(/bin/cat /VERSION), pinned=$AGNOS_VERSION). Skipping update."
  fi
}

function launch {
  export PYTHONPATH="$DIR"
  if [ -f "$DIR/.venv/bin/activate" ]; then
    source "$DIR/.venv/bin/activate"
  fi

  # hardware specific init
  if [ -f /AGNOS ]; then
    agnos_init
  fi

  # write tmux scrollback to a file
  tmux capture-pane -pq -S-1000 > /tmp/launch_log

  # start manager
  cd "$DIR/system/manager" || exit 1
  if [ -f "$DIR/SConstruct" ] || [ ! -f "$DIR/prebuilt" ]; then
    ./build.py || return 1
  fi
  ./manager.py

  # if broken, keep on screen error
  while true; do sleep 1; done
}

launch
