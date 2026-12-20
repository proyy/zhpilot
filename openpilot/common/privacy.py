"""Disable telemetry independently of internet access and model downloads."""
from typing import Final

# A build policy, deliberately independent of environment and mutable Params.
CLOUD_SERVICES_ENABLED: Final = False
REMOTE_SERVICES = frozenset({
  "manage_athenad", "athenad", "uploader", "updated", "tombstoned",
  "webrtcd", "stream_encoderd", "navd", "mapsd",
})


def require_cloud_service() -> None:
  if not CLOUD_SERVICES_ENABLED:
    raise PermissionError("Remote services and data sharing are disabled in this build")


def configure_privacy(params) -> None:
  # Revoke pending transfers and stale cloud UI state, never delete route files.
  for key in ("AthenadUploadQueue", "AthenadRecentlyViewedRoutes", "ApiCache_FirehoseStats",
              "LastAthenaPingTime", "Notifications", "Offroad_Pairing", "Offroad_UploadsIgnored",
              "Offroad_ConnectivityNeeded", "Offroad_ConnectivityNeededPrompt", "Offroad_UnregisteredHardware"):
    params.remove(key)
  for key in ("RecordFront", "RecordAudio", "IsLiveStreaming", "NavigationEnabled"):
    params.put_bool(key, False, block=True)
  params.put_bool("DisableUpdates", True, block=True)
