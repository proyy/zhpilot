from cereal import log, custom
from openpilot.common.realtime import DT_MDL
from openpilot.common.zhpilot_candidate4 import MANEUVER_SPEED_MIN
from openpilot.common.zhpilot_lane_change import BlindspotLatch
from openpilot.common.zhpilot_app_params import report_maneuver_runtime
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeController, AutoLaneChangeMode
from openpilot.sunnypilot.selfdrive.controls.lib.lane_turn_desire import LaneTurnController

LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection
TurnDirection = custom.ModelDataV2SP.TurnDirection

LANE_CHANGE_SPEED_MIN = MANEUVER_SPEED_MIN
LANE_CHANGE_TIME_MAX = 10.

DESIRES = {
  LaneChangeDirection.none: {
    LaneChangeState.off: log.Desire.none,
    LaneChangeState.preLaneChange: log.Desire.none,
    LaneChangeState.laneChangeStarting: log.Desire.none,
    LaneChangeState.laneChangeFinishing: log.Desire.none,
  },
  LaneChangeDirection.left: {
    LaneChangeState.off: log.Desire.none,
    LaneChangeState.preLaneChange: log.Desire.none,
    LaneChangeState.laneChangeStarting: log.Desire.laneChangeLeft,
    LaneChangeState.laneChangeFinishing: log.Desire.laneChangeLeft,
  },
  LaneChangeDirection.right: {
    LaneChangeState.off: log.Desire.none,
    LaneChangeState.preLaneChange: log.Desire.none,
    LaneChangeState.laneChangeStarting: log.Desire.laneChangeRight,
    LaneChangeState.laneChangeFinishing: log.Desire.laneChangeRight,
  },
}

TURN_DESIRES = {
  TurnDirection.none: log.Desire.none,
  TurnDirection.turnLeft: log.Desire.turnLeft,
  TurnDirection.turnRight: log.Desire.turnRight,
}


class SignalCarState:
  def __init__(self, source, direction):
    self.source=source;self.leftBlinker=direction==1;self.rightBlinker=direction==-1
  def __getattr__(self,key):
    return getattr(self.source,key)


class DesireHelper:
  def __init__(self):
    self.lane_change_state = LaneChangeState.off
    self.lane_change_direction = LaneChangeDirection.none
    self.lane_change_timer = 0.0
    self.lane_change_ll_prob = 1.0
    self.keep_pulse_timer = 0.0
    self.prev_one_blinker = False
    self.prev_below_speed = True
    self.desire = log.Desire.none
    self.blindspot_latch = BlindspotLatch()
    self.alc = AutoLaneChangeController(self)
    self.lane_turn_controller = LaneTurnController(self)
    self.lane_turn_direction = TurnDirection.none
    self.pattern_cycle=None;self.pattern_consumed=False;self.pattern_resolution='pending'

  @staticmethod
  def get_lane_change_direction(CS):
    return LaneChangeDirection.left if CS.leftBlinker else LaneChangeDirection.right

  def update(self, carstate, lateral_active, lane_change_prob, signal_pattern=None):
    self.alc.update_params()
    self.lane_turn_controller.update_params()
    pattern_mode=self.lane_turn_controller.intent_mode==3
    classified_mode=None
    if pattern_mode:
      direction=0;classified_mode='pending'
      if signal_pattern is not None and signal_pattern.valid:
        if signal_pattern.cycle!=self.pattern_cycle:
          self.pattern_cycle=signal_pattern.cycle
          self.pattern_consumed=not(signal_pattern.state=='counting' and signal_pattern.pulses==1)
          self.pattern_resolution='pending'
          self.lane_turn_controller.intent.direction=0
          self.lane_change_state=LaneChangeState.off
          self.blindspot_latch=BlindspotLatch();self.prev_one_blinker=False
        state=signal_pattern.state
        if state in ('counting','preparing','short','turn'):
          direction=signal_pattern.direction
          classified_mode='lane_change' if state=='short' else 'turn' if state=='turn' else 'pending'
        if self.pattern_consumed and self.lane_change_state==LaneChangeState.off:direction=0
        if classified_mode!=self.pattern_resolution and classified_mode in ('lane_change','turn'):
          self.prev_one_blinker=False
          self.pattern_resolution=classified_mode
      if signal_pattern is None or not signal_pattern.valid or not lateral_active or not carstate.canValid or carstate.brakePressed:
        self.pattern_consumed=True;direction=0
      carstate=SignalCarState(carstate,direction)
    v_ego = carstate.vEgo
    one_blinker = carstate.leftBlinker != carstate.rightBlinker
    below_lane_change_speed = v_ego < LANE_CHANGE_SPEED_MIN - 1e-6
    blindspot_blocked = self.blindspot_latch.update(carstate.leftBlinker, carstate.rightBlinker,
                                                  carstate.leftBlindspot, carstate.rightBlindspot, carstate.canValid)

    # Lane turn controller update
    self.lane_turn_controller.update_lane_turn(carstate, lateral_active, blindspot_blocked, classified_mode=classified_mode)
    self.lane_turn_direction = self.lane_turn_controller.get_turn_direction()

    # Withdraw the model request if a hazard appears after initiation. Keep
    # steering active; controlsd still applies curvature and jerk limits.
    if blindspot_blocked and self.lane_change_state in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing):
      self.lane_change_state = LaneChangeState.preLaneChange
    if blindspot_blocked:
      self.lane_change_ll_prob = min(self.lane_change_ll_prob + DT_MDL, 1.0)

    opposing_driver=(carstate.steeringPressed and ((carstate.leftBlinker and carstate.steeringTorque<0) or (carstate.rightBlinker and carstate.steeringTorque>0)))
    if pattern_mode and opposing_driver:self.pattern_consumed=True
    if (not lateral_active or not carstate.canValid or carstate.brakePressed or opposing_driver or not self.lane_turn_controller.lane_change_allowed or
        self.lane_change_timer > LANE_CHANGE_TIME_MAX or self.alc.lane_change_set_timer == AutoLaneChangeMode.OFF):
      self.lane_change_state = LaneChangeState.off
      self.lane_change_direction = LaneChangeDirection.none
    else:
      # LaneChangeState.off
      if self.lane_change_state == LaneChangeState.off and one_blinker and (not self.prev_one_blinker or self.prev_below_speed) and not below_lane_change_speed and self.lane_turn_controller.lane_change_may_start:
        self.lane_change_state = LaneChangeState.preLaneChange
        self.lane_change_ll_prob = 1.0
        # Initialize lane change direction to prevent UI alert flicker
        self.lane_change_direction = self.get_lane_change_direction(carstate)

      # LaneChangeState.preLaneChange
      elif self.lane_change_state == LaneChangeState.preLaneChange:
        # Update lane change direction
        self.lane_change_direction = self.get_lane_change_direction(carstate)

        torque_applied = carstate.steeringPressed and \
                         ((carstate.steeringTorque > 0 and self.lane_change_direction == LaneChangeDirection.left) or
                          (carstate.steeringTorque < 0 and self.lane_change_direction == LaneChangeDirection.right))

        blindspot_detected = blindspot_blocked or ((carstate.leftBlindspot and self.lane_change_direction == LaneChangeDirection.left) or
                              (carstate.rightBlindspot and self.lane_change_direction == LaneChangeDirection.right))

        self.alc.update_lane_change(blindspot_detected, carstate.brakePressed)

        if not one_blinker or below_lane_change_speed:
          self.lane_change_state = LaneChangeState.off
          self.lane_change_direction = LaneChangeDirection.none
        elif (torque_applied or self.alc.auto_lane_change_allowed) and not blindspot_detected:
          self.lane_change_state = LaneChangeState.laneChangeStarting
          if pattern_mode:self.pattern_consumed=True

      # LaneChangeState.laneChangeStarting
      elif self.lane_change_state == LaneChangeState.laneChangeStarting:
        # fade out over .5s
        self.lane_change_ll_prob = max(self.lane_change_ll_prob - 2 * DT_MDL, 0.0)

        # 98% certainty
        if lane_change_prob < 0.02 and self.lane_change_ll_prob < 0.01:
          self.lane_change_state = LaneChangeState.laneChangeFinishing

      # LaneChangeState.laneChangeFinishing
      elif self.lane_change_state == LaneChangeState.laneChangeFinishing:
        # fade in laneline over 1s
        self.lane_change_ll_prob = min(self.lane_change_ll_prob + DT_MDL, 1.0)

        if self.lane_change_ll_prob > 0.99:
          self.lane_change_direction = LaneChangeDirection.none
          if one_blinker and not pattern_mode:
            self.lane_change_state = LaneChangeState.preLaneChange
          else:
            self.lane_change_state = LaneChangeState.off

    if self.lane_change_state in (LaneChangeState.off, LaneChangeState.preLaneChange):
      self.lane_change_timer = 0.0
    else:
      self.lane_change_timer += DT_MDL

    self.prev_one_blinker = one_blinker
    self.prev_below_speed = below_lane_change_speed

    if self.lane_turn_direction != TurnDirection.none:
      self.desire = TURN_DESIRES[self.lane_turn_direction]
    else:
      self.desire = DESIRES[self.lane_change_direction][self.lane_change_state]

    # Send keep pulse once per second during LaneChangeStart.preLaneChange
    if self.lane_change_state in (LaneChangeState.off, LaneChangeState.laneChangeStarting):
      self.keep_pulse_timer = 0.0
    elif self.lane_change_state == LaneChangeState.preLaneChange:
      self.keep_pulse_timer += DT_MDL
      if self.keep_pulse_timer > 1.0:
        self.keep_pulse_timer = 0.0
      elif self.desire in (log.Desire.keepLeft, log.Desire.keepRight):
        self.desire = log.Desire.none

    self.alc.update_state()
    report_maneuver_runtime(dict(
      laneChangeTimer=self.alc.lane_change_set_timer, autoDelaySeconds=self.alc.lane_change_delay,
      autoWaitSeconds=self.alc.lane_change_wait_timer, autoAllowed=self.alc.auto_lane_change_allowed,
      intentSelection=self.lane_turn_controller.intent_mode, intentState=self.lane_turn_controller.intent.mode,
      turnConfirmed=self.lane_turn_controller.intent.confirmed, patternCycle=self.pattern_cycle,
      patternConsumed=self.pattern_consumed, patternResolution=self.pattern_resolution,
      blindspotLatched=self.blindspot_latch.blocked,
      laneChangeState={LaneChangeState.off:'off', LaneChangeState.preLaneChange:'preLaneChange',
        LaneChangeState.laneChangeStarting:'laneChangeStarting', LaneChangeState.laneChangeFinishing:'laneChangeFinishing'}[self.lane_change_state],
      desire=int(self.desire)))
