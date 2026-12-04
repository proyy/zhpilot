"""Small bounded policies; actuator limits and Panda permission remain authoritative."""
import math


def stopped_gap_reference(target_gap, v_ego, predicted_speeds, lead_mask):
  """Adjust existing MPC cost references, retaining its compiled collision constraint.

  The native cost contains (distance - dynamic_gap - 6)/(v+10).
  A negative reference moves the low-speed comfort target closer without moving
  the real obstacle or weakening the solver's original danger-zone constraint.
  """
  if not math.isfinite(target_gap) or not math.isfinite(v_ego) or not all(math.isfinite(v) for v in predicted_speeds):
    return [0.0 for _ in predicted_speeds]
  target_gap = min(8.0, max(4.5, float(target_gap)))
  weight = min(1.0, max(0.0, (5.0 - max(v_ego, 0.0)) / 3.0))
  return [(target_gap - 6.0) * weight / (max(v, 0.0) + 10.0) if lead else 0.0
          for v, lead in zip(predicted_speeds, lead_mask)]


def curve_speed_envelope(v_ego, velocities, yaw_rates, distances, max_lat, decel, delay=.5):
  """Bound speed from geometric curvature and distance available before each bend."""
  if not (len(velocities) == len(yaw_rates) == len(distances) and len(distances) >= 2):
    return None
  if not all(math.isfinite(x) for seq in (velocities, yaw_rates, distances) for x in seq):
    return None
  if not all(math.isfinite(x) for x in (v_ego,max_lat,decel,delay)) or max_lat<=0 or decel<=0 or v_ego < 0 or any(v < 0 for v in velocities):
    return None
  if any(distances[i] < distances[i-1] for i in range(1,len(distances))):
    return None
  points=[]; curves=[]; limits=[]
  for v, rate, distance in zip(velocities,yaw_rates,distances):
    if v < .5 or distance < 0 or distance > min(100., max(15., v_ego * 4.)):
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
    self.dt=dt; self.correction=0.

  def update(self, v_ego, desired, left_y, right_y, left_prob, right_prob, *, enabled,
             offset_left=0., blocked=False):
    values=(v_ego,desired,left_y,right_y,left_prob,right_prob,offset_left)
    valid=all(math.isfinite(x) for x in values)
    width=right_y-left_y if valid else 0.
    eligible=(valid and enabled and not blocked and v_ego>=5 and abs(desired)<.003 and
              2.6<=width<=4.3 and left_prob>=.8 and right_prob>=.8)
    target=0.
    if eligible:
      # Device/model coordinates: y increases to the RIGHT. A positive app
      # offset requests LEFT; negative curvature steers toward negative y.
      error=max(-.3,min(.3,(left_y+right_y)*.5-max(-.2,min(.2,offset_left))))
      lookahead=max(15.,v_ego*1.5)
      limit=.12/max(v_ego**2,25.)
      target=max(-limit,min(limit,2*error/lookahead**2))
    if not eligible:
      # Do not carry centering into a lane change, override, or invalid model.
      self.correction=0.
    else:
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
