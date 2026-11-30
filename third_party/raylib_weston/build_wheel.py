"""Add an EGL/Wayland backend to comma's pinned ARM wheel using its original CFFI declarations."""
import os
import shlex
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

work, cache, recipe = (Path(arg).resolve() for arg in sys.argv[1:])
version = "6.0.0.0+zhpilot.1"
wheel_root = work / "wheel"
with zipfile.ZipFile(cache / "raylib-arm.whl") as upstream:
  upstream.extractall(work / "upstream")
purelib, = (work / "upstream").glob("*.data/purelib")
shutil.copytree(purelib, wheel_root, dirs_exist_ok=True)
dist_info, = (work / "upstream").glob("*.dist-info")
info = wheel_root / f"raylib-{version}.dist-info"
shutil.copytree(dist_info, info, dirs_exist_ok=True)


def replace_once(path, old, new):
  source = path.read_text()
  if source.count(old) != 1:
    raise ValueError(f"Unexpected upstream content in {path}: {old!r}")
  path.write_text(source.replace(old, new))


package = wheel_root / "raylib"
replace_once(info / "METADATA", "Version: 6.0.0.0\n", f"Version: {version}\n")
replace_once(package / "version.py", '"6.0.0.0"', f'"{version}"')
backend = package / "_backend.py"
replace_once(backend, 'BACKENDS = (DESKTOP, COMMA)', 'WESTON = "weston"\nBACKENDS = (DESKTOP, COMMA, WESTON)')
replace_once(backend, '  COMMA: "_raylib_cffi_comma",', '  COMMA: "_raylib_cffi_comma",\n  WESTON: "_raylib_cffi_weston",')
replace_once(backend, '  COMMA: "libraylib_comma.a",', '  COMMA: "libraylib_comma.a",\n  WESTON: "libraylib_weston.a",')
replace_once(backend, '    return COMMA\n', '''    from ._weston_session import display_socket
    return WESTON if display_socket(environ) is not None else COMMA
''')
replace_once(backend, "must be 'comma' or 'desktop'", "must be 'comma', 'desktop' or 'weston'")
shutil.copyfile(recipe / "session.py", package / "_weston_session.py")
replace_once(package / "__init__.py", "_BACKEND = detect_backend()", '''_BACKEND = detect_backend()
if _BACKEND == "weston":
  from ._weston_session import configure
  configure(os.environ)''')

lib = package / "install/lib"
archive, = work.glob("raylib-*/src/libraylib.a")
shutil.copyfile(archive, lib / "libraylib_weston.a")
shutil.copyfile(work / "sdl/lib/libSDL2.a", lib / "libSDL2.a")
# Use the static Wayland-enabled SDL. Resolve its system dependencies using the build's configuration.
libs = shlex.split(subprocess.check_output([work / "sdl/bin/sdl2-config", "--static-libs"], text=True))
libs = [s for s in libs if not s.startswith("-L") and s not in ("-lSDL2", "-lSDL2main", "-Wl,--no-undefined")]
replace_once(backend, "BACKEND_LINK_ARGS = {", f'BACKEND_LINK_ARGS = {{\n  WESTON: (os.path.join(os.path.dirname(__file__), "install/lib/libSDL2.a"), "-lGLESv2", "-lEGL", *{libs!r}),')

builder = wheel_root / "build_cffi.py"
shutil.copyfile(cache / builder.name, builder)
shutil.copyfile(cache / "validate_bindings.py", wheel_root / "validate_bindings.py")
prototype = "void ZhSetTouchCallback(void (*cb)(int, int, float, float, unsigned int));"
replace_once(builder, '  ffi_includes = """', f'  ffibuilder.cdef("{prototype}")\n  ffi_includes = """\n    {prototype}')
replace_once(builder, "py_limited_api=True,", 'py_limited_api=True, define_macros=[("Py_LIMITED_API", "0x03080000")],')
subprocess.run([sys.executable, builder], cwd=wheel_root, env=dict(os.environ, RAYLIB_BACKEND="weston"), check=True)
extension, = package.glob("_raylib_cffi_weston*.so")
subprocess.run(["strip", "--strip-unneeded", extension], check=True)
extension.rename(package / "_raylib_cffi_weston.abi3.so")
# Only distribute package payloads, without the CFFI compiler's intermediate objects.
stage = work / "wheel-stage"
stage.mkdir(exist_ok=True)
for directory in (package, wheel_root / "pyray", info):
  shutil.copytree(directory, stage / directory.name, dirs_exist_ok=True,
                  ignore=shutil.ignore_patterns("__pycache__", "*.c", "*.o", "*.pyc"))
shutil.copyfile(work / "SDL2-2.0.14/COPYING.txt", stage / info.name / "SDL-LICENSE.txt")
subprocess.run([sys.executable, "-m", "wheel", "pack", stage, "--dest-dir", work], check=True)
