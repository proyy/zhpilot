"""Resolve each UVC camera once, then reconnect by identity instead of a reusable index."""
import platform
import re
from dataclasses import dataclass
from pathlib import Path

IMX678 = re.compile(r"USB 4KHD HBVCAM Camera(?::[^\r\n]*)?|imx[\s_-]*678(?:\b.*)?", re.IGNORECASE)


@dataclass(frozen=True)
class Device:
  source: str | int
  uid: str
  name: str

  @property
  def sensor(self):
    return "imx678" if IMX678.fullmatch(self.name.strip()) else "unknown"


def linux_devices(root: Path = Path("/sys/class/video4linux")) -> list[Device]:
  devices = []
  for node in sorted(root.glob("video*")):
    try:
      # UVC creates a second node for metadata with the same product name.
      if (node / "index").read_text().strip() != "0":
        continue
      name = (node / "name").read_text().strip()
      interface = (node / "device").resolve(strict=True)
    except OSError:
      continue
    # The USB port survives /dev/videoN reassignment, including identical
    # modules with the same factory serial. Reject duplicate interfaces.
    physical = interface.parent if (interface.parent / "idVendor").exists() else interface
    devices.append(Device(f"/dev/{node.name}", str(physical), name))
  return devices


def list_devices() -> list[Device]:
  if platform.system() != "Darwin":
    return linux_devices()
  # Keep AVFoundation imports and device access out of manager's pre-fork preparation.
  from AVFoundation import AVCaptureDevice, AVMediaTypeMuxed, AVMediaTypeVideo
  cameras = [dev for media in (AVMediaTypeVideo, AVMediaTypeMuxed) for dev in AVCaptureDevice.devicesWithMediaType_(media)]
  # Match orderedVideoCaptureDevices() in OpenCV's AVFoundation backend.
  cameras.sort(key=lambda dev: str(dev.uniqueID()))
  return [Device(i, str(dev.uniqueID()), str(dev.localizedName())) for i, dev in enumerate(cameras)]


def resolve_devices(requests: dict[str, str], devices: list[Device]) -> dict[str, Device]:
  """Resolve explicit roles first. Auto-assign the rest in stable port/UID order."""
  selected: dict[str, Device] = {}
  automatic = []
  auto_wide = requests.get("WIDE") == "auto"
  for role, selector in requests.items():
    if role == "WIDE" and auto_wide:
      continue
    selector = selector.strip()
    if selector.lower() == "usb:imx678":
      automatic.append(role)
      continue
    if selector.startswith("uid:"):
      found = [dev for dev in devices if dev.uid == selector[4:]]
    else:
      source = str(Path(selector).resolve()) if selector.startswith("/dev/") else selector
      found = [dev for dev in devices if source == str(dev.source) or f"/dev/video{source}" == dev.source]
    if len(found) != 1:
      raise LookupError(f"{role} camera {selector!r} unavailable or ambiguous")
    selected[role] = found[0]

  used = {dev.uid for dev in selected.values()}
  if len(used) != len(selected):
    raise ValueError("Each camera role requires a distinct device")
  if automatic or auto_wide:
    candidates = sorted((dev for dev in devices if dev.sensor == "imx678" and dev.uid not in used), key=lambda dev: dev.uid)
    if auto_wide and len(candidates) > len(automatic):
      if "ROAD" in selected and selected["ROAD"].sensor != "imx678":
        raise LookupError("Select WIDE_CAM explicitly when using a different road camera")
      automatic.append("WIDE")
    if len(candidates) != len(automatic) or len({dev.uid for dev in candidates}) != len(automatic):
      raise LookupError(f"Expected {len(automatic)} distinct IMX678 cameras, found {len(candidates)}. Select cameras explicitly.")
    selected.update(zip(automatic, candidates, strict=True))
  return {role: selected[role] for role in requests if role in selected}


if __name__ == "__main__":
  for device in list_devices():
    print(device.source, device.name, f"uid:{device.uid}")
