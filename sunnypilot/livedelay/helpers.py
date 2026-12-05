"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
from openpilot.common.params import Params


def get_lat_delay(params: Params, stock_lat_delay: float, steer_actuator_delay=None) -> float:
  """Select the same delay for model, torque learning and control.

  Online enabled uses the live estimate; disabled uses hardware + configured
  software delay. LagdValueCache is diagnostic and must not override live data.
  Keep the estimator's existing 0.15--1.0 second envelope.
  """
  def valid(value, fallback):
    try:
      number = float(value)
    except (TypeError, ValueError, OverflowError):
      return fallback
    return number if math.isfinite(number) and 0. <= number <= 3. else fallback

  base = valid(steer_actuator_delay, .3)
  fallback = min(1., max(.15, base + .2))
  if params.get_bool("LagdToggle"):
    live = valid(stock_lat_delay, fallback)
    return min(1., max(.15, live if live > 0. else fallback))
  if steer_actuator_delay is None:
    selected = valid(params.get("LagdValueCache", return_default=True), fallback)
  else:
    software = valid(params.get("LagdToggleDelay", return_default=True), .2)
    selected = base + min(.5, max(.05, software))
  return min(1., max(.15, selected))
