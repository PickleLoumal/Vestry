"""Original 56-second stereo score. Deterministic synthesis, no sampled music."""
from pathlib import Path
import wave
import numpy as np

RATE = 48000
DURATION = 56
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

for start, length, notes in [
    (0, 14, [38, 57, 61, 64]), (10, 14, [35, 54, 57, 61]),
    (20, 13, [43, 55, 59, 62]), (29, 13, [40, 55, 59, 66]),
    (38, 13, [45, 57, 59, 64]), (47, 9, [38, 57, 61, 64, 69]),
]:
    pad(start, length, notes)

for start, note, gain, pan in [
    (.6, 74, .10, -.2), (3.0, 69, .07, .3), (6.3, 73, .09, .2),
    (9.0, 66, .07, -.3), (12.2, 74, .13, -.15), (14.6, 78, .08, .25),
    (17.1, 76, .065, -.2), (20.1, 71, .09, .3), (22.6, 74, .075, -.2),
    (26.4, 78, .09, -.1), (29.3, 76, .085, .3), (31.5, 74, .07, -.3),
    (33.2, 71, .065, .15), (36.3, 69, .10, -.2), (38.5, 73, .08, .3),
    (40.5, 76, .065, -.1), (43.3, 78, .11, .2), (46, 81, .065, -.3),
    (49.2, 74, .11, -.2), (49.27, 81, .055, .2), (52, 78, .065, .15),
]:
    key(start, note, gain, pan)

# Gentle low-register arrivals at the brand reveal and final lockup.
for start in [12, 49]:
    t = np.arange(4*RATE)/RATE
    add(start, np.sin(2*np.pi*73.416*t)*(1-np.exp(-t*8))*np.exp(-t*1.1), .075)

timeline = np.arange(len(mix))/RATE
envelope = np.minimum(timeline/1.5, 1) * np.clip((56-timeline)/3, 0, 1)
mix *= envelope[:,None]
mix = np.tanh(mix * 1.5)
mix *= (10 ** (-3 / 20)) / np.max(np.abs(mix))
target = Path(__file__).resolve().parents[1] / 'public/soundtrack.wav'
with wave.open(str(target), 'wb') as output:
    output.setnchannels(2)
    output.setsampwidth(2)
    output.setframerate(RATE)
    output.writeframes((mix*32767).astype('<i2').tobytes())
print(f'Created {target}: {DURATION}s, 48kHz stereo, peak -3 dBFS')
