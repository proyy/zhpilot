#!/usr/bin/env python3
import math
import time
from numbers import Number

from cereal import car, log
import cereal.messaging as messaging
from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.zhpilot_app_params import get_control_params
from openpilot.common.zhpilot_grade import GradeCompensation
from openpilot.common.zhpilot_driving import LaneCenterCorrection, positive_accel_output
from openpilot.common.zhpilot_stopped_steering import StoppedSteeringGuard
from openpilot.common.realtime import config_realtime_process, DT_CTRL, Priority, Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.system.hardware import DRIVER_CAMERA_AVAILABLE

from opendbc.car.car_helpers import interfaces
from opendbc.car.vehicle_model import VehicleModel
from openpilot.selfdrive.controls.lib.drive_helpers import clip_curvature
from openpilot.selfdrive.controls.lib.latcontrol import LatControl
from openpilot.selfdrive.controls.lib.latcontrol_pid import LatControlPID
from openpilot.selfdrive.controls.lib.latcontrol_angle import LatControlAngle, STEER_ANGLE_SATURATION_THRESHOLD
from openpilot.selfdrive.controls.lib.latcontrol_torque import LatControlTorque
from openpilot.selfdrive.controls.lib.longcontrol import LongControl
from openpilot.selfdrive.modeld.modeld import LAT_SMOOTH_SECONDS
from openpilot.selfdrive.locationd.helpers import PoseCalibrator, Pose

from openpilot.sunnypilot.selfdrive.controls.controlsd_ext import ControlsExt

State = log.SelfdriveState.OpenpilotState
LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection

ACTUATOR_FIELDS = tuple(car.CarControl.Actuators.schema.fields.keys())


class Controls(ControlsExt):
  def __init__(self) -> None:
    self.params = Params()
    cloudlog.info("controlsd is waiting for CarParams")
    self.CP = messaging.log_from_bytes(self.params.get("CarParams", block=True), car.CarParams)
    cloudlog.info("controlsd got CarParams")

    # Initialize sunnypilot controlsd extension and base model state
    ControlsExt.__init__(self, self.CP, self.params)

    self.CI = interfaces[self.CP.carFingerprint](self.CP, self.CP_SP)

    self.sm = messaging.SubMaster(['liveDelay', 'liveParameters', 'liveTorqueParameters', 'modelV2', 'selfdriveState',
                                   'liveCalibration', 'livePose', 'longitudinalPlan', 'lateralManeuverPlan', 'carState', 'carOutput',
                                   'onroadEvents', 'driverAssistance'] + self.sm_services_ext + (['driverMonitoringState'] if DRIVER_CAMERA_AVAILABLE else []),
                                  poll='selfdriveState')
    self.pm = messaging.PubMaster(['carControl', 'controlsState'] + self.pm_services_ext)

    self.steer_limited_by_safety = False
    self.curvature = 0.0
    self.desired_curvature = 0.0
    self.lane_center_correction = LaneCenterCorrection()
    self.stopped_steering_guard = StoppedSteeringGuard(DT_CTRL)
    self.grade_compensation = GradeCompensation()
    self._grade_request = {}

    self.pose_calibrator = PoseCalibrator()
    self.calibrated_pose: Pose | None = None

    self.LoC = LongControl(self.CP, self.CP_SP)
    self.VM = VehicleModel(self.CP)
    self.LaC: LatControl
    if self.CP.steerControlType == car.CarParams.SteerControlType.angle:
      self.LaC = LatControlAngle(self.CP, self.CP_SP, self.CI, DT_CTRL)
    elif self.CP.lateralTuning.which() == 'pid':
      self.LaC = LatControlPID(self.CP, self.CP_SP, self.CI, DT_CTRL)
    elif self.CP.lateralTuning.which() == 'torque':
      self.LaC = LatControlTorque(self.CP, self.CP_SP, self.CI, DT_CTRL)

    self.LaC = ControlsExt.initialize_lateral_control(self, self.LaC, self.CI, DT_CTRL)

  def update(self):
    self.sm.update(15)
    if self.sm.updated["liveCalibration"]:
      self.pose_calibrator.feed_live_calib(self.sm['liveCalibration'])
    if self.sm.updated["livePose"]:
      device_pose = Pose.from_live_pose(self.sm['livePose'])
      self.calibrated_pose = self.pose_calibrator.build_calibrated_pose(device_pose)

  def state_control(self):
    CS = self.sm['carState']

    # Update VehicleModel
    lp = self.sm['liveParameters']
    x = max(lp.stiffnessFactor, 0.1)
    sr = max(lp.steerRatio, 0.1)
    self.VM.update_params(x, sr)

    steer_angle_without_offset = math.radians(CS.steeringAngleDeg - lp.angleOffsetDeg)
    self.curvature = -self.VM.calc_curvature(steer_angle_without_offset, CS.vEgo, lp.roll)

    # Update Torque Params
    if self.CP.lateralTuning.which() == 'torque':
      torque_params = self.sm['liveTorqueParameters']
      if self.sm.all_checks(['liveTorqueParameters']) and torque_params.useParams:
        self.LaC.update_live_torque_params(torque_params.latAccelFactorFiltered, torque_params.latAccelOffsetFiltered,
                                           torque_params.frictionCoefficientFiltered)

        self.LaC.extension.update_limits()

      self.LaC.extension.update_model_v2(self.sm['modelV2'])

      self.LaC.extension.update_lateral_lag(self.lat_delay)

    long_plan = self.sm['longitudinalPlan']
    model_v2 = self.sm['modelV2']

    CC = car.CarControl.new_message()
    CC.enabled = self.sm['selfdriveState'].enabled

    # Check which actuators can be enabled
    standstill = abs(CS.vEgo) <= max(self.CP.minSteerSpeed, 0.3) or CS.standstill

    # Get which state to use for active lateral control
    _lat_active = self.get_lat_active(self.sm)

    CC.latActive = _lat_active and not CS.steerFaultTemporary and not CS.steerFaultPermanent and \
                   (not standstill or self.CP.steerAtStandstill)
    if self.CP.brand == 'gwm':
      # The GWM interface permits steerAtStandstill. Suppress model/roll/friction
      # torque at a stop, reset the lateral controller below, and re-arm with
      # speed hysteresis. Longitudinal hold/launch and engagement stay separate.
      CC.latActive = self.stopped_steering_guard.update(CS.vEgo, CS.standstill,
        enabled=CC.latActive, valid=CS.canValid)
    CC.longActive = CC.enabled and not any(e.overrideLongitudinal for e in self.sm['onroadEvents']) and \
                    (self.CP.openpilotLongitudinalControl or not self.CP_SP.pcmCruiseSpeed)

    actuators = CC.actuators
    actuators.longControlState = self.LoC.long_control_state

    # Enable blinkers while lane changing
    if model_v2.meta.laneChangeState != LaneChangeState.off:
      CC.leftBlinker = model_v2.meta.laneChangeDirection == LaneChangeDirection.left
      CC.rightBlinker = model_v2.meta.laneChangeDirection == LaneChangeDirection.right

    if not CC.latActive:
      self.LaC.reset()
    if not CC.longActive:
      self.LoC.reset()

    # accel PID loop
    pid_accel_limits = self.CI.get_pid_accel_limits(self.CP, self.CP_SP, CS.vEgo, CS.vCruise * CV.KPH_TO_MS)
    accel_target = long_plan.aTarget
    actuators.accel = float(self.LoC.update(CC.longActive, CS, accel_target, long_plan.shouldStop, pid_accel_limits))
    if self.CP.brand == 'gwm':
      gain = get_control_params('controlsd')['gasResponse'] if accel_target > 0. and not long_plan.shouldStop else 1.
      actuators.accel = positive_accel_output(actuators.accel, gain, pid_accel_limits[1])

    # Steering PID loop and lateral MPC
    # Reset desired curvature to current to avoid violating the limits on engage
    if self.sm.valid['lateralManeuverPlan']:
      new_desired_curvature = self.sm['lateralManeuverPlan'].desiredCurvature if CC.latActive else self.curvature
    else:
      new_desired_curvature = model_v2.action.desiredCurvature if CC.latActive else self.curvature
    curvature_limits = {}
    if self.CP.brand == 'gwm':
      lateral_params = get_control_params('controlsd')
      if len(model_v2.laneLines) == 4 and len(model_v2.laneLineProbs) == 4 and len(model_v2.laneLines[1].y) and len(model_v2.laneLines[2].y):
        new_desired_curvature = self.lane_center_correction.update(
          CS.vEgo, new_desired_curvature, model_v2.laneLines[1].y[0], model_v2.laneLines[2].y[0],
          model_v2.laneLineProbs[1], model_v2.laneLineProbs[2],
          enabled=lateral_params['laneCenterAssist'] and CC.latActive and self.sm.all_checks(['modelV2']),
          offset_left=lateral_params['laneCenterOffsetMeters'], reentry_seconds=lateral_params['laneCenterReentrySeconds'],
          blocked=CS.steeringPressed or CS.leftBlinker or CS.rightBlinker or str(model_v2.meta.laneChangeState)!='off' or self.sm.valid['lateralManeuverPlan'])
      else:
        self.lane_center_correction.correction = 0.
        self.lane_center_correction.stable_time = 0.
      curvature_limits = {"lateral_accel": lateral_params["lateralMaxAccel"], "lateral_jerk": lateral_params["lateralMaxJerk"]}
    self.desired_curvature, curvature_limited = clip_curvature(CS.vEgo, self.desired_curvature, new_desired_curvature, lp.roll,
                                                            **curvature_limits)
    lat_delay = self.lat_delay + LAT_SMOOTH_SECONDS

    actuators.curvature = self.desired_curvature
    steer, steeringAngleDeg, lac_log = self.LaC.update(CC.latActive, CS, self.VM, lp,
                                                       self.steer_limited_by_safety, self.desired_curvature,
                                                       self.calibrated_pose, curvature_limited, lat_delay)
    actuators.torque = float(steer)
    actuators.steeringAngleDeg = float(steeringAngleDeg)
    # Ensure no NaNs/Infs
    for p in ACTUATOR_FIELDS:
      attr = getattr(actuators, p)
      if not isinstance(attr, Number):
        continue

      if not math.isfinite(attr):
        cloudlog.error(f"actuators.{p} not finite {actuators.to_dict()}")
        setattr(actuators, p, 0.0)

    if self.CP.brand == 'gwm':
      pose = self.calibrated_pose
      lp_msg = self.sm['livePose']
      now_boot = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
      pose_valid = bool(pose is not None and self.pose_calibrator.calib_valid and
        self.sm.all_checks(['livePose','liveCalibration','modelV2','longitudinalPlan']) and
        0<=now_boot-self.sm.logMonoTime['livePose']<=200_000_000 and lp_msg.inputsOK and lp_msg.sensorsOK and
        lp_msg.orientationNED.valid and math.isfinite(lp_msg.orientationNED.yStd) and 0<=lp_msg.orientationNED.yStd<.05)
      target_speed = 0.
      if len(model_v2.velocity.t)==len(model_v2.velocity.x) and len(long_plan.speeds)>1:
        index=next((i for i,t in enumerate(model_v2.velocity.t) if t>=1.),len(model_v2.velocity.t)-1)
        if 0<=index<min(len(model_v2.velocity.x),len(long_plan.speeds)):
          target_speed=min(model_v2.velocity.x[index],long_plan.speeds[index],CS.vCruise*CV.KPH_TO_MS)
      self._grade_request=self.grade_compensation.update(get_control_params(),now_ns=time.monotonic_ns(),
        valid=pose_valid,active=CC.longActive,speed=CS.vEgo,target_speed=target_speed,
        target_accel=long_plan.aTarget,net_command=actuators.accel,
        pitch=pose.orientation.pitch if pose_valid else 0.,roll=pose.orientation.roll if pose_valid else 0.,
        pitch_rate=pose.angular_velocity.y if pose_valid else 0.,stopping=long_plan.shouldStop or not long_plan.allowThrottle,
        driver_override=CS.brakePressed or CS.gasPressed)
    return CC, lac_log

  def publish(self, CC, lac_log):
    CS = self.sm['carState']

    # Orientation and angle rates can be useful for carcontroller
    # Only calibrated (car) frame is relevant for the carcontroller
    CC.currentCurvature = self.curvature
    if self.calibrated_pose is not None:
      CC.orientationNED = self.calibrated_pose.orientation.xyz.tolist()
      CC.angularVelocity = self.calibrated_pose.angular_velocity.xyz.tolist()

    CC.cruiseControl.override = CC.enabled and not CC.longActive and (self.CP.openpilotLongitudinalControl or not self.CP_SP.pcmCruiseSpeed)
    if self.CP.brand == 'gwm':
      # Do not spam cancel while OP is engaged. GWM owns longitudinal by
      # forwarding its ACC_CMD frames; the stock camera should remain available
      # as the fallback source and only be cancelled after OP disengages.
      CC.cruiseControl.cancel = CS.cruiseState.enabled and not CC.enabled
    else:
      CC.cruiseControl.cancel = CS.cruiseState.enabled and (not CC.enabled or not self.CP.pcmCruise)
    # GWM host-owner mode launches from OP's longitudinal request. The factory
    # camera's standstill/resume state must not choose when OP starts moving.
    gwm_host_longitudinal = self.CP.brand == 'gwm' and self.CP.openpilotLongitudinalControl
    CC.cruiseControl.resume = (not gwm_host_longitudinal and CC.enabled and CS.cruiseState.standstill and
                               not self.sm['longitudinalPlan'].shouldStop)

    hudControl = CC.hudControl
    hudControl.setSpeed = float(CS.vCruiseCluster * CV.KPH_TO_MS)
    hudControl.speedVisible = CC.enabled
    hudControl.lanesVisible = CC.enabled
    hudControl.leadVisible = self.sm['longitudinalPlan'].hasLead
    hudControl.leadDistanceBars = self.sm['selfdriveState'].personality.raw + 1
    hudControl.visualAlert = self.sm['selfdriveState'].alertHudVisual

    hudControl.rightLaneVisible = True
    hudControl.leftLaneVisible = True
    if self.sm.valid['driverAssistance']:
      hudControl.leftLaneDepart = self.sm['driverAssistance'].leftLaneDeparture
      hudControl.rightLaneDepart = self.sm['driverAssistance'].rightLaneDeparture

    if self.get_lat_active(self.sm):
      CO = self.sm['carOutput']
      if self.CP.steerControlType == car.CarParams.SteerControlType.angle:
        self.steer_limited_by_safety = abs(CC.actuators.steeringAngleDeg - CO.actuatorsOutput.steeringAngleDeg) > \
                                              STEER_ANGLE_SATURATION_THRESHOLD
      else:
        self.steer_limited_by_safety = abs(CC.actuators.torque - CO.actuatorsOutput.torque) > 1e-2

    # TODO: both controlsState and carControl valids should be set by
    #       sm.all_checks(), but this creates a circular dependency

    # controlsState
    dat = messaging.new_message('controlsState')
    dat.valid = CS.canValid
    cs = dat.controlsState

    cs.curvature = self.curvature
    cs.longitudinalPlanMonoTime = self.sm.logMonoTime['longitudinalPlan']
    cs.lateralPlanMonoTime = self.sm.logMonoTime['modelV2']
    cs.desiredCurvature = self.desired_curvature
    cs.longControlState = self.LoC.long_control_state
    cs.upAccelCmd = float(self.LoC.pid.p)
    cs.uiAccelCmd = float(self.LoC.pid.i)
    cs.ufAccelCmd = float(self.LoC.pid.f)
    dm_force_decel = DRIVER_CAMERA_AVAILABLE and self.sm['driverMonitoringState'].alertLevel == log.DriverMonitoringState.AlertLevel.three
    cs.forceDecel = dm_force_decel or self.sm['selfdriveState'].state == State.softDisabling

    lat_tuning = self.CP.lateralTuning.which()
    if self.CP.steerControlType == car.CarParams.SteerControlType.angle:
      cs.lateralControlState.angleState = lac_log
    elif lat_tuning == 'pid':
      cs.lateralControlState.pidState = lac_log
    elif lat_tuning == 'torque':
      cs.lateralControlState.torqueState = lac_log

    self.pm.send('controlsState', dat)

    # carControl
    cc_send = messaging.new_message('carControl')
    cc_send.valid = CS.canValid
    cc_send.carControl = CC
    self.pm.send('carControl', cc_send)

  def run(self):
    rk = Ratekeeper(100, print_delay_threshold=None)
    while True:
      self.update()
      CC, lac_log = self.state_control()
      self.publish(CC, lac_log)
      self.get_params_sp(self.sm)
      self.run_ext(self.sm, self.pm)
      rk.monitor_time()


def main():
  config_realtime_process(4, Priority.CTRL_HIGH)
  controls = Controls()
  controls.run()


if __name__ == "__main__":
  main()
