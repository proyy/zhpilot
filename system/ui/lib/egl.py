import cffi
from dataclasses import dataclass
from typing import Any
from openpilot.common.swaglog import cloudlog

EGL_NONE = 0x3038
GL_TEXTURE_EXTERNAL_OES = 0x8D65
DRM_FORMAT_NV12 = int.from_bytes(b"NV12", "little")


@dataclass
class EGLImage:
  handle: Any


class EGL:
  """DMA-BUF import on the EGL display currently bound to the UI render thread."""

  def __init__(self):
    self.ffi = cffi.FFI()
    self.ffi.cdef("""
      typedef void *EGLDisplay;
      EGLDisplay eglGetCurrentDisplay(void);
      void *eglGetCurrentContext(void);
      const char *eglQueryString(EGLDisplay, int);
      void (*eglGetProcAddress(const char *))(void);
      unsigned int eglGetError(void);
      const unsigned char *glGetString(unsigned int);
      void glGenTextures(int, unsigned int *);
      void glDeleteTextures(int, const unsigned int *);
      void glTexParameteri(unsigned int, unsigned int, int);
      void glActiveTexture(unsigned int);
      void glBindTexture(unsigned int, unsigned int);
      unsigned int glGetError(void);
    """)
    self.egl = self._load("libEGL.so.1", "libEGL.so")
    self.gl = self._load("libGLESv2.so.2", "libGLESv2.so")
    self.display = self.egl.eglGetCurrentDisplay()
    if self.display == self.ffi.NULL or self.egl.eglGetCurrentContext() == self.ffi.NULL:
      raise RuntimeError("no current EGL display/context")
    extensions = self.egl.eglQueryString(self.display, 0x3055)  # EGL_EXTENSIONS
    gl_extensions = self.gl.glGetString(0x1F03)  # GL_EXTENSIONS
    if (extensions == self.ffi.NULL or b"EGL_EXT_image_dma_buf_import" not in self.ffi.string(extensions).split() or
        gl_extensions == self.ffi.NULL or b"GL_OES_EGL_image_external_essl3" not in self.ffi.string(gl_extensions).split()):
      raise RuntimeError("NV12 DMA-BUF import or external ES3 sampler unavailable")
    self.create = self._proc(b"eglCreateImageKHR", "void *(*)(void *, void *, unsigned int, void *, const int *)")
    self.destroy = self._proc(b"eglDestroyImageKHR", "unsigned int (*)(void *, void *)")
    self.image_target = self._proc(b"glEGLImageTargetTexture2DOES", "void (*)(unsigned int, void *)")

  def _load(self, soname, vendor_name):
    try:
      return self.ffi.dlopen(soname)
    except OSError:
      return self.ffi.dlopen(vendor_name)

  def _proc(self, name, signature):
    address = self.egl.eglGetProcAddress(name)
    if address == self.ffi.NULL:
      raise RuntimeError(f"missing {name.decode()}")
    return self.ffi.cast(signature, address)

  def texture(self) -> int:
    name = self.ffi.new("unsigned int *")
    self.gl.glGenTextures(1, name)
    self.gl.glActiveTexture(0x84C0)
    self.gl.glBindTexture(GL_TEXTURE_EXTERNAL_OES, name[0])
    for parameter, value in ((0x2800, 0x2601), (0x2801, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
      self.gl.glTexParameteri(GL_TEXTURE_EXTERNAL_OES, parameter, value)
    return name[0]

  def import_nv12(self, frame) -> EGLImage | None:
    # EGL takes a reference to the DMA-BUF. VisionIPC retains ownership of frame.fd.
    attrs = [0x3057, frame.width, 0x3056, frame.height, 0x3271, DRM_FORMAT_NV12,
             0x3272, frame.fd, 0x3273, 0, 0x3274, frame.stride,
             0x3275, frame.fd, 0x3276, frame.uv_offset, 0x3277, frame.stride, EGL_NONE]
    image = self.create(self.display, self.ffi.NULL, 0x3270, self.ffi.NULL, attrs)
    if image == self.ffi.NULL:
      cloudlog.warning(f"EGL NV12 import failed (0x{self.egl.eglGetError():04x})")
      return None
    return EGLImage(image)

  def bind(self, texture: int, image: EGLImage) -> bool:
    self.gl.glGetError()  # isolate errors from earlier drawing
    self.gl.glActiveTexture(0x84C0)
    self.gl.glBindTexture(GL_TEXTURE_EXTERNAL_OES, texture)
    self.image_target(GL_TEXTURE_EXTERNAL_OES, image.handle)
    return self.gl.glGetError() == 0
