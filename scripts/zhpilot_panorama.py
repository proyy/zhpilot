"""Local DG replay. Read fcamera and rlog, never send frames or write vehicle data."""
from bisect import bisect_right
from pathlib import Path
import argparse
import math
import subprocess
import time

import cv2
import numpy as np
import zstandard

from openpilot.cereal import log
from openpilot.common.transformations.camera import view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler
from openpilot.selfdrive.ui.panorama.foreground import Foreground
from openpilot.selfdrive.ui.panorama.reconstruction import (SOURCE_H, SOURCE_W, CURRENT, GENERATED, HISTORY,
                                                          Generator, Reconstructor, Sample)


def read_log(folder):
  channels = {k: [] for k in ('narrowRoadEncodeIdx', 'carState', 'extrinsicsCalibration', 'carParams', 'narrowRoadCameraState')}
  with (folder / 'rlog.zst').open('rb') as f, zstandard.ZstdDecompressor().stream_reader(f) as reader:
    data = reader.read()
  for msg in log.Event.read_multiple_bytes(data):
    try:
      name = msg.which()
    except Exception:  # SP may have services outside the 1.0 schema
      continue
    if name in channels:
      item = getattr(msg, name)
      channels[name].append((msg.logMonoTime, item, msg.valid))
  return channels


def samples(folder, start, count, hfov=58.0):
  channels = read_log(folder)
  idx = {x.segmentId: x for _, x, valid in channels['narrowRoadEncodeIdx'] if valid}
  if not all(i in idx for i in range(start, start + count)):
    raise ValueError('Incomplete or invalid narrowRoadEncodeIdx for requested segment range')
  if not any(c.carFingerprint == 'GWM_HAVAL_DG' for _, c, _ in channels['carParams']):
    raise ValueError('Expected a GWM_HAVAL_DG rlog')
  if not any(str(c.sensor) == 'imx678' for _, c, _ in channels['narrowRoadCameraState']):
    raise ValueError('Expected IMX678 front camera')
  def previous(name, stamp, age):
    entries = channels[name]
    at = bisect_right(entries, stamp, key=lambda p: p[0]) - 1
    if at < 0 or not entries[at][2] or stamp - entries[at][0] > age*1e9:
      raise ValueError(f'Missing or stale {name}')
    return entries[at][1]
  f = 0.5 / math.tan(math.radians(hfov) / 2)
  k = np.array([[f, 0., 0.5], [0., f*16/9, 0.5], [0., 0., 1.]])
  command = ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '3', '-i', str(folder/'fcamera.hevc'),
             '-vf', f'trim=start_frame={start}:end_frame={start+count},scale={SOURCE_W}:{SOURCE_H}',
             '-fps_mode', 'passthrough', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-']
  with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
    assert proc.stdout
    for i in range(start, start + count):
      buf = proc.stdout.read(SOURCE_H * SOURCE_W * 3)
      if len(buf) != SOURCE_H * SOURCE_W * 3:
        raise ValueError(f'Incomplete video at frame {i}')
      stamp = idx[i].timestampSof
      cs = previous('carState', stamp, 0.15)
      calibration = previous('extrinsicsCalibration', stamp, 1.0)
      if not cs.canValid or str(cs.gearShifter) not in ('drive', 'manumatic') or str(calibration.calStatus) != 'calibrated':
        raise ValueError(f'Invalid CAN, gear or calibration at {i}')
      matrix = k @ view_frame_from_device_frame @ rot_from_euler(calibration.rpyCalib)
      yield idx[i].frameId, Sample(stamp/1e9, max(0., cs.vEgo), cs.yawRate, calibration.height[0], matrix,
                                   np.frombuffer(buf, np.uint8).reshape(SOURCE_H, SOURCE_W, 3))
    if proc.wait():
      raise ValueError('Video decoding failed')


def main():
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument('segment', type=Path)
  p.add_argument('out', type=Path)
  p.add_argument('--start', type=int, default=280)
  p.add_argument('--count', type=int, default=1)
  p.add_argument('--step', type=int, default=2)
  p.add_argument('--hfov', type=float, default=58.)
  args = p.parse_args()
  if not 0 < args.hfov < 180 or args.start < 40 or args.count < 1 or args.step < 1:
    p.error('Use a valid FOV, at least 40 warm-up frames and positive count and step')
  args.out.mkdir(parents=True, exist_ok=True)
  cv2.setNumThreads(4)
  scene = Reconstructor(Generator(), Foreground())
  times = []
  for i, (frame_id, sample) in enumerate(samples(args.segment, args.start - 40, 40 + args.count, args.hfov)):
    scene.observe(sample)
    if i < 40 or (i-40) % args.step:
      continue
    start = time.monotonic()
    view = scene.render()
    times.append((time.monotonic()-start)*1000)
    mask = view.source
    colors = np.array([[0, 0, 0], [247, 169, 63], [69, 130, 220], [53, 199, 156]], dtype=np.uint8)
    stem = args.out / f'{i-40:05d}'
    for suffix, image in [('rgb', view.rgb), ('source', colors[mask]), ('input', sample.rgb)]:
      if not cv2.imwrite(f'{stem}-{suffix}.png', image[:, :, ::-1]):
        raise OSError(stem)
    if len(times) == 1:
      print('frame', frame_id, 'kph', round(sample.speed*3.6), 'current/history/AI %',
            [round(float(np.mean(mask == k))*100, 1) for k in (CURRENT, HISTORY, GENERATED)], flush=True)
  print(f'{len(times)} frames, render median {np.median(times):.1f} ms')


if __name__ == '__main__':
  main()
