"""Host launcher exits when the UI window is closed; no devices involved."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from openpilot.system.manager import manager


class TestHostUIExit(unittest.TestCase):
  def _ui(self, exitcode, started=True):
    return SimpleNamespace(proc=SimpleNamespace(exitcode=exitcode), started_at=1. if started else 0)

  def test_clean_close_exits_only_on_host(self):
    with patch.object(manager, "managed_processes", {"ui": self._ui(0)}):
      with patch.object(manager, "PC", True):
        self.assertTrue(manager.host_ui_closed(True, False))
        self.assertFalse(manager.host_ui_closed(False, False))
        self.assertFalse(manager.host_ui_closed(True, True))
      with patch.object(manager, "PC", False):
        self.assertFalse(manager.host_ui_closed(True, False))

  def test_running_crash_or_never_started_is_not_a_close(self):
    with patch.object(manager, "PC", True):
      for procs in ({"ui": self._ui(None)}, {"ui": self._ui(1)}, {"ui": self._ui(0, started=False)}, {}):
        with patch.object(manager, "managed_processes", procs):
          self.assertFalse(manager.host_ui_closed(True, False))
