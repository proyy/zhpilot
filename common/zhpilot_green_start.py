import math


def green_launch_model_intent(*, enabled, fresh, stop_seen, should_stop, desired_accel, path_end,
                              no_lead, standstill, can_valid, driver_override, long_active,
                              experimental, force_decel, cruise_ahead):
  """Allow a model go intent to release a latched stop, never to create throttle."""
  if not all(math.isfinite(v) for v in (desired_accel, path_end)):
    return False
  return bool(enabled and fresh and stop_seen and not should_stop and desired_accel > .05 and
              path_end > 30. and no_lead and standstill and can_valid and not driver_override and
              long_active and experimental and not force_decel and cruise_ahead)
