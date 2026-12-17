# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

# Standalone SCons build for common/params_pyx.so on non-C3X hosts (macOS / Pad).
#
# The zhpilot snapshot ships only Linux aarch64 prebuilt binaries and does not
# include the upstream common/SConscript.  This is the minimal replacement the
# platform bootstrap uses to build the params binding natively:
#
#   .venv/bin/scons -f scripts/zhpilot_platform_common_sconstruct.py -Q
#
# Run from the repository root.  Needs the Python deps from uv (numpy,
# json11, zeromq, capnproto, cython, scons).
import os
import platform
import sysconfig

import numpy as np
import json11
import zeromq
import capnproto


def _env():
  env = Environment(
    ENV=os.environ,
    CCFLAGS=["-g", "-fPIC", "-O2", "-Wno-unknown-warning-option"],
    CFLAGS=["-std=gnu11"],
    CXXFLAGS=["-std=c++1z"],
    CPPPATH=[
      "#", "#common", "#cereal",
      json11.INCLUDE_DIR, zeromq.INCLUDE_DIR, capnproto.INCLUDE_DIR,
    ],
    LIBPATH=[json11.LIB_DIR, zeromq.LIB_DIR],
    tools=["default", "cython"],
    toolpath=["#site_scons/site_tools"],
  )

  cython_env = env.Clone()
  cython_env["CPPPATH"] += [
    sysconfig.get_paths()['include'],
    np.get_include(),
  ]
  if platform.system() == "Darwin":
    cython_env["LINKFLAGS"] = ["-bundle", "-undefined", "dynamic_lookup"]
  else:
    cython_env["LINKFLAGS"] = ["-pthread", "-shared"]
  return cython_env


envCython = _env()
envCython.Program(
  "common/params_pyx.so",
  ["common/params.cc", "common/swaglog.cc", "common/util.cc", "common/ratekeeper.cc",
   "common/params_pyx.pyx"],
  LIBS=["zmq", "json11"],
)
