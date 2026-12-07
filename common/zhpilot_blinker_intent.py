"""Explicit per-signal intent; this does not generate an intersection trajectory."""
import math
from openpilot.common.zhpilot_candidate4 import MANEUVER_SPEED_MIN


class BlinkerIntent:
  def __init__(self, dt=.05):
    self.dt = dt
    self.direction = 0
    self.mode = "none"
    self.confirmed = False
    self.confirm_time = self.active_time = self.center_time = self.peak_angle = 0.

  def update(self, *, left, right, speed, threshold, active, valid, blocked,
             turn_enabled, steering_pressed, torque, angle, brake=False, intent_mode=0, classified_mode=None):
    direction = 1 if left and not right else -1 if right and not left else 0
    if direction != self.direction:
      self.direction = direction
      self.confirmed = False
      self.confirm_time = self.active_time = self.center_time = self.peak_angle = 0.
      # Classify once. Slowing a lane change must never turn it into a turn.
      self.mode = ((classified_mode or 'pending') if intent_mode==3 else "turn" if intent_mode==2 or (intent_mode==0 and turn_enabled and speed<threshold) else "lane_change") if direction else "none"
    if direction and self.mode=='pending' and classified_mode in ('turn','lane_change'):
      self.mode=classified_mode
    valid = valid and all(math.isfinite(x) for x in (speed, threshold, torque, angle)) and speed >= -.1
    if direction and (not active or not valid or blocked or brake):
      self.mode = "blocked_lane_change" if self.mode in ("lane_change", "blocked_lane_change") else "blocked"
    if self.mode != "turn":
      return 0
    if not turn_enabled:
      self.mode = "blocked"
      return 0
    if intent_mode==3 and not self.confirmed and speed>threshold:
      self.confirm_time=0.
      return 0
    if speed > threshold + 1.:
      self.mode = "blocked"
      return 0
    if not self.confirmed and speed > threshold:
      self.confirm_time = 0.
      return 0
    if steering_pressed and torque * direction < 0:
      self.mode = "blocked"
      return 0
    if not self.confirmed and speed < MANEUVER_SPEED_MIN - 1e-6:
      self.confirm_time = 0.
      return 0
    if not self.confirmed:
      self.confirm_time = self.confirm_time + self.dt if steering_pressed and torque * direction > 0 else 0.
      self.confirmed = self.confirm_time >= .15 - 1e-9
    if not self.confirmed:
      return 0
    self.active_time += self.dt
    self.peak_angle = max(self.peak_angle, abs(angle))
    self.center_time = self.center_time + self.dt if self.peak_angle >= 30. and abs(angle) <= 10. else 0.
    # Withdraw intent after return-to-center; never command a straight path or
    # override the driver's wheel. Re-arming requires a new signal cycle.
    if self.center_time >= .3 - 1e-9 or self.active_time > 10.:
      self.mode = "complete"
      return 0
    return direction
