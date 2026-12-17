#!/usr/bin/env python3
"""Boot-started, read-only CAN recorder with bounded rolling storage."""

import signal
import shutil
import os
from argparse import Namespace
from pathlib import Path
from threading import Event

from selfdrive.debug.can_full_capture import capture


OUTPUT_DIR = Path("/data/media/0/zhpilot_can_captures/auto")
MAX_STORAGE_BYTES = 1024 ** 3
MIN_FREE_BYTES = 1024 ** 3
SESSION_SECONDS = 20 * 60
STOP_EVENT = Event()


def request_stop(_signum, _frame):
  STOP_EVENT.set()


def log_groups(directory):
  suffixes = ("_can.jsonl.gz", "_context.jsonl.gz", "_summary.json")
  groups = {}
  for path in directory.iterdir():
    if not path.is_file() or path.is_symlink():
      continue
    for suffix in suffixes:
      if path.name.startswith("boot_auto_") and path.name.endswith(suffix):
        groups.setdefault(path.name[:-len(suffix)], []).append(path)
        break
  return groups


def prune_old_sessions(directory):
  directory.mkdir(parents=True, exist_ok=True)
  groups = log_groups(directory)
  ordered = sorted(groups.values(), key=lambda files: min(path.stat().st_mtime for path in files))

  def used_bytes():
    return sum(path.stat().st_size for files in log_groups(directory).values() for path in files)

  while ordered and (used_bytes() > MAX_STORAGE_BYTES or
                     shutil.disk_usage(str(directory)).free < MIN_FREE_BYTES):
    oldest = ordered.pop(0)
    for path in oldest:
      try:
        if path.resolve().parent == directory.resolve() and path.is_file() and not path.is_symlink():
          path.unlink()
      except OSError as exc:
        print("CAN采集：清理旧日志失败：%s" % exc, flush=True)


def make_capture_args():
  return Namespace(
    duration=SESSION_SECONDS,
    label="boot_auto",
    phase="auto",
    acc_state="unknown",
    target_state="unknown",
    target_distance_m=None,
    note="C3X开机自动只读采集；接收CAN、发送请求和运行状态",
    out_dir=str(OUTPUT_DIR),
    min_free_gb=1.0,
    dbc=None,
  )


def main():
  signal.signal(signal.SIGTERM, request_stop)
  signal.signal(signal.SIGINT, request_stop)
  try:
    os.nice(10)
  except (AttributeError, OSError):
    pass
  OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
  print("CAN采集进程已启动；每段20分钟，目录上限1 GiB；只订阅数据，不发送CAN。", flush=True)

  while not STOP_EVENT.is_set():
    try:
      prune_old_sessions(OUTPUT_DIR)
      result = capture(make_capture_args(), stop_event=STOP_EVENT)
      prune_old_sessions(OUTPUT_DIR)
      if result != 0 and not STOP_EVENT.is_set():
        print("CAN采集：本段未收到CAN帧或采集未完成；60秒后重试。", flush=True)
        STOP_EVENT.wait(60)
    except Exception as exc:
      print("CAN采集进程异常：%s；60秒后重试。" % exc, flush=True)
      STOP_EVENT.wait(60)

  print("CAN采集进程已停止。", flush=True)


if __name__ == "__main__":
  main()
