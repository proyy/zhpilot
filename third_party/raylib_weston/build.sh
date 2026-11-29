#!/usr/bin/env bash
# Rebuild in an empty directory on Linux/aarch64 with GNU make, GCC, CFFI, wheel,
# Wayland development headers, wayland-scanner, libxkbcommon and EGL/GLES.
set -euo pipefail
recipe=$(cd "$(dirname "$0")" && pwd)
work=${1:?Specify an empty build directory}
cache=${2:?Specify a source download directory}
mkdir -p "$work" "$cache"
work=$(cd "$work" && pwd)
cache=$(cd "$cache" && pwd)
cd "$cache"
src=dff603f4f122163900469e73d113deacd9ec9817
upstream=https://raw.githubusercontent.com/commaai/dependencies/raylib/v6.0.0.0/raylib
fetch() { if [[ ! -f $1 ]]; then curl -fLSs --retry 3 "$2" -o "$1"; fi; }
fetch wayland-1.18.0.tar.xz https://wayland.freedesktop.org/releases/wayland-1.18.0.tar.xz
fetch SDL2-2.0.14.tar.gz https://www.libsdl.org/release/SDL2-2.0.14.tar.gz
fetch raylib-src.tar.gz "https://codeload.github.com/commaai/raylib/tar.gz/$src"
fetch raylib-arm.whl https://github.com/commaai/dependencies/releases/download/raylib/v6.0.0.0/raylib-6.0.0.0-py3-none-linux_aarch64.whl
fetch build_cffi.py "$upstream/build_cffi.py"
fetch validate_bindings.py "$upstream/validate_bindings.py"
sha256sum -c "$recipe/sources.sha256"
cd "$work"
tar --no-same-owner -xzf "$cache/SDL2-2.0.14.tar.gz"
tar --no-same-owner -xzf "$cache/raylib-src.tar.gz" "raylib-$src/src"
# Generate client protocol calls that are available in legacy libwayland-client.
tar --no-same-owner -xf "$cache/wayland-1.18.0.tar.xz"
cd wayland-1.18.0
./configure --prefix="$work/protocol" --disable-libraries --disable-documentation --disable-dtd-validation
make -j4
make install
mkdir -p "$work/protocol/include"
cp src/wayland-client*.h src/wayland-util.h src/wayland-version.h "$work/protocol/include/"
"$work/protocol/bin/wayland-scanner" client-header protocol/wayland.xml "$work/protocol/include/wayland-client-protocol.h"
export CPPFLAGS="-I$work/protocol/include"
export PKG_CONFIG_PATH="$work/protocol/lib/pkgconfig:$work/protocol/share/pkgconfig"
cd "$work"
patch -d "raylib-$src" -p1 < "$recipe/raylib-sdl.patch"
patch -d SDL2-2.0.14 -p1 < "$recipe/sdl-touch.patch"
mkdir -p sdl-build
cd sdl-build
CFLAGS="-O2 -fPIC" ../SDL2-2.0.14/configure --prefix="$work/sdl" --disable-shared --enable-static \
  --disable-video-x11 --disable-video-kmsdrm --disable-video-opengl --enable-video-opengles --enable-video-wayland \
  --disable-audio --disable-haptic --disable-sensor --disable-libudev --disable-input-tslib --disable-dbus --disable-ibus
make -j4
make install
cd "$work/raylib-$src/src"
make -j4 PLATFORM=PLATFORM_DESKTOP_SDL GRAPHICS=GRAPHICS_API_OPENGL_ES3 SDL_INCLUDE_PATH="$work/sdl/include/SDL2" CUSTOM_CFLAGS=-fPIC
cd "$work"
python3 "$recipe/build_wheel.py" "$work" "$cache" "$recipe"
