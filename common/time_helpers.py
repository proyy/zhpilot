import datetime
import time
from pathlib import Path

MIN_DATE = datetime.datetime(year=2025, month=2, day=21)
MAX_DATE = datetime.datetime(year=2035, month=1, day=1)

def min_date():
  # on systemd systems, the default time is the systemd build time
  systemd_path = Path("/lib/systemd/systemd")
  if systemd_path.exists():
    d = datetime.datetime.fromtimestamp(systemd_path.stat().st_mtime)
    return max(MIN_DATE, d + datetime.timedelta(days=1))
  return MIN_DATE

def system_time_valid():
  return min_date() < datetime.datetime.now() < MAX_DATE


def boot_time_ns() -> int:
  """Monotonic boot clock: CLOCK_BOOTTIME on Linux, monotonic_ns elsewhere (macOS)."""
  if hasattr(time, "CLOCK_BOOTTIME"):
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)
  return time.monotonic_ns()
