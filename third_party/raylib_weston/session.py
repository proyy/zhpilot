"""Locate the compositor used by AGNOS 12.4, including launches outside its session."""
import os
from pathlib import Path


def display_socket(environ):
  display = environ.get("WAYLAND_DISPLAY", "wayland-0")
  if os.path.isabs(display):
    return Path(display)
  runtime = environ.get("XDG_RUNTIME_DIR")
  if runtime:
    path = Path(runtime) / display
    if path.is_socket() or runtime == "/var/tmp/weston":
      return path
  device_socket = Path("/var/tmp/weston") / display
  if device_socket.is_socket() or Path("/usr/comma/weston.ini").is_file():
    return device_socket
  return None


def configure(environ):
  path = display_socket(environ)
  if path is not None:
    environ["XDG_RUNTIME_DIR"] = str(path.parent)
    environ["WAYLAND_DISPLAY"] = path.name
  environ["SDL_VIDEODRIVER"] = "wayland"
