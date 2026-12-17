import os
import sys

from cereal import log
from openpilot.system.hardware.base import HardwareBase

NetworkType = log.DeviceState.NetworkType


class Pc(HardwareBase):
  def get_device_type(self):
    return "pc"

  def reboot(self, reason=None):
    print("REBOOT!")
    root = os.environ.get("ZHPILOT_ROOT")
    if root:
      # zhpilot standalone (macOS / Pad5): after INSTALL (DoReboot) re-run the
      # platform launcher so the just-updated checkout enters service.
      from openpilot.common.params import Params
      Params().put_bool("DoReboot", False, block=True)
      launcher = "launch_macos.sh" if sys.platform == "darwin" else "launch_pad5.sh"
      os.execv("/bin/bash", ["/bin/bash", os.path.join(root, launcher)])

  def get_network_type(self):
    return NetworkType.wifi
