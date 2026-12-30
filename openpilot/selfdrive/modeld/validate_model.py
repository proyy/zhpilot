"""Exercise a newly compiled candidate in isolation before it can be selected."""
import sys
from pathlib import Path
import time
import numpy as np

from openpilot.cereal import log, messaging
from openpilot.common.hardware import AGNOS
from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.selfdrive.modeld.modeld import ModelState, ModelConstants, get_action_from_model
from openpilot.selfdrive.modeld.fill_model_msg import PublishState, fill_model_msg, fill_driving_model_data, fill_pose_msg
from openpilot.selfdrive.modeld.helpers import local_device


def validate(path: Path):
  camera = DEVICE_CAMERAS["tici", "ar0231"] if AGNOS else DEVICE_CAMERAS["pc", "imx678"]
  model = ModelState(*camera.narrow_road.size, False, artifact=path)
  if model.model_device.split(":")[0] != local_device().split(":")[0]:
    raise ValueError("Wrong device")
  model.warmup()
  frames = {name: np.zeros(model.frame_copy_size, dtype=np.uint8) for name in model.vision_input_names}
  transforms = {name: get_warp_matrix(np.zeros(3), cam.intrinsics, i == 1)
                for i, (name, cam) in enumerate(zip(model.vision_input_names, (camera.narrow_road, camera.wide_road), strict=True))}
  inputs = {"desire_pulse": np.zeros(8, dtype=np.float32), "traffic_convention": np.array([1., 0.], np.float32),
            "action_t": np.array([.35, .45], np.float32)}
  times = []
  first = None
  publish = PublishState()
  action = log.ModelDataV2.Action.new_message()
  for i in range(26):
    frames[model.vision_input_names[i % 2]].fill(16 + (i * 47) % 220)
    start = time.perf_counter()
    output = model.run(frames, transforms, inputs)
    elapsed = time.perf_counter() - start
    if i >= 2:
      times.append(elapsed)
    if not np.isfinite(output["plan"]).all():
      raise ValueError("Non-finite plan")
    if first is None:
      first = output["plan"].copy()
    action = get_action_from_model(output, action, .35, .45, 20.)
    if not np.isfinite([action.desiredCurvature, action.desiredAcceleration]).all():
      raise ValueError("Non-finite action")
    msg = messaging.new_message("modelV2")
    fill_model_msg(msg, output, action, publish, i, i, i, 0., 0, elapsed, True)
    fill_driving_model_data(messaging.new_message("drivingModelData"), msg)
    fill_pose_msg(messaging.new_message("cameraOdometry"), output, i, 0, 0, True)
  median, p95 = np.percentile(times, [50, 95])
  print(f"{model.model_device} median {median*1000:.1f} ms, p95 {p95*1000:.1f} ms", flush=True)
  if np.array_equal(first, output["plan"]):
    raise ValueError("Unchanging predictions")
  if p95 >= 1 / ModelConstants.MODEL_RUN_FREQ:
    print("Model too slow for 20 Hz", file=sys.stderr)
    sys.exit(2)
  (path.parent / "p95_ms").write_text(str(float(p95 * 1000)))


if __name__ == "__main__":
  validate(Path(sys.argv[1]))
