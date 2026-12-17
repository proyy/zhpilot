import math
import numpy as np
from cereal import car
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.controls.lib.drive_helpers import CONTROL_N
from openpilot.common.pid import PIDController
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.common.zhpilot_app_params import get_control_params

CONTROL_N_T_IDX = ModelConstants.T_IDXS[:CONTROL_N]

LongCtrlState = car.CarControl.Actuators.LongControlState


def long_control_state_trans(CP, CP_SP, active, long_control_state, v_ego,
                             should_stop, brake_pressed, cruise_standstill):
  # Gas Interceptor
  cruise_standstill = cruise_standstill and not CP_SP.enableGasInterceptor

  stopping_condition = should_stop
  starting_condition = (not should_stop and
                        not cruise_standstill and
                        not brake_pressed)
  started_condition = v_ego > CP.vEgoStarting

  if not active:
    long_control_state = LongCtrlState.off

  else:
    if long_control_state == LongCtrlState.off:
      if not starting_condition:
        long_control_state = LongCtrlState.stopping
      else:
        if starting_condition and CP.startingState:
          long_control_state = LongCtrlState.starting
        else:
          long_control_state = LongCtrlState.pid

    elif long_control_state == LongCtrlState.stopping:
      if starting_condition and CP.startingState:
        long_control_state = LongCtrlState.starting
      elif starting_condition:
        long_control_state = LongCtrlState.pid

    elif long_control_state in [LongCtrlState.starting, LongCtrlState.pid]:
      if stopping_condition:
        long_control_state = LongCtrlState.stopping
      elif started_condition:
        long_control_state = LongCtrlState.pid
  return long_control_state

class LongControl:
  def __init__(self, CP, CP_SP):
    self.CP = CP
    self.CP_SP = CP_SP
    self.long_control_state = LongCtrlState.off
    self.pid = PIDController((CP.longitudinalTuning.kpBP, CP.longitudinalTuning.kpV),
                             (CP.longitudinalTuning.kiBP, CP.longitudinalTuning.kiV),
                             rate=1 / DT_CTRL)
    self.last_output_accel = 0.0

  def reset(self):
    self.pid.reset()

  def update(self, active, CS, a_target, should_stop, accel_limits):
    """Update longitudinal control. This updates the state machine and runs a PID loop"""
    self.pid.neg_limit = accel_limits[0]
    self.pid.pos_limit = accel_limits[1]

    host_longitudinal = self.CP.brand == 'gwm' and self.CP.openpilotLongitudinalControl
    self.long_control_state = long_control_state_trans(self.CP, self.CP_SP, active, self.long_control_state, CS.vEgo,
                                                       should_stop, CS.brakePressed,
                                                       CS.cruiseState.standstill and not host_longitudinal)
    if self.long_control_state == LongCtrlState.off:
      self.reset()
      output_accel = 0.

    elif self.long_control_state == LongCtrlState.stopping:
      output_accel = self.last_output_accel
      if host_longitudinal:
        if CS.standstill:
          # At zero speed, keep the calibrated hold request. If the prior
          # moving stop was stronger, ease out toward the hold level rather
          # than leaving that stronger request latched indefinitely.
          if output_accel > self.CP.stopAccel:
            output_accel = max(self.CP.stopAccel,
                               output_accel - self.CP.stoppingDecelRate * DT_CTRL)
          else:
            output_accel = min(self.CP.stopAccel,
                               output_accel + self.CP.stoppingDecelRate * DT_CTRL)
        elif CS.vEgo > self.CP.vEgoStopping and math.isfinite(a_target):
          # The planner/MPC already accounts for the stop trajectory and jerk
          # cost. The generic stopping ramp used to add another fixed
          # deceleration every control tick and hold it while moving, which
          # could turn a gentle terminal plan into progressively harder braking.
          # Follow its bounded target directly; never request positive torque
          # while the stop state is active.
          output_accel = min(a_target, 0.0)
        elif math.isfinite(a_target):
          # In the low-speed transition, retain braking requests but do not
          # add the generic deceleration ramp on top of the planner target.
          output_accel = min(a_target, 0.0)
      elif output_accel > self.CP.stopAccel:
        output_accel = min(output_accel, 0.0)
        output_accel -= self.CP.stoppingDecelRate * DT_CTRL
      self.reset()

    elif self.long_control_state == LongCtrlState.starting:
      if host_longitudinal:
        # Follow the planner, including app response and lead/curve restrictions.
        # Slew-limit release rather than holding a fixed launch acceleration.
        target = np.clip(a_target, 0., accel_limits[1])
        # Apply the configured rise while releasing the prior negative request
        # too. Output still ramps through zero, preserving brake/gas separation.
        rise = get_control_params()['launchAccelSlew']
        output_accel = np.clip(target, self.last_output_accel - DT_CTRL, self.last_output_accel + rise * DT_CTRL)
      else:
        output_accel = self.CP.startAccel
      self.reset()

    else:  # LongCtrlState.pid
      error = a_target - CS.aEgo
      output_accel = self.pid.update(error, speed=CS.vEgo,
                                     feedforward=a_target)

    self.last_output_accel = np.clip(output_accel, accel_limits[0], accel_limits[1])
    return self.last_output_accel
