"""Raptor OEM camera target reader using the merged vehicle DBC.

300ms is this receiver's engineering freshness limit, NOT an OEM timeout.
The tested reference-point correction remains in radard's existing app setting.
"""
import math
import time

from opendbc.can import CANParser
from opendbc.car import Bus, structs
from opendbc.car.gwm.values import CAR, DBC
from opendbc.car.interfaces import RadarInterfaceBase


FRESHNESS_NS = 300_000_000
PAIR_SKEW_NS = 60_000_000
# The OEM target report is observed up to about 119.6 m. 130 m is a sanity
# bound, not a claim that the OEM radar remains accurate beyond its physical
# range. It prevents the last edge target (119.1-119.6 m) from invalidating the
# whole target stream.
MAX_OBSERVED_RANGE_M = 130.0
# The camera's echo field is coarser than the raw range. At a valid target the
# two values can differ by one or two counts (observed at 46-60 m and 119 m).
# Larger differences indicate a stale/mixed pair, not a usable target.
ECHO_TOLERANCE_COUNTS = 2
# A target acquisition or target switch can reject one or two pairs. Keep the
# fail-closed longitudinal gate while this is happening, but delay the
# radar-unavailable error so a short reacquisition does not raise
# radarTempUnavailable/commIssue or disengage openpilot.
RADAR_UNAVAILABLE_GRACE_NS = 500_000_000


def boot_time_ns():
  if hasattr(time, "CLOCK_BOOTTIME"):
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)
  return time.monotonic_ns()


def target_pair_consistent(raw: int, echo: int, state: int, target_counter: int,
                           counter: int, identifier: int) -> bool:
  """Cross-check the two OEM target messages before accepting a pair."""
  present = state != 0
  return (abs((raw >> 3) - echo) <= ECHO_TOLERANCE_COUNTS and
          (raw > 0) == present and
          target_counter == counter and
          target_counter < 15 and
          (not present or 0 < identifier < 128))


def oem_longitudinal_ready(CP, radar_interface):
  """Only the measured Raptor port is gated; other cars retain their old path."""
  return not (CP.carFingerprint == CAR.GWM_HAVAL_RAPTOR_23_24 and
              CP.openpilotLongitudinalControl and not radar_interface.oem_healthy)


class RadarInterface(RadarInterfaceBase):
  def __init__(self, CP, CP_SP, clock=boot_time_ns):
    super().__init__(CP, CP_SP)
    self.enabled = CP.carFingerprint == CAR.GWM_HAVAL_RAPTOR_23_24
    self.clock = clock
    self.oem_healthy = False
    self.oem_status = {"status": "waiting", "receiver_freshness_ms": 300}
    self.last_pair = (0, 0)
    self.last_good_ns = 0
    self.good_pairs = 0
    self.target = None
    self.last_target = None
    self.track_generation = 0
    self.track_id = 0
    self.accel_hold_until_ns = 0
    self.target_discontinuities = 0
    self.fault_reason = "waiting_for_pair"
    self.last_rejected_pair = None
    self.unhealthy_since_ns = 0
    if self.enabled:
      self.rcp = CANParser(DBC[CP.carFingerprint][Bus.pt], [("CAM_2B8", 10), ("ACC", 10)], 2)

  def _set_health(self, healthy: bool, now: int) -> None:
    if healthy:
      self.unhealthy_since_ns = 0
    elif self.unhealthy_since_ns == 0:
      self.unhealthy_since_ns = now
    self.oem_healthy = healthy

  def _pair_update(self, now):
    b = self.rcp.vl["CAM_2B8"]
    a = self.rcp.vl["ACC"]
    bt = int(self.rcp.ts_nanos["CAM_2B8"]["OEM_TARGET_RANGE_RAW"])
    at = int(self.rcp.ts_nanos["ACC"]["OEM_TARGET_STATE"])
    fresh = (bt > 0 and at > 0 and 0 <= now-bt <= FRESHNESS_NS and 0 <= now-at <= FRESHNESS_NS)
    parser_ok = self.rcp.can_valid
    if not fresh or not parser_ok:
      self.fault_reason = "stale_or_missing" if not fresh else "checksum_counter_or_can_error"
      self.good_pairs = 0
      self._set_health(False, now)
      self.target = None
      return

    if bt > self.last_pair[0] and at > self.last_pair[1] and abs(bt-at) <= PAIR_SKEW_NS:
      self.last_pair = (bt, at)
      raw = int(b["OEM_TARGET_RANGE_RAW"])
      identifier = int(b["OEM_TARGET_ID"])
      state = int(a["OEM_TARGET_STATE"])
      echo = int(a["OEM_TARGET_RANGE_ECHO_RAW"])
      target_counter = int(a["OEM_TARGET_COUNTER"])
      speed = (int(b["OEM_TARGET_REL_SPEED_RAW"])-4096)/32.0
      present = state != 0
      match = target_pair_consistent(raw, echo, state, target_counter,
                                     int(a["COUNTER"]), identifier)
      distance = raw/16.0
      bounded = not present or (math.isfinite(speed) and -50 <= speed <= 50 and 0 < distance <= MAX_OBSERVED_RANGE_M)
      plausible = True
      if present and self.last_target and self.last_target[0] == identifier:
        old_id, old_d, old_t = self.last_target
        dt = (min(bt, at)-old_t)/1e9
        if 0 < dt < .31:
          plausible = abs(distance-old_d) <= 3.0+dt*(abs(speed)+15.0)
      if not (match and bounded):
        self.fault_reason = "pair_mismatch" if not match else "outside_validated_envelope"
        if self.good_pairs or self.last_rejected_pair is None:
          self.last_rejected_pair = dict(reason=self.fault_reason, timeNs=now,
                                         rangeTimeNs=bt, statusTimeNs=at,
                                         rawRange=raw, rangeEcho=echo, echoDelta=(raw >> 3)-echo,
                                         maxRangeM=MAX_OBSERVED_RANGE_M, state=state, targetId=identifier,
                                         relativeSpeed=speed, targetCounter=target_counter, counter=int(a["COUNTER"]))
        self.good_pairs = 0
        self._set_health(False, now)
        self.target = None
        return
      # The OEM identifier can be reused during selection/loss of a target.
      # A cross-checked range discontinuity is a new track, not an ECU fault.
      # Reset the speed filter on both closer cut-ins and farther selections;
      # do not interpret a nearer, valid target as an empty road.
      new_track = present and (self.last_target is None or identifier != self.last_target[0] or not plausible)
      if new_track:
        self.track_generation += 1
        self.track_id = self.track_generation
      if not plausible:
        self.target_discontinuities += 1
        self.accel_hold_until_ns = now + FRESHNESS_NS
      self.good_pairs += 1
      self.last_good_ns = min(bt, at)
      self.target = (identifier, distance, speed) if present else None
      self.last_target = (identifier, distance, self.last_good_ns) if present else None
      self.fault_reason = "recovering" if self.good_pairs < 3 else ""

    self._set_health(self.good_pairs >= 3 and 0 <= now-self.last_good_ns <= FRESHNESS_NS, now)
    if not self.oem_healthy and not self.fault_reason:
      self.fault_reason = "unpaired_or_stale"

  def update(self, can_packets):
    if not self.enabled:
      return super().update(can_packets)
    self.frame += 1
    now = self.clock()
    self.rcp.update(can_packets)
    self._pair_update(now)
    unhealthy_age_ms = 0.0 if self.oem_healthy or self.unhealthy_since_ns == 0 else (now - self.unhealthy_since_ns) / 1e6
    unavailable_reported = (not self.oem_healthy and self.unhealthy_since_ns > 0 and
                            now - self.unhealthy_since_ns >= RADAR_UNAVAILABLE_GRACE_NS)
    self.oem_status = {"status": "target" if self.oem_healthy and self.target else "clear" if self.oem_healthy else self.fault_reason,
                       "healthy": self.oem_healthy, "target": self.target,
                       "last_good_ns": self.last_good_ns, "receiver_freshness_ms": 300,
                       "track_generation": self.track_generation, "target_discontinuities": self.target_discontinuities,
                       "positive_accel_inhibited": now < self.accel_hold_until_ns,
                       "unhealthy_age_ms": unhealthy_age_ms, "unavailable_after_ms": RADAR_UNAVAILABLE_GRACE_NS/1e6,
                       "unavailable_reported": unavailable_reported,
                       "echo_tolerance_counts": ECHO_TOLERANCE_COUNTS, "max_range_m": MAX_OBSERVED_RANGE_M,
                       "last_rejected_pair": self.last_rejected_pair,
                       "target_reference": "OEM camera, physical reference not calibrated"}
    if self.frame % 5:
      return None
    ret = structs.RadarData()
    if not self.oem_healthy:
      # Short target acquisition/switch gaps stay a valid empty RadarData. The
      # longitudinal gate in card.py still closes while oem_healthy is false.
      if unavailable_reported:
        ret.errors.radarUnavailableTemporary = True
      return ret
    if self.target:
      identifier, distance, speed = self.target
      pt = structs.RadarData.RadarPoint()
      pt.trackId = self.track_id
      pt.dRel = distance
      # Lateral position is not decoded; selected OEM longitudinal target only.
      pt.yRel = 0.0
      pt.vRel = speed
      pt.aRel = float("nan")
      pt.yvRel = float("nan")
      pt.measured = True
      ret.points = [pt]
    return ret
