"""Display-only detection utilities. No control or CAN interfaces."""
import math
import numpy as np

LABELS={0:'行人',1:'自行车',2:'车辆',3:'摩托车',5:'公交车',7:'货车'}


def detections(raw, threshold=.5, size=320):
  raw=np.asarray(raw)
  if raw.ndim!=3 or raw.shape[0]!=1 or raw.shape[1]!=84:return []
  rows=raw[0].T;classes=np.argmax(rows[:,4:],axis=1);scores=rows[np.arange(len(rows)),classes+4]
  order=np.argsort(-scores);result=[]
  for index in order[:300]:
    row=rows[index];cls=int(classes[index]);score=float(scores[index])
    if score<threshold:break
    if cls not in LABELS or not np.all(np.isfinite(row[:4])) or not math.isfinite(score) or score>1.:continue
    cx,cy,w,h=map(float,row[:4]);box=[max(0.,cx-w/2),max(0.,cy-h/2),min(size,cx+w/2),min(size,cy+h/2)]
    if box[2]-box[0]<2 or box[3]-box[1]<2:continue
    duplicate=False
    for previous in result:
      if cls!=previous['classId']:continue
      a=previous['box'];intersection=max(0.,min(a[2],box[2])-max(a[0],box[0]))*max(0.,min(a[3],box[3])-max(a[1],box[1]))
      union=(a[2]-a[0])*(a[3]-a[1])+(box[2]-box[0])*(box[3]-box[1])-intersection
      if union>0 and intersection/union>.45:duplicate=True;break
    if not duplicate:result.append(dict(box=box,classId=cls,confidence=round(score,3)))
    if len(result)>=20:break
  return result


def nv12_rgb(frame,size=320):
  ys=np.linspace(0,frame.height-1,size).astype(int);xs=np.linspace(0,frame.width-1,size).astype(int)
  data=np.frombuffer(frame.data,dtype=np.uint8)
  y=data[:frame.stride*frame.height].reshape(frame.height,frame.stride)[np.ix_(ys,xs)].astype(np.float32)
  uv=data[frame.uv_offset:frame.uv_offset+frame.stride*(frame.height//2)].reshape(frame.height//2,frame.stride)
  u=uv[np.ix_(ys//2,(xs//2)*2)].astype(np.float32)-128.
  v=uv[np.ix_(ys//2,(xs//2)*2+1)].astype(np.float32)-128.
  yy=(y-16.)*1.164
  rgb=np.stack((yy+1.596*v,yy-.392*u-.813*v,yy+2.017*u),axis=-1).clip(0,255)
  return np.ascontiguousarray(rgb.transpose(2,0,1)[None]/255.,dtype=np.float32)


def project(matrix, point):
  out=np.asarray(matrix)@np.asarray(point)
  if not np.all(np.isfinite(out)) or out[2]<=1e-6:return None
  return out[:2]/out[2]


def ground_distance(matrix, screen_x, screen_y, height):
  if not all(math.isfinite(x) for x in (screen_x,screen_y,height)) or not .5<=height<=3.:return None
  ground=np.array(matrix,dtype=float).copy();ground[:,2]*=height
  try:p=np.linalg.solve(ground,np.array([screen_x,screen_y,1.]))
  except np.linalg.LinAlgError:return None
  if not np.all(np.isfinite(p)) or abs(p[2])<1e-6:return None
  distance=p[0]/p[2]
  return float(distance) if 1.<=distance<=150. else None


def reference_targets(leads):
  result=[]
  for lead in leads:
    if not lead.status or not all(math.isfinite(v) for v in (lead.dRel,lead.yRel,lead.vRel)) or not 1.<lead.dRel<150.:continue
    if any(abs(lead.dRel-p.dRel)<3. and abs(lead.yRel-p.yRel)<1. for p in result):continue
    result.append(lead)
  return result
