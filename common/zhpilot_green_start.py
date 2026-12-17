import math


def defaulted_bool(raw, default=False):
  if raw is None:
    return bool(default)
  if isinstance(raw, bytes):
    raw = raw.decode('ascii', 'ignore')
  if isinstance(raw, bool):
    return raw
  return str(raw).strip() == '1'


def front_clear_within_5m(radar_leads, model_leads, *, clearance=5.0, probability_threshold=0.1):
  """Conservatively check tracked radar/model leads in the forward 5 m.

  This is not a general pedestrian or occupancy-grid detector. Missing or
  invalid data blocks launch.
  """
  try:
    if not math.isfinite(float(clearance)) or clearance <= 0:
      return False
    for lead in radar_leads:
      if lead.status:
        distance = float(lead.dRel)
        if not math.isfinite(distance) or distance <= clearance:
          return False
    if len(model_leads) == 0:
      return False
    for lead in model_leads:
      probability = float(lead.prob)
      if not math.isfinite(probability):
        return False
      if probability >= probability_threshold:
        if len(lead.x) == 0:
          return False
        distance = float(lead.x[0])
        if not math.isfinite(distance) or distance <= clearance:
          return False
  except (AttributeError, IndexError, TypeError, ValueError, OverflowError):
    return False
  return True


def green_launch_model_intent(*, enabled, fresh, stop_seen, should_stop, desired_accel, path_end,
                              front_clear_5m, standstill, can_valid, driver_override, long_active,
                              experimental, force_decel, cruise_ahead):
  """Release a latched stop on sustained model go intent, never direct throttle."""
  if not all(math.isfinite(v) for v in (desired_accel, path_end)):
    return False
  return bool(enabled and fresh and stop_seen and not should_stop and desired_accel > .05 and
              path_end > 30. and front_clear_5m and standstill and can_valid and not driver_override and
              long_active and experimental and not force_decel and cruise_ahead)
