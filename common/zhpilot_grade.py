"""Bounded uphill calibration request. Default gain zero keeps it observational."""
import math


class GradeCompensation:
  def __init__(self, dt=.01):
    self.dt=dt;self.pitch=0.;self.confirm=0.;self.extra=0.

  def update(self, config, *, now_ns, valid, active, speed, target_speed,
             target_accel, net_command, pitch, roll, pitch_rate, stopping, driver_override):
    finite=all(math.isfinite(x) for x in (speed,target_speed,target_accel,net_command,pitch,roll,pitch_rate))
    eligible=(valid and finite and active and not stopping and not driver_override and
      .5<speed<25. and target_speed>speed+.05 and target_accel>.05 and net_command>0. and
      -.1<pitch<.35 and abs(roll)<.2 and abs(pitch_rate)<.2)
    if not eligible:
      self.confirm=0.;self.extra=0.;self.pitch=0.
      return dict(version=1,mono=now_ns,extraPct=0.,suggestedExtraPct=0.,eligible=False,reason='保持规划、驾驶员和数据约束')
    self.pitch+=self.dt/(.5+self.dt)*(pitch-self.pitch)
    self.confirm=min(1.,self.confirm+self.dt) if self.pitch>.025 else 0.
    load=max(0.,9.81*math.sin(self.pitch))
    maximum=config['uphillMaxLoadAccel'];gain=config['uphillCompensationGain']
    suggested=min(maximum,load) if self.confirm>=.5 else 0.
    target=min(maximum,load*gain) if self.confirm>=.5 else 0.
    delta=config['uphillCompensationSlew']*self.dt
    self.extra=min(target,self.extra+delta) if target>=self.extra else max(target,self.extra-delta)
    return dict(version=1,mono=now_ns,extraPct=round(self.extra*10.,4),suggestedExtraPct=round(suggested*10.,4),
      eligible=True,pitchRad=round(self.pitch,5),targetAccel=target_accel,targetSpeed=target_speed,speed=speed,
      mode='标定执行' if gain>0 else '仅观察',reason='原油门上限内的正向爬坡负载标定；不是坡道保持')
