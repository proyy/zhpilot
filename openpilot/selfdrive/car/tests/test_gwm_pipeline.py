"""In-process GWM controls replay. The only CAN endpoint is a compiled safety test library."""
from collections import defaultdict
import math
import unittest
from unittest.mock import Mock, patch

from opendbc.car import structs
from opendbc.car.gwm.tests.helpers import Chassis, DG, RAPTOR, engagement
from opendbc.car.gwm.values import CAR
from opendbc.safety.tests.libsafety import libsafety_py
from openpilot.cereal import messaging
from openpilot.selfdrive.car.card import Car
from openpilot.selfdrive.car.car_events import CarEvents, EventName
from openpilot.selfdrive.controls import controlsd
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.selfdrive.controls.radard import RadarD
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.pandad import can_capnp_to_list


class Messages(dict):
  def __init__(self):
    super().__init__()
    for name in ("selfdriveState", "controlsState", "modelV2", "vehicleParameters", "lateralDelay", "lateralTorqueParameters",
                 "longitudinalPlan", "carOutput", "driverMonitoringState"):
      self[name] = getattr(messaging.new_message(name), name)
    self["onroadEvents"] = []
    self.valid = defaultdict(bool)
    self.valid["modelV2"] = True
    self.alive = {"modelV2": True, "longitudinalPlan": True}
    self.logMonoTime = defaultdict(int)
    self.seen = {"modelV2": True}
    self.recv_frame = {"carState": 0}

  def all_checks(self, services=None):
    return services is None

  def send(self, name, event):
    self[name] = getattr(event, name)
    self.logMonoTime[name] = event.logMonoTime
    self.valid[name] = event.valid


class TestGwmPipeline(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.safety = libsafety_py.ffi.dlopen(libsafety_py._build_libsafety(release=True))

  def test_plan_to_actuators(self):
    for car in CAR:
      for alpha in (False, True):
        with self.subTest(car=car, alpha=alpha):
          self.drive(car, alpha)

  @staticmethod
  def make_controls(cp, sm):
    with patch.object(controlsd, "Params") as params, patch.object(messaging, "SubMaster", return_value=sm), \
         patch.object(messaging, "PubMaster", return_value=sm):
      params.return_value.get.return_value = cp.to_bytes()
      return controlsd.Controls()

  def test_invalid_prediction_and_stop_transition(self):
    for car in CAR:
      with self.subTest(car=car):
        f, sm = Chassis(car), Messages()
        controls = self.make_controls(f.ci.CP, sm)
        sm["carState"] = f.step()
        sm["selfdriveState"].enabled = sm["selfdriveState"].active = True
        sm["vehicleParameters"].steerRatio = f.ci.CP.steerRatio
        sm["vehicleParameters"].stiffnessFactor = 1.
        sm.valid["longitudinalPlan"] = True
        sm["longitudinalPlan"].aTarget = math.nan
        cc, _ = controls.state_control()
        self.assertTrue(cc.latActive)
        self.assertFalse(cc.longActive)
        sm["longitudinalPlan"].aTarget = 0.
        sm["longitudinalPlan"].shouldStop = True
        sm["modelV2"].action.desiredCurvature = math.inf
        cc, _ = controls.state_control()
        self.assertFalse(cc.latActive)
        self.assertTrue(cc.longActive)
        self.assertEqual(cc.actuators.longControlState, "stopping")
        sm["modelV2"].action.desiredCurvature = 0.
        sm.alive["modelV2"] = False
        cc, _ = controls.state_control()
        self.assertFalse(cc.latActive or cc.longActive)
        self.assertEqual(f.ci.apply(cc, f.now)[1], [])

  def drive(self, car, alpha, model=None):
    f = Chassis(car, alpha=alpha)
    cp = f.ci.CP
    cfg = cp.safetyConfigs[0]
    safety = self.safety
    self.assertEqual(safety.set_safety_hooks(cfg.safetyModel.raw, cfg.safetyParam), 0)
    safety.init_tests()
    sm = Messages()
    controls = self.make_controls(cp, sm)
    radar = f.ci.RadarInterface(cp)
    fusion = RadarD()
    planner = LongitudinalPlanner(cp, init_v=15.)
    events = CarEvents(cp)
    sm["vehicleParameters"].steerRatio = cp.steerRatio
    sm["vehicleParameters"].stiffnessFactor = 1.
    sm["lateralDelay"].lateralDelay = cp.steerActuatorDelay
    if model is None:
      m = sm["modelV2"]
      m.action.desiredCurvature = .001
      m.action.desiredAcceleration = .8
      lead = [{"prob": .99, "x": [21.52], "y": [0.], "v": [10.], "a": [0.] * len(ModelConstants.LEAD_T_IDXS),
                   "xStd": [1.], "yStd": [1.], "vStd": [1.]}, {"prob": 0.}]
      m.leadsV3 = lead
      m.velocity.x = [15.]
    else:
      sm["modelV2"] = model
    prev = structs.CarState()
    cc = structs.CarControl()
    sent = set()
    for tick in range(81):
      values = engagement(car, alpha, tick)
      if tick == 80:
        values[0xA1] = {"AP_CANCEL_COMMAND": 1}
      # 10 Hz forward target, 50 Hz command templates, 100 Hz control.
      skip = {0x12B, 0x143} if tick % 2 else set()
      if tick % 10:
        skip.add(0x2B8)
      elif car == DG:
        values[0x2B8] = {"PRIMARY_TARGET_DISTANCE": 20 - tick * .05, "PRIMARY_TARGET_STATUS_RAW": 1,
                         "PRIMARY_TARGET_LONGITUDINAL_SPEED_RAW": 160}
      if car == RAPTOR:
        distance = round(16 * (20 - tick * .05))
        values.setdefault(0x2AB, {}).update(OEM_TARGET_STATE=1, OEM_TARGET_RANGE_ECHO_RAW=distance >> 3)
        values[0x2B8] = {"OEM_TARGET_RANGE_RAW": distance, "OEM_TARGET_REL_SPEED_RAW": 4096 - 5 * 32, "OEM_TARGET_ID": 26}
      cs = f.step(values, skip=skip)
      cs.vCruise = 72.
      sm["carState"] = cs
      sm.recv_frame["carState"] += 1
      safety.set_timer(f.now // 1000)
      for addr, data, bus in f.frames:
        self.assertTrue(safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, bus, data)))
      names = events.update(cs, prev, cc).names
      if EventName.pcmEnable in names or EventName.buttonEnable in names:
        sm["selfdriveState"].enabled = sm["selfdriveState"].active = True
      if EventName.buttonCancel in names:
        sm["selfdriveState"].enabled = sm["selfdriveState"].active = False
      self.assertEqual(sm["selfdriveState"].enabled, safety.get_controls_allowed(), tick)
      tracks = radar.update([(f.now, f.frames)])
      if tracks is not None:
        fusion.update(sm, tracks)
        sm["radarState"] = fusion.radar_state
        planner.update(sm)
        planner.publish(sm, sm)
        self.assertTrue(math.isfinite(sm["longitudinalPlan"].aTarget))
        if model is None and tick > 30:
          self.assertTrue(sm["longitudinalPlan"].hasLead)
          self.assertEqual(sm["radarState"].leadOne.radar, car in (RAPTOR, DG))
          if alpha:
            self.assertLess(sm["longitudinalPlan"].aTarget, 0.)
      cc, state = controls.state_control()
      controls.publish(cc, state)
      out, frames = f.ci.apply(sm["carControl"], f.now)
      sm["carOutput"].actuatorsOutput = out
      for addr, data, bus in frames:
        self.assertTrue(6 <= tick < 80)
        self.assertTrue(safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, bus, data)), (tick, hex(addr)))
        self.assertEqual(safety.safety_fwd_hook(2, addr), -1)
        sent.add(addr)
      prev = cs
    self.assertEqual(sent, {0x12B, 0x143} if alpha else {0x12B})
    self.assertEqual(safety.safety_fwd_hook(2, 0x12B), 0)
    self.assertEqual(safety.safety_fwd_hook(2, 0x143), 0)

  def test_invalid_and_stale_control(self):
    for car in CAR:
      f = Chassis(car)
      cc = structs.CarControl(enabled=True, latActive=True, longActive=True)
      cc.actuators.accel = 1.
      cc.actuators.steeringAngleDeg = -20.
      for valid, age in [(False, 0), (True, 40_000_000), (True, -1), (True, 0)]:
        cs = f.step()
        worker = Mock(CI=f.ci, CP=f.ci.CP, initialized_prev=True)
        worker.sm.valid = {"carControl": valid}
        worker.sm.logMonoTime = {"carControl": 2_000_000_000 - age}
        f.ci.CC.frame = 0
        with patch("openpilot.selfdrive.car.card.REPLAY", False), patch("time.monotonic", return_value=2.0):
          Car.controls_update(worker, cs, cc)
        payload = worker.pm.send.call_args.args[1]
        frames = can_capnp_to_list([payload], "sendcan")[0][1]
        self.assertEqual(bool(frames), valid and age == 0)
