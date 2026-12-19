#!/usr/bin/env bash
export ZHPILOT_TARGET=c3x
exec "$(dirname "$0")/start_zhpilot.sh" "$@"
