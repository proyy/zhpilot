#!/usr/bin/env bash
set -euo pipefail

ARCHIVE="${1:?usage: phone_upgrade.sh /path/to/package.tar.gz}"
LIVE=/data/zhpilot
STAGING=/data/.zhpilot-phone-update
if [ "$(id -u)" -ne 0 ]; then
  echo "must run as root" >&2
  exit 2
fi
if [ ! -f "$ARCHIVE" ]; then
  echo "package not found: $ARCHIVE" >&2
  exit 2
fi
if ! tar -tzf "$ARCHIVE" | grep -qx 'start_zhpilot.sh'; then
  echo "package is not a zhpilot C3X source archive" >&2
  exit 2
fi

rm -rf -- "$STAGING"
mkdir -p "$STAGING"
tar -xzf "$ARCHIVE" -C "$STAGING"
test -x "$STAGING/start_zhpilot.sh"
test -x "$STAGING/install_default_startup.sh"

# Keep the device-local runtime/cache needed for the already-validated UI start.
if [ -d "$LIVE/.venv" ]; then cp -a "$LIVE/.venv" "$STAGING/"; fi
if [ -d "$LIVE/.c3x-compat" ]; then cp -a "$LIVE/.c3x-compat" "$STAGING/"; fi

BACKUP="/data/zhpilot.previous.$(date +%Y%m%d%H%M%S)"
if [ -e "$LIVE" ]; then mv "$LIVE" "$BACKUP"; fi
if ! mv "$STAGING" "$LIVE"; then
  [ ! -e "$BACKUP" ] || mv "$BACKUP" "$LIVE"
  exit 1
fi
if ! "$LIVE/install_default_startup.sh"; then
  mv "$LIVE" "$STAGING.failed"
  [ ! -e "$BACKUP" ] || mv "$BACKUP" "$LIVE"
  exit 1
fi
echo "Update staged at $LIVE; previous source retained at $BACKUP. Reboot the device to start the new version."
