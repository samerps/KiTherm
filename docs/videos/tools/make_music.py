"""An original soundtrack for the promo cuts, synthesized from scratch: an 80s power ballad
(distorted guitars, the default) or synthwave.

    python docs/videos/tools/make_music.py <out dir> [--cut trailer|social|bumper|all] [--style ballad|synthwave]

Ballad: plucked-string (Karplus-Strong) guitars through an amp and cabinet model: a clean chorused
arpeggio for the intro and breaks, double-tracked distorted power chords, palm-muted 8ths and a
singing lead with bends under the solo, a half-time groove with a big gated snare.

120 BPM (a beat 0.5 s, a bar 2 s) in A minor, Am - F - C - G a chord per bar, written to each
cut's cue points (SECTIONS): a riser into the drop, an impact on it, the lead melody where the
cut peaks, a snare-roll build and a ringing final chord on the end card. Everything is made
here (no samples, no third-party audio), so the track is free to use anywhere.

Instruments: a detuned-saw pad, a quarter-note bass lightly ducked by the kick, an 8th-note arpeggio
with a ping-pong delay, a detuned-saw lead (a hook per chord, MOTIFS), a half-time groove (kick,
gated-reverb snare on 3, soft hats), toms,
risers, impacts and crashes. A Schroeder reverb, a soft clip and a level to about -14 dBFS RMS
(peaks at -1 dBFS). Writes music_<cut>.wav (48 kHz, 16-bit stereo) and music_<cut>.mp3.
"""
from __future__ import annotations

import argparse
import subprocess
import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, lfilter, sosfilt

SR = 48000
BEAT = 0.5
BAR = 2.0
RNG = np.random.default_rng(1)

# chords per bar: (bass root midi, chord tones midi)
CHORDS = [(45, [57, 60, 64]),      # Am
          (41, [53, 57, 60]),      # F
          (48, [55, 60, 64]),      # C
          (43, [55, 59, 62])]      # G

# each cut's cue points (seconds); keep in step with make_promo.py
SECTIONS = {
    "trailer": dict(dur=37.0, drop=4.0, end=34.5, lead=18.5, breaks=[(10.0, 12.5)], build=32.5,
                    crashes=[18.5], intro_riser=(2.0, 4.0)),
    "social": dict(dur=15.0, drop=2.0, end=12.0, lead=8.0, breaks=[], build=11.0,
                   crashes=[8.0], intro_riser=(0.5, 2.0)),
    "bumper": dict(dur=6.0, drop=None, end=2.0, lead=None, breaks=[], build=None,
                   crashes=[], intro_riser=(0.0, 2.0)),
}


def hz(m):
    return 440.0 * 2 ** ((np.asarray(m, float) - 69) / 12)


def tvec(n):
    return np.arange(n) / SR


def saw(f, n, phase=0.0):
    ph = (phase + np.cumsum(np.full(n, f) if np.isscalar(f) else f) / SR) % 1.0
    return 2 * ph - 1


def square(f, n, duty=0.5):
    ph = (np.cumsum(np.full(n, f)) / SR) % 1.0
    return np.where(ph < duty, 1.0, -1.0)


def lp(x, fc, order=2):
    return sosfilt(butter(order, min(fc, SR * 0.45) / (SR / 2), "low", output="sos"), x)


def hp(x, fc, order=2):
    return sosfilt(butter(order, fc / (SR / 2), "high", output="sos"), x)


def bp(x, lo, hi, order=2):
    return sosfilt(butter(order, [lo / (SR / 2), hi / (SR / 2)], "band", output="sos"), x)


def env_adsr(n, a, d, s, r, hold=None):
    """attack, decay, sustain level, release (s); hold = time before release (default: the rest)."""
    t = tvec(n)
    hold = (n / SR - r) if hold is None else hold
    e = np.where(t < a, t / max(a, 1e-4), s + (1 - s) * np.exp(-(t - a) / max(d, 1e-4)))
    rel = np.clip(1 - (t - hold) / max(r, 1e-4), 0, 1)
    return e * np.where(t > hold, rel, 1.0)


class Track:
    def __init__(self, dur):
        self.n = int(dur * SR)
        self.L = np.zeros(self.n)
        self.R = np.zeros(self.n)

    def add(self, t0, x, gain=1.0, pan=0.0):
        """mono x (or (L, R) tuple) at time t0; pan -1..1."""
        i = int(round(t0 * SR))
        if i >= self.n:
            return
        if isinstance(x, tuple):
            l, r = x
        else:
            l = x * np.sqrt(0.5 * (1 - pan)) * np.sqrt(2)
            r = x * np.sqrt(0.5 * (1 + pan)) * np.sqrt(2)
        m = min(len(l), self.n - i)
        if i < 0:
            return
        self.L[i:i + m] += gain * l[:m]
        self.R[i:i + m] += gain * r[:m]

    def stereo(self):
        return np.stack([self.L, self.R])


# ----------------------------------------------------------------------------- instruments
def kick():
    n = int(0.45 * SR); t = tvec(n)
    f = 45 + 110 * np.exp(-t / 0.035)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.22)
    click = hp(RNG.standard_normal(n), 2000) * np.exp(-t / 0.004) * 0.3
    return np.tanh(1.6 * (body + click))


def gated_snare():
    n = int(0.42 * SR); t = tvec(n)
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.05)
    noise = bp(RNG.standard_normal(n), 900, 9000) * np.exp(-t / 0.09)
    dry = tone * 0.7 + noise
    # the gated reverb: a dense noise tail, flat for 0.25 s, then cut
    tail = bp(RNG.standard_normal(n), 400, 7000) * 0.55
    gate = np.clip(1 - (t - 0.26) / 0.04, 0, 1) * np.clip(t / 0.01, 0, 1)
    return np.tanh(1.3 * (dry + tail * gate * np.exp(-t / 0.6)))


def hat(open_=False):
    n = int((0.22 if open_ else 0.045) * SR); t = tvec(n)
    return hp(RNG.standard_normal(n), 7000, 4) * np.exp(-t / (0.08 if open_ else 0.012))


def tom(m):
    n = int(0.35 * SR); t = tvec(n)
    f = hz(m) * (1 + 0.6 * np.exp(-t / 0.03))
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.18)


def crash(dur=2.2):
    n = int(dur * SR); t = tvec(n)
    return hp(RNG.standard_normal(n), 3500, 2) * np.exp(-t / (dur * 0.35))


def impact(dur=3.0):
    n = int(dur * SR); t = tvec(n)
    boom = np.sin(2 * np.pi * np.cumsum(38 + 60 * np.exp(-t / 0.08)) / SR) * np.exp(-t / 0.9)
    return np.tanh(1.5 * boom) + 0.5 * crash(dur)


def riser(dur):
    n = int(dur * SR); t = tvec(n)
    x = RNG.standard_normal(n)
    # a noise sweep: block-wise band-pass with a rising centre, plus a rising detuned saw
    out = np.zeros(n); blk = 2048
    for i in range(0, n, blk):
        c = 300 * (40 ** (i / n))
        seg = bp(x[max(0, i - 4096):i + blk], c * 0.7, min(c * 1.5, 20000))
        out[i:i + blk] = seg[-min(blk, n - i):]
    f = 110 * 2 ** (2 * t / dur)
    tone = 0.25 * (saw(f, n) + saw(f * 1.005, n))
    return (out * 0.6 + lp(tone, 4000)) * (t / dur) ** 2


def pad_chord(notes, dur, cutoff=1800, detune=0.12):
    n = int(dur * SR)
    L = np.zeros(n); R = np.zeros(n)
    for m in notes:
        for k, d in enumerate(np.linspace(-detune, detune, 5)):
            f = hz(m + d)
            ph = RNG.random()
            s = saw(f, n, ph)
            if k % 2:
                L += s
            else:
                R += s
            if k == 2:
                L += s; R += s
    e = env_adsr(n, 0.35, 0.6, 0.85, 0.6)
    return lp(L, cutoff) * e / 6, lp(R, cutoff) * e / 6


def bass_note(m, dur):
    n = int(dur * SR); t = tvec(n)
    f = hz(m)
    x = 0.7 * saw(f, n) + 0.3 * square(f / 2, n) + 0.25 * np.sin(2 * np.pi * f / 2 * t)
    cut = 300 + 1200 * np.exp(-t / 0.06)
    y = np.zeros(n); blk = 1200
    for i in range(0, n, blk):
        y[i:i + blk] = lp(x[max(0, i - 2400):i + blk], float(cut[i]))[-min(blk, n - i):]
    return y * env_adsr(n, 0.004, 0.12, 0.55, 0.05)


def pluck(m, dur, bright=1.0):
    n = int(dur * SR); t = tvec(n)
    x = square(hz(m), n, 0.3) * 0.6 + saw(hz(m) * 1.003, n) * 0.4
    return lp(x, 1500 + 4000 * bright) * np.exp(-t / 0.09)


def lead_note(m, dur):
    n = int(dur * SR); t = tvec(n)
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.5 * t) * np.clip((t - 0.15) / 0.2, 0, 1)
    f = hz(m) * vib
    x = saw(f, n) + saw(f * 1.006, n, 0.3) + 0.5 * square(f * 0.5, n)
    return lp(x, 3500) * env_adsr(n, 0.01, 0.25, 0.7, 0.12) / 2.5


def pingpong(x, delay=0.375, fb=0.35, mix=0.35, taps=6):
    d = int(delay * SR)
    L = x.copy(); R = x.copy()
    for k in range(1, taps + 1):
        g = mix * fb ** (k - 1)
        tgt = L if k % 2 else R
        tgt[d * k:] += g * x[:-d * k] if d * k < len(x) else 0
    return L, R


def reverb(x, wet=0.25):
    """Schroeder: four combs in parallel, two all-passes in series."""
    out = np.zeros_like(x)
    for d, g in ((1557, 0.84), (1617, 0.83), (1491, 0.85), (1422, 0.84)):
        d = int(d * SR / 44100)
        a = np.zeros(d + 1); a[0] = 1; a[d] = -g
        out += lfilter([1.0], a, x)
    out /= 4
    for d, g in ((225, 0.7), (556, 0.7)):
        d = int(d * SR / 44100)
        b = np.zeros(d + 1); b[0] = -g; b[d] = 1
        a = np.zeros(d + 1); a[0] = 1; a[d] = -g
        out = lfilter(b, a, out)
    return x * (1 - wet) + out * wet


# ----------------------------------------------------------------------------- the song
# the hook: one short phrase per chord (beat in the bar, length in beats, midi), so it
# fits wherever the lead starts. Second time round ("B") it varies, then resolves.
MOTIFS = {
    "A": {0: [(0, 1.5, 76), (1.5, 0.5, 74), (2, 1, 72), (3, 1, 69)],          # Am: E-D-C-A, falling
          1: [(0, 1, 72), (1, 0.5, 74), (1.5, 0.5, 76), (2, 2, 77)],          # F:  C-D-E up to F
          2: [(0, 1.5, 79), (1.5, 0.5, 77), (2, 1, 76), (3, 1, 72)],          # C:  G-F-E-C, the answer
          3: [(0, 1.5, 74), (1.5, 0.5, 71), (2, 2, 74)]},                     # G:  D-B-D, hanging
    "B": {0: [(0, 1, 76), (1, 1, 79), (2, 1, 76), (3, 1, 72)],                # Am: E-G-E-C
          1: [(0, 1.5, 77), (1.5, 0.5, 76), (2, 2, 72)],                      # F:  F-E-C
          2: [(0, 1, 72), (1, 1, 74), (2, 2, 76)],                            # C:  C-D-E
          3: [(0, 1, 74), (1, 1, 71), (2, 2, 69)]},                           # G:  D-B-A, resolving
}


def compose(cut: str) -> np.ndarray:
    S = SECTIONS[cut]
    dur, drop, end = S["dur"], S["drop"], S["end"]
    pad, bass, arp, drums, lead, fx = (Track(dur) for _ in range(6))
    in_break = lambda t: any(a <= t < b for a, b in S["breaks"])   # noqa: E731

    # pad: a chord per bar until the end hit, then the final Am held and let ring
    nbars = int(np.ceil(end / BAR))
    for b in range(nbars):
        t0 = b * BAR
        root, notes = CHORDS[b % 4]
        cutoff = 900 if (drop is None or t0 < drop) else 2000
        L, R = pad_chord(notes, BAR + 0.6, cutoff)
        pad.add(t0, (L, R), 0.55)
    L, R = pad_chord([57, 60, 64, 69], dur - end, 2600)
    tail = np.linspace(1, 0, len(L)) ** 1.5
    pad.add(end, (L * tail, R * tail), 0.6)

    # arpeggio: 8ths over the chord tones, two octaves; filtered in the intro (calm: not 16ths)
    pattern = [0, 1, 2, 3, 2, 1, 0, 2]
    t = 0.0
    while t < end - 1e-6:
        b = int(t // BAR)
        _, notes = CHORDS[b % 4]
        tones = notes + [x + 12 for x in notes] + [notes[0] + 24]
        k = int(round(t / (BEAT / 2)))
        m = tones[pattern[k % 8] + (2 if (k // 8) % 2 else 0)]
        bright = 0.15 if (drop is not None and t < drop) else 0.6
        arp.add(t, pluck(m, 0.3, bright), 0.18, pan=0.0)
        t += BEAT / 2
    aL, aR = pingpong(arp.L)
    arp.L, arp.R = aL, aR

    # drums and bass after the drop
    kicks = []
    t = drop if drop is not None else end
    while t < end - 1e-6:
        beat_in_bar = int(round((t % BAR) / BEAT))
        build = S["build"] is not None and t >= S["build"]
        # a calm half-time groove: kick on 1 and the "and" of 2, snare on 3, soft 8th hats
        if beat_in_bar == 0:
            drums.add(t, kick(), 0.5); kicks.append(t)
        if beat_in_bar == 1:
            drums.add(t + BEAT / 2, kick(), 0.35); kicks.append(t + BEAT / 2)
        if beat_in_bar == 2 and not in_break(t) and not build:
            drums.add(t, gated_snare(), 0.45)
        if not in_break(t):
            for h in range(2):
                drums.add(t + h * BEAT / 2, hat(False), 0.07 if h else 0.09, pan=0.25)
        root, _ = CHORDS[int(t // BAR) % 4]
        bass.add(t, bass_note(root, BEAT - 0.02), 0.2 if in_break(t) else 0.32)   # quarter-note bass
        t += BEAT
    # a tom fill out of each break, a snare roll into the end hit
    for a, b in S["breaks"]:
        for i, m in enumerate([50, 47, 45, 43]):
            drums.add(b - BEAT + i * BEAT / 4, tom(m), 0.5, pan=0.3 - 0.2 * i)
    if S["build"] is not None:
        t, step = S["build"], BEAT / 2
        while t < end - 1e-3:
            prog = (t - S["build"]) / max(end - S["build"], 1e-3)
            drums.add(t, gated_snare(), 0.25 + 0.35 * prog)
            step = BEAT / 2 if prog < 0.5 else BEAT / 4 if prog < 0.75 else BEAT / 8
            t += step

    # the lead melody from its start to the end hit
    if S["lead"] is not None:
        b0 = int(S["lead"] // BAR)
        for b in range(b0, int(np.ceil(end / BAR))):
            var = "A" if ((b - b0) // 4) % 2 == 0 else "B"
            for (bt, ln, m) in MOTIFS[var][b % 4]:
                ts = b * BAR + bt * BEAT
                if ts < S["lead"] - 1e-6 or ts >= end - 0.05:
                    continue
                lead.add(ts, lead_note(m, min(ln * BEAT, end - ts) * 0.95), 0.38)
        lL, lR = pingpong(lead.L, delay=0.375, fb=0.3, mix=0.25)
        lead.L, lead.R = lL, lR

    # fx: risers, the impacts, crashes
    a, b = S["intro_riser"]
    if b > a:
        fx.add(a, riser(b - a), 0.9)
    if S["build"] is not None:
        fx.add(S["build"], riser(end - S["build"]), 0.6)
        rc = crash(1.5)[::-1]
        fx.add(end - 1.5, rc, 0.25)
    if drop is not None:
        fx.add(drop, impact(), 0.5)
    fx.add(end, impact(3.0), 0.55)
    for c in S["crashes"]:
        fx.add(c, crash(), 0.22, pan=-0.2)

    # sidechain: pad, bass and arpeggio duck under each kick
    duck = np.ones(int(dur * SR))
    tt = tvec(len(duck))
    for k in kicks:
        i = int(k * SR)
        seg = tt[i:i + int(0.4 * SR)] - k
        duck[i:i + len(seg)] = np.minimum(duck[i:i + len(seg)], 1 - 0.3 * np.exp(-seg / 0.12))
    for tr in (pad, bass, arp):
        tr.L *= duck; tr.R *= duck

    mix = (pad.stereo() * 0.9 + bass.stereo() * 1.0 + arp.stereo() * 1.0 + drums.stereo() * 1.0
           + lead.stereo() * 0.9 + fx.stereo() * 0.8)
    mix[0] = hp(mix[0], 35); mix[1] = hp(mix[1], 35)
    # a gentle low shelf cut (-3 dB under ~120 Hz) so it doesn't boom on small speakers
    lowL, lowR = lp(mix[0], 120), lp(mix[1], 120)
    mix[0] -= 0.3 * lowL; mix[1] -= 0.3 * lowR
    wet = np.stack([reverb(mix[0], 0.26), reverb(mix[1][::-1], 0.26)[::-1]])
    out = wet
    # level: about -14 dBFS RMS, soft clip, peaks at -1 dBFS; a short fade in and out
    rms = np.sqrt(np.mean(out ** 2))
    out = out * (10 ** (-14 / 20) / max(rms, 1e-9))
    out = np.tanh(out * 1.2) / np.tanh(1.2)
    out *= 10 ** (-1 / 20) / max(np.abs(out).max(), 1e-9)
    nfi, nfo = int(0.05 * SR), int(0.6 * SR)
    out[:, :nfi] *= np.linspace(0, 1, nfi)
    out[:, -nfo:] *= np.linspace(1, 0, nfo) ** 2
    return out


# ----------------------------------------------------------------------------- recorded guitar samples
class Sampler:
    """A small SFZ player: key and velocity zones, random round-robin, pitch by resampling (with a
    time-varying pitch for bends and vibrato), a release fade. Reads <global>/<group>/<region> opcodes
    (sample, lokey/hikey/key, pitch_keycenter, lovel/hivel, lorand/hirand); FLAC through ffmpeg."""

    def __init__(self, sfz: Path):
        import re
        self.root = sfz.parent
        txt = re.sub(r"//[^\n]*", "", sfz.read_text(errors="ignore"))
        glob_, group, regions, where = {}, {}, [], None
        for tok in re.split(r"(<\w+>)", txt):
            tok = tok.strip()
            if tok in ("<global>", "<group>", "<region>", "<control>"):
                where = tok
                if tok == "<group>":
                    group = {}
                if tok == "<region>":
                    regions.append({**glob_, **group})
                continue
            if not tok:
                continue
            kv = dict(re.findall(r"(\w+)=(.+?)(?=\s+\w+=|$)", " ".join(tok.split())))
            {"<global>": glob_, "<group>": group, "<control>": {}}.get(where, regions[-1] if regions else {}).update(kv)
        self.regions = []
        for r in regions:
            if "sample" not in r:
                continue
            lo = int(r.get("lokey", r.get("key", 0))); hi = int(r.get("hikey", r.get("key", 127)))
            self.regions.append(dict(path=self.root / r["sample"].replace("\\", "/"), lo=lo, hi=hi,
                                     center=int(r.get("pitch_keycenter", r.get("key", (lo + hi) // 2))),
                                     lovel=int(r.get("lovel", 0)), hivel=int(r.get("hivel", 127)),
                                     lorand=float(r.get("lorand", 0)), hirand=float(r.get("hirand", 1))))
        self.cache: dict = {}

    def _load(self, p: Path) -> np.ndarray:
        if p not in self.cache:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                                 capture_output=True, check=True).stdout
            self.cache[p] = np.frombuffer(raw, np.float32).reshape(-1, 2).T.astype(np.float64)
        return self.cache[p]

    def note(self, m, dur, vel=110, bend=None, vib=0.0, release=0.25):
        """(L, R) for MIDI note m held for dur s. bend: semitones at the attack, ramping to 0 over 0.14 s;
        vib: vibrato depth in semitones, fading in after 0.25 s."""
        cand = [r for r in self.regions if r["lo"] <= m <= r["hi"] and r["lovel"] <= vel <= r["hivel"]]
        if not cand:
            cand = sorted(self.regions, key=lambda r: abs(r["center"] - m))[:4]
        x = RNG.random()
        pick = [r for r in cand if r["lorand"] <= x < r["hirand"]] or cand
        r = pick[int(RNG.integers(len(pick)))]
        smp = self._load(r["path"])
        n = int((dur + release) * SR); t = tvec(n)
        semis = np.full(n, float(m - r["center"]))
        if bend:
            semis += bend * np.clip(1 - t / 0.14, 0, 1)
        if vib:
            semis += vib * np.sin(2 * np.pi * 5.6 * t) * np.clip((t - 0.25) / 0.3, 0, 1)
        pos = np.concatenate([[0.0], np.cumsum(2 ** (semis / 12))[:-1]])
        pos = pos[pos < smp.shape[1] - 1]
        out = np.stack([np.interp(pos, np.arange(smp.shape[1]), smp[c]) for c in (0, 1)])
        env = np.ones(out.shape[1])
        k0 = int(dur * SR)
        if k0 < len(env):
            env[k0:] = np.linspace(1, 0, len(env) - k0) ** 2
        return out[0] * env, out[1] * env


# sample level per part, matched by RMS to the synthesized parts so the mix balance holds
SAMPLE_GAIN = {"chord": 1.7, "lead": 2.4, "clean": 0.55}
DIST: Sampler | None = None      # FreePats FSBS Electric Guitar Distorted #2 (CC0)
CLEAN: Sampler | None = None     # FreePats FSBS Electric Guitar Clean #1, small (CC0)


def load_samplers(folder: Path):
    """Find the two FreePats banks under folder (the .sfz files)."""
    global DIST, CLEAN
    for sfz in folder.rglob("*.sfz"):
        name = sfz.name.lower()
        if "dist" in name and DIST is None:
            DIST = Sampler(sfz)
        elif "clean" in name and CLEAN is None:
            CLEAN = Sampler(sfz)
    return DIST is not None and CLEAN is not None


# ----------------------------------------------------------------------------- 80s power ballad
def ks(f, dur, half=1.2, bright=0.6):
    """Karplus-Strong plucked string: a filtered noise burst in a lossy delay loop.
    half: seconds for the string to fall to half amplitude; bright: 0..1 pick brightness."""
    n = int(dur * SR)
    N = max(2, int(round(SR / f)))
    g = 0.5 ** (1.0 / (f * half))
    x = np.zeros(n)
    burst = lp(RNG.uniform(-1, 1, N + 64), 1500 + 9000 * bright)[64:]
    x[:N] = burst
    a = np.zeros(N + 2); a[0] = 1.0; a[N] = -0.5 * g; a[N + 1] = -0.5 * g
    return lfilter([1.0], a, x)


def amp(x, gain=10.0, presence=4800):
    """A crunchy amp into a 4x12 cabinet: high-pass, tube-like soft clip, a mid bump, speaker roll-off."""
    y = hp(x, 90)
    y = np.tanh(gain * y) * 0.7 + 0.3 * np.tanh(gain * 0.3 * y)
    y = y + 0.3 * bp(y, 900, 2200)                     # the "honk" of a guitar cab
    return lp(lp(y, presence, 4), 9000)


def power_chord(root, dur, palm=False, take=0):
    """Root, fifth and octave, strummed down (a few ms apart). Recorded samples (DIST) when loaded,
    else Karplus-Strong strings through the amp model."""
    out = np.zeros(int(dur * SR))
    if DIST is not None:
        for k, iv in enumerate((0, 7, 12)):
            L, R = DIST.note(root + iv, dur, vel=int(RNG.integers(60, 85)) if palm else int(RNG.integers(100, 127)),
                             release=0.04 if palm else 0.2)
            x = 0.5 * (L + R)
            off = int(((0.007 + 0.003 * take) * k + RNG.uniform(0, 0.004)) * SR)
            m = min(len(out) - off, len(x))
            out[off:off + m] += x[:m]
        if palm:                                  # palm mute: dark, quickly damped
            out = lp(out, 2200) * np.exp(-tvec(len(out)) / 0.07)
        return out * SAMPLE_GAIN["chord"]
    for k, iv in enumerate((0, 7, 12)):
        f = hz(root + iv) * (1 + 0.0015 * (take - 0.5))
        s = ks(f, dur, half=0.12 if palm else 1.6, bright=0.5 if palm else 0.75)
        off = int((0.006 + 0.002 * take) * k * SR)
        out[off:] += s[:len(out) - off]
    y = amp(out * 2.2, gain=12 if not palm else 9)
    t = tvec(len(y))
    env = np.clip(1 - (t - (dur - 0.05)) / 0.05, 0, 1)
    return y * env * (0.7 if palm else 1.0)


def clean_note(m, dur):
    """A clean, chorused guitar note for the arpeggios (recorded samples when loaded)."""
    if CLEAN is not None:
        L, R = CLEAN.note(m, dur, vel=int(RNG.integers(80, 110)), release=0.3)
        x = 0.5 * (L + R)
        return x * SAMPLE_GAIN["clean"]
    a = ks(hz(m), dur, half=0.9, bright=0.45)
    b = ks(hz(m) * 1.004, dur, half=0.9, bright=0.45)
    return lp(a + 0.6 * b, 5500) * 0.6


def guitar_lead(m, dur, bend=False):
    """A singing lead: a pick attack (Karplus-Strong) blended into a sustained, vibrato'd tone, bent up
    a whole step into long notes, through a hot amp. Recorded samples (DIST) when loaded."""
    if DIST is not None:
        L, R = DIST.note(m, dur, vel=120, bend=-2.0 if bend else None, vib=0.2, release=0.15)
        return 0.5 * (L + R) * SAMPLE_GAIN["lead"]
    n = int(dur * SR); t = tvec(n)
    pitch = np.full(n, float(m))
    if bend:
        pitch -= 2.0 * np.clip(1 - t / 0.14, 0, 1)
    vib = 0.18 * np.sin(2 * np.pi * 5.8 * t) * np.clip((t - 0.25) / 0.3, 0, 1)
    f = hz(pitch + vib)
    sustain = saw(f, n) * 0.5 + saw(f * 1.002, n, 0.4) * 0.5
    pick = ks(hz(m), dur, half=0.6, bright=0.8)
    x = 0.6 * pick + 0.35 * sustain * np.clip(t / 0.06, 0, 1)
    y = amp(x * 1.6, gain=16, presence=5200)
    return y * env_adsr(n, 0.004, 0.4, 0.85, 0.08)


def compose_ballad(cut: str) -> np.ndarray:
    S = SECTIONS[cut]
    dur, drop, end = S["dur"], S["drop"], S["end"]
    pad, bass, rhy, clean, drums, lead, fx = (Track(dur) for _ in range(7))
    in_break = lambda t: any(a <= t < b for a, b in S["breaks"])   # noqa: E731
    lead_t = S["lead"] if S["lead"] is not None else end
    loud = lambda t: drop is not None and drop <= t < end and not in_break(t)   # noqa: E731

    # a soft pad underneath, and the final chord ringing after the end hit
    for b in range(int(np.ceil(end / BAR))):
        _, notes = CHORDS[b % 4]
        L, R = pad_chord(notes, BAR + 0.6, 1400)
        pad.add(b * BAR, (L, R), 0.35)
    L, R = pad_chord([57, 60, 64, 69], dur - end, 2000)
    tail = np.linspace(1, 0, len(L)) ** 1.5
    pad.add(end, (L * tail, R * tail), 0.45)

    # clean arpeggiated guitar: the intro and the breaks (8ths, chord tones)
    pattern = [0, 1, 2, 4, 3, 2, 1, 2]
    t = 0.0
    while t < end - 1e-6:
        if (drop is None or t < drop) or in_break(t):
            _, notes = CHORDS[int(t // BAR) % 4]
            tones = [notes[0] - 12] + notes + [notes[0] + 12, notes[1] + 12]
            k = int(round(t / (BEAT / 2)))
            g = 0.6 if (drop is None or t < drop) else 0.4        # louder on its own in the intro
            clean.add(t, clean_note(tones[pattern[k % 8]], 1.2), g, pan=0.25 if k % 2 else -0.25)
        t += BEAT / 2

    # distorted rhythm guitars, double-tracked hard left and right
    for b in range(int(np.ceil(end / BAR))):
        t0 = b * BAR
        if not loud(t0) and not (drop is not None and drop <= t0 < end and in_break(t0 + BAR - 0.01)):
            if not loud(t0):
                continue
        root, _ = CHORDS[b % 4]
        root = root + 12 if root < 40 else root
        if t0 < lead_t:
            # verses: one big chord per bar, let ring
            for side, take in ((-0.85, 0), (0.85, 1)):
                rhy.add(t0, power_chord(root, BAR, take=take), 0.42, pan=side)
        else:
            # the solo: an accented chord, then palm-muted 8ths
            for side, take in ((-0.85, 0), (0.85, 1)):
                rhy.add(t0, power_chord(root, BEAT, take=take), 0.42, pan=side)
                for e in range(2, 8):
                    rhy.add(t0 + e * BEAT / 2, power_chord(root, BEAT / 2, palm=True, take=take), 0.34, pan=side)
    # the end hit: one last ringing power chord on A
    if end < dur:
        for side, take in ((-0.85, 0), (0.85, 1)):
            rhy.add(end, power_chord(45, dur - end, take=take), 0.5, pan=side)

    # bass: half notes in the verses, 8ths under the solo
    for b in range(int(np.ceil(end / BAR))):
        t0 = b * BAR
        if not loud(t0):
            continue
        root, _ = CHORDS[b % 4]
        if t0 < lead_t:
            for h in range(2):
                bass.add(t0 + h * BAR / 2, bass_note(root, BAR / 2 - 0.02), 0.32)
        else:
            for e in range(8):
                bass.add(t0 + e * BEAT / 2, bass_note(root, BEAT / 2 - 0.02), 0.26)

    # drums: half-time ballad groove, a big gated snare on 3, crashes on the solo's bars
    kicks = []
    t = drop if drop is not None else end
    while t < end - 1e-6:
        bb = int(round((t % BAR) / BEAT))
        build = S["build"] is not None and t >= S["build"]
        if bb == 0:
            drums.add(t, kick(), 0.55); kicks.append(t)
        if bb == 1 and not in_break(t):
            drums.add(t + BEAT / 2, kick(), 0.4); kicks.append(t + BEAT / 2)
        if bb == 2 and not in_break(t) and not build:
            drums.add(t, gated_snare(), 0.6)
        if not in_break(t):
            for h in range(2):
                drums.add(t + h * BEAT / 2, hat(False), 0.08 if h else 0.1, pan=0.25)
        if bb == 0 and t >= lead_t and not build:
            drums.add(t, crash(1.8), 0.16, pan=-0.3)
        t += BEAT
    for a, b in S["breaks"]:
        for i, m in enumerate([50, 47, 45, 43]):
            drums.add(b - BEAT + i * BEAT / 4, tom(m), 0.55, pan=0.3 - 0.2 * i)
    if S["build"] is not None:
        t = S["build"]
        while t < end - 1e-3:
            prog = (t - S["build"]) / max(end - S["build"], 1e-3)
            drums.add(t, gated_snare(), 0.3 + 0.35 * prog)
            t += BEAT / 2 if prog < 0.5 else BEAT / 4 if prog < 0.75 else BEAT / 8

    # the guitar solo: the hook (MOTIFS), long notes bent up into pitch
    if S["lead"] is not None:
        b0 = int(S["lead"] // BAR)
        for b in range(b0, int(np.ceil(end / BAR))):
            var = "A" if ((b - b0) // 4) % 2 == 0 else "B"
            for (bt, ln, m) in MOTIFS[var][b % 4]:
                ts = b * BAR + bt * BEAT
                if ts < S["lead"] - 1e-6 or ts >= end - 0.05:
                    continue
                d = min(ln * BEAT, end - ts) * 0.97
                lead.add(ts, guitar_lead(m, d, bend=ln >= 1.5), 0.32)
        lL, lR = pingpong(lead.L, delay=0.375, fb=0.3, mix=0.22)
        lead.L, lead.R = lL, lR

    # fx: risers, impacts
    a, b = S["intro_riser"]
    if b > a:
        fx.add(a, riser(b - a), 0.6)
    if S["build"] is not None:
        fx.add(S["build"], riser(end - S["build"]), 0.45)
        fx.add(end - 1.5, crash(1.5)[::-1], 0.25)
    if drop is not None:
        fx.add(drop, impact(), 0.45)
        fx.add(drop, crash(2.5), 0.3)
    fx.add(end, impact(3.0), 0.5)
    fx.add(end, crash(3.0), 0.3)

    mix = (pad.stereo() * 0.8 + bass.stereo() + rhy.stereo() * 0.9 + clean.stereo() + drums.stereo()
           + lead.stereo() * 1.0 + fx.stereo() * 0.8)
    return master(mix, wet=0.30)


def master(mix: np.ndarray, wet: float = 0.26) -> np.ndarray:
    """High-pass, a gentle low cut, stereo reverb, about -14 dBFS RMS, soft clip, -1 dBFS peaks, fades."""
    mix[0] = hp(mix[0], 35); mix[1] = hp(mix[1], 35)
    lowL, lowR = lp(mix[0], 120), lp(mix[1], 120)
    mix[0] -= 0.3 * lowL; mix[1] -= 0.3 * lowR
    out = np.stack([reverb(mix[0], wet), reverb(mix[1][::-1], wet)[::-1]])
    rms = np.sqrt(np.mean(out ** 2))
    out = out * (10 ** (-14 / 20) / max(rms, 1e-9))
    out = np.tanh(out * 1.2) / np.tanh(1.2)
    out *= 10 ** (-1 / 20) / max(np.abs(out).max(), 1e-9)
    nfi, nfo = int(0.05 * SR), int(0.6 * SR)
    out[:, :nfi] *= np.linspace(0, 1, nfi)
    out[:, -nfo:] *= np.linspace(1, 0, nfo) ** 2
    return out


STYLES = {"ballad": compose_ballad, "synthwave": compose}


def write(out: np.ndarray, path: Path):
    pcm = (np.clip(out.T, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-c:a", "libmp3lame", "-b:a", "256k",
                    str(path.with_suffix(".mp3"))], check=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--cut", default="all", choices=["all", *SECTIONS])
    ap.add_argument("--style", default="ballad", choices=list(STYLES), help="ballad (80s power ballad) or synthwave")
    ap.add_argument("--samples", help="folder with the FreePats CC0 guitar banks (the ballad's real guitars)")
    a = ap.parse_args(argv)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if a.samples:
        if not load_samplers(Path(a.samples)):
            raise SystemExit("guitar samples not found under --samples. Download (CC0, FreePats):\n"
                             "  https://github.com/freepats/electric-guitar-FSBS-dist2/releases/download/2022-09-11/"
                             "EGuitarFSBS-dist2-SFZ+FLAC-20220911.7z\n"
                             "  https://github.com/freepats/electric-guitar-FSBS-clean/releases/download/2026-08-07/"
                             "EGuitarFSBS-clean-bridge-small-SFZ+FLAC-20260807.7z\nand extract them into that folder.")
        print(f"samples: distorted {len(DIST.regions)} regions, clean {len(CLEAN.regions)} regions")
    for cut in (SECTIONS if a.cut == "all" else [a.cut]):
        audio = STYLES[a.style](cut)
        p = out / f"music_{cut}.wav"
        write(audio, p)
        rms = 20 * np.log10(np.sqrt(np.mean(audio ** 2)))
        print(p, f"{audio.shape[1] / SR:.2f} s, peak {20 * np.log10(np.abs(audio).max()):.1f} dBFS, RMS {rms:.1f} dBFS")


if __name__ == "__main__":
    main()
