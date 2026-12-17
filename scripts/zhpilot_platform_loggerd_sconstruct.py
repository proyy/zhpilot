# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.
#
import os
import platform
import sysconfig
import numpy as np
import ffmpeg, libyuv, zstd, libjpeg, capnproto, json11, zeromq, eigen

inc = [
  '#', '#common', '#cereal', '#cereal/gen/cpp', '#msgq_repo', '#msgq_repo/msgq',
  '#msgq_repo/msgq/visionipc', '#third_party',
  ffmpeg.INCLUDE_DIR, libyuv.INCLUDE_DIR, zstd.INCLUDE_DIR, libjpeg.INCLUDE_DIR,
  capnproto.INCLUDE_DIR, json11.INCLUDE_DIR, zeromq.INCLUDE_DIR, eigen.INCLUDE_DIR,
  sysconfig.get_paths()['include'], np.get_include(),
]
libpath = [ffmpeg.LIB_DIR, libyuv.LIB_DIR, zstd.LIB_DIR, libjpeg.LIB_DIR,
           capnproto.LIB_DIR, json11.LIB_DIR, zeromq.LIB_DIR, '#msgq_repo']
frameworks = ['VideoToolbox', 'CoreMedia', 'CoreFoundation', 'CoreVideo']

env = Environment(
  ENV=os.environ,
  CCFLAGS=['-g', '-fPIC', '-O2', '-Wno-unknown-warning-option', '-Wno-deprecated-declarations'],
  CFLAGS=['-std=gnu11'], CXXFLAGS=['-std=c++1z'],
  CPPPATH=inc, LIBPATH=libpath, FRAMEWORKS=frameworks,
)

common = env.Library('common', ['common/params.cc', 'common/swaglog.cc', 'common/util.cc', 'common/ratekeeper.cc'])
socketmaster = env.Library('socketmaster', ['cereal/messaging/socketmaster.cc'])

logger_src = [
  'system/loggerd/logger.cc', 'system/loggerd/zstd_writer.cc', 'system/loggerd/video_writer.cc',
  'system/loggerd/encoder/encoder.cc', 'system/loggerd/encoder/jpeg_encoder.cc',
  'system/loggerd/encoder/ffmpeg_encoder.cc',
]
logger_lib = env.Library('logger', logger_src)
libs = [logger_lib, common, socketmaster, 'msgq', 'visionipc', 'capnp', 'kj',
        'avformat', 'avcodec', 'swresample', 'avutil', 'x264', 'zstd', 'yuv', 'jpeg',
        'zmq', 'json11', 'pthread', 'z', 'm']
env.Program('system/loggerd/loggerd', ['system/loggerd/loggerd.cc'], LIBS=libs)
env.Program('system/loggerd/encoderd', ['system/loggerd/encoderd.cc'], LIBS=libs)
env.Program('system/loggerd/bootlog', ['system/loggerd/bootlog.cc'], LIBS=libs)
