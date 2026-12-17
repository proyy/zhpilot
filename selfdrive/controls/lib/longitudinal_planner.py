#!/usr/bin/env python3
import math
import time
import numpy as np

import cereal.messaging as messaging
from opendbc.car.interfaces import ACCEL_MIN, ACCEL_MAX
from openpilot.common.constants import CV
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import LongitudinalMpc, LongitudinalPlanSource
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import T_IDXS as T_IDXS_MPC
from openpilot.selfdrive.controls.lib.drive_helpers import CONTROL_N, get_accel_from_plan
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX, V_CRUISE_UNSET
from openpilot.common.swaglog import cloudlog
from openpilot.common.zhpilot_app_params import get_control_params, report_longitudinal_runtime

from openpilot.sunnypilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlannerSP
from openpilot.common.zhpilot_driving import ModelStopIntent, planned_stop
from openpilot.common.zhpilot_green_start import green_launch_model_intent, front_clear_within_5m
from openpilot.common.zhpilot_stop_and_go import ModelStopBrakeGuard, LeadFollowRelease
from openpilot.common.zhpilot_candidate4 import stop_distance_policy, CruiseRecovery, map_speed_target
from openpilot.sunnypilot.selfdrive.controls.lib.turn_guard import TurnGuard

A_CRUISE_MAX_VALS = [1.6, 1.2, 0.8, 0.6]
A_CRUISE_MAX_BP = [0., 10.0, 25., 40.]
CONTROL_N_T_IDX = ModelConstants.T_IDXS[:CONTROL_N]
ALLOW_THROTTLE_THRESHOLD = 0.4
MIN_ALLOW_THROTTLE_SPEED = 2.5

# Lookup table for turns
_A_TOTAL_MAX_V = [1.7, 3.2]
_A_TOTAL_MAX_BP = [20., 40.]

def get_max_accel(v_ego):
  return np.interp(v_ego, A_CRUISE_MAX_BP, A_CRUISE_MAX_VALS)


def follow_accel_gain(gain, v_ego, has_lead):
  # At parking-lot speeds the planner already sized the request for the gap.
  # Blend back to the driver's normal response over the MPC gap transition.
  if not has_lead:
    return gain
  blend = min(1., max(0., (v_ego - 2.) / 3.))
  return 1. + (gain - 1.) * blend

def get_coast_accel(pitch):
  return np.sin(pitch) * -5.65 - 0.3  # fitted from data using xx/projects/allow_throttle/compute_coast_accel.py

def limit_accel_in_turns(v_ego, angle_steers, a_target, CP):
  """
  This function returns a limited long acceleration allowed, depending on the existing lateral acceleration
  this should avoid accelerating when losing the target in turns
  """
  # FIXME: This function to calculate lateral accel is incorrect and should use the VehicleModel
  # The lookup table for turns should also be updated if we do this
  a_total_max = np.interp(v_ego, _A_TOTAL_MAX_BP, _A_TOTAL_MAX_V)
  a_y = v_ego ** 2 * angle_steers * CV.DEG_TO_RAD / (CP.steerRatio * CP.wheelbase)
  a_x_allowed = math.sqrt(max(a_total_max ** 2 - a_y ** 2, 0.))

  return [a_target[0], min(a_target[1], a_x_allowed)]


class LongitudinalPlanner(LongitudinalPlannerSP):
  def __init__(self, CP, CP_SP, init_v=0.0, init_a=0.0, dt=DT_MDL):
    self.CP = CP
    self.mpc = LongitudinalMpc(dt=dt)
    LongitudinalPlannerSP.__init__(self, self.CP, CP_SP, self.mpc)
    self.fcw = False
    self.dt = dt
    self.allow_throttle = True

    self.a_desired = init_a
    self.v_desired_filter = FirstOrderFilter(init_v, 2.0, self.dt)
    self.prev_accel_clip = [ACCEL_MIN, ACCEL_MAX]
    self.output_a_target = 0.0
    self.output_should_stop = False

    self.v_desired_trajectory = np.zeros(CONTROL_N)
    self.a_desired_trajectory = np.zeros(CONTROL_N)
    self.j_desired_trajectory = np.zeros(CONTROL_N)
    self.cruise_recovery = CruiseRecovery(dt=self.dt)
    self.stop_intent_latched = False
    self.stop_release_time = 0.0
    self.green_launch_permit = False
    self.model_stop_intent = ModelStopIntent(dt=self.dt)
    self.model_stop_brake_guard = ModelStopBrakeGuard(dt=self.dt)
    self.lead_follow_release = LeadFollowRelease(dt=self.dt)
    self.turn_guard = TurnGuard(CP, dt=self.dt)
    self.last_follow_log = -float('inf')
    self.last_invalid_plan_log = -float('inf')

  @staticmethod
  def parse_model(model_msg):
    if (len(model_msg.position.x) == ModelConstants.IDX_N and
      len(model_msg.velocity.x) == ModelConstants.IDX_N and
      len(model_msg.acceleration.x) == ModelConstants.IDX_N):
      x = np.interp(T_IDXS_MPC, ModelConstants.T_IDXS, model_msg.position.x)
      v = np.interp(T_IDXS_MPC, ModelConstants.T_IDXS, model_msg.velocity.x)
      a = np.interp(T_IDXS_MPC, ModelConstants.T_IDXS, model_msg.acceleration.x)
      j = np.zeros(len(T_IDXS_MPC))
    else:
      x = np.zeros(len(T_IDXS_MPC))
      v = np.zeros(len(T_IDXS_MPC))
      a = np.zeros(len(T_IDXS_MPC))
      j = np.zeros(len(T_IDXS_MPC))
    if len(model_msg.meta.disengagePredictions.gasPressProbs) > 1:
      throttle_prob = model_msg.meta.disengagePredictions.gasPressProbs[1]
    else:
      throttle_prob = 1.0
    return x, v, a, j, throttle_prob

  def update(self, sm):
    LongitudinalPlannerSP.update(self, sm)

    if len(sm['carControl'].orientationNED) == 3:
      accel_coast = get_coast_accel(sm['carControl'].orientationNED[1])
    else:
      accel_coast = ACCEL_MAX

    v_ego = sm['carState'].vEgo
    app_tuning = get_control_params('plannerd') if self.CP.brand == 'gwm' else None
    v_cruise_kph = min(sm['carState'].vCruise, V_CRUISE_MAX)
    v_cruise = v_cruise_kph * CV.KPH_TO_MS
    v_cruise_initialized = sm['carState'].vCruise != V_CRUISE_UNSET

    long_control_off = sm['controlsState'].longControlState == LongCtrlState.off
    force_slow_decel = sm['controlsState'].forceDecel

    # Reset current state when not engaged, or user is controlling the speed
    reset_state = long_control_off if self.CP.openpilotLongitudinalControl else not sm['selfdriveState'].enabled
    # PCM cruise speed may be updated a few cycles later, check if initialized
    reset_state = reset_state or not v_cruise_initialized

    # No change cost when user is controlling the speed, or when standstill
    prev_accel_constraint = not (reset_state or sm['carState'].standstill)

    accel_clip = [ACCEL_MIN, get_max_accel(v_ego)]
    if app_tuning:
      accel_clip[1] = min(ACCEL_MAX, accel_clip[1] * app_tuning['accelResponse'])
    steer_angle_without_offset = sm['carState'].steeringAngleDeg - sm['liveParameters'].angleOffsetDeg
    accel_clip = limit_accel_in_turns(v_ego, steer_angle_without_offset, accel_clip, self.CP)

    if reset_state:
      self.stop_intent_latched = False
      self.stop_release_time = 0.0
      self.green_launch_permit = False
      self.lead_follow_release.reset()
      self.v_desired_filter.x = v_ego
      # Clip aEgo to cruise limits to prevent large accelerations when becoming active
      self.a_desired = np.clip(sm['carState'].aEgo, accel_clip[0], accel_clip[1])

    # Prevent divergence, smooth in current v_ego
    self.v_desired_filter.x = max(0.0, self.v_desired_filter.update(v_ego))
    _, _, _, _, throttle_prob = self.parse_model(sm['modelV2'])
    # Don't clip at low speeds since throttle_prob doesn't account for creep
    self.allow_throttle = throttle_prob > ALLOW_THROTTLE_THRESHOLD or v_ego <= MIN_ALLOW_THROTTLE_SPEED

    if not self.allow_throttle:
      clipped_accel_coast = max(accel_coast, accel_clip[0])
      clipped_accel_coast_interp = np.interp(v_ego, [MIN_ALLOW_THROTTLE_SPEED, MIN_ALLOW_THROTTLE_SPEED*2], [accel_clip[1], clipped_accel_coast])
      accel_clip[1] = min(accel_clip[1], clipped_accel_coast_interp)

    # Get new v_cruise and a_desired from Smart Cruise Control and Speed Limit Assist
    v_cruise, self.a_desired = LongitudinalPlannerSP.update_targets(self, sm, self.v_desired_filter.x, self.a_desired, v_cruise)

    if app_tuning:
      gps_service=self.resolver._gps_location_service
      now_boot=time.clock_gettime_ns(time.CLOCK_BOOTTIME)
      v_cruise=map_speed_target(v_cruise, sm['liveMapDataSP'].speedLimit,
        enabled=app_tuning['cruiseUseMapSpeed'], map_valid=bool(sm.valid['liveMapDataSP'] and sm['liveMapDataSP'].speedLimitValid),
        message_age=(now_boot-sm.logMonoTime['liveMapDataSP'])/1e9,
        gps_age=time.time()-sm[gps_service].unixTimestampMillis/1000.,
        has_fix=bool(sm.valid[gps_service] and sm[gps_service].hasFix))
      self.output_v_target=min(self.output_v_target,v_cruise)

    if force_slow_decel:
      v_cruise = 0.0

    self.mpc.set_weights(prev_accel_constraint, personality=sm['selfdriveState'].personality)
    self.mpc.set_cur_state(self.v_desired_filter.x, self.a_desired)
    stop_gap = stop_distance_policy(app_tuning)['rawStopTargetMeters'] if app_tuning else 3.0
    self.mpc.update(sm['radarState'], v_cruise, personality=sm['selfdriveState'].personality,
                    stop_distance=stop_gap,
                    moving_distance=app_tuning[{0: 'followAggressiveMeters', 1: 'followStandardMeters', 2: 'followRelaxedMeters'}[
                      sm['selfdriveState'].personality.raw]] if app_tuning and app_tuning['followDistanceEnabled'] else None)

    self.v_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.v_solution)
    self.a_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.a_solution)
    self.j_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC[:-1], self.mpc.j_solution)

    # TODO counter is only needed because radar is glitchy, remove once radar is gone
    self.fcw = self.mpc.crash_cnt > 2 and not sm['carState'].standstill
    if self.fcw:
      cloudlog.info("FCW triggered")

    # Interpolate 0.05 seconds and save as starting point for next iteration
    a_prev = self.a_desired
    self.a_desired = float(np.interp(self.dt, CONTROL_N_T_IDX, self.a_desired_trajectory))
    self.v_desired_filter.x = self.v_desired_filter.x + self.dt * (self.a_desired + a_prev) / 2.0

    action_t =  self.CP.longitudinalActuatorDelay + DT_MDL
    output_a_target_mpc, output_should_stop_mpc = get_accel_from_plan(self.v_desired_trajectory, self.a_desired_trajectory, CONTROL_N_T_IDX,
                                                                        action_t=action_t, vEgoStopping=self.CP.vEgoStopping)
    output_a_target_e2e = sm['modelV2'].action.desiredAcceleration
    output_should_stop_e2e = sm['modelV2'].action.shouldStop

    model_stop_assist = self.model_stop_intent.update(
      bool(app_tuning and app_tuning['modelStopAssist'] and not reset_state), sm.all_checks(['modelV2']),
      planned_stop(sm['modelV2'].velocity.x, sm['modelV2'].position.x), v_ego)
    if self.is_e2e(sm) or model_stop_assist:
      output_a_target = min(output_a_target_e2e, output_a_target_mpc)
      self.output_should_stop = output_should_stop_e2e or output_should_stop_mpc
      if output_a_target < output_a_target_mpc:
        self.mpc.source = LongitudinalPlanSource.e2e
    else:
      output_a_target = output_a_target_mpc
      self.output_should_stop = output_should_stop_mpc

    # A green-light model event can release a prior visual stop latch only
    # after sustained forward intent, fresh vehicle data, no detected lead,
    # no driver override, and MPC clearance. It never commands fixed throttle.
    model = sm['modelV2']
    car = sm['carState']
    lead_one, lead_two = sm['radarState'].leadOne, sm['radarState'].leadTwo
    front_clear_5m = front_clear_within_5m((lead_one, lead_two), model.leadsV3)
    follow_go = self.lead_follow_release.update(
      lead_one, fresh=sm.all_checks(['modelV2', 'radarState', 'carState', 'carControl', 'controlsState']),
      long_active=bool(self.CP.brand == 'gwm' and not self.CP.radarUnavailable and sm['carControl'].longActive),
      standstill=car.standstill, driver_override=car.brakePressed or car.gasPressed or force_slow_decel,
      model_stop=model.action.shouldStop, model_accel=model.action.desiredAcceleration,
      path_end=model.position.x[-1] if len(model.position.x) else float('nan'),
      mpc_stop=output_should_stop_mpc, mpc_accel=output_a_target_mpc,
      front_clear=front_clear_within_5m((lead_one, lead_two), model.leadsV3, clearance=3.0),
      stop_distance=stop_gap)
    green_go = green_launch_model_intent(
      enabled=self.e2e_alerts_helper.green_light_alert_enabled,
      fresh=sm.all_checks(['modelV2', 'carState', 'carControl', 'controlsState', 'radarState', 'selfdriveState']),
      stop_seen=self.e2e_alerts_helper.model_stop_seen,
      should_stop=model.action.shouldStop,
      desired_accel=model.action.desiredAcceleration,
      path_end=model.position.x[-1] if len(model.position.x) else float('nan'),
      front_clear_5m=front_clear_5m, standstill=car.standstill, can_valid=car.canValid,
      driver_override=car.brakePressed or car.gasPressed,
      long_active=sm['carControl'].longActive,
      experimental=sm['selfdriveState'].experimentalMode,
      force_decel=force_slow_decel, cruise_ahead=v_cruise > v_ego + .5)
    if self.stop_intent_latched and self.e2e_alerts_helper.green_light_alert and green_go:
      self.green_launch_permit = True
    elif not green_go:
      self.green_launch_permit = False

    if self.output_should_stop:
      self.stop_intent_latched = True
      self.stop_release_time = 0.0
    elif self.stop_intent_latched:
      waiting_for_model_green = (self.e2e_alerts_helper.green_light_alert_enabled and
                                 self.e2e_alerts_helper.model_stop_seen and
                                 sm['carControl'].longActive and sm['selfdriveState'].experimentalMode)
      if follow_go or (self.green_launch_permit and green_go and not output_should_stop_mpc):
        self.stop_intent_latched = False
        self.green_launch_permit = False
        self.stop_release_time = 0.0
      elif waiting_for_model_green:
        # The alert helper has already applied the configurable 1–3 s delay.
        self.stop_release_time = 0.0
      else:
        stable_go = (sm.all_checks(['modelV2', 'carState', 'controlsState']) and
                     not model.action.shouldStop and model.action.desiredAcceleration > .05 and
                     len(model.position.x) > 0 and model.position.x[-1] > 25. and
                     v_cruise > v_ego + .5 and not force_slow_decel)
        self.stop_release_time = min(.3, self.stop_release_time + self.dt) if stable_go else 0.0
        if self.stop_release_time >= .3 - 1e-6:
          self.stop_intent_latched = False
          self.stop_release_time = 0.0
    self.output_should_stop = bool(self.output_should_stop or self.stop_intent_latched)

    no_lead = False
    if app_tuning:
      model=sm['modelV2']
      no_lead=not(sm['radarState'].leadOne.status or sm['radarState'].leadTwo.status) and len(model.leadsV3)>=2 and all(lead.prob<.3 for lead in (model.leadsV3[0],model.leadsV3[1]))
      output_a_target=self.cruise_recovery.update(output_a_target, output_a_target_mpc,
        enabled=app_tuning['cruiseClearRoadAssist'], valid=sm.all_checks(['modelV2','radarState','carState','controlsState']) and sm['carState'].canValid,
        active=sm['carControl'].longActive and not force_slow_decel, no_lead=no_lead,
        model_accel=output_a_target_e2e, should_stop=self.output_should_stop,
        allow_throttle=self.allow_throttle and throttle_prob>.8, speed=v_ego, target_speed=v_cruise,
        curve=self.scc.vision.is_active or self.scc.map.is_active or not math.isfinite(sm['controlsState'].curvature) or abs(sm['controlsState'].curvature)*v_ego**2>.5)

    # Sunnypilot turn guard: cap positive acceleration around sharp turns when
    # there is no lead or the lead was just lost. Disabled unless its param is set.
    try:
      cs = sm['carState']
      steer = cs.steeringAngleDeg - sm['liveParameters'].angleOffsetDeg
      output_a_target = self.turn_guard.update(
        v_ego, output_a_target, steer, sm['radarState'].leadOne, sm['modelV2'],
        sm['carControl'].longActive, cs.gasPressed)
    except Exception:
      cloudlog.exception("turn_guard failed")

    for idx in range(2):
      accel_clip[idx] = np.clip(accel_clip[idx], self.prev_accel_clip[idx] - 0.05, self.prev_accel_clip[idx] + 0.05)
    if app_tuning:
      # Apply response once, in the planner, so planned and displayed targets
      # agree with the controller. Never boost acceleration through turn/stop caps.
      if output_a_target < 0:
        output_a_target *= app_tuning['brakeResponse']
      elif not (self.scc.vision.is_active or self.scc.map.is_active or self.turn_guard.active or model_stop_assist):
        output_a_target *= follow_accel_gain(app_tuning['accelResponse'], v_ego, lead_one.status or lead_two.status)
    if app_tuning:
      model_age = (time.clock_gettime_ns(time.CLOCK_BOOTTIME)-sm.logMonoTime['modelV2'])/1e9
      output_a_target = self.model_stop_brake_guard.update(
        output_a_target, enabled=not reset_state and (self.is_e2e(sm) or model_stop_assist),
        fresh=sm.all_checks(['modelV2', 'carState']) and car.canValid and 0 <= model_age <= .3,
        speed=max(0.0, v_ego), stop_distance=planned_stop(model.velocity.x, model.position.x),
        delay=self.CP.longitudinalActuatorDelay+max(0.0, model_age), maximum_decel=abs(accel_clip[0]))
    # The model's stop intent and its acceleration estimate can briefly
    # disagree (observed in the extracted logs). Never publish positive
    # acceleration while the same plan still requests a stop.
    if self.output_should_stop:
      output_a_target = min(output_a_target, 0.0)
    self.output_a_target = np.clip(output_a_target, accel_clip[0], accel_clip[1])
    self.prev_accel_clip = accel_clip
    if (app_tuning and car.standstill and sm['carControl'].longActive and
        lead_one.status and time.monotonic() - self.last_follow_log >= 1.0):
      self.last_follow_log = time.monotonic()
      cloudlog.info(dict(event="gwm_follow_hold", track=int(lead_one.radarTrackId),
                         distance=float(lead_one.dRel), relativeSpeed=float(lead_one.vRel),
                         goal=float(stop_gap), mpcStop=bool(output_should_stop_mpc),
                         mpcAccel=float(output_a_target_mpc), modelStop=bool(model.action.shouldStop),
                         modelAccel=float(model.action.desiredAcceleration),
                         pathEnd=float(model.position.x[-1]) if len(model.position.x) else None,
                         followRelease=bool(follow_go), hold=bool(self.output_should_stop),
                         targetAccel=float(self.output_a_target)))
    release_reason = ('前车驶离、模型与MPC允许：释放跟停锁存' if follow_go else
                      'MPC仍要求停车' if output_should_stop_mpc else
                      '模型仍请求停车或未给出正向加速度' if model.action.shouldStop or model.action.desiredAcceleration <= .05 else
                      '车辆/模型数据无效或过期' if not sm.all_checks(['modelV2', 'carState', 'controlsState', 'radarState']) else
                      '检测到前车或目标' if not no_lead else
                      '驾驶员覆盖/巡航目标不高于当前车速' if car.brakePressed or car.gasPressed or v_cruise <= v_ego + .5 else
                      '等待模型通行意图达到设定时间' if not self.green_launch_permit else
                      '原生规划已允许释放')
    report_longitudinal_runtime(dict(stopRequest=bool(self.output_should_stop), mpcStop=bool(output_should_stop_mpc),
      modelStop=bool(model.action.shouldStop), modelAcceleration=round(float(model.action.desiredAcceleration), 3),
      modelForwardPathMeters=round(float(model.position.x[-1]), 2) if len(model.position.x) else 0.,
      greenModelAlert=bool(self.e2e_alerts_helper.green_light_alert), greenLaunchPermit=bool(self.green_launch_permit),
      greenGateSatisfied=bool(green_go), responseSeconds=float(app_tuning['greenLightResponseSeconds']) if app_tuning else 1.0,
      leadFollowRelease=bool(follow_go), stopBrakeGuardActive=bool(self.model_stop_brake_guard.active),
      stopBrakeRequiredDecel=round(float(self.model_stop_brake_guard.required_decel), 3),
      stopLatched=bool(self.stop_intent_latched), hasLead=bool(lead_one.status or lead_two.status),
      targetAcceleration=round(float(self.output_a_target), 3), releaseReason=release_reason))

  def publish(self, sm, pm):
    plan_send = messaging.new_message('longitudinalPlan')

    plan_send.valid = sm.all_checks(service_list=['carState', 'controlsState', 'selfdriveState', 'radarState'])

    longitudinalPlan = plan_send.longitudinalPlan
    longitudinalPlan.modelMonoTime = sm.logMonoTime['modelV2']
    longitudinalPlan.processingDelay = (plan_send.logMonoTime - longitudinalPlan.modelMonoTime) / 1e9
    longitudinalPlan.solverExecutionTime = self.mpc.solve_time

    longitudinalPlan.speeds = self.v_desired_trajectory.tolist()
    longitudinalPlan.accels = self.a_desired_trajectory.tolist()
    longitudinalPlan.jerks = self.j_desired_trajectory.tolist()

    longitudinalPlan.hasLead = sm['radarState'].leadOne.status
    longitudinalPlan.longitudinalPlanSource = self.mpc.source
    longitudinalPlan.fcw = self.fcw

    longitudinalPlan.aTarget = float(self.output_a_target)
    longitudinalPlan.shouldStop = bool(self.output_should_stop)
    longitudinalPlan.allowBrake = True
    longitudinalPlan.allowThrottle = bool(self.allow_throttle)

    pm.send('longitudinalPlan', plan_send)

    now = time.monotonic()
    if self.CP.brand == 'gwm' and not plan_send.valid and now - self.last_invalid_plan_log >= 1.0:
      self.last_invalid_plan_log = now
      inputs = ('carState', 'controlsState', 'selfdriveState', 'radarState')
      cloudlog.warning(dict(event="gwm_invalid_longitudinal_plan",
                            invalid=[s for s in inputs if not sm.valid[s]],
                            missing=[s for s in inputs if not sm.alive[s]],
                            slow=[s for s in inputs if not sm.freq_ok[s]],
                            messageMonoNs=[int(sm.logMonoTime[s]) for s in inputs],
                            planMonoNs=int(plan_send.logMonoTime)))

    self.publish_longitudinal_plan_sp(sm, pm)
