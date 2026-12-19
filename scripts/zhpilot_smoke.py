"""Isolated GWM and model checks. Only --camera-smoke opens external road cameras."""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import numpy as np
from openpilot.common.hardware.host import WHEEL_ONLY, NO_IMU


def check_driver_model():
  from openpilot.selfdrive.modeld import dmonitoringmodeld
  from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
  transform = np.eye(3, dtype=np.float32)
  dm = dmonitoringmodeld.ModelState(1344, 760)
  frame = np.zeros(get_nv12_info(1344, 760)[3], dtype=np.uint8)
  previous = None
  for level in (0, 80, 160):
    frame.fill(level)
    out, elapsed = dm.run(frame, np.zeros(dm.numpy_inputs["calib"].size, dtype=np.float32), transform)
    if not np.isfinite(out).all() or (previous is not None and np.array_equal(previous, out)):
      raise RuntimeError("DM output failed the input change check")
    previous = out.copy()
  print(f"DM {dm.DEV}, {elapsed * 1000:.1f} ms")

def check_models():
  from openpilot.selfdrive.modeld import modeld
  if not WHEEL_ONLY:
    check_driver_model()
  transform = np.eye(3, dtype=np.float32)
  drive = modeld.ModelState(1344, 760, False)
  drive.warmup()
  images = {key: np.zeros(drive.frame_copy_size, dtype=np.uint8) for key in drive.vision_input_names}
  previous = None
  times = []
  # Openpilot 1.0 Metal reference, also checked against the unoptimized CL
  # backend. A broken image kernel can be deterministic and still change output.
  reference = (384.41, 459.88, 461.33, 433.50)
  for i in range(5):
    images["img" if i < 2 else "big_img"].fill(i * 50)
    start = time.monotonic()
    output = drive.run(images, dict.fromkeys(images, transform),
                       {key: np.zeros(size, dtype=np.float32) for key, size in [("desire_pulse", 8), ("traffic_convention", 2), ("action_t", 2)]})
    times.append(1000 * (time.monotonic() - start))
    plan = output["plan"]
    if not np.isfinite(plan).all() or (previous is not None and np.array_equal(previous, plan)):
      raise RuntimeError("Driving model plan failed the input change check")
    if drive.model_device in ("CL", "METAL") and i < len(reference):
      np.testing.assert_allclose(np.linalg.norm(plan), reference[i], rtol=.03, err_msg=f"1.0 reference plan {i}")
    previous = plan.copy()
  print(f"Driving {drive.model_device}, median {np.median(times[1:]):.1f} ms, max {max(times[1:]):.1f} ms (four warm samples)")


def check_vision(live_camera=False):
  """Feed generated or live frames to modeld with synthetic vehicle state and no CAN transport."""
  from opendbc.car.car_helpers import interfaces
  from opendbc.car.gwm.values import CAR
  from openpilot.cereal import messaging
  from openpilot.common.params import Params
  from openpilot.system.camerad.webcam.camera import Frame, bgr_to_nv12
  from openpilot.system.camerad.webcam.camerad import Camerad, camera_requests
  from openpilot.system.camerad.webcam.devices import Device, list_devices, resolve_devices

  car = CAR.GWM_HAVAL_H6_PHEV19_MK4
  cp = interfaces[car].get_params(car, {}, [], False, True, False)
  Params().put("CarParams", cp.to_bytes(), block=True)
  env = os.environ.copy()
  server = None
  images = {}
  if live_camera:
    devices = resolve_devices(camera_requests(), list_devices())
    devices.pop("DRIVER", None)
    if any(dev.sensor != "imx678" for dev in devices.values()):
      raise RuntimeError("Camera check only supports external IMX678 road cameras")
    dual = "WIDE" in devices
    env.update(ROAD_CAM="uid:" + devices["ROAD"].uid, WIDE_CAM="uid:" + devices["WIDE"].uid if dual else "", DRIVER_CAM="")
    env.pop("NARROW_ROAD_CAM", None)
  else:
    dual = bool(os.getenv("WIDE_CAM", "").strip())
    roles = ["ROAD"] + (["WIDE"] if dual else []) + ([] if WHEEL_ONLY else ["DRIVER"])
    server = Camerad({role: Device(i, role, "IMX678") for i, role in enumerate(roles)})
    images = {role: bgr_to_nv12(np.full((1080, 1920, 3), 50 + 60*i, np.uint8), (1344, 760), None) for i, role in enumerate(roles)}
  pm = messaging.PubMaster(["deviceState", "extrinsicsCalibration", "carState", "selfdriveState"])
  wheel = WHEEL_ONLY or live_camera
  driver = "driverMonitoringState" if wheel else "driverStateV2"
  cameras = ["narrowRoadCameraState"] + (["wideRoadCameraState"] if dual else [])
  sm = messaging.SubMaster(["modelV2", driver, "cameraOdometry", "drivingModelData"] + cameras + (["deviceMotion"] if NO_IMU else []))
  processes = []
  pairs, drivers, motions = set(), set(), set()
  first_pair = None

  def publish_vehicle():
    cs = messaging.new_message("carState", valid=True)
    cs.carState.canValid = True
    pm.send("carState", cs)
    pm.send("selfdriveState", messaging.new_message("selfdriveState", valid=True))

  try:
    if live_camera:
      processes.append(subprocess.Popen([sys.executable, "-m", "openpilot.system.camerad.webcam.camerad"], env=env))
    modules = ["modeld.modeld", "monitoring.dmonitoringd" if wheel else "modeld.dmonitoringmodeld"]
    if NO_IMU:
      modules.append("locationd.locationd")
    for name in modules:
      processes.append(subprocess.Popen([sys.executable, "-m", f"openpilot.selfdrive.{name}"], env=env))
    start = time.monotonic()
    tick = 0
    while time.monotonic() - start < 60 and all(p.poll() is None for p in processes):
      if tick % 50 == 0:
        msg = messaging.new_message("deviceState", valid=True)
        msg.deviceState.deviceType = "pc"
        pm.send("deviceState", msg)
      if tick % 25 == 0:
        msg = messaging.new_message("extrinsicsCalibration", valid=True)
        msg.extrinsicsCalibration.rpyCalib = [0., 0., 0.]
        pm.send("extrinsicsCalibration", msg)
      publish_vehicle()
      if server is not None and tick % 5 == 0:
        now = time.monotonic_ns()
        server.publish(1 + tick // 5, {k: Frame(now, now, v) for k, v in images.items()})
      sm.update(0)
      if sm.updated["modelV2"] and sm.valid["modelV2"]:
        m = sm["modelV2"]
        if m.frameId != m.frameIdExtra or not m.position.x or not np.isfinite([m.position.x, m.position.y, m.position.z]).all():
          raise RuntimeError("Invalid road pair or model trajectory")
        if first_pair is None:
          first_pair = time.monotonic()
        pairs.add(m.frameId)
      if sm.updated[driver] and sm.valid[driver]:
        if wheel and sm[driver].activePolicy != "wheeltouch":
          raise RuntimeError("Unexpected monitoring policy without cabin camera")
        drivers.add(sm.logMonoTime[driver])
      if NO_IMU and sm.updated["deviceMotion"] and sm.valid["deviceMotion"]:
        motion = sm["deviceMotion"]
        if motion.sensorsOK or motion.orientationNED.valid or not motion.angularVelocityDevice.valid:
          raise RuntimeError("Unexpected inertial data or invalid camera rotation")
        motions.add(motion.timestamp)
      elapsed = time.monotonic() - first_pair if first_pair is not None else 0.
      if min(len(pairs), len(drivers)) >= 6 and (not NO_IMU or len(motions) >= 3) and all(sm.seen.values()) and elapsed >= (5. if live_camera else 2.):
        print(f"VisionIPC OK, {len(cameras)} road stream(s), {len(pairs)} modelV2 frames,",
              f"{len(drivers)} {driver} updates, {len(motions)} visual motion estimates")
        print(f"Observed modelV2 rate with driver monitoring: {(len(pairs)-1)/elapsed:.1f} Hz over {elapsed:.1f} s (20 Hz input)")
        return
      tick += 1
      time.sleep(max(0, start + tick * 0.01 - time.monotonic()))
    raise RuntimeError(f"VisionIPC failed, model {len(pairs)}, driver {len(drivers)}, motion {len(motions)}, statuses {[p.poll() for p in processes]}")
  finally:
    for proc in processes:
      if proc.poll() is None:
        proc.terminate()
      proc.wait(timeout=10)


def check_manager(ui):
  from openpilot.cereal import messaging
  from openpilot.system.manager.process_config import managed_processes
  from opendbc.car.car_helpers import interfaces
  from opendbc.car.gwm.values import CAR
  for car in CAR:
    cp = interfaces[car].get_params(car, {}, [], True, True, False)
    if cp.dashcamOnly or cp.safetyConfigs[0].safetyModel != "gwm" or not cp.openpilotLongitudinalControl:
      raise RuntimeError(f"unexpected GWM configuration for {car}")
  required = {"logmessaged", "hardwared"}
  if ui:
    required.add("ui")
  env = dict(os.environ, NOBOARD="1", ZHPILOT_SMOKE="1", BLOCK=",".join(sorted(set(managed_processes) - required)))
  # Run the real manager without its interactive terminal wrapper.
  proc = subprocess.Popen([sys.executable, "-c", "from openpilot.system.manager.manager import main; main()"], env=env)
  try:
    socket = messaging.sub_sock("managerState", timeout=1000, conflate=True)
    state = messaging.sub_sock("deviceState", timeout=1000, conflate=True)
    ui_debug = messaging.sub_sock("uiDebug", timeout=1000, conflate=True) if ui else None
    deadline = time.monotonic() + 45
    steady_since = None
    while proc.poll() is None and time.monotonic() < deadline:
      msg = messaging.recv_one(socket)
      if msg is None:
        continue
      running = {p.name for p in msg.managerState.processes if p.running}
      if not required <= running or messaging.recv_one(state) is None or (ui_debug is not None and messaging.recv_one(ui_debug) is None):
        steady_since = None
        continue
      steady_since = steady_since or time.monotonic()
      if time.monotonic() - steady_since >= 5:
        print("Manager and deviceState OK", sorted(running))
        return
    raise RuntimeError(f"manager did not stabilize (return code {proc.poll()})")
  finally:
    if proc.poll() is None:
      proc.send_signal(signal.SIGTERM)
      proc.wait(timeout=20)


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--smoke", action="store_true")
  parser.add_argument("--ui-smoke", action="store_true")
  parser.add_argument("--camera-smoke", action="store_true")
  args = parser.parse_args()
  prefix = os.environ["OPENPILOT_PREFIX"]
  if "_check_" not in prefix or not os.getenv("NOBOARD"):
    raise RuntimeError("Use the launcher to isolate the test")
  from openpilot.common.hardware.hw import Paths
  (Path(Paths.shm_path()) / ("msgq_" + prefix)).mkdir(parents=True, exist_ok=True)
  if args.camera_smoke:
    if os.getenv("ZHPILOT_TARGET") not in ("macos", "pad5"):
      raise RuntimeError("Camera test requires a host launcher")
    check_vision(live_camera=True)
    return
  check_manager(args.ui_smoke)
  if os.getenv("USE_WEBCAM"):
    check_vision()
  check_models()


if __name__ == "__main__":
  main()
