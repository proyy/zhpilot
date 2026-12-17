# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

"""zhpilot host platform detection + adaptive USB camera helpers.

C3X (comma tizi, AGNOS) always keeps its existing launch path. This module only
guides the non-C3X launchers: macOS, Xiaomi Pad 5 (Linux aarch64, no AGNOS)
and a generic Linux PC with a USB camera / USB CAN adapter.

The IMX678 USB camera is identified strictly by its device name (the same
pattern zpilot verified: "USB 4KHD HBVCAM Camera" or an explicit imx678 label);
a generic "HBVCAM" is never promoted to IMX678 geometry.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

# verified name + Linux UVC suffix (": USB 4KH"), or an explicit imx678 label
IMX678_DEVICE_PATTERN = re.compile(
  r"^(?:USB 4KHD HBVCAM Camera(?::[^\r\n]*)?|imx[\s_-]*678(?:\b.*)?)$", re.IGNORECASE)

CAMERA_PROFILES = {
  # kind: (width, height, fps)  -- IMX678 capture mode
  "macos": (3840, 2160, 20),
  "pad": (1920, 1080, 20),
  "linux": (1920, 1080, 20),
}


def detect_platform(sysname: str | None = None, machine: str | None = None,
                    agnos: bool | None = None, model: str | None = None) -> str:
  """Return one of: c3x, macos, pad, linux."""
  sysname = (sysname or platform.system()).strip()
  machine = (machine or platform.machine()).strip().lower()
  if agnos is None:
    agnos = os.path.exists("/AGNOS")
  if model is None:
    try:
      model = Path("/sys/firmware/devicetree/base/model").read_bytes().replace(b"\0", b"").decode(errors="ignore")
    except OSError:
      model = ""
  if sysname == "Darwin":
    return "macos"
  if agnos or (model and "tizi" in model.lower()):
    return "c3x"
  if sysname == "Linux" and machine in ("aarch64", "arm64"):
    return "pad"
  return "linux"


def default_camera_profile(kind: str | None = None) -> tuple[int, int, int]:
  return CAMERA_PROFILES.get(kind or detect_platform(), CAMERA_PROFILES["linux"])


def is_imx678_name(name: str) -> bool:
  return bool(IMX678_DEVICE_PATTERN.search(name or ""))


def list_v4l2_capture_nodes(name_dir: str = "/sys/class/video4linux") -> list[tuple[str, str]]:
  """Return (namespace node, device name) pairs for /sys/class/video4linux."""
  out: list[tuple[str, str]] = []
  root = Path(name_dir)
  if not root.is_dir():
    return out
  for entry in sorted(root.glob("video*")):
    # UVC exposes a capture node and a metadata node with the *same* device
    # name (/sys/.../index is 0 for capture, 1 for metadata). Keep only index 0
    # so usb:imx678 is not reported as ambiguous on a normal UVC camera.
    try:
      index = entry.joinpath("index").read_text().strip()
      if index not in ("", "0"):
        continue
    except OSError:
      pass
    try:
      name = entry.joinpath("name").read_text().strip()
    except OSError:
      continue
    out.append((f"/dev/{entry.name}", name))
  return out


def _avfoundation_ffmpeg_candidates(explicit: str | None):
  seen: set[str] = set()
  preferred = [explicit, os.getenv("OPENPILOT_FFMPEG"), "/opt/homebrew/bin/ffmpeg",
               "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg"]
  path_ffmpeg = shutil.which("ffmpeg")
  if path_ffmpeg:
    preferred.append(path_ffmpeg)
  for candidate in preferred:
    if candidate and candidate not in seen:
      seen.add(candidate)
      yield candidate


_NATIVE_AVFOUNDATION_ENUMERATOR = r"""
import AVFoundation
import Foundation

// Match OpenCV's AVFoundation backend (cap_avfoundation.mm):
// video devices followed by muxed devices. FFmpeg's own numeric indices are
// NOT interchangeable (it adds additional virtual cameras and reorders).
let devices = AVCaptureDevice.devices(for: .video) + AVCaptureDevice.devices(for: .muxed)
let payload: [[String: Any]] = devices.enumerated().map { index, device in
  ["index": index, "name": device.localizedName, "uniqueID": device.uniqueID]
}
let data = try! JSONSerialization.data(withJSONObject: payload)
FileHandle.standardOutput.write(data)
"""

_native_avfoundation_devices: list[tuple[int, str]] | None = None


def list_avfoundation_video_devices_native() -> list[tuple[int, str]]:
  """AVFoundation device list in the order OpenCV's backend enumerates.

  FFmpeg's `-f avfoundation -list_devices` index can point at a different
  camera than OpenCV's index (observed: it opened the 1552x1552 MacBook
  camera instead of the USB IMX678). Query AVCaptureDevice directly instead.
  """
  global _native_avfoundation_devices
  if _native_avfoundation_devices is not None:
    return _native_avfoundation_devices
  try:
    result = subprocess.run(
      ["/usr/bin/swift", "-"], input=_NATIVE_AVFOUNDATION_ENUMERATOR,
      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30, check=False)
    payload = json.loads(result.stdout)
    devices = [(int(item["index"]), str(item["name"])) for item in payload
               if isinstance(item, dict) and "index" in item and "name" in item]
    if devices:
      _native_avfoundation_devices = devices
      return devices
  except (FileNotFoundError, json.JSONDecodeError, subprocess.SubprocessError, OSError, ValueError, KeyError):
    pass
  return []


def list_avfoundation_video_devices(ffmpeg: str | None = None) -> list[tuple[int, str]]:
  """Best-effort macOS AVFoundation video device list (via ffmpeg, when installed).

  Try the system ffmpeg before a PATH one: the vendored FFmpeg python package
  puts an ffmpeg in .venv/bin (which the launcher puts first in PATH) that is
  built without AVFoundation and rejects -list_devices.
  """
  native = list_avfoundation_video_devices_native()
  if native:
    return native

  for candidate in _avfoundation_ffmpeg_candidates(ffmpeg):
    try:
      result = subprocess.run(
        [candidate, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=5, check=False)
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
      continue
    if "AVFoundation video devices:" not in result.stdout:
      continue
    devices: list[tuple[int, str]] = []
    in_video = False
    for line in result.stdout.splitlines():
      if "AVFoundation video devices:" in line:
        in_video = True
        continue
      if "AVFoundation audio devices:" in line:
        break
      if not in_video:
        continue
      m = re.search(r"\]\s+\[(\d+)\]\s+(.+?)\s*$", line)
      if m and not m.group(2).lower().startswith("capture screen"):
        devices.append((int(m.group(1)), m.group(2)))
    return devices
  return []


class CameraNotFound(RuntimeError):
  pass


def camera_device_selector(cam_id, kind: str | None = None) -> str:
  """Return the selector OpenCV expects for a resolved ROAD_CAM value.

  On Linux a resolved selector is already a full node path (e.g. /dev/video0)
  and must NOT get the legacy "/dev/video" prefix again. macOS takes the
  AVFoundation index directly; plain numeric values keep the /dev/videoN rule.
  """
  cam_id = str(cam_id)
  is_macos = (platform.system() == "Darwin") if kind is None else (kind == "macos")
  if is_macos or cam_id.startswith("/"):
    return cam_id
  return f"/dev/video{cam_id}"


def resolve_camera_request(requested, kind: str | None = None,
                           v4l2_nodes: list[tuple[str, str]] | None = None) -> str:
  """Resolve ROAD_CAM="usb:imx678"/"usb"/"auto" to a concrete capture selector.

  Linux: returns /dev/videoN (from /sys/class/video4linux names).
  macOS: returns the AVFoundation index (when ffmpeg can enumerate it).
  Plain numeric/path requests are returned unchanged.
  """
  requested = str(requested if requested is not None else "0").strip()
  low = requested.lower()
  if low not in ("usb:imx678", "usb", "auto"):
    return requested
  kind = kind or detect_platform()
  if kind == "macos":
    devices = list_avfoundation_video_devices()
    preferred = next(((i, n) for i, n in devices if is_imx678_name(n)), None)
    if low == "usb:imx678":
      if preferred is None:
        raise CameraNotFound(
          "USB IMX678 camera not found on macOS: cannot enumerate an AVFoundation device "
          "named 'USB 4KHD HBVCAM Camera'. Install ffmpeg or set ROAD_CAM=<index>.")
      return str(preferred[0])
    if preferred is not None:
      return str(preferred[0])
    if devices:
      return str(devices[0][0])
    raise CameraNotFound(f"no AVFoundation video device available for ROAD_CAM={requested!r}")
  nodes = v4l2_nodes if v4l2_nodes is not None else list_v4l2_capture_nodes()
  imx = [(node, name) for node, name in nodes if is_imx678_name(name)]
  if low == "usb:imx678":
    if len(imx) != 1:
      raise CameraNotFound(
        f"USB IMX678 camera not found or ambiguous ({len(imx)} candidates); "
        f"detected: {[(name, node) for node, name in nodes]}")
    return imx[0][0]
  if imx:
    return imx[0][0]
  if nodes:
    return nodes[0][0]
  raise CameraNotFound(f"no V4L2 video node available for ROAD_CAM={requested!r}")
