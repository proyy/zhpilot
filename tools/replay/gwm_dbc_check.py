"""Check GWM DBC values and the recorded cruise switch path in local rlogs."""
import argparse
import json
from collections import Counter
from pathlib import Path

from opendbc.can import CANPacker, CANParser
from opendbc.can.dbc import Msg, Signal
from opendbc.car.gwm.checksums import GWM_PT_DBCS
from openpilot.tools.lib.logreader import LogReader


def declared_mask(msg: Msg) -> int:
  mask = 0
  for signal in msg.sigs.values():
    bit = signal.start_bit
    for _ in range(signal.size):
      mask |= 1 << bit
      if signal.is_little_endian:
        bit += 1
      else:
        bit = bit - 1 if bit % 8 else bit + 15
  return mask


def signal_shift(msg: Msg, signal: Signal) -> int:
  if signal.is_little_endian:
    return signal.start_bit
  byte, bit = divmod(signal.start_bit, 8)
  return (msg.size - byte) * 8 - (7 - bit) - signal.size


def can_packets(path: Path):
  if path.suffix == '.jsonl':
    # Device SD dumps contain whitespace-delimited time, bus, hex address and payload.
    with path.open() as stream:
      for line in stream:
        stamp, bus, addr, payload = line.split()
        seconds, _, fraction = stamp.partition('.')
        nanos = int(seconds) * 10**9 + int(fraction.ljust(9, '0')[:9])
        yield nanos, [(int(bus), int(addr, 16), bytes.fromhex(payload))]
  else:
    for event in LogReader(str(path), only_union_types=True):
      if event.which() == 'can':
        yield event.logMonoTime, ((f.src, f.address, bytes(f.dat)) for f in event.can)


def check_files(paths: list[Path], dbc: str = "gwm_tank_500_pt") -> dict:
  packer = CANPacker(dbc)
  messages = packer.dbc.addr_to_msg
  masks = {addr: declared_mask(msg) for addr, msg in messages.items()}
  layouts = {addr: [(s, signal_shift(msg, s), (1 << s.size) - 1) for s in msg.sigs.values()]
             for addr, msg in messages.items()}
  parsers = {}
  checked = Counter()
  outside_dbc = Counter()
  bad_length = Counter()
  mismatches = Counter()
  value_errors = Counter()
  template_frames = Counter()
  template_errors = Counter()
  checksum_errors = Counter()
  opaque_templates = Counter()
  parser_rejections = Counter()
  stalk = {"chassis": Counter(), "camera_tx_echo": Counter()}
  cruise = {"camera": Counter(), "chassis_tx_echo": Counter()}
  for path in paths:
    parsers.clear()
    for nanos, frames in can_packets(path):
      for bus, addr, data in frames:
        if addr == 0x0A1 and len(data) == 8 and bus in (0, 130):
          switches = stalk["chassis" if bus == 0 else "camera_tx_echo"]
          switches["frames"] += 1
          switches["enable_pressed"] += bool(data[5] & 0x80)
          switches["cancel_pressed"] += bool(data[5] & 0x40)
        if addr == 0x2AB and len(data) == 64 and bus in (2, 128):
          cruise["camera" if bus == 2 else "chassis_tx_echo"][(data[18] >> 3) & 7] += 1
        if bus not in (0, 2):
          continue
        key = f'{bus}:{addr:#x}/{len(data)}'
        if addr not in messages:
          outside_dbc[key] += 1
          continue
        if len(data) != messages[addr].size:
          bad_length[key] += 1
          continue
        if (bus, addr) not in parsers:
          parsers[bus, addr] = CANParser(packer.dbc.name, [(addr, 0)], bus)
        parser = parsers[bus, addr]
        updated = parser.update([(nanos, [(addr, data, bus)])])
        checked[addr] += 1
        little = int.from_bytes(data, 'little')
        big = int.from_bytes(data, 'big')
        if addr not in updated:
          parser_rejections[key] += 1
          # Check the independent DBC layout even after capture losses or an invalid CRC.
          # Production rejection is reported separately from field interpretation.
          probe = CANParser(dbc, [(addr, 0)], bus)
          probe.message_states[addr].ignore_counter = probe.message_states[addr].ignore_checksum = True
          probe.update([(nanos, [(addr, data, bus)])])
          values = probe.vl[addr]
        else:
          values = parser.vl[addr]
        for signal in messages[addr].checksums:
          if data[signal.start_bit // 8] != signal.calc_checksum(addr, signal, data):
            checksum_errors[f'{key}/{signal.name}'] += 1
        for signal, shift, mask in layouts[addr]:
          raw = ((little if signal.is_little_endian else big) >> shift) & mask
          if signal.is_signed and raw >> (signal.size - 1):
            raw -= mask + 1
          expected = raw if signal.factor == 1 and signal.offset == 0 else raw * signal.factor + signal.offset
          if expected != values[signal.name]:
            value_errors[f'{key}/{signal.name}'] += 1
        packed = packer.make_can_msg(addr, bus, values)[1]
        changed_bits = int.from_bytes(packed, 'little') ^ little
        if changed_bits & masks[addr]:
          mismatches[key] += 1
        if (bus == 2 and addr in (0x12B, 0x143, 0x23D)) or (bus == 0 and addr == 0x0A1):
          template_frames[key] += 1
          if packed != data:
            opaque_templates[key] += 1
            if packer.make_can_msg(addr, bus, values, base=data)[1] != data:
              template_errors[key] += 1

  return {
    'dbc': dbc, 'segments': len(paths), 'parser_rejections': dict(parser_rejections),
    'templates_requiring_original_bytes': dict(opaque_templates),
    'checked_frames': checked.total(),
    'seen_messages': len(checked),
    'seen_signals': sum(len(messages[addr].sigs) for addr in checked),
    'checked_values': sum(count * len(messages[addr].sigs) for addr, count in checked.items()),
    'checked_crc_blocks': sum(count * len(messages[addr].checksums) for addr, count in checked.items()),
    'checksum_errors': dict(checksum_errors),
    'declared_messages': len(messages),
    'declared_signals': sum(len(msg.sigs) for msg in messages.values()),
    'declared_bits_by_message': {hex(addr): masks[addr].bit_count() for addr in sorted(messages)},
    'stalk': stalk, 'cruise_states': cruise,
    'unseen_messages': sorted(hex(addr) for addr in messages.keys() - checked.keys()),
    'wrong_dlc': dict(bad_length), 'value_errors': dict(value_errors),
    'roundtrip_errors': dict(mismatches), 'outside_dbc': dict(outside_dbc),
    'template_frames': dict(template_frames), 'template_roundtrip_errors': dict(template_errors),
  }


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('paths', type=Path, nargs='+', help='local rlog files or directories of route segments')
  parser.add_argument('--dbc', choices=sorted(GWM_PT_DBCS), default='gwm_tank_500_pt')
  args = parser.parse_args()
  paths = set()
  for path in args.paths:
    if path.is_file():
      paths.add(path.resolve())
    elif path.is_dir():
      paths.update(f.resolve() for f in path.rglob('rlog*') if f.is_file() and f.name in ('rlog', 'rlog.bz2', 'rlog.zst'))
    else:
      parser.error(f'path does not exist: {path}')
  if not paths:
    parser.error('no rlogs found')
  result = check_files(sorted(paths), args.dbc)
  print(json.dumps(result, indent=2))
  errors = any(result[key] for key in ('wrong_dlc', 'checksum_errors', 'value_errors', 'roundtrip_errors', 'template_roundtrip_errors'))
  raise SystemExit(int(not result['checked_frames'] or errors))
