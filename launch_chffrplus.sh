#!/usr/bin/env bash

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null && pwd )"

source "$DIR/launch_env.sh"

function agnos_init {
  # TODO: move this to agnos
  sudo rm -f /data/etc/NetworkManager/system-connections/*.nmmeta

  # set success flag for current boot slot
  sudo abctl --set_success

  # TODO: do this without udev in AGNOS
  # udev does this, but sometimes we startup faster
  sudo chgrp gpu /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0
  sudo chmod 660 /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0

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
  # manager.py skips any daemon in $BLOCK (and pandad if $NOBOARD is set). Clear
  # them here too so panda detection works no matter how this launcher is invoked.
  unset BLOCK NOBOARD
  ./manager.py

  # if broken, keep on screen error
  while true; do sleep 1; done
}

launch
