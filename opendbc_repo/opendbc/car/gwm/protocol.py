"""Freshness checks for accepted GWM CAN templates."""

TEMPLATE_MAX_AGE_NS = 100_000_000
TX_TIMEOUT_NS = 40_000_000  # GWM_TX_TIMEOUT_US in the Panda hook


class TemplateFreshness:
  def __init__(self, length: int = 64):
    self.length = length
    self.timestamp = 0
    self.received_at = 0
    self.sent_timestamp = 0

  def update(self, data: bytes | None, timestamp: int, can_now: int, local_now: int) -> bool:
    # CAN timestamps use boot time. apply() uses monotonic time, which may
    # have a different origin. Check both ages to detect a frozen CAN clock.
    if not data or len(data) != self.length or timestamp <= 0 or not 0 <= can_now - timestamp <= TEMPLATE_MAX_AGE_NS:
      return False
    if timestamp > self.timestamp:
      self.timestamp = timestamp
      self.received_at = local_now
    return timestamp == self.timestamp and 0 <= local_now - self.received_at <= TEMPLATE_MAX_AGE_NS

  def consume(self) -> bool:
    # One output per accepted input. Never advance counters on a cached frame.
    if self.timestamp <= self.sent_timestamp:
      return False
    self.sent_timestamp = self.timestamp
    return True
