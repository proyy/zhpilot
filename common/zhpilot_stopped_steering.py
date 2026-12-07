"""Stop only GWM lateral actuation near standstill; never request wheel centering."""
import math


class StoppedSteeringGuard:
  STOP_SPEED = .3
  RESUME_SPEED = .6
  RESUME_SECONDS = .2

  def __init__(self, dt=.01):
    self.dt = dt
    self.paused = True
    self.moving_time = 0.

  def update(self, speed, standstill, *, enabled, valid):
    if not enabled or not valid or not math.isfinite(speed) or standstill or speed <= self.STOP_SPEED + 1e-4:
      self.paused = True
      self.moving_time = 0.
      return False
    if self.paused:
      self.moving_time = self.moving_time + self.dt if speed >= self.RESUME_SPEED else 0.
      if self.moving_time >= self.RESUME_SECONDS - 1e-9:
        self.paused = False
    return not self.paused
