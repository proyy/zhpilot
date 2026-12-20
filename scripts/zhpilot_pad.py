"""Scope the Xiaomi Pad 5 performance settings to the lifetime of the OP process."""
import contextlib
import fcntl
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import syslog
import time

CPU = Path("/sys/devices/system/cpu/cpufreq")
GPU = Path("/sys/class/devfreq/2c00000.gpu")
PROFILE = Path("/usr/bin/powerprofilesctl")


def read(path):
  if path == PROFILE:
    return subprocess.check_output([PROFILE, "get"], text=True, timeout=3).strip()
  return path.read_text().strip()


def write(path, value):
  # Never run the launcher, a checkout script or the model as root.
  cmd = [PROFILE, "set", value] if path == PROFILE else ["/usr/bin/tee", path]
  if os.geteuid() != 0:
    cmd = ["/usr/bin/sudo", "-n", *cmd]
  subprocess.run(cmd, input=value + "\n", text=True, stdout=subprocess.DEVNULL, check=True, timeout=4)


def restore(path, previous, applied):
  try:
    # Leave a later manual change alone. The GPU's effective floor may also
    # be temporarily capped by the kernel, so always release our request.
    if path == GPU / "min_freq" or read(path) == applied:
      write(path, previous)
  except (OSError, subprocess.SubprocessError) as e:
    syslog.syslog(syslog.LOG_ERR, f"zhpilot could not restore {path}: {e}")


def enable(stack):
  applied, failed = [], []

  def change(path, label, value, previous=None):
    try:
      old = read(path) if previous is None else previous
      if old != value:
        write(path, value)
        stack.callback(restore, path, old, value)
      applied.append(f"{label}={read(path)}")
    except (OSError, subprocess.SubprocessError):
      failed.append(label)

  # The nabu desktop has no 'performance' profile. Leave power saver
  # temporarily, and use the kernel's actual performance governors.
  try:
    if PROFILE.exists() and read(PROFILE) == "power-saver":
      change(PROFILE, "desktop", "balanced", "power-saver")
  except (OSError, subprocess.SubprocessError):
    failed.append("desktop")
  for policy in sorted(CPU.glob("policy*")):
    if "performance" in read(policy / "scaling_available_governors").split():
      change(policy / "scaling_governor", policy.name, "performance")
  # Never raise max_freq, overclock or disable thermal limits. Sample the
  # prior floor over several frames to avoid persisting transient boosts.
  floor = GPU / "min_freq"
  if floor.exists():
    previous = int(read(floor))
    for _ in range(6):
      time.sleep(.05)
      previous = min(previous, int(read(floor)))
    change(floor, "gpu_min_hz", read(GPU / "max_freq"), str(previous))
  status = " ".join(applied) or "unavailable"
  if failed:
    status += f" (could not apply {', '.join(failed)}, check noninteractive sudo)"
  return status


def watch():
  # pidfd follows the launcher through exec, including a crash or SIGKILL.
  # The watcher is in a separate session and never inherits the UI terminal.
  parent = os.getppid()
  if parent == 1:
    return
  poll = select.poll()
  poll.register(os.pidfd_open(parent), select.POLLIN)
  signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
  with contextlib.ExitStack() as stack:
    lock = stack.enter_context((GPU / "min_freq").open())
    waiting = False
    while True:
      try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
      except BlockingIOError:
        if not waiting:
          print("already active in another session", flush=True)
          waiting = True
        if poll.poll(250):
          return
    status = enable(stack)
    if not waiting:
      print(status, flush=True)
    poll.poll()


def main():
  if sys.argv[1:] == ["--watch"]:
    watch()
    return
  model = Path("/proc/device-tree/model")
  if model.exists() and model.read_bytes().rstrip(b"\0") == b"Xiaomi Pad 5" and (GPU / "min_freq").exists():
    watcher = subprocess.Popen([sys.executable, "-I", __file__, "--watch"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    status = watcher.stdout.readline().strip() or "unavailable, using system settings"
    print(f"Pad performance: {status}", flush=True)
  os.execv(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
  main()
