"""KiTherm promo trailer: silent, cut to a 120 BPM grid, in 16:9, 1:1 and 9:16.

    python tools/promo/make_promo.py <out dir> --shots <dir> --ui <take dir> --images docs/images
        [--formats 16x9,1x1,9x16] [--cut trailer|social|bumper] [--preview] [--turntable clip.mp4]

Sources (see find_sources):
- the Blender shots, <shots>/<name>.mp4 from render_all.py (or <name>/orbit.mp4 from
  blender_render.py);
- record_promo.js's clean full-screen UI take (marks.json);
- the README figures in docs/images (IMAGES), as cover stills or floating panels;
- optionally a KiCad turntable clip.
Each output frame: the shot (cover-cropped to the format, or as a floating
app window for UI shots), a zoom punch on each cut, kinetic type in the brand
(brand.py), a vignette and a little grain; frames are piped to x264. Writes
kitherm_<cut>_<format>.mp4 plus cues.csv / cues.json (bar, beat, time, event)
and click_120bpm.wav for lining a music track up. The video stays silent.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import struct
import subprocess
import sys
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brand as B  # noqa: E402

FPS = 30
BEAT = 0.5                      # 120 BPM
BAR = 4 * BEAT
FORMATS = {"16x9": (1920, 1080), "1x1": (1080, 1080), "9x16": (1080, 1920)}


# ----------------------------------------------------------------------------- easing
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease_out(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def ease_back(x, k=2.2):
    x = clamp(x)
    return 1 + (k + 1) * (x - 1) ** 3 + k * (x - 1) ** 2


# ----------------------------------------------------------------------------- sources
class Stream:
    """Frames of one source clip, decoded lazily through an ffmpeg pipe at a fixed size."""

    def __init__(self, src: str, t_in: float, dur_out: float, speed: float, size: tuple[int, int],
                 focus=(0.5, 0.5), interp=False, reverse=False, crop=None):
        self.w, self.h = size
        self.n = int(round(dur_out * FPS)) + 2
        vf = []
        if crop:                                 # a part of the source frame (fractions x0, y0, x1, y1)
            x0, y0, x1, y1 = crop
            vf.append(f"crop=trunc(iw*{x1 - x0:.4f}/2)*2:trunc(ih*{y1 - y0:.4f}/2)*2:iw*{x0:.4f}:ih*{y0:.4f}")
        if interp:
            vf.append("minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
        vf.append(f"setpts=(PTS-STARTPTS)/{speed:.5f},fps={FPS}")
        # cover-fit: scale so both sides cover, crop around the focus point
        sw, sh = probe_size(src)
        if crop:
            sw, sh = int(sw * (crop[2] - crop[0])) // 2 * 2, int(sh * (crop[3] - crop[1])) // 2 * 2
        s = max(self.w / sw, self.h / sh)
        W, H = math.ceil(sw * s / 2) * 2, math.ceil(sh * s / 2) * 2
        x = int(clamp(focus[0] * W - self.w / 2, 0, W - self.w))
        y = int(clamp(focus[1] * H - self.h / 2, 0, H - self.h))
        vf.append(f"scale={W}:{H}:flags=lanczos,crop={self.w}:{self.h}:{x}:{y}")
        if reverse:
            vf.append("reverse")
        cmd = ["ffmpeg", "-loglevel", "error", "-ss", f"{t_in:.3f}", "-t", f"{dur_out * speed + 0.5:.3f}",
               "-i", src, "-vf", ",".join(vf), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        self.last = np.zeros((self.h, self.w, 3), np.uint8)
        self.i = -1

    def frame(self, k: int) -> np.ndarray:
        """Frame k (0-based, in output frames); holds the last frame past the end."""
        while self.i < k:
            buf = self.p.stdout.read(self.w * self.h * 3)
            if len(buf) < self.w * self.h * 3:
                break
            self.last = np.frombuffer(buf, np.uint8).reshape(self.h, self.w, 3)
            self.i += 1
        return self.last

    def close(self):
        try:
            self.p.stdout.close(); self.p.kill()
        except Exception:
            pass


class ImageStream:
    """A still (a region of an image) as a stream: cover-fit to the output size around a focus
    point, or, for panels, the region itself."""

    def __init__(self, path: str, box, size, focus=(0.5, 0.5)):
        im = Image.open(path).convert("RGB")
        if box:
            im = im.crop(tuple(int(v) for v in box))
        self.region = im
        w, h = size
        s = max(w / im.width, h / im.height)
        W, H = math.ceil(im.width * s), math.ceil(im.height * s)
        big = im.resize((W, H), Image.LANCZOS)
        x = int(clamp(focus[0] * W - w / 2, 0, W - w))
        y = int(clamp(focus[1] * H - h / 2, 0, H - h))
        self.img = np.asarray(big.crop((x, y, x + w, y + h)))

    def frame(self, k: int) -> np.ndarray:
        return self.img

    def close(self):
        pass


_SIZES: dict[str, tuple[int, int]] = {}


def probe_size(src: str) -> tuple[int, int]:
    if src not in _SIZES:
        o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", src], capture_output=True, text=True, check=True).stdout
        w, h = (int(x) for x in o.strip().split(",")[:2])
        _SIZES[src] = (w, h)
    return _SIZES[src]


def probe_fps(src: str) -> float:
    o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                        "-of", "csv=p=0", src], capture_output=True, text=True, check=True).stdout.strip()
    a, b = o.split("/")
    return float(a) / float(b)


def probe_dur(src: str) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
                                capture_output=True, text=True, check=True).stdout)


# ----------------------------------------------------------------------------- timeline
@dataclass
class Text:
    t0: float
    t1: float
    text: str
    size: int = 96                      # px at a 1080-px short side
    font: str = B.F_BLACK
    color: tuple | str = B.WHITE        # or "heat" for the gradient
    pos: str = "center"                 # center | upper | lower | side | below_card
    dy: float = 0.0                     # extra offset, in line heights
    anim: str = "pop"                   # pop | slide | fade
    counter: tuple | None = None        # (from, to, fmt, t_end): a number that counts
    ref: str | None = None              # place as if the text were this (a line that grows word by word)


@dataclass
class Shot:
    t0: float
    t1: float
    src: str | None = None              # a source key (SOURCES) or None for the brand background
    t_in: float = 0.0
    speed: float = 1.0
    mode: str = "cover"                 # cover | card | panel
    focus: tuple = (0.5, 0.5)
    focus_v: tuple | None = None        # crop centre in 9:16
    wipe_to: str | None = None          # a second source wiped in at wipe_t
    wipe_t: float = 0.0
    dim: float = 0.0                    # darken the shot (text over it)
    punch: bool = True
    card_side: str = "right"
    reverse: bool = False
    part: tuple = (0.0, 1.0)            # UI takes: the fraction of the recorded scene to show
    # mode "panel": a README figure fitted whole into a floating panel (the type beside or under it)
    steps: tuple = ()                   # panels: ((t, key), ...) wiped in one after another
    wipe_in: bool = False               # wipe over the previous shot's last frame (0.35 s) instead of a cut


@dataclass
class Cut:
    name: str
    dur: float
    shots: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    flashes: list = field(default_factory=list)      # times of white flashes
    logo: list = field(default_factory=list)         # (t0, t1, pos, size) wordmark appearances
    cues: list = field(default_factory=list)         # (t, event)


def trailer() -> Cut:
    """38 s (19 bars at 120 BPM): the import line short, the features three seconds each."""
    c = Cut("trailer", 38.0)
    S, T = c.shots, c.texts
    TAG = "Open-source FEM thermal simulation for PCBs"
    # 0-4: introducing KiTherm, the real board heating up
    S.append(Shot(0.0, 4.0, "hook", speed=1.0, punch=False, dim=0.15))
    T += [Text(0.5, 3.85, "Introducing KiTherm", 110, pos="center", dy=-0.6),
          Text(1.5, 3.85, "Open-source thermal simulation for PCBs", 48, font=B.F_SEMI, color=B.AMBER, pos="center", dy=0.65, anim="slide")]
    # 4-5: one line
    S.append(Shot(4.0, 5.0, None))
    T += [Text(4.0, 4.95, "Import your KiCad PCB.", 110, pos="center")]
    # 5-7.5: the drop - flash, the real board wiped to its temperature, the wordmark
    S.append(Shot(5.0, 7.5, "reveal", speed=1.0, dim=0.5))
    c.flashes.append(5.0)
    c.logo.append((5.0, 7.45, "center", 170))
    T.append(Text(6.0, 7.45, TAG, 52, font=B.F_SEMI, color=B.WHITE, pos="center", dy=1.55, anim="slide"))
    # 7.5-19.5: the features, three seconds each
    S.append(Shot(7.5, 10.5, "buck_kicad", mode="panel", steps=((8.5, "buck_temp"), (9.5, "buck_overlay"))))
    T += [Text(7.5, 10.45, "FEM PCB thermal\nsimulation", 96, pos="side"),
          Text(8.0, 10.45, "Copper, vias and parts, straight from KiCad", 40, font=B.F_SEMI, color=B.AMBER, pos="side", dy=1.85, anim="slide")]
    S.append(Shot(10.5, 12.0, "stack", mode="card", card_side="right"))
    S.append(Shot(12.0, 13.5, "app_mesh_air", focus=(0.5, 0.5), dim=0.15))
    T += [Text(10.5, 13.45, "Every layer\nand via", 104, pos="side"),
          Text(11.0, 13.45, "Meshed with Gmsh, with the air around the board", 40, font=B.F_SEMI, color=B.AMBER, pos="side", dy=1.85, anim="slide")]
    S.append(Shot(13.5, 16.5, "results", mode="card", card_side="left"))
    T += [Text(13.5, 16.45, "Results\nin 3D", 104, pos="side"),
          Text(14.0, 16.45, "Part temperatures, heat flow, energy balance", 40, font=B.F_SEMI, color=B.AMBER, pos="side", dy=1.85, anim="slide")]
    S.append(Shot(16.5, 18.0, "wake_T", focus=(0.5, 0.5)))
    S.append(Shot(18.0, 19.5, "wake_speed", focus=(0.5, 0.5)))
    T += [Text(16.5, 19.45, "Airflow simulation", 110, pos="lower"),
          Text(17.0, 19.45, "The air around the board, solved", 44, font=B.F_SEMI, color=B.AMBER, pos="lower", dy=0.95, anim="slide")]
    # 19.5-24.5: still air, then the fan wiped in - each Blender clip whole
    S.append(Shot(19.5, 22.0, "cmp_still", dim=0.3, punch=False))
    S.append(Shot(22.0, 24.5, "cmp_fan", dim=0.3, punch=False, wipe_in=True))
    T += [Text(19.5, 21.95, "Still air", 120, color="heat", pos="upper"),
          Text(19.75, 21.95, "Q2 at 106 °C", 48, font=B.F_BOLD, color=B.AMBER, pos="upper", dy=1.15, anim="slide"),
          Text(22.0, 24.45, "With fan", 120, pos="upper"),
          Text(22.25, 24.45, "2 m/s · Q2 at 71 °C", 48, font=B.F_BOLD, color=(125, 211, 252), pos="upper", dy=1.15, anim="slide")]
    S.append(Shot(24.5, 26.5, "step_ic", mode="panel"))
    S.append(Shot(26.5, 28.5, "coupling", mode="panel"))
    T += [Text(24.5, 26.45, "Real 3D part models", 84, pos="upper", dy=-0.2),
          Text(26.5, 28.45, "Heat coupling between parts", 84, pos="upper", dy=-0.2)]
    S.append(Shot(28.5, 31.5, "measured", mode="panel"))
    T += [Text(28.5, 31.45, "Checked against\nmeasurements", 92, pos="side"),
          Text(29.0, 31.45, "22 still-air boards · mean error 11.4 %", 40, font=B.F_SEMI, color=B.AMBER, pos="side", dy=1.85, anim="slide")]
    # 31.5-38: the hero orbit (6.5 s, its own speed): the offer, then the end card
    S.append(Shot(31.5, 38.0, "hero", speed=1.0, dim=0.42))
    T += [Text(31.5, 35.45, "Free and open source", 104, color="heat", pos="center", dy=-1.15),
          Text(32.0, 35.45, "Set up in your browser", 80, pos="center", dy=0.2),
          Text(32.5, 35.45, "Runs on your own computer", 80, pos="center", dy=1.3)]
    c.flashes.append(35.5)
    c.logo.append((35.5, 38.0, "center", 150))
    T += [Text(35.75, 38.0, TAG, 50, font=B.F_SEMI, color=B.WHITE, pos="center", dy=1.45, anim="slide"),
          Text(36.0, 38.0, "github.com/samerps/KiTherm", 54, font=B.F_BOLD, color=B.AMBER, pos="center", dy=2.3, anim="slide")]
    c.cues = [(0.0, "start: introducing KiTherm, heat spreading over the real board"), (1.5, "tagline"),
              (4.0, "import your KiCad PCB"), (5.0, "DROP: white flash, KiTherm reveal"),
              (7.5, "feature: FEM PCB thermal simulation"), (8.5, "wipe: its temperature"), (9.5, "wipe: both laid over each other"),
              (10.5, "feature: every layer and via"), (12.0, "the mesh, with the air"), (13.5, "feature: results in 3D"),
              (16.5, "feature: airflow simulation (the wake)"), (18.0, "air speed"), (19.5, "still air"),
              (22.0, "wipe hit: with fan"), (24.5, "feature: real 3D part models"), (26.5, "heat coupling between parts"),
              (28.5, "proof: measurements"), (31.5, "offer: free and open source"), (32.0, "set up in your browser"),
              (32.5, "runs on your own computer"), (35.5, "END HIT: flash, end card"), (38.0, "end")]
    return c


def social() -> Cut:
    """15 s: hook, reveal, four features, offer."""
    c = Cut("social", 15.0)
    S, T = c.shots, c.texts
    S.append(Shot(0.0, 2.0, "hook", t_in=1.6, punch=False, dim=0.15))
    T += [Text(0.0, 1.95, "Introducing KiTherm", 110, pos="center", dy=-0.6),
          Text(0.5, 1.95, "Open-source thermal simulation for PCBs", 48, font=B.F_SEMI, color=B.AMBER, pos="center", dy=0.65, anim="slide")]
    S.append(Shot(2.0, 4.0, "reveal", dim=0.5)); c.flashes.append(2.0); c.logo.append((2.0, 3.95, "center", 160))
    T.append(Text(2.75, 3.95, "Open-source FEM thermal simulation for PCBs", 50, font=B.F_SEMI, color=B.WHITE, pos="center", dy=1.55, anim="slide"))
    S.append(Shot(4.0, 6.0, "buck_kicad", mode="panel", steps=((4.5, "buck_temp"), (5.0, "buck_overlay"))))
    T.append(Text(4.0, 5.95, "FEM PCB thermal\nsimulation", 96, pos="side"))
    S.append(Shot(6.0, 8.0, "stack", mode="card")); T.append(Text(6.0, 7.95, "Every layer\nand via", 104, pos="side"))
    S.append(Shot(8.0, 9.0, "wake_T")); S.append(Shot(9.0, 10.0, "wake_speed"))
    T.append(Text(8.0, 9.95, "Airflow simulation", 110, pos="lower"))
    S.append(Shot(10.0, 12.0, "cmp_still", wipe_to="cmp_fan", wipe_t=11.0, dim=0.3))
    T += [Text(10.0, 10.95, "Still air", 120, color="heat", pos="upper"), Text(11.0, 11.95, "With fan", 120, pos="upper"),
          Text(10.25, 10.95, "Q2 at 106 °C", 48, font=B.F_BOLD, color=B.AMBER, pos="upper", dy=1.15, anim="slide"),
          Text(11.25, 11.95, "2 m/s · Q2 at 71 °C", 48, font=B.F_BOLD, color=(125, 211, 252), pos="upper", dy=1.15, anim="slide")]
    S.append(Shot(12.0, 15.0, "hero", speed=0.85, t_in=1.5, dim=0.42)); c.flashes.append(12.0)
    c.logo.append((12.0, 15.0, "center", 140))
    T += [Text(12.25, 15.0, "Free and open source", 50, font=B.F_BOLD, color=B.WHITE, pos="center", dy=1.45, anim="slide"),
          Text(12.5, 15.0, "github.com/samerps/KiTherm", 54, font=B.F_BOLD, color=B.AMBER, pos="center", dy=2.3, anim="slide")]
    c.cues = [(0.0, "introducing KiTherm"), (0.5, "tagline"), (2.0, "DROP: flash, reveal"), (4.0, "any KiCad board"), (5.0, "wipe to temperature"),
              (6.0, "every layer"), (8.0, "airflow"), (10.0, "still air"), (11.0, "wipe hit: with fan"),
              (12.0, "END HIT: end card"), (15.0, "end")]
    return c


def bumper() -> Cut:
    """6 s: heat-up, wordmark, URL."""
    c = Cut("bumper", 6.0)
    c.shots.append(Shot(0.0, 2.0, "reveal", punch=False))
    c.shots.append(Shot(2.0, 6.0, "hero", speed=0.85, t_in=2.0, dim=0.4))
    c.flashes.append(2.0)
    c.logo.append((2.0, 6.0, "center", 150))
    c.texts += [Text(2.5, 6.0, "Open-source FEM thermal simulation for PCBs", 50, font=B.F_SEMI, color=B.WHITE, pos="center", dy=1.45, anim="slide"),
                Text(3.0, 6.0, "github.com/samerps/KiTherm", 54, font=B.F_BOLD, color=B.AMBER, pos="center", dy=2.3, anim="slide")]
    c.cues = [(0.0, "heat-up"), (2.0, "HIT: flash, wordmark"), (6.0, "end")]
    return c


CUTS = {"trailer": trailer, "social": social, "bumper": bumper}


# ----------------------------------------------------------------------------- drawing
_TXT: dict = {}


def text_image(text: str, font: str, px: int, color, align="left") -> Image.Image:
    key = (text, font, px, str(color), align)
    if key in _TXT:
        return _TXT[key]
    f = ImageFont.truetype(font, px)
    lines = text.split("\n")
    lh = int(px * 1.08)
    widths = [f.getlength(l) for l in lines]
    W = int(max(widths) + px * 0.2) + 2
    H = lh * len(lines) + int(px * 0.3)
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    for k, l in enumerate(lines):
        x = int(px * 0.1) + ((W - int(px * 0.2) - 2 - widths[k]) / 2 if align == "center" else 0)
        d.text((x, k * lh), l, font=f, fill=255)
    if color == "heat":
        im = B.gradient(W, H).convert("RGBA")
    else:
        im = Image.new("RGBA", (W, H), (*color, 255))
    im.putalpha(m)
    # a soft shadow so type reads over bright frames
    # a wide dark halo plus a tight drop shadow, so type reads over the hot renders
    P = int(px * 0.6) + 20
    sh = Image.new("RGBA", (W + 2 * P, H + 2 * P), (0, 0, 0, 0))
    a = Image.new("L", sh.size, 0); a.paste(m, (P, P + int(px * 0.03)))
    wide = a.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(px * 0.28)).point(lambda v: min(255, int(v * 1.1)))
    tight = a.filter(ImageFilter.GaussianBlur(px * 0.08)).point(lambda v: int(v * 0.8))
    sh.putalpha(Image.fromarray(np.maximum(np.asarray(wide), np.asarray(tight))))
    sh.alpha_composite(im, (P, P))
    bb = sh.getbbox()
    out = sh.crop(bb) if bb else sh
    _TXT[key] = out
    return out


def vignette(W, H, k=0.55) -> np.ndarray:
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.hypot((x - W / 2) / (W / 2), (y - H / 2) / (H / 2)) / math.sqrt(2)
    return (1 - k * np.clip(r, 0, 1) ** 2.2)[..., None]


def brand_bg(W, H, t) -> np.ndarray:
    """Navy with slow, dim inferno blobs drifting: the background of the type-only beats."""
    w, h = 96, max(2, int(96 * H / W))
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    v = np.zeros((h, w), np.float32)
    for k, (cx, cy, r, sp) in enumerate([(0.25, 0.7, 0.35, 0.21), (0.75, 0.35, 0.3, -0.17), (0.55, 0.9, 0.4, 0.13)]):
        px = (cx + 0.12 * math.sin(t * sp * 2 + k)) * w
        py = (cy + 0.10 * math.cos(t * sp * 3 + k)) * h
        v += np.exp(-(((x - px) ** 2 + (y - py) ** 2) / (2 * (r * w) ** 2)))
    v = np.clip(v / 1.6, 0, 1) ** 1.8 * 0.27
    stops = np.array([B.NAVY, (40, 11, 84), (101, 21, 110), (159, 42, 99), (212, 72, 66)], np.float32)
    tt = v * (len(stops) - 1)
    i = np.minimum(tt.astype(int), len(stops) - 2)
    f = (tt - i)[..., None]
    img = (stops[i] * (1 - f) + stops[i + 1] * f).astype(np.uint8)
    return np.asarray(Image.fromarray(img).resize((W, H), Image.BICUBIC))


def card_geom(W, H, side):
    """The floating app window: (x, y, inner size) for each format."""
    if W > H:                                   # 16:9: window on one side, type on the other
        s = int(H * 0.74)
        x = W - s - int(W * 0.07) if side == "right" else int(W * 0.07)
        return x, (H - s) // 2 + 18, s
    if W == H:
        s = int(W * 0.48)
        return (W - s) // 2, int(H * 0.05) + 18, s
    s = int(W * 0.72)
    return (W - s) // 2, int(H * 0.13) + 18, s


def draw_card(canvas: Image.Image, frame: np.ndarray, side: str, k: float):
    W, H = canvas.size
    x, y, s = card_geom(W, H, side)
    sc = 1.0 + 0.025 * k                        # a slow drift in
    s2 = int(s * sc)
    x -= (s2 - s) // 2; y -= (s2 - s) // 2
    bar = int(s2 * 0.06)
    # shadow + glow
    sh = Image.new("RGBA", (s2 + 160, s2 + bar + 160), (0, 0, 0, 0))
    m = Image.new("L", sh.size, 0)
    ImageDraw.Draw(m).rounded_rectangle([80, 90, 80 + s2, 90 + s2 + bar], radius=int(s2 * 0.03), fill=255)
    sh.putalpha(m.filter(ImageFilter.GaussianBlur(40)).point(lambda v: int(v * 0.7)))
    canvas.alpha_composite(sh, (x - 80, y - bar - 80))
    glow = Image.new("RGBA", sh.size, (*B.ORANGE, 0))
    glow.putalpha(m.filter(ImageFilter.GaussianBlur(70)).point(lambda v: int(v * 0.18)))
    canvas.alpha_composite(glow, (x - 80, y - bar - 90))
    win = Image.new("RGBA", (s2, s2 + bar), (*B.NAVY2, 255))
    d = ImageDraw.Draw(win)
    d.rectangle([0, 0, s2, bar], fill=(30, 41, 59))
    for j, col in enumerate([(248, 113, 113), (251, 191, 36), (74, 222, 128)]):
        r = bar * 0.17
        cx = bar * 0.55 + j * bar * 0.5
        d.ellipse([cx - r, bar / 2 - r, cx + r, bar / 2 + r], fill=col)
    f = ImageFont.truetype(B.F_SEMI, int(bar * 0.42))
    t = "KiTherm"
    d.text(((s2 - d.textlength(t, font=f)) / 2, bar * 0.26), t, font=f, fill=B.SLATE)
    win.paste(Image.fromarray(frame).resize((s2, s2), Image.LANCZOS), (0, bar))
    mask = Image.new("L", win.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s2 - 1, s2 + bar - 1], radius=int(s2 * 0.03), fill=255)
    canvas.paste(win, (x, y - bar), mask)


def panel_geom(W, H, side, aspect):
    """Where a README figure of this aspect (w/h) sits: (x, y, w, h), fitted into a box that
    leaves room for the type (beside it in 16:9, under it otherwise)."""
    if aspect > 1.45:                            # wide figures: full width, the type above
        if W > H:
            bx, by, bw, bh = W * 0.06, H * 0.30, W * 0.88, H * 0.64
        elif W == H:
            bx, by, bw, bh = W * 0.05, H * 0.36, W * 0.90, H * 0.58
        else:
            bx, by, bw, bh = W * 0.04, H * 0.34, W * 0.92, H * 0.36
    elif W > H:
        bx, by, bw, bh = (W * 0.49 if side == "right" else W * 0.04), H * 0.12, W * 0.47, H * 0.76
    elif W == H:
        bx, by, bw, bh = W * 0.06, H * 0.06, W * 0.88, H * 0.50
    else:
        bx, by, bw, bh = W * 0.05, H * 0.14, W * 0.90, H * 0.40
    w = min(bw, bh * aspect); h = w / aspect
    return int(bx + (bw - w) / 2), int(by + (bh - h) / 2), int(w), int(h)


def draw_panel(canvas: Image.Image, region: Image.Image, side: str, k: float):
    """A README figure on a floating rounded panel with a shadow and a faint warm glow."""
    W, H = canvas.size
    x, y, w, h = panel_geom(W, H, side, region.width / region.height)
    sc = 1.0 + 0.03 * k
    w2, h2 = int(w * sc), int(h * sc)
    x -= (w2 - w) // 2; y -= (h2 - h) // 2
    rad = int(min(w2, h2) * 0.025)
    pad = 120
    m = Image.new("L", (w2 + 2 * pad, h2 + 2 * pad), 0)
    ImageDraw.Draw(m).rounded_rectangle([pad, pad + 12, pad + w2, pad + h2 + 12], radius=rad, fill=255)
    sh = Image.new("RGBA", m.size, (0, 0, 0, 0)); sh.putalpha(m.filter(ImageFilter.GaussianBlur(36)).point(lambda v: int(v * 0.75)))
    canvas.alpha_composite(sh, (x - pad, y - pad))
    gl = Image.new("RGBA", m.size, (*B.ORANGE, 0)); gl.putalpha(m.filter(ImageFilter.GaussianBlur(70)).point(lambda v: int(v * 0.16)))
    canvas.alpha_composite(gl, (x - pad, y - pad - 10))
    mask = Image.new("L", (w2, h2), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w2 - 1, h2 - 1], radius=rad, fill=255)
    canvas.paste(region.resize((w2, h2), Image.LANCZOS), (x, y), mask)


def text_xy(W, H, pos, side, img, dy_px, has_card, bottom=None):
    u = min(W, H) / 1080
    if pos == "side" and W > H:
        x0, y0, s = card_geom(W, H, side)
        # the type sits in the free half, left-aligned, vertically centred
        tx = int(W * 0.07) if side == "right" else x0 + s + int(W * 0.06)
        return tx, int(H * 0.36 - img.height / 2 + dy_px)
    if pos == "side":                            # square / vertical: under the window
        x0, y0, s = card_geom(W, H, side)
        bot = bottom if bottom is not None else y0 + s
        return (W - img.width) // 2, int(bot + (H - bot) * 0.1 + dy_px - img.height / 2 + 60 * u)
    cy = {"center": 0.5, "upper": 0.2, "lower": 0.8}[pos]
    if H > W:                                    # 9:16: keep clear of the platform UI
        cy = {"center": 0.47, "upper": 0.22, "lower": 0.72}[pos]
    return (W - img.width) // 2, int(H * cy - img.height / 2 + dy_px)


def fit_size(text, font, px, maxw):
    f = ImageFont.truetype(font, px)
    w = max(f.getlength(l) for l in text.split("\n")) if text else 0
    return int(px * min(1.0, maxw / w)) if w > maxw else px


# ----------------------------------------------------------------------------- render
SOURCES = {}   # key -> dict(src, t_in, dur, interp)
STEP_STREAMS: dict = {}       # shot index -> [(t, ImageStream)] for panel step wipes


# README figures (docs/images of the KiTherm repo): file and crop box in px (None = whole image)
IMAGES = {
    "buck_kicad": ("buck_dcdc_board_temperature.png", (4, 68, 770, 776)),
    "buck_temp": ("buck_dcdc_board_temperature.png", (796, 68, 1549, 776)),
    "buck_overlay": ("buck_dcdc_board_temperature.png", (1572, 68, 2325, 776)),
    "mesh_air": ("mhz_inverter_mesh_air.png", None),
    "still_temp": ("mhz_inverter_still_air_temperature.png", (0, 0, 1470, 902)),
    "still_speed": ("mhz_inverter_still_air_speed.png", (0, 0, 1470, 911)),
    "fan_temp": ("mhz_inverter_fan_air_temperature.png", (0, 0, 1470, 885)),
    "fan_speed": ("mhz_inverter_fan_air_speed.png", (0, 0, 1470, 902)),
    "step_ic": ("step_model_ic.png", None),
    "u1_section": ("u1_section.png", None),
    "coupling": ("bms_c1_coupling_board.png", None),
    "measured": ("measured_vs_kitherm.png", None),
}


def find_sources(shots: Path, ui: Path, turntable: Path | None, images: Path | None = None):
    """Blender shots as <shots>/<name>.mp4 (render_all.py) or <shots>/<name>/orbit.mp4, the UI
    take (marks.json), the KiCad turntable and the README images."""
    for k in ("hook", "reveal", "plume", "cmp_still", "cmp_fan", "hero"):
        for f in (shots / f"{k}.mp4", shots / k / "orbit.mp4"):
            if f.exists():
                SOURCES[k] = dict(src=str(f), t_in=0.0, interp=probe_fps(str(f)) < 25, fit=None)
                break
    for d in str(ui).split(","):                 # one or more takes (record_promo.js dirs)
        m = json.loads((Path(d) / "marks.json").read_text())
        for sc in m["scenes"]:
            key = "app_mesh_air" if sc["name"] == "mesh_air" else sc["name"]
            SOURCES[key] = dict(src=m["video"], t_in=sc["start"], span=sc["end"] - sc["start"], interp=False,
                                crop=sc.get("crop"))
    if turntable and turntable.exists():
        SOURCES["turntable"] = dict(src=str(turntable), t_in=0.0, interp=False)
    if images:
        for k, (f, box) in IMAGES.items():
            if (images / f).exists():
                SOURCES[k] = dict(img=str(images / f), box=box)


def open_stream(key, shot: Shot, W, H, mode=None):
    s = SOURCES[key]
    if "img" in s:
        foc = shot.focus_v if (H > W and shot.focus_v) else shot.focus
        return ImageStream(s["img"], s["box"], (W, H), foc)
    dur = shot.t1 - shot.t0
    speed, t_in = shot.speed, s["t_in"] + shot.t_in
    if "span" in s:                              # UI takes: a part of the scene squeezed into the shot
        f0, f1 = shot.part
        t_in = s["t_in"] + f0 * s["span"]
        speed = max(1.0, (f1 - f0) * s["span"] / dur)
    size = (900, 900) if (mode or shot.mode) == "card" else (W, H)
    foc = shot.focus_v if (H > W and shot.focus_v) else shot.focus
    return Stream(s["src"], t_in, dur, speed, size, foc, s.get("interp", False), shot.reverse, s.get("crop"))


def render(cut: Cut, fmt: str, out: Path, preview=False):
    W, H = FORMATS[fmt]
    if preview:
        W, H = W // 2, H // 2
    u = min(W, H) / 1080
    vig = vignette(W, H)
    rng = np.random.default_rng(7)
    grain = [rng.normal(0, 3.0, (H // 2, W // 2, 1)).astype(np.float32) for _ in range(6)]
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast" if preview else "slow",
                            "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    n = int(round(cut.dur * FPS))
    streams: dict[int, tuple] = {}
    prev_last = None                             # the last frame of a shot the next one wipes over
    wm_cache: dict[int, Image.Image] = {}
    for fi in range(n):
        t = fi / FPS
        si = next((k for k, s in enumerate(cut.shots) if s.t0 <= t + 1e-6 < s.t1), len(cut.shots) - 1)
        sh = cut.shots[si]
        lt = t - sh.t0
        # ---- the shot
        if sh.src is None:
            base = brand_bg(W, H, t)
        else:
            if si not in streams:
                for k in list(streams):
                    for st in streams[k]:
                        st and st.close()
                    del streams[k]
                a = open_stream(sh.src, sh, W, H)
                b = open_stream(sh.wipe_to, sh, W, H) if sh.wipe_to else None
                streams[si] = (a, b)
                STEP_STREAMS[si] = [(tt, open_stream(k, sh, W, H)) for tt, k in sh.steps]
            a, b = streams[si]
            k = int(round(lt * FPS))
            fr = a.frame(k)
            if b is not None:
                fb = b.frame(k)
                # a soft diagonal wipe over 0.35 s from the wipe time
                p = ease_out((t - sh.wipe_t) / 0.35)
                if p > 0:
                    hh, ww = fr.shape[:2]
                    yy, xx = np.mgrid[0:hh, 0:ww].astype(np.float32)
                    edge = (xx / ww + 0.25 * (1 - yy / hh)) / 1.25
                    mk = np.clip((p * 1.15 - edge) / 0.06, 0, 1)[..., None]
                    fr = (fr * (1 - mk) + fb * mk).astype(np.uint8)
            if sh.mode == "card":
                cv = Image.fromarray(brand_bg(W, H, t)).convert("RGBA")
                draw_card(cv, fr, sh.card_side, lt / max(sh.t1 - sh.t0, 1e-3))
                base = np.asarray(cv.convert("RGB"))
            elif sh.mode == "panel":
                ra = a.region
                chain = [(sh.t0, a.region)] + [(tt, st.region) for tt, st in STEP_STREAMS.get(si, [])]
                if len(chain) > 1:                   # step wipes: the latest step wipes over the one before
                    j = max(k for k, (tt, _) in enumerate(chain) if tt <= t + 1e-6)
                    ra = chain[j][1]
                    if j > 0:
                        prev, cur = chain[j - 1][1], chain[j][1].resize(chain[j - 1][1].size, Image.LANCZOS)
                        p = ease_out((t - chain[j][0]) / 0.35)
                        hh, ww = prev.height, prev.width
                        yy, xx = np.mgrid[0:hh, 0:ww].astype(np.float32)
                        edge = (xx / ww + 0.25 * (1 - yy / hh)) / 1.25
                        mk = np.clip((p * 1.15 - edge) / 0.06, 0, 1)[..., None]
                        ra = Image.fromarray((np.asarray(prev) * (1 - mk) + np.asarray(cur) * mk).astype(np.uint8))
                if b is not None:
                    rb = b.region.resize(ra.size, Image.LANCZOS)
                    p = ease_out((t - sh.wipe_t) / 0.35)
                    if p > 0:
                        hh, ww = ra.height, ra.width
                        yy, xx = np.mgrid[0:hh, 0:ww].astype(np.float32)
                        edge = (xx / ww + 0.25 * (1 - yy / hh)) / 1.25
                        mk = np.clip((p * 1.15 - edge) / 0.06, 0, 1)[..., None]
                        ra = Image.fromarray((np.asarray(ra) * (1 - mk) + np.asarray(rb) * mk).astype(np.uint8))
                cv = Image.fromarray(brand_bg(W, H, t)).convert("RGBA")
                draw_panel(cv, ra, sh.card_side, lt / max(sh.t1 - sh.t0, 1e-3))
                base = np.asarray(cv.convert("RGB"))
            else:
                base = fr
        if sh.wipe_in and prev_last is not None and lt < 0.4 and prev_last.shape == base.shape:
            p = ease_out(lt / 0.35)                  # the same soft diagonal wipe as within a shot
            hh, ww = base.shape[:2]
            yy, xx = np.mgrid[0:hh, 0:ww].astype(np.float32)
            edge = (xx / ww + 0.25 * (1 - yy / hh)) / 1.25
            mk = np.clip((p * 1.15 - edge) / 0.06, 0, 1)[..., None]
            base = (prev_last * (1 - mk) + base * mk).astype(np.uint8)
        if si + 1 < len(cut.shots) and cut.shots[si + 1].wipe_in:
            prev_last = base
        img = base.astype(np.float32)
        # zoom punch on the cut + a slow push
        if sh.src is not None and sh.mode == "cover":
            z = 1.0 + 0.04 * (lt / max(sh.t1 - sh.t0, 1e-3))
            if sh.punch:
                z += 0.07 * (1 - ease_out(lt / 0.3))
            if z > 1.001:
                im = Image.fromarray(base)
                cw, ch = W / z, H / z
                im = im.resize((W, H), Image.BICUBIC, box=((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2))
                img = np.asarray(im).astype(np.float32)
        if sh.dim:
            img *= 1 - sh.dim
        # whip: a horizontal smear across hard cuts between two shots
        d_cut = min(abs(t - sh.t0), abs(sh.t1 - t))
        if si > 0 and d_cut < 1.5 / FPS and abs(t - sh.t0) < 1.5 / FPS and sh.src is not None and not sh.wipe_in:
            sm = sum(np.roll(img, s, axis=1) for s in range(-int(24 * u), int(24 * u) + 1, max(1, int(6 * u))))
            img = sm / len(range(-int(24 * u), int(24 * u) + 1, max(1, int(6 * u))))
        cv = Image.fromarray(np.clip(img * vig, 0, 255).astype(np.uint8)).convert("RGBA")
        # ---- the wordmark
        for (a0, a1, pos, size) in cut.logo:
            if a0 <= t < a1:
                px = int(size * u * (1.25 if W > H else 0.9))
                if px not in wm_cache:
                    wm = B.wordmark(px)
                    mx = W * 0.86
                    if wm.width > mx:
                        wm = wm.resize((int(mx), int(wm.height * mx / wm.width)), Image.LANCZOS)
                    # a dark halo under the wordmark so "Therm" reads over the hot board
                    P = int(wm.height * 0.5)
                    hal = Image.new("L", (wm.width + 2 * P, wm.height + 2 * P), 0)
                    hal.paste(wm.getchannel("A"), (P, P))
                    hal = hal.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(wm.height * 0.22)).point(lambda v: min(255, int(v * 1.2)))
                    w3 = Image.new("RGBA", hal.size, (*B.NAVY, 0)); w3.putalpha(hal)
                    w3.alpha_composite(wm, (P, P)); wm = w3
                    wm_cache[px] = wm
                wm = wm_cache[px]
                p = (t - a0) / 0.35
                s = 1.18 - 0.18 * ease_back(p) if p < 1 else 1.0
                al = clamp((t - a0) / 0.1) * clamp((a1 - t) / 0.12) if a1 < cut.dur else clamp((t - a0) / 0.1)
                w2 = wm.resize((max(1, int(wm.width * s)), max(1, int(wm.height * s))), Image.BICUBIC)
                if al < 1:
                    w2 = w2.copy(); w2.putalpha(w2.getchannel("A").point(lambda v: int(v * al)))
                cy = 0.42 if H > W else 0.44
                cv.alpha_composite(w2, ((W - w2.width) // 2, int(H * cy - w2.height / 2)))
        # ---- the type
        for tx in cut.texts:
            if not (tx.t0 <= t < tx.t1):
                continue
            txt = tx.text
            if tx.counter:
                a0, a1, fmt_, te = tx.counter
                p = ease_out((t - tx.t0) / max(te - tx.t0, 1e-3))
                txt = fmt_.format(a0 + (a1 - a0) * p)
            K = 1.45 if W > H else 1.2
            if tx.pos == "side" and W <= H:      # under the window: smaller and tighter
                K = 0.9
            maxw = W * (0.35 if (tx.pos == "side" and W > H) else 0.88)
            px = fit_size(tx.ref or txt, tx.font, int(tx.size * u * K), maxw)
            align = "left" if (tx.pos == "side" and W > H) else "center"
            ti = text_image(txt, tx.font, px, tx.color, align)
            lt2 = t - tx.t0
            al = clamp(lt2 / 0.08) * (clamp((tx.t1 - t) / 0.1) if tx.t1 < cut.dur - 1e-6 else 1.0)
            scale, oy = 1.0, 0.0
            if tx.anim == "cut":
                al = 1.0 if tx.t1 < cut.dur - 1e-6 and tx.t1 - t > 0.1 else al
            if tx.anim == "pop":
                scale = 1.28 - 0.28 * ease_back(lt2 / 0.2)
            elif tx.anim == "slide":
                oy = 40 * u * (1 - ease_out(lt2 / 0.3)); al *= clamp(lt2 / 0.2)
            elif tx.anim == "fade":
                al *= clamp(lt2 / 0.2)
            if abs(scale - 1) > 0.005:
                ti = ti.resize((max(1, int(ti.width * scale)), max(1, int(ti.height * scale))), Image.BICUBIC)
            if al < 0.999:
                ti = ti.copy(); ti.putalpha(ti.getchannel("A").point(lambda v, al=al: int(v * al)))
            side = sh.card_side
            bot = None
            if sh.mode == "panel" and sh.src in SOURCES:
                rs = SOURCES[sh.src]
                bw, bh = (rs["box"][2] - rs["box"][0], rs["box"][3] - rs["box"][1]) if rs["box"] else Image.open(rs["img"]).size
                _, py, _, ph = panel_geom(W, H, sh.card_side, bw / bh)
                bot = py + ph
            x, y = text_xy(W, H, tx.pos, side, ti, tx.dy * 100 * u * K + oy, sh.mode == "card", bot)
            if tx.ref:
                full = text_image(tx.ref, tx.font, px, tx.color, align)
                x = text_xy(W, H, tx.pos, side, full, 0, False)[0]
            if tx.pos == "side" and W > H:
                # left-aligned in the free half; keep the pop centred on its own box
                x -= int(ti.width - ti.width / scale) // 2 if scale != 1 else 0
            else:
                pass
            cv.alpha_composite(ti, (int(x), int(y)))
        out_img = np.asarray(cv.convert("RGB")).astype(np.float32)
        # ---- flashes
        for ft in cut.flashes:
            if 0 <= t - ft < 0.45:
                fa = (1 - ease_out((t - ft) / 0.45)) * 0.9
                out_img = out_img * (1 - fa) + 255 * fa
        # ---- grain + fade in/out
        g = grain[fi % len(grain)]
        g = np.repeat(np.repeat(g, 2, axis=0), 2, axis=1)[:H, :W]
        out_img = out_img + g
        if t > cut.dur - 0.25:
            out_img *= clamp((cut.dur - t) / 0.25) * 0.0 + 1.0   # the end card holds (the music ends it)
        enc.stdin.write(np.clip(out_img, 0, 255).astype(np.uint8).tobytes())
        if fi % 60 == 0:
            print(f"  {cut.name} {fmt} {t:5.1f}/{cut.dur:.0f} s", flush=True)
    for v in streams.values():
        for st in v:
            st and st.close()
    enc.stdin.close(); enc.wait()


def write_cues(cut: Cut, out_dir: Path):
    rows = []
    for t, ev in cut.cues:
        bar, beat = int(t // BAR) + 1, int((t % BAR) // BEAT) + 1
        rows.append(dict(time_s=f"{t:.2f}", bar=bar, beat=beat, event=ev))
    with open(out_dir / f"cues_{cut.name}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["time_s", "bar", "beat", "event"]); w.writeheader(); w.writerows(rows)
    (out_dir / f"cues_{cut.name}.json").write_text(json.dumps(dict(bpm=120, beat_s=BEAT, bar_s=BAR, duration_s=cut.dur, cues=rows), indent=1))


def click_track(path: Path, dur: float, sr=48000):
    """A 120 BPM click (accent on each bar's first beat) to line a music track up with the cuts."""
    n = int(dur * sr)
    a = np.zeros(n, np.float32)
    for k in range(int(dur / BEAT) + 1):
        i = int(k * BEAT * sr)
        f, L = (1600.0, 0.035) if k % 4 == 0 else (1000.0, 0.025)
        m = min(n - i, int(L * sr))
        if m <= 0:
            continue
        tt = np.arange(m) / sr
        a[i:i + m] += 0.6 * np.sin(2 * np.pi * f * tt) * np.exp(-tt / (L / 4))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--shots", required=True, help="dir with the Blender shots (<name>.mp4 or <name>/orbit.mp4)")
    ap.add_argument("--ui", required=True, help="record_promo.js take dir(s), comma-separated (marks.json)")
    ap.add_argument("--turntable")
    ap.add_argument("--images", help="the README images (KiTherm docs/images)")
    ap.add_argument("--cut", default="trailer", choices=list(CUTS))
    ap.add_argument("--formats", default="16x9,1x1,9x16")
    ap.add_argument("--preview", action="store_true", help="half size, fast encode")
    ap.add_argument("--still", type=float, help="write one frame at this time (per format) as PNG and stop")
    a = ap.parse_args(argv)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    find_sources(Path(a.shots), a.ui, Path(a.turntable) if a.turntable else None,
                 Path(a.images) if a.images else None)
    cut = CUTS[a.cut]()
    missing = sorted(({s.src for s in cut.shots if s.src} | {s.wipe_to for s in cut.shots if s.wipe_to}
                      | {k for s in cut.shots for _, k in s.steps}) - set(SOURCES))
    if missing:
        sys.exit(f"missing sources: {missing}")
    write_cues(cut, out)
    click_track(out / f"click_120bpm_{cut.name}.wav", cut.dur)
    for fmt in a.formats.split(","):
        if a.still is not None:
            c2 = Cut(cut.name, a.still + 1 / FPS, cut.shots, cut.texts, cut.flashes, cut.logo)
            tmp = out / f"_still_{fmt}.mp4"
            render(c2, fmt, tmp, preview=a.preview)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.04", "-i", str(tmp), "-frames:v", "1",
                            str(out / f"still_{cut.name}_{fmt}_{a.still:.2f}.png")], check=True)
            tmp.unlink()
            continue
        f = out / f"kitherm_{cut.name}_{fmt}{'_preview' if a.preview else ''}.mp4"
        render(cut, fmt, f, preview=a.preview)
        print(f, f"{probe_dur(str(f)):.2f} s")


if __name__ == "__main__":
    main()
