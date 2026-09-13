"""Sparse feature tracking for reference camera motion; analysis-only dependencies.
Run from repo root: source venv/bin/activate && PYTHONPATH=/tmp/vestry-motion-analysis python vestry-demo-assets/remotion/research/track-motion.py
"""
from pathlib import Path
import json,cv2,numpy as np
ROOT=Path(__file__).resolve().parent
cap=cv2.VideoCapture(str(ROOT/'media/primary.mp4')); cap.set(cv2.CAP_PROP_POS_FRAMES,2130)
ok,im=cap.read();prev=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
mask=np.zeros_like(prev);mask[110:640,90:1150]=255
pts=cv2.goodFeaturesToTrack(prev,maxCorners=400,qualityLevel=.02,minDistance=9,mask=mask)
transform=np.eye(3);rows=[{'frame':2130,'scale':1.,'x':0.,'y':0.,'inliers':len(pts)}]
for f in range(2131,2171):
 ok,im=cap.read()
 if not ok:break
 curr=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
 nxt,status,_=cv2.calcOpticalFlowPyrLK(prev,curr,pts,None,winSize=(21,21),maxLevel=3)
 back,rev,_=cv2.calcOpticalFlowPyrLK(curr,prev,nxt,None,winSize=(21,21),maxLevel=3)
 valid=(status[:,0]==1)&(rev[:,0]==1)&(np.linalg.norm(pts-back,axis=2)[:,0]<.8)
 src=pts[valid];dst=nxt[valid]
 affine,inliers=cv2.estimateAffinePartial2D(src,dst,method=cv2.RANSAC,ransacReprojThreshold=1.2)
 if affine is None:raise RuntimeError(f'Insufficient features at frame {f}')
 step=np.eye(3);step[:2,:]=affine;transform=step@transform
 rows.append({'frame':f,'scale':float(np.linalg.norm(transform[:2,0])),'x':float(transform[0,2]),'y':float(transform[1,2]),'inliers':int(inliers.sum())})
 prev=curr;pts=dst[inliers[:,0]==1].reshape(-1,1,2)
cap.release();(ROOT/'optical-flow-zoom.json').write_text(json.dumps({'source':'boJG84Jcf-4','method':'Pyramidal Lucas–Kanade, forward/backward error < .8px, RANSAC similarity per adjacent pair','samples':rows},indent=2))
print([(r['frame'],round(r['scale'],4),r['inliers']) for r in rows[::5]])
