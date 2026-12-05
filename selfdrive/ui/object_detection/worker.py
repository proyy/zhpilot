"""Optional parked-only display worker. Never publishes driving messages."""
import os,time,json,signal,ctypes
from pathlib import Path


def main():
  # DEV is the selector used by this bundled tinygrad revision. Do not probe or
  # allocate a driving GPU/DSP, and do not change global scheduling or sysfs.
  os.environ['DEV']='CPU'
  for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):os.environ[key]='1'
  os.sched_setscheduler(0,os.SCHED_OTHER,os.sched_param(0))
  os.nice(15)
  parent=os.getppid()
  def stop_group(signum,_frame):
    signal.signal(signum,signal.SIG_DFL)
    os.killpg(os.getpgrp(),signum)
  signal.signal(signal.SIGTERM,stop_group)
  ctypes.CDLL(None).prctl(1,signal.SIGTERM,0,0,0)
  if os.getppid()!=parent:return
  import numpy as np
  from cereal import messaging
  from msgq.visionipc import VisionIpcClient,VisionStreamType
  from openpilot.common.zhpilot_app_params import CONTROL_PARAM_FILE,get_control_params
  from openpilot.selfdrive.ui.object_detection.geometry import detections,nv12_rgb

  directory=CONTROL_PARAM_FILE.parent/'object_detection';directory.mkdir(exist_ok=True)
  def save(data):
    data['observedBootNs']=time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    p=directory/'status.tmp';p.write_text(json.dumps(data),encoding='utf-8');p.replace(directory/'status.json')
  sm=messaging.SubMaster(['carState','carControl'])
  def parked():
    sm.update(0);now=time.clock_gettime_ns(time.CLOCK_BOOTTIME);cs,cc=sm['carState'],sm['carControl']
    return (all(sm.seen[s] and sm.valid[s] and 0<=now-sm.logMonoTime[s]<500_000_000 for s in sm.services) and
            cs.canValid and cs.standstill and str(cs.gearShifter)=='park' and abs(cs.vEgo)<=.01 and
            not(cc.enabled or cc.latActive or cc.longActive))
  try:
    save(dict(status='warming',objects=[]))
    if os.sysconf('SC_AVPHYS_PAGES')*os.sysconf('SC_PAGE_SIZE')<512*1024*1024:
      raise MemoryError('Insufficient free memory for optional display detector')
    from tinygrad import Tensor
    from tinygrad.nn.state import safe_load,load_state_dict
    from openpilot.selfdrive.ui.object_detection.yolov8_network import YOLOv8
    Tensor.training=False
    model=YOLOv8(w=.25,r=2.,d=.33,num_classes=80)
    load_state_dict(model,safe_load(Path(__file__).with_name('yolov8n_f32.safetensors')),verbose=False)
    client=None;stream=None
    while get_control_params()['objectDetectionEnabled']:
      sm.update(100)
      if not parked():save(dict(status='park_required',objects=[]));return
      try:request=json.loads((directory/'request.json').read_text())
      except (OSError,ValueError):time.sleep(.1);continue
      desired=int(request.get('stream',int(VisionStreamType.VISION_STREAM_ROAD)))
      if desired not in (int(VisionStreamType.VISION_STREAM_ROAD),int(VisionStreamType.VISION_STREAM_WIDE_ROAD)):return
      if desired!=stream:
        client=VisionIpcClient('camerad',VisionStreamType(desired),conflate=True);stream=desired
      if not client.is_connected() and not client.connect(False):time.sleep(.2);continue
      frame=client.recv(timeout_ms=100)
      if frame is None:continue
      captured=time.clock_gettime_ns(time.CLOCK_BOOTTIME);frame_id=client.frame_id
      # Copy only a 320x320 sample before inference; a reused IPC buffer must not
      # be held while the camera producer updates it.
      image=nv12_rgb(frame)
      start=time.monotonic();raw=model(Tensor(image,device='CPU')).numpy();elapsed=time.monotonic()-start
      if not parked():save(dict(status='park_required',objects=[]));return
      save(dict(status='parked_reference',stream=stream,frameId=frame_id,capturedBootNs=captured,
                inferenceSeconds=elapsed,objects=detections(raw),backend='CPU',width=frame.width,height=frame.height))
      time.sleep(.5)
  except Exception as exc:
    save(dict(status='error',objects=[],detail=repr(exc)))


if __name__=='__main__':main()
