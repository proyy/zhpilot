"""Exercise performance mode without touching system settings."""
import contextlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import zhpilot_pad as pad


class TestPadPerformance(unittest.TestCase):
  def test_restore(self):
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as mocks:
      root = Path(tmp)
      for name in ("CPU", "GPU", "PROFILE"):
        mocks.enter_context(patch.object(pad, name, root / name))
      mocks.enter_context(patch.object(pad.time, "sleep"))
      mocks.enter_context(patch.object(pad, "read", Path.read_text))
      mocks.enter_context(patch.object(pad, "write", Path.write_text))
      pad.PROFILE.write_text("power-saver")
      pad.GPU.mkdir()
      floor = pad.GPU / "min_freq"
      floor.write_text("257000000")
      (pad.GPU / "max_freq").write_text("585000000")
      policy = pad.CPU / "policy7"
      policy.mkdir(parents=True)
      governor = policy / "scaling_governor"
      governor.write_text("schedutil")
      (policy / "scaling_available_governors").write_text("schedutil performance")

      with contextlib.ExitStack() as stack:
        pad.enable(stack)
        self.assertEqual((pad.PROFILE.read_text(), governor.read_text(), floor.read_text()), ("balanced", "performance", "585000000"))
      self.assertEqual((pad.PROFILE.read_text(), governor.read_text(), floor.read_text()), ("power-saver", "schedutil", "257000000"))

      with contextlib.ExitStack() as stack:
        pad.enable(stack)
        governor.write_text("ondemand")
      self.assertEqual(governor.read_text(), "ondemand")
