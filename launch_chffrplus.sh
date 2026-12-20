#!/usr/bin/env bash
# AGNOS compatibility entry. Use the same build, privacy and firmware checks
# as the platform launcher. Never install a staged upstream overlay here.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
if [[ -e /AGNOS && "${1:---start}" == --start ]]; then
  sudo -n abctl --set_success || echo 'Could not confirm the current AGNOS boot slot' >&2
fi
exec ./start_zhpilot.sh "$@"
