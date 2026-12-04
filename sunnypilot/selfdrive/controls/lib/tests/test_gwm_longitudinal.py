from types import SimpleNamespace

import pytest
from cereal import messaging
from opendbc.car import structs
from opendbc.car.gwm.interface import CarInterface
from opendbc.car.gwm.tests.test_gwm import fresh_inputs
from opendbc.car.gwm.values import CAR
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.longcontrol import LongControl, LongCtrlState
from openpilot.sunnypilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlannerSP


def planner_for(model, alpha=True):
  cp = CarInterface.get_params(model, {}, [], alpha, True, False)
  cp_sp = CarInterface.get_params_sp(cp, model, {}, [], alpha, True, False)
  return LongitudinalPlannerSP(cp, cp_sp, SimpleNamespace(dt=DT_MDL)), CarInterface(cp, cp_sp)


def messages():
  return {name: getattr(messaging.new_message(name), name)
          for name in ("carState", "carControl", "modelV2", "liveParameters", "radarState")}


def test_stop_margin_releases_without_reducing_tank_braking(monkeypatch):
  monkeypatch.setattr("openpilot.sunnypilot.selfdrive.controls.lib.longitudinal_planner.get_control_params",
                      lambda: {"accelResponse": 1., "brakeResponse": 1.})
  planner, interface = planner_for(CAR.GWM_TANK_500)
  planner.stop_margin.param_file = None
  planner.stop_margin.margin = 2.
  planner.turn_guard.param_file = None
  sm = messages()
  cs, model, control = sm["carState"], sm["modelV2"], sm["carControl"]
  cs.vEgo = 10.
  control.longActive = True
  model.position.x, model.velocity.x = [0., 16., 17.], [10., 0., 0.]
  for _ in range(20):
    planner.adjust_accel_target(sm, -1.2, True)
  assert planner.stop_margin.extra < -0.5

  lead = sm["radarState"].leadOne
  lead.status, lead.dRel = True, 6.
  cs.aEgo = -3.4
  pid = LongControl(interface.CP, interface.CP_SP)
  pid.long_control_state = LongCtrlState.pid
  cc = structs.CarControl(enabled=True, longActive=True)
  cs_out = interface.CS
  interface.update([])
  fresh_inputs(interface)
  cs_out.out.cruiseState.enabled = True
  brake_bytes = []
  for _ in range(12):
    target = planner.adjust_accel_target(sm, -3.4, True)
    assert target == -3.4
    limits = interface.get_pid_accel_limits(interface.CP, interface.CP_SP, cs.vEgo, 20.)
    cc.actuators.accel = float(pid.update(True, cs, target, False, limits))
    _, frames = interface.CC.update(cc, structs.CarControlSP(), cs_out, 0)
    brake_bytes.extend(data[13] for addr, data, _ in frames if addr == 0x143)
  assert brake_bytes == [48] * 6
  assert planner.stop_margin.extra == pytest.approx(0.)


@pytest.mark.parametrize("model", [CAR.GWM_TANK_500, CAR.GWM_HAVAL_RAPTOR_23_24])
def test_response_cannot_amplify_turn_cap(monkeypatch, model):
  monkeypatch.setattr("openpilot.sunnypilot.selfdrive.controls.lib.longitudinal_planner.get_control_params",
                      lambda: {"accelResponse": 1.25, "brakeResponse": 1.})
  planner, _ = planner_for(model)
  planner.turn_guard.param_file = None
  planner.turn_guard.enabled = True
  sm = messages()
  sm["carState"].vEgo = 5.
  sm["carControl"].longActive = True
  assert planner.adjust_accel_target(sm, 1., False) == 1.25
  sm["carState"].steeringAngleDeg = 45.
  trajectory = sm["modelV2"]
  trajectory.orientationRate.t, trajectory.orientationRate.z = [0., 1.], [0.15, 0.15]
  trajectory.velocity.x = [5., 5.]
  assert planner.adjust_accel_target(sm, 1., False) == 1.
  assert planner.adjust_accel_target(sm, -3.4, False) == -3.4
  sm["carState"].gasPressed = True
  planner.adjust_accel_target(sm, 1., False)
  assert not planner.turn_guard.turn
  alpha_off, _ = planner_for(model, alpha=False)
  assert alpha_off.adjust_accel_target({}, 0.8, True) == 0.8
