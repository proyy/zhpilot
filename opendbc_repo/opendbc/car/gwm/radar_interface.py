"""OEM-selected forward targets. The controller and radard consume the same validation rules."""
import math
from dataclasses import dataclass

from opendbc.can import CANParser
from opendbc.car import Bus, structs
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.gwm.values import CAR, DBC, CanBus
from opendbc.car.interfaces import RadarInterfaceBase

TARGET_CARS = (CAR.GWM_HAVAL_DG, CAR.GWM_HAVAL_RAPTOR_23_24)
FRESHNESS_NS = 300_000_000  # receiver limit, three 10 Hz reports
PAIR_SKEW_NS = 60_000_000


def message_time(cp: CANParser, addr: int) -> int:
  state = cp.message_states[addr]
  return state.timestamps[-1] if state.timestamps and not state.last_rejected else 0


def dg_wheel_speeds(cp: CANParser) -> tuple[float, float, float, float]:
  front = cp.vl["DG_WHEEL_SPEED_FRONT"]
  rear = cp.vl["DG_WHEEL_SPEED_REAR"]
  return (front["FRONT_LEFT_WHEEL_SPEED"], front["FRONT_RIGHT_WHEEL_SPEED"],
          rear["REAR_LEFT_WHEEL_SPEED"], rear["REAR_RIGHT_WHEEL_SPEED"])


@dataclass(frozen=True)
class Target:
  distance: float
  lateral: float
  speed: float
  timestamp: int
  identifier: int = 0


class TargetTracker:
  def __init__(self, candidate):
    self.dg = candidate == CAR.GWM_HAVAL_DG
    self.healthy = False
    self.accel_hold_until_ns = 0
    self.track_id = 0
    self.target: Target | None = None
    self.previous: Target | None = None
    self.last_report = 0
    self.last_status = 0
    self.good_pairs = 0
    self.now = 0

  def invalidate(self):
    self.healthy = False
    self.target = self.previous = None
    self.good_pairs = 0

  def update(self, cam: CANParser, pt: CANParser | None):
    # Use the same CAN clock as card (including replay). Expire cached data
    # even if card keeps ticking with an entirely empty receive queue.
    self.now = cam._last_update_nanos if cam._last_update_nanos > self.now else self.now + 10_000_000
    timestamp = message_time(cam, 0x2B8)
    if not timestamp or not 0 <= self.now - timestamp <= FRESHNESS_NS:
      self.invalidate()
    elif self.dg:
      assert pt is not None
      if any(not message_time(pt, addr) or not 0 <= self.now - message_time(pt, addr) <= 100_000_000 for addr in (0x231, 0x246)):
        self.invalidate()
      elif timestamp > self.last_report:
        self._update_dg(cam.vl["DG_ADAS_2B8"], timestamp, sum(dg_wheel_speeds(pt)) / 4 * CV.KPH_TO_MS)
    else:
      status_ts = message_time(cam, 0x2AB)
      # Expire the previous pair before evaluating a newly arrived one.
      # A receive-loop stall can skip every tick in the timeout window.
      if self.now - min(self.last_report, self.last_status) > FRESHNESS_NS:
        self.invalidate()
      if not status_ts or not 0 <= self.now - status_ts <= FRESHNESS_NS:
        self.invalidate()
      elif timestamp > self.last_report and status_ts > self.last_status and abs(timestamp - status_ts) <= PAIR_SKEW_NS:
        self._update_raptor(cam.vl["CAM_2B8"], cam.vl["ACC"], timestamp, status_ts)

  def _update_dg(self, msg, timestamp: int, ego_speed: float):
    self.last_report = timestamp
    state = int(msg["PRIMARY_TARGET_STATUS_RAW"])
    distance = msg["PRIMARY_TARGET_DISTANCE"]
    if state == 0:
      self.target = self.previous = None
      self.healthy = distance == 0
      return

    # Moving targets have an unsigned ten-bit speed. The other populations
    # encode two's complement around zero. Azimuth is positive to the right.
    raw = int(msg["PRIMARY_TARGET_LONGITUDINAL_SPEED_RAW"])
    if state != 1 and raw & 0x200:
      raw -= 0x400
    speed = raw * 0.0625 - ego_speed
    lateral = -distance * math.tan(math.radians(msg["PRIMARY_TARGET_AZIMUTH"]))
    # A fresh report outside the lateral envelope cannot be used for
    # following. Keep the longitudinal inhibit until a valid target or a
    # genuine state-0 clear arrives. CAN health is checked independently.
    if not (state in (1, 2, 3) and 0.5 <= distance <= 204.75 and abs(lateral) <= 6 and -70 <= speed <= 40):
      self.invalidate()
      return

    previous = self.previous
    self.previous = Target(distance, lateral, speed, timestamp)
    self.healthy = True
    if previous is not None:
      dt = (timestamp - previous.timestamp) * 1e-9
      delta = distance - previous.distance
      if (0.05 <= dt <= 0.25 and abs(delta) <= 6 and abs(lateral - previous.lateral) <= 2.5 and
          abs(speed - previous.speed) <= 4 and abs(delta / dt - speed) <= 8):
        if self.target is None:
          self.track_id += 1
        self.target = self.previous
        return

    # Don't accelerate while waiting for confirmation of a newly selected lead.
    self.target = None
    self.accel_hold_until_ns = self.now + FRESHNESS_NS

  def _update_raptor(self, msg, acc, timestamp: int, status_ts: int):
    self.last_report, self.last_status = timestamp, status_ts
    raw = int(msg["OEM_TARGET_RANGE_RAW"])
    identifier = int(msg["OEM_TARGET_ID"])
    distance = raw / 16.0
    speed = (msg["OEM_TARGET_REL_SPEED_RAW"] - 4096) / 32.0
    present = acc["OEM_TARGET_STATE"] != 0
    # ACC echoes the range in coarser units. Paired captures have up to a
    # two-count discrepancy, including at the observed 119.6 m range edge.
    if (abs((raw >> 3) - acc["OEM_TARGET_RANGE_ECHO_RAW"]) > 2 or (raw != 0) != present or
        acc["OEM_TARGET_COUNTER"] != acc["COUNTER"] or acc["COUNTER"] >= 15 or
        (present and not (0 < identifier < 128 and distance <= 130 and abs(speed) <= 50))):
      self.invalidate()
      return

    self.good_pairs += 1
    self.healthy = self.good_pairs >= 3
    if not present:
      self.target = None
      return

    # This DBC exposes only the selected longitudinal target. Lateral
    # position and the physical range reference have not been calibrated.
    if self.target is None:
      self.track_id += 1
      # Let radar fusion and the planner see a newly selected target
      # before acting on a prior clear-road acceleration request.
      self.accel_hold_until_ns = self.now + FRESHNESS_NS
    else:
      dt = (timestamp - self.target.timestamp) * 1e-9
      if identifier != self.target.identifier or abs(distance - self.target.distance) > 3 + dt * (abs(speed) + 15):
        self.track_id += 1
        self.accel_hold_until_ns = self.now + FRESHNESS_NS
    self.target = Target(distance, 0., speed, timestamp, identifier)


class RadarInterface(RadarInterfaceBase):
  trigger_msg = 0x2B8

  def __init__(self, CP):
    super().__init__(CP)
    self.pt: CANParser | None = None
    if CP.carFingerprint in TARGET_CARS and not CP.radarUnavailable:
      self.tracker = TargetTracker(CP.carFingerprint)
      dbc = DBC[CP.carFingerprint][Bus.pt]
      if self.tracker.dg:
        self.pt = CANParser(dbc, [(0x231, 50), (0x246, 50)], CanBus.main)
        self.rcp = CANParser(dbc, [(0x2B8, 10)], CanBus.camera)
      else:
        self.rcp = CANParser(dbc, [(0x2B8, 10), (0x2AB, 10)], CanBus.camera)

  def update(self, can_strings):
    if self.rcp is None:
      return super().update(can_strings)

    updated = self.rcp.update(can_strings)
    if self.pt is not None:
      self.pt.update(can_strings)
    self.tracker.update(self.rcp, self.pt)

    # The selector is 10 Hz, while radarTracks is 20 Hz. Poll even when
    # 0x2B8 stops arriving so a stale lead cannot linger unnoticed.
    self.frame += 1
    if self.frame % 5:
      return None
    return self._update(self.rcp, updated)

  def _update(self, rcp, updated_messages):
    ret = structs.RadarData()
    point = self.tracker.target
    if not rcp.can_valid or (self.pt is not None and not self.pt.can_valid):
      ret.errors.canError = True
    elif not self.tracker.healthy:
      ret.errors.radarUnavailableTemporary = True
    elif point is not None:
      ret.points = [structs.RadarData.RadarPoint(trackId=self.tracker.track_id, dRel=point.distance,
                                                yRel=point.lateral, vRel=point.speed)]
    return ret
