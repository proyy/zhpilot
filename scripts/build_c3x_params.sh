#!/usr/bin/env bash
# Rebuild the shipped CPython 3.12 Params extension with the dependencies in uv.lock.
set -euo pipefail
cd "$(dirname "$0")/.."
out=${1:?usage: bash scripts/build_c3x_params.sh OUTPUT.so}
cxx=${CXX:-c++}
case "$("$cxx" -dumpmachine)" in
  aarch64*-linux-*) ;;
  *) echo "Select a Linux aarch64 C++ compiler for C3X" >&2; exit 1 ;;
esac
python_bin=${PYTHON:-python3.12}
python_include=${PYTHON_INCLUDE:-$("$python_bin" -c 'import sysconfig; print(sysconfig.get_path("include"))')}
deps=${PARAMS_DEPS:-$("$python_bin" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')}

"$cxx" -std=c++17 -O2 -fPIC -shared -D__TICI__ -pthread -I. \
  -I"$python_include" -I"$deps/capnproto/install/include" \
  -I"$deps/json11/install/include" -I"$deps/zeromq/install/include" \
  common/params_pyx.cpp common/params.cc common/util.cc common/swaglog.cc \
  "$deps/json11/install/lib/libjson11.a" "$deps/zeromq/install/lib/libzmq.a" -o "$out"
