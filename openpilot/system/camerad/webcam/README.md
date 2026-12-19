# openpilot 1.0 USB cameras

Use the host webcam process on macOS or Linux, including a Xiaomi Pad running Linux. Comma devices normally use native camerad. Run the commands from the project root in the built host environment.

```sh
python -m openpilot.system.camerad.webcam.devices
USE_WEBCAM=1 ROAD_CAM=usb:imx678 WIDE_CAM=usb:imx678 python -m openpilot.system.camerad.webcam.camerad
```

For manager startup, export the same variables before launching the host. macOS requires Camera permission and PyObjC AVFoundation. Linux requires read/write access to the UVC capture nodes. Use a powered hub with sufficient bandwidth for two simultaneous MJPEG streams.

## Select cameras

- `NARROW_ROAD_CAM` or `ROAD_CAM` selects the main road camera. The module defaults to index 0.
- The Mac and Pad launchers default to `WIDE_CAM=auto`. One detected IMX678 uses only the narrow road stream. Two use both streams. Set `WIDE_CAM=''` for one camera or specify both UIDs to require two. A running pair never drops to single-camera mode on disconnect.
- `DRIVER_CAM` selects a separate cabin stream. Two forward cameras do not supply driver monitoring.
- Each selector accepts a numeric index, the printed `uid:...` identifier, a Linux `/dev/videoN` or `/dev/v4l/by-path/...` path, or `usb:imx678`.
- `usb:imx678` matches the verified USB 4KHD HBVCAM Camera product name or an explicit IMX678 label. Explicit roles are reserved first. Matching cameras are assigned in ascending UID order. Missing, ambiguous or duplicate cameras cannot replace a configured stream. Set explicit IDs after verifying narrow and wide placement. On Linux the UID follows the USB port. Keep the physical ports fixed.

## Geometry and timing

IMX678 defaults to 1920×1080 at 20 Hz. Set `CAMERA_WIDTH`, `CAMERA_HEIGHT`, `CAMERA_FPS`, and Linux `CAMERA_FOURCC` (default MJPG) to a supported mode. 3840×2160 is also accepted. Both forward cameras use the same capture mode. Check `ROAD_CAM_FLIP`, `WIDE_CAM_FLIP` and `DRIVER_CAM_FLIP` individually. The default `CAMERA_FLIP` is `none` on macOS and `-1` on Linux. OpenCV codes 0 and 1 flip vertically and horizontally.

Set `CAMERA_DIAGONAL_FOV` and `WIDE_CAMERA_DIAGONAL_FOV` in degrees for the actual lenses before starting manager. Both default to the 58° reference lens. A sensor name does not identify a lens. Verify camera calibration, field of view and alignment independently.

The 16:9 IMX678 input is scaled and center-cropped to the existing 1344×760 model warp with padded NV12 planes. Each 20 Hz road pair shares a frame ID. Camera state and VisionIPC carry the same host acquisition and decode timestamps for each camera. USB capture is software-paired, without hardware exposure synchronization. The model reports skews over 10 ms. Frames more than 24 ms apart or 100 ms old are not paired. A missing road camera pauses both road outputs until the same device returns. The independent driver stream can continue.

## Offline check

```sh
python -m pytest -q openpilot/system/camerad/webcam/test_webcam.py
```

This checks identity selection, a simulated reconnect, pairing, NV12 plane layout and real VisionIPC and messaging transport using generated frames. Physical capture, bandwidth, lens calibration and model timing need separate hardware checks.
