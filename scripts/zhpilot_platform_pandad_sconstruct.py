# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.
#
# macOS pandad: the snapshot's C++ pandad is Linux aarch64 and SPI-only. Build
# it for Darwin with the USB transport (panda_comms.cc from the USB path),
# choosing USB first and falling back to the SPI handle.
import os
import sysconfig
import numpy as np
import capnproto, json11, zeromq
import libusb

inc = [
  '#', '#common', '#cereal', '#cereal/gen/cpp', '#msgq_repo', '#msgq_repo/msgq',
  '#msgq_repo/msgq/visionipc', '#third_party',
  capnproto.INCLUDE_DIR, json11.INCLUDE_DIR, zeromq.INCLUDE_DIR,
  libusb.INCLUDE_DIR, sysconfig.get_paths()['include'], np.get_include(),
]
libpath = [capnproto.LIB_DIR, json11.LIB_DIR, zeromq.LIB_DIR, libusb.LIB_DIR, '#msgq_repo']

env = Environment(
  ENV=os.environ,
  CCFLAGS=['-g', '-fPIC', '-O2', '-Wno-unknown-warning-option', '-Wno-deprecated-declarations'],
  CFLAGS=['-std=gnu11'], CXXFLAGS=['-std=c++1z'],
  CPPPATH=inc, LIBPATH=libpath,
  LINKFLAGS=['-framework', 'IOKit', '-framework', 'CoreFoundation', '-framework', 'Security', '-lobjc'],
)

common = env.Library('pandadcommon', ['common/params.cc', 'common/swaglog.cc', 'common/util.cc',
                                       'common/ratekeeper.cc'])
socketmaster = env.Library('pandadsocketmaster', ['cereal/messaging/socketmaster.cc'])

pandad_src = ['main.cc', 'pandad.cc', 'panda.cc', 'panda_safety.cc', 'panda_comms.cc', 'spi_darwin.cc']
libs = [common, socketmaster, 'msgq', 'visionipc', 'capnp', 'kj', 'zmq', 'json11', 'usb-1.0', 'pthread']
env.Program('selfdrive/pandad/pandad', ['selfdrive/pandad/' + x for x in pandad_src], LIBS=libs)
