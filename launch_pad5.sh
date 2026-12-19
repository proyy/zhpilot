#!/usr/bin/env bash
export ZHPILOT_TARGET=pad5
exec "$(dirname "$0")/start_zhpilot.sh" "$@"
