"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from cereal import custom

from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.zhpilot_app_params import get_control_params
from openpilot.common.zhpilot_blinker_intent import BlinkerIntent

TurnDirection = custom.ModelDataV2SP.TurnDirection

LANE_CHANGE_SPEED_MIN = 20 * CV.MPH_TO_MS


class LaneTurnController:
  def __init__(self, desire_helper):
    self.DH = desire_helper
    self.turn_direction = TurnDirection.none
    self.params = Params()
    self.lane_turn_value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.param_read_counter = 0
    self.intent = BlinkerIntent()
    self.intent_mode = get_control_params('modeld')['blinkerIntentMode']
    self.enabled = self.params.get_bool("LaneTurnDesire") or self.intent_mode in (2, 3)

  def read_params(self):
    self.intent_mode = get_control_params('modeld')["blinkerIntentMode"]
    self.enabled = self.params.get_bool("LaneTurnDesire") or self.intent_mode in (2, 3)
    value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.lane_turn_value = min(float(LANE_CHANGE_SPEED_MIN), value)

  def update_params(self) -> None:
    if self.param_read_counter % 50 == 0:
      self.read_params()
    self.param_read_counter += 1

  def update_lane_turn(self, CS, lateral_active, blindspot_blocked, classified_mode=None) -> None:
    direction = self.intent.update(left=CS.leftBlinker, right=CS.rightBlinker, speed=CS.vEgo,
      threshold=self.lane_turn_value, active=lateral_active, valid=CS.canValid,
      blocked=blindspot_blocked, turn_enabled=self.enabled, steering_pressed=CS.steeringPressed,
      torque=CS.steeringTorque, angle=getattr(CS, 'steeringAngleDeg', 0.), brake=CS.brakePressed, intent_mode=self.intent_mode,classified_mode=classified_mode)
    self.turn_direction = TurnDirection.turnLeft if direction == 1 else TurnDirection.turnRight if direction == -1 else TurnDirection.none

  @property
  def lane_change_may_start(self):
    return self.intent.mode == 'lane_change'

  @property
  def lane_change_allowed(self):
    # Preserve the existing pre-lane-change UI while the blindspot latch blocks
    # execution. A blocked cycle cannot become a low-speed turn.
    return self.intent.mode in ('lane_change', 'blocked_lane_change')

  def get_turn_direction(self):
    if not self.enabled:
      return TurnDirection.none
    return self.turn_direction
