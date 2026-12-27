"""Read-only snapshot shared by all large-screen views."""
from __future__ import annotations

from dataclasses import dataclass
import math

from opendbc.car import structs
from openpilot.cereal import log
from openpilot.common.constants import CV

GEARS = {"drive": "D", "manumatic": "M", "neutral": "N", "park": "P", "reverse": "R", "low": "L", "sport": "S", "brake": "B", "eco": "E"}


def fresh(ui, service: str, now: float, timeout: float = 0.4) -> bool:
  sm = ui.sm
  return (ui.received_since_started(service) and sm.valid[service] and sm.alive[service]
          and 0 <= now - sm.recv_time[service] <= timeout)


@dataclass(frozen=True)
class DriveState:
  car: structs.CarState | None
  state: log.SelfdriveState | None
  gear: str
  forward: bool
  steering: bool
  speed_control: bool
  stock: bool
  op_long: bool
  distance: float | None

  @classmethod
  def read(cls, ui, now: float):
    sm = ui.sm
    car = sm["carState"] if fresh(ui, "carState", now) and sm["carState"].canValid else None
    gear = GEARS.get(str(car.gearShifter), "-") if car else "-"
    forward = gear in ("D", "M", "L", "S", "B", "E")
    state = sm["selfdriveState"] if fresh(ui, "selfdriveState", now) else None
    active = forward and state is not None and state.enabled and fresh(ui, "carControl", now)
    steering = bool(active and sm["carControl"].latActive and not (car.steeringDisengage or car.steerFaultPermanent or car.steerFaultTemporary))
    speed_control = bool(active and sm["carControl"].longActive)
    # carParams is published every 50 s. A pending settings change is not the active configuration.
    cp = sm["carParams"] if ui.received_since_started("carParams") and sm.valid["carParams"] else None
    op_long = bool(cp and cp.openpilotLongitudinalControl)
    stock = bool(forward and cp and cp.pcmCruise and not op_long and car.cruiseState.enabled)
    distance = None
    if forward and fresh(ui, "radarState", now):
      lead = sm["radarState"].leadOne
      if lead.present and 0 < lead.dRel <= 120 and abs(lead.yRel) < 20:
        distance = lead.dRel
    return cls(car, state, gear, forward, steering, speed_control, stock, op_long, distance)

  @property
  def gap(self) -> tuple[int, int]:
    if self.forward:
      if self.op_long and self.state is not None and 0 <= self.state.personality.raw < 3:
        return self.state.personality.raw + 1, 3
      if not self.op_long and 1 <= self.car.gwmCruiseGap <= 4:
        return self.car.gwmCruiseGap, 4
    return 0, 0

  def speeds(self, metric: bool, cluster_seen: bool) -> tuple[str, str]:
    speed = target = "-"
    if self.car:
      v = self.car.vEgoCluster if cluster_seen else self.car.vEgo
      if math.isfinite(v):
        speed = str(round(max(0, v) * (CV.MS_TO_KPH if metric else CV.MS_TO_MPH)))
      if self.forward and 0 < self.car.vCruiseCluster < 255:
        target = str(round(self.car.vCruiseCluster * (1 if metric else CV.KPH_TO_MPH)))
    return speed, target
