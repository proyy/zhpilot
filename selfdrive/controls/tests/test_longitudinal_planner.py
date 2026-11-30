from types import SimpleNamespace

from cereal import messaging
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.values import CAR
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner


def test_plan_latency_uses_seconds(monkeypatch):
  cp = CarInterface.get_non_essential_params(CAR.GWM_TANK_500)
  cp_sp = CarInterface.get_non_essential_params_sp(cp, CAR.GWM_TANK_500)
  planner = LongitudinalPlanner(cp, cp_sp)
  sm = messaging.SubMaster(['carState', 'controlsState', 'selfdriveState', 'radarState', 'modelV2'])
  # One pair of device timestamps from the Nov 20 route.
  sm.logMonoTime['modelV2'] = 6_231_342_551_190
  msg = messaging.new_message('longitudinalPlan')
  msg.logMonoTime = 6_231_357_496_411
  messages = {}
  monkeypatch.setattr(messaging, 'new_message', lambda service: msg)
  monkeypatch.setattr(planner, 'publish_longitudinal_plan_sp', lambda sm, pm: None)
  planner.publish(sm, SimpleNamespace(send=messages.__setitem__))
  assert messages == {'longitudinalPlan': msg}
  assert msg.longitudinalPlan.modelMonoTime == sm.logMonoTime['modelV2']
  assert abs(msg.longitudinalPlan.processingDelay - 0.014945221) < 1e-8
