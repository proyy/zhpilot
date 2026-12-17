"""Displayed sensor-distance and cruise policy; native collision limits retained."""
import math

MANEUVER_SPEED_MIN = 10. / 3.6


def stop_distance_policy(config):
  try:
    requested = float(config.get('followStopDistanceMeters', 3.0)) if isinstance(config, dict) else 3.0
  except (TypeError, ValueError, OverflowError):
    requested = 3.0
  if not math.isfinite(requested):
    requested = 3.0
  target = min(10.0, max(3.0, requested))
  return dict(requestedStopGapMeters=target, rawStopTargetMeters=target,
    stopTargetLimited=target != requested,
    stopCalibrationNote='默认3米，APP可调3～10米；使用原车测距且补偿为0。该值是MPC舒适参考，危险区随车速增加，实际间距还受制动和障碍约束影响。')


class CruiseRecovery:
  def __init__(self, dt=.05):
    self.dt=dt;self.clear_time=0.;self.active=False;self.reason='未启用'

  def update(self, current, cruise_accel, *, enabled, valid, active, no_lead, model_accel,
             should_stop, allow_throttle, speed, target_speed, curve):
    finite=all(math.isfinite(x) for x in (current,cruise_accel,model_accel,speed,target_speed))
    self.active=False
    if not valid or not finite:
      self.clear_time=0.;self.reason='数据无效，禁止巡航恢复加速'
      return min(current,0.) if math.isfinite(current) else 0.
    eligible=(enabled and active and no_lead and not should_stop and allow_throttle and not curve and
              model_accel > .05 and current >= 0. and cruise_accel > 0. and speed > 2.5 and target_speed > speed+.2)
    self.clear_time=min(1.,self.clear_time+self.dt) if eligible else 0.
    if self.clear_time < 1.-1e-6:
      self.reason='等待连续可信场景' if eligible else '保持前车、模型减速、弯道或停车约束'
      return current
    # A bounded recovery toward the existing MPC cruise command. Never changes
    # stopping decisions, permits launch, or overrides a negative model request.
    result=max(current,min(cruise_accel,model_accel+.3))
    self.active=result > current+1e-6
    self.reason='按现有巡航目标平缓恢复' if self.active else '保持现有规划输出'
    return result


def map_speed_target(cruise_speed, map_speed, *, enabled, map_valid, message_age, gps_age, has_fix):
  valid=(enabled and map_valid and has_fix and
         all(math.isfinite(x) for x in (cruise_speed,map_speed,message_age,gps_age)) and
         .5 <= map_speed <= 70. and 0. <= message_age <= 2. and -.5 <= gps_age <= 5.)
  return min(cruise_speed,map_speed) if valid else cruise_speed
