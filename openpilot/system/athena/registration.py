#!/usr/bin/env python3

from openpilot.common.params import Params


UNREGISTERED_DONGLE_ID = "UnregisteredDevice"

def is_registered_device() -> bool:
  dongle = Params().get("DongleId")
  return dongle not in (None, UNREGISTERED_DONGLE_ID)


def register(show_spinner=False) -> str:
  """Compatibility entry point. Never read keys or contact a registration server."""
  return UNREGISTERED_DONGLE_ID
