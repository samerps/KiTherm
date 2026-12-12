"""An original, quiet music bed and UI sound effects for the step-by-step spot, synthesized here
(no samples, no third-party audio): a soft electric-piano pad, a marimba-like pluck arpeggio,
a light pulse, and whooshes / clicks / a chime cued to stage.html's timeline.

    python make_bed.py out.wav cues.json

cues.json comes from record.js (stage.html's CUES: the scene starts and the sound cue times).

104 BPM, F major (Fmaj9 - Am7 - Dm9 - Bbmaj9, a chord per bar). Writes 48 kHz 16-bit stereo.
"""
import sys, wave
import numpy as np
from scipy.signal import butter, sosfilt

SR = 48000
import json
OUT = sys.argv[1]
C = json.load(open(sys.argv[2]))
END = C["END"]; S = C["S"]
N = int(END * SR)
L = np.zeros(N); R = np.zeros(N)
rng = np.random.default_rng(7)

def mtof(m): return 440.0 * 2 ** ((m - 69) / 12)
def add(x, t, pan=0.0, g=1.0):
    i = int(t * SR); j = min(N, i + len(x))
    if i >= N or j <= i: return
    x = x[: j - i] * g
    L[i:j] += x * np.sqrt(.5 * (1 - pan)); R[i:j] += x * np.sqrt(.5 * (1 + pan))
def env(n, a, d):
    t = np.arange(n) / SR
    return np.minimum(1, t / max(a, 1e-4)) * np.exp(-t / d)

BPM = 104; BEAT = 60 / BPM; BAR = 4 * BEAT
CH = [[53, 57, 60, 64, 67], [57, 60, 64, 67, 72], [50, 57, 60, 64, 65], [46, 53, 57, 62, 65]]  # Fmaj9 Am7 Dm9 Bbmaj9

def epiano(f, dur):
    n = int(dur * SR); t = np.arange(n) / SR
    x = np.sin(2 * np.pi * f * t + 1.2 * np.exp(-t * 3) * np.sin(2 * np.pi * f * 2 * t))   # FM bell-ish
    return x * np.minimum(1, t / .08) * np.exp(-t / 2.2) * np.minimum(1, (dur - t) / .4).clip(0)
def pluck(f, dur=1.2):
    n = int(dur * SR); t = np.arange(n) / SR
    x = np.sin(2 * np.pi * f * t) + .35 * np.sin(2 * np.pi * f * 4.01 * t) * np.exp(-t * 18)    # marimba: 1st + 4th partial
    return x * env(n, .003, .32)

# pad: a chord per bar, from the start to the end card
nbars = int(np.ceil(END / BAR))
for b in range(nbars):
    t0 = b * BAR
    for k, m in enumerate(CH[b % 4][:4]):
        add(epiano(mtof(m), BAR + .6), t0, pan=(-.4 + .27 * k), g=.07)
    add(epiano(mtof(CH[b % 4][0] - 12), BAR + .6), t0, g=.10)
# arpeggio: 8ths from the first card to the outro, a pentatonic pattern over each chord
pat = [0, 2, 4, 3, 1, 4, 2, 3]
for b in range(nbars):
    for i in range(8):
        t = b * BAR + i * BEAT / 2
        if t < S["board"] - .05 or t > S["outro"] + 4.8: continue
        ch = CH[b % 4]; m = ch[pat[i] % len(ch)] + 12
        add(pluck(mtof(m)), t, pan=(.35 if i % 2 else -.35), g=.09 * (1.15 if i == 0 else 1))
# a soft pulse (filtered kick) on every beat in the body
def kick():
    n = int(.35 * SR); t = np.arange(n) / SR
    f = 52 + 70 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * env(n, .002, .12)
k = kick()
for i in range(int(END / BEAT)):
    t = i * BEAT
    if S["board"] - .05 < t < S["outro"] - .1: add(k, t, g=.30 if i % 4 == 0 else .18)

# sound effects
def noise_sweep(dur, f0, f1, g=1.0):
    n = int(dur * SR); x = rng.standard_normal(n); out = np.zeros(n); blk = 1024
    for i in range(0, n, blk):
        u = i / n; f = f0 * (f1 / f0) ** u
        sos = butter(2, [max(30, f * .7), min(SR / 2 - 100, f * 1.4)], btype="band", fs=SR, output="sos")
        out[i:i + blk] = sosfilt(sos, x[i:i + blk])
    t = np.arange(n) / SR
    return out * np.sin(np.pi * t / dur) ** 2 * g
def whoosh(t, g=.20): add(noise_sweep(.55, 400, 3000), t - .25, pan=.2, g=g)
def click(t, g=.25):
    n = int(.03 * SR); tt = np.arange(n) / SR
    add(np.sin(2 * np.pi * 2400 * tt) * np.exp(-tt * 300) + .3 * rng.standard_normal(n) * np.exp(-tt * 500), t, g=g)
def chime(t, ms=(76, 81, 84), g=.12):
    for j, m in enumerate(ms): add(pluck(mtof(m), 2.5) * 1.0, t + j * .07, pan=-.2 + .2 * j, g=g)

for T in C["whoosh"]: whoosh(T)
for T in C["soft_whoosh"]: whoosh(T, .14)
for T in C["pill_in"]: click(T, .12)
for T in C["toggle"]: click(T, .28)
for T in C["click"]: click(T, .2)
for T in C["chime"]: chime(T)
for T in C["outro_lines"]: click(T, .10)
# end: a ringing Fmaj9 on the wordmark
W = C["wordmark"]
for j, m in enumerate([53, 60, 64, 67, 69, 72]): add(epiano(mtof(m), END - W), W, pan=-.5 + .2 * j, g=.10)
chime(W + .1, (77, 81, 84, 88), .10)

# reverb (a few comb + allpass, Schroeder) and level
def reverb(x, mix=.22):
    y = np.zeros_like(x)
    for d, g in [(1557, .82), (1617, .81), (1491, .8), (1422, .79)]:
        d = int(d * SR / 44100); c = np.zeros_like(x); b = np.zeros(d)
        for i in range(0, len(x), d):
            seg = x[i:i + d]; out = b[: len(seg)].copy(); c[i:i + len(seg)] = out
            b[: len(seg)] = seg + out * g
        y += c
    return x * (1 - mix) + y * mix / 4
L = reverb(L); R = reverb(R)
hp = butter(2, 35, btype="high", fs=SR, output="sos"); L = sosfilt(hp, L); R = sosfilt(hp, R)
fade = np.ones(N); nf = int(1.2 * SR); fade[-nf:] = np.linspace(1, 0, nf) ** 2; fade[:int(.3 * SR)] = np.linspace(0, 1, int(.3 * SR))
L *= fade; R *= fade
rms = np.sqrt(np.mean(np.concatenate([L, R]) ** 2)); gain = 10 ** (-18 / 20) / rms
pk = max(np.abs(L).max(), np.abs(R).max()) * gain
if pk > .89: gain *= .89 / pk
st = (np.stack([L, R], 1) * gain * 32767).astype(np.int16)
with wave.open(OUT, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(st.tobytes())
print(OUT, f"{END:.1f} s, gain {gain:.2f}")
