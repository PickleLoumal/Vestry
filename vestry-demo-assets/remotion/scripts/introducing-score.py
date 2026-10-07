"""Original 89-second stereo score. Deterministic synthesis, no sampled music."""
from pathlib import Path
import wave
import numpy as np

RATE = 48000
DURATION = 89
rng = np.random.default_rng(16)
mix = np.zeros((RATE * DURATION, 2), dtype=np.float64)

def add(start, signal, gain=1, pan=0):
    offset = round(start * RATE)
    count = min(len(signal), len(mix) - offset)
    if count <= 0:
        return
    angle = (pan + 1) * np.pi / 4
    mix[offset:offset+count, 0] += signal[:count] * gain * np.cos(angle)
    mix[offset:offset+count, 1] += signal[:count] * gain * np.sin(angle)

def pad(start, length, notes):
    t = np.arange(round(length * RATE)) / RATE
    env = np.minimum(t / 2.8, 1) * np.minimum((length-t) / 3.8, 1)
    env = np.clip(env, 0, 1) ** 1.5
    for i, note in enumerate(notes):
        hz = 440 * 2 ** ((note-69)/12)
        signal = (np.sin(2*np.pi*hz*t + 0.14*np.sin(t*0.75))
                  + 0.22*np.sin(2*np.pi*hz*2*t)
                  + 0.1*np.sin(2*np.pi*hz*3*t))
        signal *= env * (0.9+0.1*np.sin(t*0.4+i))
        add(start, signal, 0.027, (i/(len(notes)-1)-0.5)*1.2)

def key(start, note, gain=0.11, pan=0):
    length = 6
    t = np.arange(RATE * length) / RATE
    hz = 440 * 2 ** ((note-69)/12)
    env = (1-np.exp(-t*75)) * np.exp(-t*1.0)
    signal = (np.sin(2*np.pi*hz*t) + 0.3*np.sin(2*np.pi*hz*2.001*t)*np.exp(-t*2)
              + 0.13*np.sin(2*np.pi*hz*3.998*t)*np.exp(-t*3)) * env
    add(start, signal, gain, pan)
    for delay, level in [(0.19, .18), (.39,.12), (.67,.085), (1.08,.05)]:
        add(start+delay, signal, gain*level, -pan)

for start in range(0, 81, 8):
    notes = [[45,57,60,64],[41,53,57,60],[48,55,60,64],[43,55,59,62]][(start//8)%4]
    pad(start, min(12,89-start), notes)
    for beat,note in enumerate([notes[2]+12,notes[3]+12,notes[1]+12,notes[2]+12]):
        key(start+beat*2+.15,note,.055,(-1 if beat%2 else 1)*.25)
# Subtle original percussive punctuation at reference-aligned cuts.
for start in [0,5.8,7.5,11.8,15.7,18.9,22.6,27.3,30.1,34.8,38.5,41.2,46.8,50.4,55,60.5,65.2,68,75.5,77.4,81.6,84.1,86.4]:
    t=np.arange(int(RATE*.12))/RATE
    add(start,rng.normal(0,1,len(t))*np.exp(-t*65),.025)

# Gentle low-register arrivals at the brand reveal and final lockup.
for start in [5.8, 38.5, 81.6]:
    t = np.arange(4*RATE)/RATE
    add(start, np.sin(2*np.pi*73.416*t)*(1-np.exp(-t*8))*np.exp(-t*1.1), .075)

timeline = np.arange(len(mix))/RATE
envelope = np.minimum(timeline/1.5, 1) * np.clip((89-timeline)/3, 0, 1)
mix *= envelope[:,None]
mix = np.tanh(mix * 1.5)
mix *= (10 ** (-3 / 20)) / np.max(np.abs(mix))
target = Path(__file__).resolve().parents[1] / 'public/introducing-vestry/score.wav'
with wave.open(str(target), 'wb') as output:
    output.setnchannels(2)
    output.setsampwidth(2)
    output.setframerate(RATE)
    output.writeframes((mix*32767).astype('<i2').tobytes())
print(f'Created {target}: {DURATION}s, 48kHz stereo, peak -3 dBFS')
