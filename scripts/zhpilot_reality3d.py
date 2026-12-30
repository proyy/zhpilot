"""Export the parked animation or locally recorded SR geometry using the driving renderer."""
import argparse
import os
from pathlib import Path

import cv2
import raylib_nb as rl
import zstandard

from openpilot.cereal import log


def frames(segment: Path, skip: int, limit: int):
  from openpilot.selfdrive.ui.onroad.reality_scene import read_scene
  from openpilot.selfdrive.ui.onroad.render_backend import Motion

  latest = {}
  motion = Motion()

  def recent(key, stamp, age):
    msg = latest.get(key)
    if msg is not None and msg.valid and 0 <= stamp - msg.logMonoTime < int(age * 1e9):
      return getattr(msg, key)
    return None

  with (segment / "rlog.zst").open("rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as reader:
    data = reader.read()
  for msg in log.Event.read_multiple_bytes(data):
    key = msg.which()
    if key in ("carState", "carParams", "carControl", "selfdriveState", "radarState", "extrinsicsCalibration"):
      latest[key] = msg
    if key != "modelV2" or not msg.valid:
      continue
    stamp = msg.logMonoTime
    car = recent("carState", stamp, .4)
    if not car or not car.canValid or str(car.gearShifter) not in ("drive", "manumatic", "sport", "low", "eco", "brake"):
      continue
    scene = read_scene(msg.modelV2, recent("radarState", stamp, .25), stationary=car.standstill or abs(car.vEgo) < .1)
    if scene is None:
      continue
    motion.update(stamp*1e-9, 0. if car.standstill else car.vEgo, -1.)
    if skip:
      skip -= 1
      continue
    calib = recent("extrinsicsCalibration", stamp, 2.5)
    height = calib.height[0] if calib and calib.height and .4 < calib.height[0] < 3 else 1.3
    cp = recent("carParams", stamp, 60.)
    state, control = recent("selfdriveState", stamp, .4), recent("carControl", stamp, .4)
    active = bool(state and state.enabled and control and control.latActive and
                  not (car.steeringDisengage or car.steerFaultTemporary or car.steerFaultPermanent))
    yield height, scene, car, active, cp.steerRatio if cp else 0., motion
    limit -= 1
    if not limit:
      break


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("output", type=Path, help="new directory for PNG frames")
  parser.add_argument("--segment", type=Path, help="directory containing rlog.zst, omit for the fictional preview")
  parser.add_argument("--start", type=int, default=0, help="number of valid frames to skip")
  parser.add_argument("--count", type=int, default=1)
  args = parser.parse_args()
  if args.count < 1 or args.start < 0:
    parser.error("Expected a positive frame count and a non-negative start")
  os.environ.update(BIG="1", NOBOARD="1")
  from openpilot.selfdrive.ui.onroad.hud_renderer import GLASS, label
  from openpilot.selfdrive.ui.onroad.reality_scene import Projection
  from openpilot.selfdrive.ui.onroad.road_surface import draw_scene
  from openpilot.selfdrive.ui.onroad.sr_preview import illustration
  from openpilot.system.ui.lib.application import gui_app

  args.output.mkdir(parents=True, exist_ok=False)
  rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  gui_app.init_window("Reality View", fps=120)
  stream = gui_app.render()
  try:
    rect = rl.Rectangle(0, 0, gui_app.width, gui_app.height)
    source = frames(args.segment, args.start, args.count) if args.segment else None
    for i in range(args.count):
      next(stream)
      if source is None:
        t = (args.start+i)/20.
        illustration(rect, t, t % 24 >= 12, signals=True)
      else:
        frame = next(source, None)
        if frame is None:
          raise ValueError(f"Only {i} requested driving frames available")
        height, *scene_args = frame
        draw_scene(rect, Projection(rect, height, None), *scene_args)
      rl.draw_rectangle_rounded(rl.Rectangle(44, 44, 282, 66), 1., 16, GLASS)
      label(44, 44, 282, 66, "SR  /  REPLAY" if source else "SR  /  DEMO", 30)
      pixels = cv2.cvtColor(rl.cpu.screen()[::-1], cv2.COLOR_RGBA2BGR)
      if not cv2.imwrite(str(args.output / f"frame-{i:04}.png"), pixels):
        raise OSError("Failed to write frame")
  finally:
    stream.close()


if __name__ == "__main__":
  from openpilot.common.prefix import OpenpilotPrefix
  with OpenpilotPrefix("zh_sr_export", clean_dirs_on_exit=False):
    main()
