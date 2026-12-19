#!/usr/bin/env python3
"""Offline GWM CAN validation. Does not open a Panda or send any frames."""
import argparse
import json
import warnings
from collections import Counter
from pathlib import Path

from opendbc.car import CanData, structs
from opendbc.car.car_helpers import can_fingerprint, interfaces
from opendbc.car.gwm.values import CAR
from opendbc.car.logreader import LogReader


def packets(log):
  vehicle_mode = None
  for event in log:
    if event.which() == "pandaStates" and event.pandaStates:
      # Older routes assign different brand IDs. Only distinguish generic
      # passive/diagnostic modes from a vehicle safety mode here.
      vehicle_mode = event.pandaStates[0].safetyModel.raw not in (0, 3, 19)
    elif event.which() == "can":
      yield event.logMonoTime, vehicle_mode, [CanData(f.address, f.dat, f.src) for f in event.can if f.src in (0, 2)]


def replay(path: Path, check_safety: bool) -> dict:
  log = LogReader(str(path), only_union_types=True)
  expected = log.first("carParams")
  stream = iter(packets(log))
  candidate, fingerprint = can_fingerprint(lambda wait_for_one=False: [next(stream, (0, None, []))[2]])
  result = {"file": str(path), "recorded": expected.carFingerprint if expected else None, "identified": candidate}
  if candidate not in set(CAR):
    return result | {"error": "no unique GWM fingerprint"}
  if expected and expected.carFingerprint in set(CAR) and candidate != expected.carFingerprint:
    return result | {"error": "recorded model differs"}
  interface = interfaces[candidate]
  cp = interface.get_params(candidate, fingerprint, [], False, False, False)
  ci = interface(cp)
  radar = ci.RadarInterface(cp)
  command = structs.CarControl().as_reader()
  safety = None
  if check_safety:
    from opendbc.safety.tests.libsafety import libsafety_py
    safety = libsafety_py.libsafety
    cfg = cp.safetyConfigs[0]
    if safety.set_safety_hooks(cfg.safetyModel.raw, cfg.safetyParam) != 0:
      raise RuntimeError("GWM safety hook unavailable")
    safety.init_tests()

  counts = Counter()
  invalid = Counter()
  rejected = Counter()
  radar_errors = Counter()
  next_tick = 1_000_000_000
  start = None
  previous_mode = None
  for timestamp, vehicle_mode, frames in packets(log):
    if start is None:
      start = timestamp
    if safety is not None:
      if vehicle_mode and not previous_mode:
        # Match the recorded relay transition. Boot traffic on the joined
        # buses must not latch a fault into the newly selected safety mode.
        if safety.set_safety_hooks(cfg.safetyModel.raw, cfg.safetyParam) != 0:
          raise RuntimeError("cannot select GWM safety mode")
        safety.init_tests()
        next_tick = timestamp - start + 1_000_000_000
      previous_mode = vehicle_mode
      safety.set_timer(((timestamp - start) // 1000) & 0xffffffff)
      for addr, dat, bus in frames:
        counts["rx"] += 1
        if not safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, bus, dat)):
          rejected[f"{bus}:{addr:#x}"] += 1
    batch = [(timestamp, frames)]
    cs = ci.update(batch)
    rr = radar.update(batch)
    counts["packets"] += 1
    counts["inactive_tx"] += len(ci.apply(command, timestamp)[1])
    if timestamp - start < 1_000_000_000:
      continue
    counts["after_warmup"] += 1
    if safety is not None and timestamp - start >= next_tick:
      safety.safety_tick()
      counts["safety_checks"] += 1
      counts["safety_invalid"] += int(not safety.safety_config_valid())
      if vehicle_mode:
        counts["vehicle_mode_checks"] += 1
        counts["relay_faults"] += int(safety.get_relay_malfunction())
      else:
        counts["relay_unverified"] += 1
      next_tick += 1_000_000_000
    if not cs.canValid:
      counts["invalid"] += 1
      for parser in ci.can_parsers.values():
        for addr, state in parser.message_states.items():
          if not state.valid(timestamp, parser.bus_timeout) or state.counter_fail:
            invalid[f"{parser.bus}:{addr:#x}"] += 1
    if rr is not None and not cp.radarUnavailable:
      counts["radar_updates"] += 1
      counts["radar_points"] += len(rr.points)
      errors = [name for name, active in rr.errors.to_dict().items() if active]
      counts["radar_errors"] += int(bool(errors))
      radar_errors.update(errors)

  result.update(counts=counts, invalid_messages=invalid, rejected_rx=rejected, radar_errors=radar_errors)
  if not counts["after_warmup"] or counts["invalid"] or counts["inactive_tx"] or counts["safety_invalid"] or counts["relay_faults"] or rejected:
    result["error"] = "incomplete or failed CAN replay"
  return result


if __name__ == "__main__":
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("rlogs", nargs="+", type=Path)
  parser.add_argument("--safety", action="store_true", help="also build and check the development C RX hooks")
  args = parser.parse_args()
  failed = False
  for name in args.rlogs:
    with warnings.catch_warnings(record=True) as caught:
      warnings.simplefilter("always", RuntimeWarning)
      report = replay(name, args.safety)
    if caught:
      report["warnings"] = sorted({str(w.message) for w in caught})
      report.setdefault("error", "partial replay, check input log")
    print(json.dumps(report, ensure_ascii=False), flush=True)
    failed |= "error" in report
  raise SystemExit(int(failed))
