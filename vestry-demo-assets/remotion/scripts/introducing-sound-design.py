"""Original pulse score + frame-synchronous typing. No source-video audio samples."""
from pathlib import Path
import json,re,wave
import numpy as np
from scipy.signal import butter,sosfilt
ROOT=Path(__file__).resolve().parents[1]
schedule=json.loads((ROOT/'public/introducing-vestry/film-schedule.json').read_text())
DURATION=schedule['durationFrames']/schedule['fps']
MUSIC_END=next(s['frame']/30 for s in schedule['shots'] if s['component']=='End')
RATE=48000; N=round(RATE*DURATION)
rng=np.random.default_rng(9401)
score=np.zeros((N,2)); typing=np.zeros_like(score)
def add(track,start,sound,gain=1,pan=0):
 o=round(start*RATE); count=min(len(sound),N-o)
 if o<0 or count<=0:return
 angle=(pan+1)*np.pi/4
 track[o:o+count,0]+=sound[:count]*gain*np.cos(angle)
 track[o:o+count,1]+=sound[:count]*gain*np.sin(angle)
def write(name,x):
 with wave.open(str(ROOT/'public/introducing-vestry'/name),'wb') as w:
  w.setnchannels(2);w.setsampwidth(2);w.setframerate(RATE);w.writeframes((np.clip(x,-.95,.95)*32767).astype('<i2').tobytes())
beat=.6383
for i,start in enumerate(np.arange(4.53,MUSIC_END,beat)):
 t=np.arange(round(RATE*.42))/RATE
 # Dry low electronic percussion, quieter under the product.
 strength=.17 if i%4==0 else .10
 add(score,start,np.sin(2*np.pi*(47*t+42*.035*(1-np.exp(-t/.035))))*np.exp(-t*16),strength)
 if i%2:
  noise=sosfilt(butter(2,1800,fs=RATE,btype='high',output='sos'),rng.normal(0,1,len(t)))
  add(score,start,noise*np.exp(-t*43),.042)
 for j in range(3):
  tt=np.arange(round(RATE*.055))/RATE
  hh=sosfilt(butter(2,7000,fs=RATE,btype='high',output='sos'),rng.normal(0,1,len(tt)))
  add(score,start+j*beat/3,hh*np.exp(-tt*105),.024 if j==0 else .012,(-1 if j%2 else 1)*.35)
 # Original staccato figure, not transcription of the source music.
 note=[45,52,57,64,48,55,60,67][i%8]; hz=440*2**((note-69)/12)
 tone=(np.sin(2*np.pi*hz*t)+.18*np.sin(2*np.pi*hz*2*t))*np.exp(-t*10)*(1-np.exp(-t*500))
 add(score,start+beat/3,tone,.055,(-1 if i%2 else 1)*.25)
# Opening/closing air and final rounded chord.
for start in [3.65]:
 t=np.arange(round(RATE*2.6))/RATE
 for note in [45,57,64,69]:
  hz=440*2**((note-69)/12)
  add(score,start,np.sin(2*np.pi*hz*t)*(1-np.exp(-t*30))*np.exp(-t*1.8),.035)
schedule=json.loads((ROOT/'public/introducing-vestry/film-schedule.json').read_text())
cues=schedule['typingFrames']
assert len(cues)>100, 'Export the film schedule before synthesizing audio'
for f in sorted(set(cues)):
 t=np.arange(round(RATE*.045))/RATE
 key=sosfilt(butter(2,[850,5800],fs=RATE,btype='bandpass',output='sos'),rng.normal(0,1,len(t)))*np.exp(-t*170)
 key+=.2*np.sin(2*np.pi*1450*t)*np.exp(-t*220)
 add(typing,f/30,key,.15,((f%7)-3)*.035)
fade=np.minimum(np.arange(N)/RATE/.2,1)*np.clip((DURATION-np.arange(N)/RATE)/1,0,1)
fade*=np.clip((MUSIC_END-np.arange(N)/RATE)/2.0,0,1)
score*=fade[:,None]
write('pulse.wav',score);write('typing.wav',typing)
(ROOT/'public/introducing-vestry/sound-cues.json').write_text(json.dumps({'fps':30,'typingFrames':sorted(set(cues)),'pulseSeconds':beat,'music':'Original synthesized pulse; reference onset interval measured, no original melody or samples used.','sfx':'Remotion CC0 mouse-click / switch / whoosh.'},indent=2))
print('Generated two 48kHz stereo stems;',len(set(cues)),'frame-locked typing events. Peak',float(np.max(abs(score))))
