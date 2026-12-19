"""GWM input events across the opendbc and openpilot 1.0 boundary."""
import unittest

from opendbc.car import structs
from opendbc.car.gwm.tests.helpers import Chassis, MK4, engagement
from opendbc.car.gwm.values import CAR
from openpilot.selfdrive.car.car_events import CarEvents, EventName
from openpilot.selfdrive.car.cruise import VCruiseHelper


class TestGwmEvents(unittest.TestCase):
  def test_enable_cruise_and_cancel(self):
    for car in CAR:
      for alpha in (False, True):
        with self.subTest(car=car, alpha=alpha):
          f = Chassis(car, alpha=alpha)
          events = CarEvents(f.ci.CP)
          cruise = VCruiseHelper(f.ci.CP)
          cc = structs.CarControl()
          last = structs.CarState()
          for tick in range(9):
            values = engagement(car, alpha, tick)
            if tick == 7:
              values[0xA1] = {"AP_CANCEL_COMMAND": 1}
            cs = f.step(values)
            names = events.update(cs, last, cc).names
            self.assertEqual(EventName.pcmEnable in names, not alpha and tick == 6)
            self.assertEqual(EventName.buttonEnable in names, alpha and tick == 6)
            self.assertEqual(EventName.buttonCancel in names, tick in (7, 8))
            if tick == 6:
              cruise.initialize_v_cruise(cs, 40)
              cruise.update_v_cruise(cs, True, True)
              self.assertTrue(cruise.v_cruise_initialized)
              if not alpha:
                self.assertAlmostEqual(cruise.v_cruise_kph, 72.)
            last = cs

  def test_local_speed_buttons(self):
    for car in CAR:
      if car == MK4:
        continue
      with self.subTest(car=car):
        f = Chassis(car)
        cruise = VCruiseHelper(f.ci.CP)
        cruise.initialize_v_cruise(f.step(), 60)
        for signal, delta in (("AP_INCREASE_SPEED_COMMAND", 1), ("AP_DECREASE_SPEED_COMMAND", -1)):
          before = cruise.v_cruise_kph
          for value in (1, 0):
            cs = f.step({0xA1: {signal: value}})
            self.assertFalse(cs.buttonEnable)
            cruise.update_v_cruise(cs, True, True)
          self.assertEqual(cruise.v_cruise_kph, before + delta)
