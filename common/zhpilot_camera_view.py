"""Camera DISPLAY selection only. Never selects or replaces model inputs."""
import time

from openpilot.common.time_helpers import boot_time_ns

MAX_STATE_AGE_NS = 300_000_000


def camera_view_request(sm, available_streams, road_stream, wide_stream, *, now_ns=None):
  now = boot_time_ns() if now_ns is None else now_ns

  def fresh(service):
    try:
      return sm.all_checks([service]) and 0 <= now - sm.logMonoTime[service] <= MAX_STATE_AGE_NS
    except (KeyError, AttributeError, TypeError):
      return False

  road_available = road_stream in available_streams
  wide_available = wide_stream in available_streams
  road_fresh = road_available and fresh('roadCameraState')
  wide_fresh = wide_available and fresh('wideRoadCameraState')
  stream, reason = road_stream, '默认窄角显示'
  lane_change = turn = False
  if fresh('carControl') and fresh('carState') and fresh('modelV2'):
    cs, cc = sm['carState'], sm['carControl']
    if cc.latActive and cs.canValid and not cs.brakePressed:
      lane_state = sm['modelV2'].meta.laneChangeState
      # Message readers expose enum names; numeric schema constants are also
      # accepted so the policy remains independent of cereal imports.
      lane_change = str(lane_state) in ('laneChangeStarting', 'laneChangeFinishing', '2', '3')
      if fresh('modelDataV2SP'):
        turn_direction = sm['modelDataV2SP'].laneTurnDirection
        turn = str(turn_direction) in ('turnLeft', 'turnRight', '1', '2')
  if (lane_change or turn) and wide_fresh:
    stream, reason = wide_stream, '已确认转弯' if turn else '已进入变道执行阶段'
  # Keep a live view if the preferred camera is missing. This is display
  # fallback, not a change of the model's camera-failure behavior.
  if (not road_available or not road_fresh) and wide_fresh:
    stream, reason = wide_stream, '窄角画面不可用，显示可用广角'
  elif not road_available and wide_available:
    stream, reason = wide_stream, '仅广角视频流可用'
  return dict(stream=stream, reason=reason, laneChangeConfirmed=lane_change, turnConfirmed=turn)
