import unittest
from unittest.mock import patch

from openpilot.selfdrive.ui.onroad import view_switch as switch


class TestViewSwitch(unittest.TestCase):
  def test_touch_targets_clear_car_and_driver(self):
    for width, height in ((2160, 1080), (1860, 1080), (1600, 1080), (1440, 720)):
      for left_dm in (True, False):
        with self.subTest(width=width, height=height, left_dm=left_dm):
          road = switch.rl.Rectangle(300, 24, width, height)
          with (patch.object(switch.rl, "draw_rectangle_rounded") as fill, patch.object(switch.rl, "draw_rectangle_rounded_lines_ex"),
                patch.object(switch, "label") as label, patch.object(switch, "_icon") as icon, patch.object(switch, "line")):
            buttons = switch.draw_switch(road, switch.Layout.SPLIT, left_dm)
            self.assertIs(fill.call_args.args[0], buttons[switch.Layout.SPLIT])
          self.assertEqual(len(buttons), 4)
          self.assertEqual(icon.call_count, 4)
          self.assertEqual(label.call_count, 0 if left_dm or width == 1600 else 4)
          scale = height/1080
          for i, box in enumerate(buttons):
            self.assertGreaterEqual(box.width, 96*scale)
            self.assertGreaterEqual(box.height, 96*scale)
            self.assertGreaterEqual(box.x, road.x + (235*scale if left_dm else 42))
            self.assertLessEqual(box.x+box.width, road.x + width/2 - 195*scale)
            self.assertGreaterEqual(box.y, road.y)
            self.assertLessEqual(box.y+box.height, road.y+height)
            for other in buttons[:i]:
              self.assertTrue(other.x+other.width <= box.x+0.01 or other.y+other.height <= box.y+0.01)
