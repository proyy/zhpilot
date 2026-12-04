"""Blind spot inhibition shared by the model and lane-change alert logic."""


class BlindspotLatch:
  """A detected obstacle cancels this signal cycle; clear both blinkers to re-arm."""
  def __init__(self):
    self.blocked = False

  def update(self, left, right, blind_left, blind_right, can_valid=True):
    if not left and not right:
      self.blocked = False
    elif left != right and (not can_valid or (left and blind_left) or (right and blind_right)):
      self.blocked = True
    return self.blocked
