"""Rebuild EPS-directed GWM steering frames from the corresponding camera observation."""
import argparse
import json
from collections import Counter, deque
from pathlib import Path

from opendbc.can import CANPacker, CANParser
from opendbc.car.gwm.checksums import GWM_PT_DBCS
from opendbc.car.gwm.gwmcan import create_steer_command
from opendbc.car.gwm.values import CanBus
from openpilot.tools.replay.gwm_dbc_check import can_packets


def check(paths, dbc):
  counts = Counter()
  differences = Counter()
  packer = CANPacker(dbc)
  for path in paths:
    parser = CANParser(dbc, [(0x12B, 50)], CanBus.camera)
    templates = deque(maxlen=12)
    for nanos, frames in can_packets(path):
      for bus, addr, data in frames:
        if addr != 0x12B or len(data) != 64:
          continue
        if bus == CanBus.camera:
          if parser.update([(nanos, [(addr, data, bus)])]):
            templates.append((nanos, data, dict(parser.vl[addr])))
        elif bus == 128:
          counts['eps_echoes'] += 1
          count = data[15] & 15
          req = (data[15] >> 5) & 1
          direction = data[12] >> 7
          torque_raw = (data[12] & 127) << 3 | data[13] >> 5
          torque = (torque_raw ^ 512) - 512 + 1
          inverse = (data[9] & 3) << 6 | data[10] >> 2
          basic = 60 - count - 8 * req - 2 * direction + req * direction
          counts['inverse_or_checksum_errors'] += int(inverse != (1 - torque) % 256 or (data[9] >> 2) != basic % 64)
          counts['active_echoes'] += req
          for time, base, values in reversed(templates):
            if nanos - time <= 100_000_000 and base[56:] == data[56:]:
              counts['matched_camera_template'] += 1
              counts['matched_active'] += req
              _, rebuilt, _ = create_steer_command(packer, CanBus, values, count, torque, bool(req), base=base)
              if rebuilt == data:
                counts['exact_payloads'] += 1
              else:
                differences.update(i for i in range(64) if rebuilt[i] != data[i])
              break
  return {'dbc': dbc, 'segments': len(paths), 'counts': counts, 'different_byte_offsets': differences}


if __name__ == '__main__':
  cli = argparse.ArgumentParser(description=__doc__)
  cli.add_argument('--dbc', required=True, choices=sorted(GWM_PT_DBCS))
  cli.add_argument('paths', nargs='+', type=Path)
  args = cli.parse_args()
  files = sorted({f for p in args.paths for f in ([p] if p.is_file() else p.rglob('rlog.*'))
                  if f.suffix in ('.bz2', '.zst', '.jsonl')})
  if not files:
    cli.error('no capture files')
  result = check(files, args.dbc)
  print(json.dumps(result, indent=2))
  raise SystemExit(int(not result['counts']['matched_camera_template'] or result['counts']['inverse_or_checksum_errors'] != 0
                       or bool(result['different_byte_offsets'])))
