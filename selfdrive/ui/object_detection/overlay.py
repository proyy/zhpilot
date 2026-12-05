"""Reference targets and parked-only detector overlay; isolated from planning."""
import atexit,json,os,signal,shutil,subprocess,sys,time
from pathlib import Path
import numpy as np
import pyray as rl
from openpilot.common.zhpilot_app_params import CONTROL_PARAM_FILE,get_control_params
from openpilot.selfdrive.ui.object_detection.geometry import LABELS,project,ground_distance,reference_targets
from openpilot.system.ui.lib.application import gui_app


class ObjectOverlay:
  def __init__(self):
    self.video=self.car=None;self.stream=0;self.width=self.height=0
    self.process=None;self.failed=False;self.enabled_prev=False;self.next_read=0.;self.data={};self.started=0.
    self.directory=CONTROL_PARAM_FILE.parent/'object_detection'
    atexit.register(self.close)

  def close(self):
    if self.process is not None and self.process.poll() is None:
      try:os.killpg(self.process.pid,signal.SIGTERM)
      except ProcessLookupError:pass
    self.process=None

  def set_view(self,video,car,stream,width,height):
    self.video=np.array(video);self.car=np.array(car);self.stream=int(stream);self.width=width;self.height=height

  def label(self,text,x,y,color):
    rl.draw_text_ex(gui_app.font(),text,rl.Vector2(float(x),float(y)),25.,0.,color)

  def frame(self,points,label,rect,color):
    points=np.asarray(points)
    if points.shape!=(4,2) or not np.all(np.isfinite(points)):return
    x1=max(rect.x,float(points[:,0].min()));x2=min(rect.x+rect.width,float(points[:,0].max()))
    y1=max(rect.y,float(points[:,1].min()));y2=min(rect.y+rect.height,float(points[:,1].max()))
    if x2-x1<3 or y2-y1<3:return
    rl.draw_rectangle_lines_ex(rl.Rectangle(x1,y1,x2-x1,y2-y1),2.,color)
    self.label(label,x1,max(rect.y+140,y1-28),color)

  def render(self,rect,sm,frame_id):
    if getattr(self,'disabled',False):return
    try:self._render(rect,sm,frame_id)
    except Exception:
      from openpilot.common.swaglog import cloudlog
      self.close();self.disabled=True
      cloudlog.exception('Optional object overlay disabled; driving stack unchanged')

  def _render(self,rect,sm,frame_id):
    if self.video is None or self.car is None:return
    config=get_control_params();now=time.monotonic();boot=time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    fresh=lambda s:sm.seen[s] and sm.valid[s] and 0<=boot-sm.logMonoTime[s]<500_000_000
    cs,cc=sm['carState'],sm['carControl'];cal=sm['liveCalibration']
    height=float(cal.height[0]) if len(cal.height) else 1.22
    if config['objectLeadReferenceBoxes'] and fresh('radarState') and fresh('modelV2'):
      for lead in reference_targets((sm['radarState'].leadOne,sm['radarState'].leadTwo)):
        points=[project(self.car,(lead.dRel,-lead.yRel+dy,height+dz)) for dy,dz in ((-.9,-1.5),(.9,-1.5),(-.9,0),(.9,0))]
        if all(p is not None for p in points):
          self.frame(points,f'前车参考 {lead.dRel:.1f}米 / 校准 {max(0.,lead.dRel+config["followDistanceOffsetMeters"]):.1f}米',rect,rl.Color(0,220,255,230))
    enabled=config['objectDetectionEnabled']
    cool=str(sm['deviceState'].thermalStatus) not in ('red','danger')
    parked=(fresh('carState') and fresh('carControl') and cs.canValid and cs.standstill and abs(cs.vEgo)<=.01 and
            str(cs.gearShifter)=='park' and cool and not(cc.enabled or cc.latActive or cc.longActive))
    if not enabled or not parked:
      self.close();self.data={};self.failed=False if not enabled else self.failed;self.enabled_prev=enabled
      return
    if enabled and not self.enabled_prev:self.failed=False
    self.enabled_prev=enabled
    if self.process is not None and self.process.poll() is not None:self.failed=True;self.process=None
    if not self.failed and self.process is None:
      normal_scheduler=shutil.which('chrt')
      if not normal_scheduler:
        self.failed=True
        return
      self.directory.mkdir(parents=True,exist_ok=True)
      environment=dict(os.environ,DEV='CPU',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
      with (self.directory/'worker.log').open('w') as log:
        self.process=subprocess.Popen([normal_scheduler,'--other','0',sys.executable,'-m','openpilot.selfdrive.ui.object_detection.worker'],
          cwd=Path(__file__).resolve().parents[3],env=environment,stdout=log,stderr=log,start_new_session=True)
      self.started=now
      self.data={}
    if now>=self.next_read:
      self.next_read=now+1.
      try:
        temporary=self.directory/'request.tmp';temporary.write_text(json.dumps(dict(stream=self.stream)))
        temporary.replace(self.directory/'request.json')
        status=self.directory/'status.json'
        self.data=json.loads(status.read_text()) if status.stat().st_size<65536 else {}
      except (OSError,ValueError,TypeError):self.data={}
    age=(boot-self.data.get('capturedBootNs',0))/1e9
    usable=(self.data.get('status')=='parked_reference' and self.data.get('stream')==self.stream and
            0<=age<=5. and self.data.get('frameId',frame_id+1)<=frame_id)
    if self.process is not None and now-self.started>90. and not usable:
      self.close();self.failed=True
    caption=f'驻车静态检测 {age:.1f}秒前，仅显示' if usable else '驻车目标检测准备中，仅显示'
    if self.failed or self.data.get('status')=='error':caption='驻车检测暂不可用，请查看诊断；原驾驶模型不受影响'
    self.label(caption,rect.x+25,rect.y+rect.height-150,rl.Color(255,220,100,255))
    if not usable:return
    for obj in self.data.get('objects',[])[:20]:
      if obj.get('classId') not in LABELS:continue
      box=obj.get('box',[])
      if len(box)!=4 or not all(np.isfinite(box)):continue
      x1,y1,x2,y2=box
      points=[project(self.video,(x/320.*self.width,y/320.*self.height,1.)) for x,y in ((x1,y1),(x2,y1),(x1,y2),(x2,y2))]
      if not all(p is not None for p in points):continue
      bottom=project(self.video,((x1+x2)/640.*self.width,y2/320.*self.height,1.))
      distance=ground_distance(self.car,*bottom,height) if bottom is not None and fresh('liveCalibration') and str(cal.calStatus)=='calibrated' and y2<318 else None
      text=LABELS[obj['classId']]+(f' 地面估距{distance:.0f}米' if distance is not None else ' 距离未知')
      self.frame(points,text,rect,rl.Color(255,200,60,230))
