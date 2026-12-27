"""GWM input events across the opendbc and openpilot 1.0 boundary."""
import unittest

from opendbc.car import structs
from opendbc.car.gwm.tests.helpers import Chassis, DG, MK4, engagement
from opendbc.car.gwm.values import CAR
from openpilot.selfdrive.car.car_events import CarEvents, EventName
from openpilot.selfdrive.car.cruise import VCruiseHelper
from openpilot.selfdrive.selfdrived.events import Events
from openpilot.selfdrive.selfdrived.selfdrived import SelfdriveD


class TestGwmEvents(unittest.TestCase):
  def test_dg_stock_cruise_confirmation(self):
    sd = SelfdriveD.__new__(SelfdriveD)
    sd.CP = Chassis(DG, alpha=False).ci.CP
    sd.enabled = False
    sd.cruise_mismatch_counter = 0
    sd.events = Events()
    cs = structs.CarState(canValid=True)
    cs.cruiseState.enabled = True
    for i in range(1, 602):
      sd.events.clear()
      sd._update_cruise_mismatch(cs)
      self.assertEqual(EventName.gwmCruiseStillActive in sd.events.names, i > 50)
      self.assertEqual(EventName.cruiseMismatch in sd.events.names, i > 600)
    for valid, active, enabled in ((False, True, False), (True, False, False), (True, True, True)):
      cs.canValid, cs.cruiseState.enabled, sd.enabled = valid, active, enabled
      sd.events.clear()
      sd._update_cruise_mismatch(cs)
      self.assertNotIn(EventName.gwmCruiseStillActive, sd.events.names)
    self.assertEqual(sd.cruise_mismatch_counter, 0)

  def test_dg_eps_inhibit_in_batch_needs_new_cruise_edge(self):
    f = Chassis(DG, alpha=False)
    events = CarEvents(f.ci.CP)
    cc = structs.CarControl(enabled=True, latActive=True)
    f.step()
    active = {0x2AB: {"ACC_MODE_STATE": 8}}
    last = f.step(active)
    for addr, samples in ((0x162, [{"EPS_LKA_TORQUE_DELIVERED_STATUS": s, "EPS_LKA_TORQUE_DELIVERED_VALID": 1} for s in (2, 1)]),
                          (0xA1, [{"STEERING_ANGLE_SENSOR_STATUS": s} for s in (1, 0)])):
      f.now += 10_000_000
      cs = f.ci.update([(f.now, [f.packer.make_can_msg(addr, 0, values) for values in samples])])
      self.assertTrue(cs.steeringDisengage)
      self.assertIn(EventName.gwmSteeringInhibited, events.update(cs, last, cc).names)
      self.assertFalse(f.ci.apply(cc, f.now)[1])
      held = f.step(active)
      self.assertTrue(held.blockPcmEnable)
      self.assertFalse(f.ci.apply(cc, f.now)[1])
      self.assertNotIn(EventName.pcmEnable, events.update(held, cs, cc).names)
      standby = f.step()
      last = f.step(active)
      self.assertIn(EventName.pcmEnable, events.update(last, standby, cc).names)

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
