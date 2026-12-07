"""Offline specification/replay ONLY. No car/model/planner imports or actuation.

The verified stalk-stage, route topology, traffic signal and lamp-control
adapters required by this specification do not exist in candidate5. These
outputs are advisory replay results and are not consumed by driving processes.
"""
import math


class StalkPreview:
  def __init__(self):
    self.direction=0;self.previous_lamp=False;self.flashes=0;self.prepared=False

  def update(self, *, direction, lamp_on, stage, stage_verified, active,
             speed, valid, blindspot, driver_confirmed):
    if direction not in (-1,1) or direction!=self.direction:
      self.direction=direction;self.previous_lamp=False;self.flashes=0;self.prepared=False
    if direction not in (-1,1) or not valid or not active or not math.isfinite(speed):
      self.previous_lamp=bool(lamp_on)
      return dict(intent='none',prepare_turn=False,request_lane_change=False,reason='inactive_or_invalid')
    if lamp_on and not self.previous_lamp:self.flashes+=1
    self.previous_lamp=bool(lamp_on)
    if not stage_verified or stage not in (1,2):
      return dict(intent='unknown',prepare_turn=False,request_lane_change=False,reason='unverified_stalk_stage')
    if stage==2 and self.flashes>=3:self.prepared=True
    return dict(intent='turn' if stage==2 else 'lane_change',prepare_turn=stage==2 and self.prepared,
      request_lane_change=stage==1 and speed>=10/3.6 and driver_confirmed and not blindspot,
      reason='offline_replay_only')


class RampPreview:
  def __init__(self, dt=.05):
    self.dt=dt;self.clear_time=0.

  def update(self, config, *, phase, route_valid, route_age, topology_verified, lamp_interface_verified,
             blindspot_valid, blindspot, gap_safe, driver_confirmed, in_rightmost_lane,
             speed, distance, cruise_speed, speed_limit):
    numbers=(route_age,speed,distance,cruise_speed,speed_limit)
    valid=route_valid and all(math.isfinite(n) for n in numbers) and 0<=route_age<=2. and min(speed,distance,cruise_speed,speed_limit)>=0
    clear=valid and blindspot_valid and not blindspot and gap_safe
    self.clear_time=min(1.,self.clear_time+self.dt) if clear else 0.
    if not valid:return dict(state='unavailable',speed_target=None,request_right=False,request_lamp=False)
    limits=dict(entry=config['rampEntrySpeedKph'],ramp=config['rampCruiseSpeedKph'],merge=config['rampMergeSpeedKph'])
    target=min(cruise_speed,speed_limit,limits.get(phase,cruise_speed*3.6)/3.6)
    # The stopping-distance envelope specifies comfortable approach to the
    # entry speed; it cannot override a slower lead/obstacle/traffic controller.
    if phase=='entry':
      available=max(0.,distance-speed*config['rampPreviewSeconds'])
      target=min(cruise_speed,speed_limit,math.sqrt(target**2+2*config['rampComfortDecel']*available))
    right=(phase=='entry' and not in_rightmost_lane and topology_verified and lamp_interface_verified and
           self.clear_time>=1.-1e-6 and driver_confirmed and speed>=10/3.6)
    return dict(state=phase,speed_target=target,request_right=right,request_lamp=right,
      reason='offline_replay_only_no_vehicle_adapter')
