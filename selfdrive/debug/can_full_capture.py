#!/usr/bin/env python3
"""Read-only recorder for raw vehicle CAN plus low-rate vehicle/radar context.

This tool subscribes to existing cereal `can` and `sendcan` publishers. It
never opens a Panda device directly and never publishes or writes CAN frames.
"""

import argparse
import gzip
import json
import re
import shutil
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from sys import path as python_path
from threading import Event

# Keep imports working when invoked directly from the repository checkout.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in python_path:
  python_path.insert(0, str(REPO_ROOT))

import cereal.messaging as messaging


KNOWN_GWM_IDS = {
  0x16F: "RADAR_BEHIND (rear BSM status in the current GWM DBC)",
  0x143: "ACC_CMD (control/status frame, not a target list)",
  0x2AB: "ACC (cruise status/settings in the current GWM DBC)",
}
MAX_UNIQUE_SAMPLES = 64
MAX_PAYLOAD_SAMPLES = 3


def wall_iso(mono_ns, wall_minus_mono_ns):
  wall_ns = mono_ns + wall_minus_mono_ns
  return datetime.fromtimestamp(wall_ns / 1e9, timezone.utc).astimezone().isoformat(timespec="milliseconds")


def jsonl_write(stream, value):
  stream.write(json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
  stream.write("\n")


def safe_float(value):
  value = float(value)
  return value if value == value and abs(value) != float("inf") else None


def load_dbc_names(dbc_path):
  names = dict(KNOWN_GWM_IDS)
  if dbc_path is None:
    return names, None

  path = Path(dbc_path).expanduser().resolve()
  with path.open("r", encoding="utf-8", errors="replace") as dbc_file:
    for line in dbc_file:
      match = re.match(r"BO_\s+(\d+)\s+([^:\s]+)", line)
      if match:
        names[int(match.group(1))] = match.group(2)
  return names, str(path)


def discover_gwm_dbc():
  repo_root = REPO_ROOT
  candidates = (
    repo_root / "opendbc" / "dbc" / "gwm_haval_raptor_pt.dbc",
    repo_root / "opendbc_repo" / "opendbc" / "dbc" / "gwm_haval_raptor_pt.dbc",
  )
  return next((path for path in candidates if path.is_file()), None)


class MessageStats:
  def __init__(self, direction, src, address, data_len):
    self.direction = direction
    self.src = src
    self.bus = src & 0x7F
    self.address = address
    self.data_len = data_len
    self.count = 0
    self.first_mono_ns = None
    self.last_mono_ns = None
    self.max_gap_ns = 0
    self.payload_changes = 0
    self.previous_payload = None
    self.changed_offsets = set()
    self.byte_values = [set() for _ in range(data_len)]
    self.payload_samples = []
    self.unique_payloads = set()
    self.unique_payloads_capped = False

  def add(self, mono_ns, data):
    self.count += 1
    if self.first_mono_ns is None:
      self.first_mono_ns = mono_ns
    elif self.last_mono_ns is not None:
      self.max_gap_ns = max(self.max_gap_ns, mono_ns - self.last_mono_ns)
    self.last_mono_ns = mono_ns

    if self.previous_payload is not None:
      if data != self.previous_payload:
        self.payload_changes += 1
      for index, (old, new) in enumerate(zip(self.previous_payload, data)):
        if old != new:
          self.changed_offsets.add(index)
    self.previous_payload = data

    for index, byte in enumerate(data):
      self.byte_values[index].add(byte)
    if len(self.payload_samples) < MAX_PAYLOAD_SAMPLES:
      self.payload_samples.append(data.hex())
    if len(self.unique_payloads) < MAX_UNIQUE_SAMPLES:
      self.unique_payloads.add(data)
    else:
      self.unique_payloads_capped = True

  def as_dict(self, wall_minus_mono_ns, names):
    elapsed = max(0.001, (self.last_mono_ns - self.first_mono_ns) / 1e9) if self.count > 1 else 0.001
    offsets = sorted(self.changed_offsets)
    return {
      "direction": self.direction,
      "src": self.src,
      "bus": self.bus,
      "address": self.address,
      "address_hex": "0x%X" % self.address,
      "message_name": names.get(self.address),
      "dlc": self.data_len,
      "frames": self.count,
      "frames_per_second": round((self.count - 1) / elapsed, 3) if self.count > 1 else 0.0,
      "max_interframe_gap_s": round(self.max_gap_ns / 1e9, 6),
      "first_wall": wall_iso(self.first_mono_ns, wall_minus_mono_ns),
      "last_wall": wall_iso(self.last_mono_ns, wall_minus_mono_ns),
      "payload_change_ratio": round(self.payload_changes / max(1, self.count - 1), 4),
      "changing_byte_offsets": offsets,
      "byte_value_counts": [len(values) for values in self.byte_values],
      "byte_values_hex": [["%02X" % value for value in sorted(values)[:16]] for values in self.byte_values],
      "byte_values_truncated": [len(values) > 16 for values in self.byte_values],
      "unique_payloads_observed_at_least": len(self.unique_payloads),
      "unique_payload_count_capped": self.unique_payloads_capped,
      "payload_samples_hex": self.payload_samples,
    }


def context_record(topic, msg, mono_ns):
  payload = {"topic": topic, "topic_mono_ns": mono_ns}
  if topic == "carState":
    car = msg.carState
    payload.update({
      "speed_mps": safe_float(car.vEgo),
      "speed_kph": safe_float(float(car.vEgo) * 3.6),
      "gear": str(car.gearShifter),
      "standstill": bool(car.standstill),
      "oem_cruise_enabled": bool(car.cruiseState.enabled),
      "left_blindspot": bool(car.leftBlindspot),
      "right_blindspot": bool(car.rightBlindspot),
    })
  elif topic == "selfdriveState":
    state = msg.selfdriveState
    payload.update({"enabled": bool(state.enabled), "active": bool(state.active), "state": str(state.state)})
  elif topic == "radarState":
    radar = msg.radarState
    leads = []
    for lead in (radar.leadOne, radar.leadTwo):
      leads.append({
        "status": bool(lead.status),
        "radar": bool(lead.radar),
        "track_id": int(lead.radarTrackId),
        "distance_m": safe_float(lead.dRel),
        "relative_speed_mps": safe_float(lead.vRel),
      })
    payload.update({"leads": leads})
  elif topic == "liveTracks":
    points = msg.liveTracks.points
    payload["track_count"] = len(points)
    payload["tracks"] = [{
      "track_id": int(point.trackId),
      "distance_m": safe_float(point.dRel),
      "lateral_m": safe_float(point.yRel),
      "relative_speed_mps": safe_float(point.vRel),
      "measured": bool(point.measured),
    } for point in points[:32]]
  return payload


def default_output_dir():
  c3x_media = Path("/data/media/0")
  if c3x_media.is_dir():
    return str(c3x_media / "zhpilot_can_captures")
  return str(Path.home() / "zhpilot_can_captures")


def capture(args, stop_event=None):
  if stop_event is None:
    stop_event = Event()
  out_dir = Path(args.out_dir).expanduser()
  out_dir.mkdir(parents=True, exist_ok=True)
  free_gb = shutil.disk_usage(str(out_dir)).free / (1024 ** 3)
  if free_gb < args.min_free_gb:
    raise RuntimeError("剩余空间 %.2f GiB，小于安全阈值 %.2f GiB；没有开始采集" % (free_gb, args.min_free_gb))

  timestamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
  label = re.sub(r"[^A-Za-z0-9_-]+", "_", args.label).strip("_") or "capture"
  prefix = "%s_%s" % (label, timestamp)
  can_path = out_dir / (prefix + "_can.jsonl.gz")
  context_path = out_dir / (prefix + "_context.jsonl.gz")
  summary_path = out_dir / (prefix + "_summary.json")

  dbc_path = args.dbc or discover_gwm_dbc()
  names, dbc_loaded = load_dbc_names(dbc_path) if dbc_path else (dict(KNOWN_GWM_IDS), None)
  wall_minus_mono_ns = time.time_ns() - time.monotonic_ns()
  start_mono_ns = time.monotonic_ns()
  start_wall_ns = start_mono_ns + wall_minus_mono_ns
  deadline = start_mono_ns + int(args.duration * 1e9)
  stats = {}
  source_counts = Counter()
  frame_count = 0
  stop_reason = "duration_elapsed"
  latest_context = {}
  last_context_ns = 0
  last_flush_frames = 0
  last_progress_ns = start_mono_ns
  can_sock = messaging.sub_sock("can")
  sendcan_sock = messaging.sub_sock("sendcan")
  context_socks = {topic: messaging.sub_sock(topic) for topic in ("carState", "selfdriveState", "radarState", "liveTracks")}
  can_file = gzip.open(str(can_path), "wt", encoding="utf-8", compresslevel=1)
  context_file = gzip.open(str(context_path), "wt", encoding="utf-8", compresslevel=1)

  metadata = {
    "type": "metadata",
    "schema_version": 1,
    "label": args.label,
    "phase": args.phase,
    "acc_state": args.acc_state,
    "target_state": args.target_state,
    "target_distance_m": args.target_distance_m,
    "note": args.note,
    "start_wall": datetime.fromtimestamp(start_wall_ns / 1e9, timezone.utc).astimezone().isoformat(timespec="seconds"),
    "duration_requested_s": args.duration,
    "cereal_topics": ["can", "sendcan"],
    "sendcan_semantics": "只订阅 C3X 计划发送的命令帧；不代表已在总线上成功发送",
    "read_only": True,
    "can_tx_used": False,
    "dbc_path": dbc_loaded,
    "message_name_source": "DBC BO_ records plus built-in GWM notes; names do not prove radar function",
  }
  jsonl_write(can_file, metadata)
  jsonl_write(context_file, metadata)
  print("只读 CAN 采集已开始；不会发送 CAN 帧。输出目录：%s" % out_dir)
  print("标签=%s，阶段=%s，计划时长=%ss，当前剩余空间=%.2f GiB" % (args.label, args.phase, args.duration, free_gb))

  try:
    while time.monotonic_ns() < deadline and not stop_event.is_set():
      messages = messaging.drain_sock(can_sock, wait_for_one=True)
      for event in messages:
        event_mono_ns = int(event.logMonoTime) or time.monotonic_ns()
        for frame in event.can:
          src = int(frame.src)
          address = int(frame.address)
          data = bytes(frame.dat)
          key = ("rx", src, address, len(data))
          stat = stats.get(key)
          if stat is None:
            stat = stats[key] = MessageStats("rx", src, address, len(data))
          stat.add(event_mono_ns, data)
          source_counts["rx:%d" % src] += 1
          frame_count += 1
          jsonl_write(can_file, {
            "direction": "rx",
            "t_wall": wall_iso(event_mono_ns, wall_minus_mono_ns),
            "t_mono_ns": event_mono_ns,
            "src": src,
            "bus": src & 0x7F,
            "address": address,
            "address_hex": "0x%X" % address,
            "dlc": len(data),
            "is_fd_sized": len(data) > 8,
            "data_hex": data.hex(),
          })

      for event in messaging.drain_sock(sendcan_sock):
        if event.which() != "sendcan":
          continue
        event_mono_ns = int(event.logMonoTime) or time.monotonic_ns()
        for frame in event.sendcan:
          src = int(frame.src)
          address = int(frame.address)
          data = bytes(frame.dat)
          key = ("tx_request", src, address, len(data))
          stat = stats.get(key)
          if stat is None:
            stat = stats[key] = MessageStats("tx_request", src, address, len(data))
          stat.add(event_mono_ns, data)
          source_counts["tx_request:%d" % src] += 1
          frame_count += 1
          jsonl_write(can_file, {
            "direction": "tx_request",
            "t_wall": wall_iso(event_mono_ns, wall_minus_mono_ns),
            "t_mono_ns": event_mono_ns,
            "src": src,
            "bus": src & 0x7F,
            "address": address,
            "address_hex": "0x%X" % address,
            "dlc": len(data),
            "is_fd_sized": len(data) > 8,
            "data_hex": data.hex(),
          })

      for topic, sock in context_socks.items():
        for event in messaging.drain_sock(sock):
          try:
            if event.which() == topic:
              latest_context[topic] = context_record(topic, event, int(event.logMonoTime))
          except (AttributeError, TypeError, ValueError):
            continue

      now_ns = time.monotonic_ns()
      if latest_context and now_ns - last_context_ns >= 1_000_000_000:
        jsonl_write(context_file, {
          "t_wall": wall_iso(now_ns, wall_minus_mono_ns),
          "t_mono_ns": now_ns,
          "topics": latest_context,
        })
        last_context_ns = now_ns
      if frame_count - last_flush_frames >= 10000:
        can_file.flush()
        context_file.flush()
        last_flush_frames = frame_count
      if now_ns - last_progress_ns >= 5_000_000_000:
        elapsed = max(0.001, (now_ns - start_mono_ns) / 1e9)
        print("采集中：%.0f/%ss，%d 帧，%.0f 帧/秒" % (elapsed, args.duration, frame_count, frame_count / elapsed))
        last_progress_ns = now_ns
  except KeyboardInterrupt:
    stop_reason = "keyboard_interrupt"
    print("收到 Ctrl-C，正在完成并关闭日志。")
  finally:
    can_file.flush()
    context_file.flush()
    can_file.close()
    context_file.close()
    for sock in [can_sock, sendcan_sock] + list(context_socks.values()):
      try:
        sock.close()
      except Exception:
        pass

  if stop_event.is_set():
    stop_reason = "termination_signal"

  end_mono_ns = time.monotonic_ns()
  actual_duration = max(0.0, (end_mono_ns - start_mono_ns) / 1e9)
  message_rows = [stat.as_dict(wall_minus_mono_ns, names) for stat in stats.values()]
  message_rows.sort(key=lambda row: (row["bus"], row["address"], row["dlc"], row["src"]))
  rx_frame_count = sum(count for source, count in source_counts.items() if source.startswith("rx:"))
  tx_request_count = sum(count for source, count in source_counts.items() if source.startswith("tx_request:"))
  candidates = [row for row in message_rows
                if row["direction"] == "rx" and row["message_name"] is None
                and row["frames"] >= 20 and row["changing_byte_offsets"]]
  candidates.sort(key=lambda row: (len(row["changing_byte_offsets"]), row["payload_change_ratio"], row["frames"]), reverse=True)
  summary = {
    "schema_version": 1,
    "metadata": metadata,
    "stop_reason": stop_reason,
    "end_wall": datetime.now().astimezone().isoformat(timespec="seconds"),
    "duration_actual_s": round(actual_duration, 3),
    "captured_can_frames": frame_count,
    "received_can_frames": rx_frame_count,
    "sendcan_request_frames": tx_request_count,
    "raw_sources_frame_counts": dict(source_counts),
    "unique_source_address_dlc_tuples": len(message_rows),
    "messages": message_rows,
    "unmapped_changing_id_review": candidates[:100],
    "review_warning": "未映射且数据变化的 ID 只是排查候选；变化也可能来自计数器、校验和或其他 ECU，不能仅凭变化判定为前雷达。",
    "files": {"can": str(can_path), "context": str(context_path)},
  }
  with summary_path.open("w", encoding="utf-8") as summary_file:
    json.dump(summary, summary_file, ensure_ascii=False, indent=2, allow_nan=False)
  print("采集结束：%d 帧，%.1f 秒。" % (frame_count, actual_duration))
  print("CAN：%s" % can_path)
  print("车辆状态/雷达话题：%s" % context_path)
  print("ID 汇总：%s" % summary_path)
  return 0 if frame_count else 2


def compare_summaries(args):
  with Path(args.baseline).expanduser().open("r", encoding="utf-8") as f:
    baseline = json.load(f)
  with Path(args.test).expanduser().open("r", encoding="utf-8") as f:
    test = json.load(f)

  def indexed(summary):
    return {(row.get("direction", "rx"), row["src"], row["address"], row["dlc"]): row for row in summary.get("messages", [])}

  base = indexed(baseline)
  tested = indexed(test)
  names = {}
  for summary in (baseline, test):
    for row in summary.get("messages", []):
      if row.get("message_name") is not None:
        names[row["address"]] = row["message_name"]
  rows = []
  for key in sorted(set(base) | set(tested)):
    old, new = base.get(key), tested.get(key)
    old_offsets = set(old.get("changing_byte_offsets", [])) if old else set()
    new_offsets = set(new.get("changing_byte_offsets", [])) if new else set()
    address = key[2]
    message_name = str(names.get(address) or "")
    if "RADAR_BEHIND" in message_name.upper() or "BSM" in message_name.upper():
      continue
    if message_name and "RADAR" not in message_name.upper():
      continue
    old_values = old.get("byte_values_hex", []) if old else []
    new_values = new.get("byte_values_hex", []) if new else []
    value_offsets = []
    for index in range(max(len(old_values), len(new_values))):
      old_set = set(old_values[index]) if index < len(old_values) else set()
      new_set = set(new_values[index]) if index < len(new_values) else set()
      if old_set != new_set:
        value_offsets.append(index)
    rows.append({
      "direction": key[0], "src": key[1], "bus": key[1] & 0x7F, "address": address, "address_hex": "0x%X" % address,
      "message_name": names.get(address), "dlc": key[3],
      "baseline_frames": old.get("frames", 0) if old else 0,
      "test_frames": new.get("frames", 0) if new else 0,
      "baseline_changing_offsets": sorted(old_offsets),
      "test_changing_offsets": sorted(new_offsets),
      "newly_changing_offsets": sorted(new_offsets - old_offsets),
      "cross_condition_value_offsets": value_offsets,
      "test_payload_change_ratio": new.get("payload_change_ratio", 0.0) if new else 0.0,
      "baseline_samples_hex": old.get("payload_samples_hex", []) if old else [],
      "test_samples_hex": new.get("payload_samples_hex", []) if new else [],
    })
  rows.sort(key=lambda row: (len(row["cross_condition_value_offsets"]), len(row["newly_changing_offsets"]), row["test_payload_change_ratio"], row["test_frames"]), reverse=True)
  result = {
    "baseline_summary": str(Path(args.baseline).expanduser().resolve()),
    "test_summary": str(Path(args.test).expanduser().resolve()),
    "comparison_note": "按源/bus、ID、DLC 对比变化字节；这是筛选未知报文的线索，不是雷达识别结论。请使用静止车辆、固定目标和已知距离的对照采集。",
    "radar_or_unmapped_review": rows[:300],
  }
  out_path = Path(args.out).expanduser()
  out_path.parent.mkdir(parents=True, exist_ok=True)
  with out_path.open("w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
  print("对比结果：%s" % out_path)
  print("候选/雷达命名报文行数：%d" % len(result["radar_or_unmapped_review"]))
  return 0


def build_parser():
  parser = argparse.ArgumentParser(description="只读采集 C3X 已发布的全车 CAN 帧及雷达/车辆状态上下文")
  subparsers = parser.add_subparsers(dest="command", required=True)

  capture_parser = subparsers.add_parser("capture", help="采集原始 CAN 与低频车辆状态")
  capture_parser.add_argument("--duration", type=float, default=1200, help="采集秒数；默认 20 分钟")
  capture_parser.add_argument("--label", default="can_capture", help="文件标签")
  capture_parser.add_argument("--phase", choices=("static", "dynamic", "target_check", "auto", "other"), default="other")
  capture_parser.add_argument("--acc-state", choices=("on", "off", "unknown"), default="unknown")
  capture_parser.add_argument("--target-state", choices=("none", "vehicle", "unknown"), default="unknown")
  capture_parser.add_argument("--target-distance-m", type=float, default=None, help="已知前方目标距离，仅作实验标注")
  capture_parser.add_argument("--note", default="", help="实验条件备注")
  capture_parser.add_argument("--out-dir", default=default_output_dir())
  capture_parser.add_argument("--min-free-gb", type=float, default=0.5, help="剩余空间低于该值时拒绝开始")
  capture_parser.add_argument("--dbc", default=None, help="可选 DBC 路径，用于给汇总 ID 命名")
  capture_parser.set_defaults(func=capture)

  compare_parser = subparsers.add_parser("compare", help="对比两次采集汇总，筛选变化报文")
  compare_parser.add_argument("--baseline", required=True, help="基线采集的 _summary.json")
  compare_parser.add_argument("--test", required=True, help="目标条件采集的 _summary.json")
  compare_parser.add_argument("--out", required=True, help="输出对比 JSON")
  compare_parser.set_defaults(func=compare_summaries)
  return parser


def main():
  args = build_parser().parse_args()
  try:
    return args.func(args)
  except Exception as exc:
    print("采集工具错误：%s" % exc, file=sys.stderr)
    return 1


if __name__ == "__main__":
  sys.exit(main())
