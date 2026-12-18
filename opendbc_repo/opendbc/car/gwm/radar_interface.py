# zhpilot — GWM openpilot adaptation (open-source community project)
# GitHub: https://github.com/proyy/zhpilot
# License: see LICENSE.md / LICENSE (openpilot / sunnypilot upstream licenses)
# Risk: bench / learning use only — NOT for road use. Use at your own risk.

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
from opendbc.car.common.conversions import Conversions as CV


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


# Haval DG selected front target (0x2B8 DG_ADAS_2B8). Values from the zpilot
# DG radar decoder; the DBC carries distance (0.05 m), azimuth (signed deg) and
# a status-dependent 10-bit longitudinal speed.
DG_TARGET_SPEED_FACTOR_MPS = 0.0625
DG_MIN_TARGET_DISTANCE = 0.5
DG_MAX_TARGET_DISTANCE = 204.75
DG_MAX_TARGET_LATERAL_POSITION = 6.0
DG_MAX_TARGET_SPEED = 64.0
DG_MIN_RELATIVE_SPEED = -70.0
DG_MAX_RELATIVE_SPEED = 40.0
DG_MAX_DISTANCE_JUMP = 6.0
DG_MAX_LATERAL_JUMP = 2.5
DG_MAX_REL_SPEED_JUMP = 4.0
DG_MAX_RANGE_RATE_ERROR = 8.0
DG_MIN_SAMPLE_PERIOD = 0.05
DG_MAX_SAMPLE_PERIOD = 0.25
DG_VALID_TARGET_STATUSES = (1, 2, 3)
DG_MIN_CONFIRMATION_FRAMES = 2
DG_TARGET_ADDR = 0x2B8


def dg_target_longitudinal_speed_mps(status: int, raw_speed: int) -> float:
  """Decode 0x2B8's status-dependent ten-bit target-speed representation."""
  counts = raw_speed
  if status != 1 and raw_speed & 0x200:
    counts -= 0x400
  return counts * DG_TARGET_SPEED_FACTOR_MPS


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
  """Raptor/DG longitudinal is gated on their OEM target stream being healthy."""
  return not (CP.carFingerprint in (CAR.GWM_HAVAL_RAPTOR_23_24, CAR.GWM_HAVAL_DG) and
              CP.openpilotLongitudinalControl and not radar_interface.oem_healthy)


class RadarInterface(RadarInterfaceBase):
  def __init__(self, CP, CP_SP, clock=boot_time_ns):
    super().__init__(CP, CP_SP)
    self.dg = CP.carFingerprint == CAR.GWM_HAVAL_DG
    self.enabled = self.dg or CP.carFingerprint == CAR.GWM_HAVAL_RAPTOR_23_24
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
    if self.enabled and not self.dg:
      self.rcp = CANParser(DBC[CP.carFingerprint][Bus.pt], [("CAM_2B8", 10), ("ACC", 10)], 2)
    if self.dg:
      dbc = DBC[CP.carFingerprint][Bus.pt]
      self.dg_rcp = CANParser(dbc, [("DG_ADAS_2B8", 10)], 2)
      self.dg_vcp = CANParser(dbc, [("DG_WHEEL_SPEED_FRONT", 50), ("DG_WHEEL_SPEED_REAR", 50)], 0)
      self.dg_valid_target_frames = 0
      self.dg_previous_target = None
      self.dg_track_id = 0
      self.dg_last_status = "waiting"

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
    if self.dg:
      return self._update_dg(can_packets)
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

  def _update_dg(self, can_packets):
    """Haval DG 0x2B8 selected-target reader (simplified zpilot DG port)."""
    self.frame += 1
    updated = self.dg_rcp.update(can_packets)
    self.dg_vcp.update(can_packets)
    if DG_TARGET_ADDR not in updated:
      return None
    ret = structs.RadarData()
    stream_ok = bool(self.dg_rcp.can_valid and self.dg_vcp.can_valid)
    if not stream_ok:
      ret.errors.canError = True
    self.oem_healthy = False
    if not stream_ok:
      self.pts.pop(DG_TARGET_ADDR, None)
      self.dg_previous_target = None
      self.dg_valid_target_frames = 0
      self.dg_last_status = "stream_invalid"
      return ret

    target = self.dg_rcp.vl["DG_ADAS_2B8"]
    status = int(target["PRIMARY_TARGET_STATUS_RAW"])
    distance = float(target["PRIMARY_TARGET_DISTANCE"])
    azimuth = math.radians(float(target["PRIMARY_TARGET_AZIMUTH"]))
    lateral_position = distance * math.tan(azimuth)
    target_speed = dg_target_longitudinal_speed_mps(
      status, int(target["PRIMARY_TARGET_LONGITUDINAL_SPEED_RAW"]))
    wf = self.dg_vcp.vl["DG_WHEEL_SPEED_FRONT"]
    wr = self.dg_vcp.vl["DG_WHEEL_SPEED_REAR"]
    wheel_kph = (wf["FRONT_LEFT_WHEEL_SPEED"] + wf["FRONT_RIGHT_WHEEL_SPEED"] +
                 wr["REAR_LEFT_WHEEL_SPEED"] + wr["REAR_RIGHT_WHEEL_SPEED"]) / 4.0
    relative_speed = target_speed - wheel_kph * CV.KPH_TO_MS
    timestamp = int(self.dg_rcp.ts_nanos["DG_ADAS_2B8"]["PRIMARY_TARGET_DISTANCE"])

    plausible = (
      status in DG_VALID_TARGET_STATUSES
      and DG_MIN_TARGET_DISTANCE <= distance <= DG_MAX_TARGET_DISTANCE
      and abs(lateral_position) <= DG_MAX_TARGET_LATERAL_POSITION
      and abs(target_speed) <= DG_MAX_TARGET_SPEED
      and DG_MIN_RELATIVE_SPEED <= relative_speed <= DG_MAX_RELATIVE_SPEED
      and timestamp > 0
    )
    # status 0 is the OEM "no selected target" report: a healthy clear stream.
    clear = status == 0
    self.oem_healthy = bool(plausible or clear)
    if clear or not plausible:
      self.pts.pop(DG_TARGET_ADDR, None)
      self.dg_previous_target = None
      self.dg_valid_target_frames = 0
      self.dg_last_status = "clear" if clear else f"implausible_status_{status}"
      return ret

    continuous = False
    if self.dg_previous_target is not None:
      p_ts, p_status, p_dist, p_lat, p_vrel = self.dg_previous_target
      dt = (timestamp - p_ts) * 1e-9
      distance_rate = (distance - p_dist) / dt if dt > 0.0 else float("inf")
      continuous = (
        p_status in DG_VALID_TARGET_STATUSES
        and DG_MIN_SAMPLE_PERIOD <= dt <= DG_MAX_SAMPLE_PERIOD
        and abs(distance - p_dist) <= DG_MAX_DISTANCE_JUMP
        and abs(lateral_position - p_lat) <= DG_MAX_LATERAL_JUMP
        and abs(relative_speed - p_vrel) <= DG_MAX_REL_SPEED_JUMP
        and abs(distance_rate - relative_speed) <= DG_MAX_RANGE_RATE_ERROR
      )
    if self.dg_previous_target is not None and not continuous:
      # Target jump / re-selection / cut-in: briefly inhibit positive accel so a
      # newly selected nearer target is not accelerated into (same as Raptor).
      self.accel_hold_until_ns = self.clock() + FRESHNESS_NS
    self.dg_valid_target_frames = (self.dg_valid_target_frames + 1) if continuous else 1
    self.dg_previous_target = (timestamp, status, distance, lateral_position, relative_speed)
    self.dg_last_status = "target"

    if self.dg_valid_target_frames < DG_MIN_CONFIRMATION_FRAMES:
      self.pts.pop(DG_TARGET_ADDR, None)
      return ret

    if DG_TARGET_ADDR not in self.pts:
      point = structs.RadarData.RadarPoint()
      point.trackId = self.dg_track_id
      self.dg_track_id += 1
      self.pts[DG_TARGET_ADDR] = point
    point = self.pts[DG_TARGET_ADDR]
    point.dRel = distance
    # DG azimuth is right-positive; RadarData is left-positive.
    point.yRel = -lateral_position
    point.vRel = relative_speed
    point.aRel = float("nan")
    point.yvRel = float("nan")
    point.measured = True
    ret.points = list(self.pts.values())
    return ret
