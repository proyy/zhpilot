"""Bounded stop geometry and following-release policies; no direct actuation."""
import math


class ModelStopBrakeGuard:
  def __init__(self, dt=.05):
    self.dt = dt
    self.reset()

  def reset(self):
    self.confirm = 0.0
    self.remaining = None
    self.decel = 0.0
    self.active = False
    self.required_decel = 0.0

  def update(self, requested_accel, *, enabled, fresh, speed, stop_distance, delay, maximum_decel):
    valid = (enabled and fresh and stop_distance is not None and
             all(math.isfinite(v) for v in (requested_accel, speed, stop_distance, delay, maximum_decel)) and
             speed > .3 and 0.0 <= stop_distance <= 200.0 and 0.0 <= delay <= 1.5 and maximum_decel > 0)
    if not valid:
      self.reset()
      return requested_accel
    # Track the same model stop point in ego coordinates. Do not let a
    # receding prediction silently undo braking already needed for that stop.
    self.remaining = stop_distance if self.remaining is None else min(stop_distance, max(0.0, self.remaining-speed*self.dt))
    self.confirm = min(.15, self.confirm+self.dt)
    if self.confirm < .15-1e-6:
      return requested_accel
    available = max(.25, self.remaining-speed*delay)
    self.required_decel = min(maximum_decel, speed*speed/(2.0*available))
    # Increase promptly when the remaining distance demands it; only fade
    # toward a weaker request gradually. The actuator/Panda bounds still apply.
    self.decel = min(maximum_decel, max(self.required_decel, self.decel-self.dt))
    result = min(requested_accel, -self.decel)
    self.active = result < requested_accel-1e-6
    return result


class LeadFollowRelease:
  def __init__(self, dt=.05):
    self.dt = dt
    self.reset()

  def reset(self):
    self.track_id = None
    self.minimum_distance = None
    self.confirm = 0.0
    self.ready = False

  def update(self, lead, *, fresh, long_active, standstill, driver_override,
             model_stop, model_accel, path_end, mpc_stop, mpc_accel, front_clear,
             stop_distance=3.0):
    valid = (fresh and long_active and standstill and not driver_override and lead.status and
             all(math.isfinite(v) for v in (lead.dRel, lead.vRel, model_accel, path_end, mpc_accel, stop_distance)) and
             stop_distance >= 0)
    if not valid:
      self.reset()
      return False
    if self.track_id != lead.radarTrackId:
      self.track_id = lead.radarTrackId
      self.minimum_distance = float(lead.dRel)
      self.confirm = 0.0
    self.minimum_distance = min(self.minimum_distance, float(lead.dRel))
    departing = lead.dRel-self.minimum_distance >= .3 and lead.vRel > .2
    release_distance = max(3.3, stop_distance + .3)
    eligible = (departing and lead.dRel >= release_distance and front_clear and not model_stop and
                model_accel > .05 and path_end > 10.0 and not mpc_stop and mpc_accel > .05)
    # Require a little more evidence that the lead has really departed before
    # releasing a standstill hold. This is a short debounce, not a fixed launch
    # delay after motion has already been established.
    self.confirm = min(.5, self.confirm+self.dt) if eligible else 0.0
    self.ready = self.confirm >= .5-1e-6
    return self.ready
