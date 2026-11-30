import time
from collections import deque
from typing import NamedTuple

MAX_TOUCH_SLOTS = 2


class MousePos(NamedTuple):
  x: float
  y: float


class MousePosWithTime(NamedTuple):
  x: float
  y: float
  t: float


class MouseEvent(NamedTuple):
  pos: MousePos
  slot: int
  left_pressed: bool
  left_released: bool
  left_down: bool
  t: float
  cancelled: bool = False


class TouchContacts:
  """Map compositor contact IDs to widget slots and retain all transitions between frames."""

  def __init__(self, width: float, height: float):
    self.width, self.height = width, height
    self.portrait = False
    self.active: dict[int | None, tuple[int, MousePos]] = {}
    self.events: deque[MouseEvent] = deque()
    self._timestamp: int | None = None
    self._time = 0.0

  def update(self, action: int, contact: int, x: float, y: float, timestamp: int):
    # 0..3 are touch down, motion, up, cancel. 4..7 are their wl_pointer equivalents.
    key = contact if action < 4 else None
    action %= 4
    if self.portrait:
      x, y = y, 1.0 - x
    pos = MousePos(x * self.width, y * self.height)
    if action == 0:
      if key in self.active or (key is None and self.active):
        return
      if None in self.active:
        self.update(7, 0, 0, 0, 0)
      occupied = {slot for slot, _ in self.active.values()}
      slot = next((i for i in range(MAX_TOUCH_SLOTS) if i not in occupied), None)
      if slot is None:
        return
      self.active[key] = (slot, pos)
    elif key in self.active:
      slot, last_pos = self.active[key]
      if action == 1:
        self.active[key] = (slot, pos)
      else:
        del self.active[key]
        pos = last_pos
    else:
      return

    if action != 3:
      # The compositor clock has an arbitrary epoch and wraps every 2^32 milliseconds.
      self._time = (time.monotonic() if self._timestamp is None else
                    self._time + ((timestamp - self._timestamp) & 0xffffffff) / 1000)
      self._timestamp = timestamp
    self.events.append(MouseEvent(pos, slot, action == 0, action == 2, action in (0, 1), self._time, action == 3))
