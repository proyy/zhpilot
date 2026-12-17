"""Small bounded policies; actuator limits and Panda permission remain authoritative."""
import math
from openpilot.common.zhpilot_app_params import CONTROL_LIMITS
from openpilot.common.zhpilot_candidate4 import stop_distance_policy


def planned_stop(vx, px):
  """Return the model's predicted stop distance, or None for invalid/non-stop trajectories."""
  stop_velocity = 0.3
  n = min(len(vx), len(px))
  if (n < 2 or len(vx) != len(px) or not all(math.isfinite(v) for v in (*vx, *px)) or
      any(px[i] < px[i - 1] for i in range(1, n)) or vx[n - 1] >= stop_velocity):
    return None
  i = n - 1
  while i > 0 and vx[i - 1] < stop_velocity:
    i -= 1
  if i == 0:
    return float(px[0])
  f = (vx[i - 1] - stop_velocity) / max(vx[i - 1] - vx[i], 1e-3)
  return float(px[i - 1] + f * (px[i] - px[i - 1]))


def stopped_gap_reference(target_gap, v_ego, predicted_speeds, lead_mask):
  """Adjust the MPC comfort cost without changing obstacle coordinates.

  The native cost contains (distance - dynamic_gap - 6)/(v+10).
  A negative reference moves the low-speed comfort target toward the configured
  value without moving the real obstacle. The separate speed-dependent danger
  constraint is scaled per MPC stage by dynamic_danger_factor().
  """
  if not math.isfinite(target_gap) or not math.isfinite(v_ego) or not all(math.isfinite(v) for v in predicted_speeds):
    return [0.0 for _ in predicted_speeds]
  # The configured reference is in the raw OEM radar distance convention.
  target_gap = min(10.0, max(3.0, float(target_gap)))
  weight = min(1.0, max(0.0, (5.0 - max(v_ego, 0.0)) / 3.0))
  return [(target_gap - 6.0) * weight / (max(v, 0.0) + 10.0) if lead else 0.0
          for v, lead in zip(predicted_speeds, lead_mask)]


def moving_gap_reference(target_gap, v_ego, predicted_speeds, lead_mask, t_follow):
  """Only increase native moving comfort distance. Never reduce time headway.

  Transition from the stop target over 2--5 m/s; use the previous solution to
  linearize the native speed-dependent cost. Braking-distance terms and
  obstacle coordinates are unchanged.
  """
  if not all(math.isfinite(x) for x in (target_gap, v_ego, t_follow, *predicted_speeds)):
    return [0. for _ in predicted_speeds]
  blend = min(1., max(0., (v_ego - 2.) / 3.))
  return [max(0., min(80., max(5., target_gap)) - (6. + t_follow * max(v, 0.))) * blend / (max(v, 0.) + 10.)
          if lead else 0. for v, lead in zip(predicted_speeds, lead_mask)]


def configured_gap_reference(stop_target, moving_target, v_ego, predicted_speeds, lead_mask, t_follow,
                              *, comfort_brake=2.5, native_stop_gap=6.0):
  """Use configured stop/moving gaps as the MPC comfort target.

  Cancel the compiled native comfort reference (braking-distance term, time
  headway, and 6 m stop offset) for the cost function only. The independent
  per-stage danger-zone constraint remains active in the solver.
  """
  values = (stop_target, moving_target, v_ego, t_follow, comfort_brake, native_stop_gap, *predicted_speeds)
  if (not all(math.isfinite(x) for x in values) or len(predicted_speeds) != len(lead_mask) or
      comfort_brake <= 0 or t_follow < 0):
    return [0. for _ in predicted_speeds]

  stop_target = min(10., max(3., float(stop_target)))
  moving_target = min(80., max(5., float(moving_target)))
  blend = min(1., max(0., (max(v_ego, 0.) - 2.) / 3.))
  configured_target = stop_target + blend * (moving_target - stop_target)

  references = []
  for speed, lead in zip(predicted_speeds, lead_mask):
    speed = max(0., speed)
    native = native_stop_gap + speed ** 2 / (2. * comfort_brake) + t_follow * speed
    references.append((configured_target - native) / (speed + 10.) if lead else 0.)
  return references


def dynamic_danger_factor(v_ego, t_follow, *, minimum_gap=2.5, native_stop_gap=6.0, comfort_brake=2.5):
  """Scale the solver's compiled native gap to a 2.5 m stop floor plus dynamic terms.

  The generated solver expresses its soft danger constraint as
  ``factor * (native_stop_gap + v²/(2b) + t_follow*v)``. Choosing this factor
  per horizon stage preserves the speed-dependent braking/headway terms while
  setting the standstill reference to minimum_gap. Invalid input retains the
  original, more conservative factor of 1.
  """
  if not all(math.isfinite(x) for x in (v_ego, t_follow, minimum_gap, native_stop_gap, comfort_brake)):
    return 1.0
  if minimum_gap < 0 or native_stop_gap <= 0 or comfort_brake <= 0 or t_follow < 0:
    return 1.0
  speed = max(0.0, v_ego)
  dynamic_gap = speed * speed / (2.0 * comfort_brake) + t_follow * speed
  denominator = native_stop_gap + dynamic_gap
  if denominator <= 0:
    return 1.0
  return min(1.0, max(0.0, (minimum_gap + dynamic_gap) / denominator))


def follow_policy_status(v_ego, personality, config):
  t_follow = {0: 1.25, 1: 1.45, 2: 1.75}.get(personality, 1.45)
  key = {0: 'followAggressiveMeters', 1: 'followStandardMeters', 2: 'followRelaxedMeters'}.get(personality, 'followStandardMeters')
  speed = max(0., v_ego)
  native = 6. + speed ** 2 / (2. * 2.5) + t_follow * speed
  stop_policy=stop_distance_policy(config)
  safety_floor = 2.5 + speed ** 2 / (2. * 2.5) + t_follow * speed
  blend = min(1., max(0., (speed - 2.) / 3.))
  configured_target = stop_policy['rawStopTargetMeters'] + blend * (max(5., min(80., config[key])) - stop_policy['rawStopTargetMeters'])
  comfort_target = configured_target if config['followDistanceEnabled'] else native
  return dict(requestedFollowMeters=config[key], nominalFollowGapMeters=round(comfort_target, 2),
              nativeMovingGapMeters=round(native, 2), dynamicSafetyFloorMeters=round(safety_floor, 2),
              followDistancePreferenceEnabled=config['followDistanceEnabled'],
              configuredStopGapMeters=stop_policy['rawStopTargetMeters'], **stop_policy,
              followPolicyNote='设定值用于MPC舒适目标；速度相关危险区、前车制动距离和执行器约束仍生效，实际间距可高于设定值。低速由跟停参考平滑过渡到行驶设定值。')


def positive_accel_output(accel, gain, upper):
  if not all(math.isfinite(x) for x in (accel, gain, upper)):
    return 0.
  return min(max(0., upper), accel * min(CONTROL_LIMITS['gasResponse'][1], max(CONTROL_LIMITS['gasResponse'][0], gain))) if accel > 0. else accel


def curve_speed_envelope(v_ego, velocities, yaw_rates, distances, max_lat, decel, delay=.5, preview=4.):
  """Bound speed from geometric curvature and distance available before each bend."""
  if not (len(velocities) == len(yaw_rates) == len(distances) and len(distances) >= 2):
    return None
  if not all(math.isfinite(x) for seq in (velocities, yaw_rates, distances) for x in seq):
    return None
  if not all(math.isfinite(x) for x in (v_ego,max_lat,decel,delay,preview)) or max_lat<=0 or decel<=0 or delay<0 or preview<=0 or v_ego < 0 or any(v < 0 for v in velocities):
    return None
  if any(distances[i] < distances[i-1] for i in range(1,len(distances))):
    return None
  points=[]; curves=[]; limits=[]
  for v, rate, distance in zip(velocities,yaw_rates,distances):
    if v < .5 or distance < 0 or distance > min(100., max(15., v_ego * min(6., preview))):
      continue
    curvature=abs(rate)/v
    if curvature > .2:  # reject near-zero-speed geometry singularities
      continue
    points.append((distance,curvature))
  for i,(distance,raw_curve) in enumerate(points):
    neighbors=sorted(p[1] for p in points[max(0,i-1):min(len(points),i+2)])
    curvature=neighbors[len(neighbors)//2] if len(neighbors)==3 else raw_curve
    curves.append(curvature)
    if curvature > 1e-6:
      curve_speed=math.sqrt(max_lat/curvature)
      available=max(distance-v_ego*delay,0.)
      limits.append(math.sqrt(curve_speed**2+2*decel*available))
  if not curves:
    return None
  return (min(limits) if limits else float('inf'), max(curves)*v_ego**2)


class LaneCenterCorrection:
  def __init__(self, dt=.01):
    self.dt=dt; self.correction=0.; self.stable_time=0.

  def update(self, v_ego, desired, left_y, right_y, left_prob, right_prob, *, enabled,
             offset_left=0., blocked=False, reentry_seconds=0.):
    values=(v_ego,desired,left_y,right_y,left_prob,right_prob,offset_left)
    valid=all(math.isfinite(x) for x in values)
    width=right_y-left_y if valid else 0.
    eligible=(valid and enabled and not blocked and v_ego>=5 and abs(desired)<.003 and
              2.6<=width<=4.3 and left_prob>=.8 and right_prob>=.8)
    if not valid or not enabled or blocked or v_ego<5. or abs(desired)>=.003:
      self.correction=0.;self.stable_time=0.
      return desired
    self.stable_time = min(2., self.stable_time+self.dt) if eligible else 0.
    ready=eligible and math.isfinite(reentry_seconds) and self.stable_time>=max(0.,min(2.,reentry_seconds))-1e-9
    target=0.
    if ready:
      # Device/model coordinates: y increases to the RIGHT. A positive app
      # offset requests LEFT; negative curvature steers toward negative y.
      error=max(-.3,min(.3,(left_y+right_y)*.5-max(-.2,min(.2,offset_left))))
      lookahead=max(15.,v_ego*1.5)
      limit=.12/max(v_ego**2,25.)
      target=max(-limit,min(limit,2*error/lookahead**2))
    # Confidence/width flicker should fade the small added correction rather
    # than create repeated discontinuities. Overrides and maneuvers above
    # still withdraw it immediately; the base model trajectory is never delayed.
    alpha=self.dt/(1.+self.dt)
    self.correction+=alpha*(target-self.correction)
    return desired+self.correction


class ModelStopIntent:
  def __init__(self, dt=.05):
    self.dt=dt;self.confirm=0.

  def update(self, enabled, valid, stop_distance, v_ego):
    predicted=(enabled and valid and stop_distance is not None and math.isfinite(stop_distance) and
               0. <= stop_distance <= 90. and math.isfinite(v_ego) and 0. <= v_ego <= 70/3.6)
    self.confirm=min(.3,self.confirm+self.dt) if predicted else 0.
    return predicted and self.confirm>=.3
