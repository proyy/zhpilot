import unittest
from unittest.mock import patch

from openpilot.system.manager.process import PythonProcess


class TestUIRestart(unittest.TestCase):
  def test_only_requested_services_restart_with_backoff(self):
    with patch("openpilot.system.manager.process.Process") as child, patch("openpilot.system.manager.process.time.monotonic") as clock:
      clock.return_value = 1.
      ui = PythonProcess("ui", "test.ui", lambda *_: True, restart_on_exit=True)
      ui.start()
      child.return_value.exitcode = 0
      child.return_value.is_alive.return_value = False
      child.return_value.pid = 42
      ui.start()
      self.assertFalse(ui.get_process_state_msg().running)
      self.assertTrue(ui.get_process_state_msg().shouldBeRunning)
      child.assert_called_once()
      clock.return_value = 2.
      ui.start()
      self.assertEqual(child.call_count, 2)
      child.return_value.exitcode = 1
      ui.start()
      clock.return_value = 3.
      ui.start()
      self.assertEqual(child.call_count, 2)
      clock.return_value = 4.
      ui.start()
      self.assertEqual(child.call_count, 3)
      other = PythonProcess("other", "test.other", lambda *_: True)
      other.start()
      clock.return_value = 90.
      other.start()
      self.assertEqual(child.call_count, 4)
