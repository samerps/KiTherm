"""Cut a quick start take (record_quickstart.js) into a tutorial video: dead waits squeezed out, a camera that
eases in on each click and text box, and (later) captions, cards and a clock over the long waits.

    python docs/videos/tools/make_quickstart.py <take dir> <out.mp4> [--story <video>/story.py] [--half] [--from S --to S]

The take dir holds frames/*.jpg, frames.json ([t, file]) and events.json from the recorder.
"""
from __future__ import annotations

import argparse
import bisect
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

FPS = 30
W, H = 1920, 1080


def smooth(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


# ---------------------------------------------------------------- time: keep what matters, squeeze the rest
def drag_end(events, e):
    """When a drag really ended: the next event after it. A turn of a big mesh in the software renderer can take
    far longer than the drag was meant to (500 s for a 5 s turn); the time map plays it in its intended ms."""
    nxt = next((x["t"] for x in events if x["t"] > e["t"] + 1e-6), e["t"] + e["ms"] / 1000)
    return max(nxt, e["t"] + 0.1)


def drag_runs(events):
    return [(e["t"], drag_end(events, e), e["ms"] / 1000) for e in events if e["type"] == "drag"]


def keep_spans(events, t0, t_end):
    """Source-time spans worth showing at real speed: around each click, typing, view hold and drag."""
    sp = []
    for e in events:
        t, k = e["t"], e["type"]
        if k == "move":
            sp.append((t - 0.2, t + 0.8))
        elif k == "click":
            sp.append((t - 0.4, t + 1.0))
        elif k == "type":
            sp.append((t - 0.3, t + 0.3))
        elif k == "typed":
            sp.append((t - 0.3, t + 0.7))
        elif k == "key":
            sp.append((t - 0.3, t + 1.2))
        elif k == "view":
            sp.append((t, t + e["ms"] / 1000))
        elif k == "drag":
            sp.append((t - 0.3, drag_end(events, e) + 0.3))
        elif k in ("start", "beat"):
            sp.append((t, t + 0.6))
    # typing: the whole run of keystrokes
    starts = [e for e in events if e["type"] == "type"]
    ends = [e for e in events if e["type"] == "typed"]
    for a, b in zip(starts, ends):
        sp.append((a["t"], b["t"]))
    sp = sorted((max(t0, a), min(t_end, b)) for a, b in sp if b > a)
    merged = []
    for a, b in sp:
        if merged and a <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def build_timemap(spans, gap_out=0.35, type_speed=2.5, events=()):
    """Piecewise map: [(out_start, src_start, src_end, speed)]. Gaps between spans play in gap_out seconds;
    typing runs faster than real time so long paths don't drag."""
    typing = [(a["t"], b["t"]) for a, b in zip([e for e in events if e["type"] == "type"], [e for e in events if e["type"] == "typed"])]
    segs, o = [], 0.0
    prev_end = None
    for a, b in spans:
        if prev_end is not None and a > prev_end:
            g = a - prev_end
            d = min(gap_out, g)
            segs.append((o, prev_end, a, g / d)); o += d
        # split this span by typing runs and drags (a drag plays in its intended length, however long it took)
        drags = drag_runs(events)
        cuts = [a]
        for ta, tb in typing + [(da, db) for da, db, _ in drags]:
            if tb > a and ta < b:
                cuts += [max(a, ta), min(b, tb)]
        cuts = sorted(set(cuts + [b]))
        for x, y in zip(cuts, cuts[1:]):
            if y <= x:
                continue
            fast = any(ta <= x and y <= tb for ta, tb in typing)
            dr = next(((db - da) / ms for da, db, ms in drags if da <= x and y <= db), None)
            sp = max(1.0, dr) if dr else (type_speed if fast else 1.0)
            segs.append((o, x, y, sp)); o += (y - x) / sp
        prev_end = b
    return segs, o


def src_time(segs, t):
    i = bisect.bisect_right([s[0] for s in segs], t) - 1
    i = max(0, min(i, len(segs) - 1))
    o, a, b, sp = segs[i]
    return min(b, a + (t - o) * sp)


def out_time(segs, ts):
    for o, a, b, sp in segs:
        if a <= ts <= b:
            return o + (ts - a) / sp
    return None


# ---------------------------------------------------------------- camera: ease in on the target, out between
@dataclass
class Shot:
    t_in: float      # output time the zoom is fully in
    t_out: float     # output time it starts to leave
    cx: float
    cy: float
    z: float


BIG = (150, 44)      # a target at least this wide or tall reads fine without a zoom
RAMP = 0.9           # seconds to ease in, out or across
MERGE = 2.5          # shots closer than this pan from one to the next instead of leaving


def zoom_for(box):
    bw, bh = max(box[2], 40), max(box[3], 24)
    z = min(W / (bw * 7.0), H / (bh * 10.0))
    return float(min(1.6, max(1.3, z)))


def small(box):
    return box[2] < BIG[0] and box[3] < BIG[1]


def camera_shots(events, segs):
    shots = []
    for e in events:
        k = e["type"]
        if k == "click" and e.get("zoom", True) and (e.get("z") or small(e["box"])):
            t = out_time(segs, e["t"])
            if t is None:
                continue
            b = e["box"]
            z = min(1.5, e["z"]) if e.get("z") else zoom_for(b)
            shots.append(Shot(t - 0.3, t + 1.2, e["x"], e["y"], z))
        elif k == "type":
            ta = out_time(segs, e["t"])
            end = next((x for x in events if x["type"] == "typed" and x["t"] >= e["t"]), None)
            tb = out_time(segs, end["t"]) if end else ta + 1
            if ta is None or tb is None:
                continue
            b = e["box"]
            # follow the caret: centre on the left part of a wide box
            cx = b[0] + min(b[2], 700) / 2
            shots.append(Shot(ta - 0.2, tb + 1.0, cx, b[1] + b[3] / 2, zoom_for([0, 0, min(b[2], 700), b[3]])))
    # a click that is the start of typing into the same box is covered by the typing shot
    shots.sort(key=lambda s: s.t_in)
    out = []
    for s in shots:
        if out and s.t_in <= out[-1].t_out and abs(s.cx - out[-1].cx) < 400 and abs(s.cy - out[-1].cy) < 200:
            p = out[-1]
            out[-1] = Shot(p.t_in, max(p.t_out, s.t_out), p.cx, p.cy, max(p.z, s.z))
        else:
            if out:                       # leave room for the pan across to this one
                p = out[-1]
                p.t_out = max(p.t_in, min(p.t_out, s.t_in - RAMP))
            out.append(s)
    return out


def smooth(u: float) -> float:          # smootherstep: gentler starts and stops than smoothstep
    u = min(1.0, max(0.0, u))
    return u * u * u * (u * (6 * u - 15) + 10)


def camera_at(shots, t, ramp=RAMP):
    """(cx, cy, z) at output time t."""
    full = (W / 2, H / 2, 1.0)
    cur = full
    for i, s in enumerate(shots):
        if t < s.t_in - ramp:
            break
        prev = cur
        if t < s.t_in:                                     # easing in (from wherever we were)
            u = smooth((t - (s.t_in - ramp)) / ramp)
            cur = tuple(p + (q - p) * u for p, q in zip(prev, (s.cx, s.cy, s.z)))
            return cur
        nxt = shots[i + 1] if i + 1 < len(shots) else None
        if t <= s.t_out:
            return (s.cx, s.cy, s.z)
        # leaving: if the next shot starts soon, hold and let its ramp pan from here
        if nxt and nxt.t_in - ramp - s.t_out < MERGE:
            cur = (s.cx, s.cy, s.z)
            if t < nxt.t_in - ramp:
                return cur
            continue
        if t < s.t_out + ramp:
            u = smooth((t - s.t_out) / ramp)
            return tuple(p + (q - p) * u for p, q in zip((s.cx, s.cy, s.z), full))
        cur = full
    return cur


def crop(img: Image.Image, cx, cy, z, out_size):
    w, h = W / z, H / z
    x0 = min(max(cx - w / 2, 0), W - w)
    y0 = min(max(cy - h / 2, 0), H - h)
    return img.resize(out_size, Image.BICUBIC, box=(x0, y0, x0 + w, y0 + h))



# ---------------------------------------------------------------- captions, title and end cards
# the approved pace and caption look, shared by every video: docs/videos/voice.json
VIDEO = json.loads((Path(__file__).resolve().parent.parent / "voice.json").read_text())
SPEED = VIDEO["pace"]["speed"]                    # the whole recording plays this much faster
T_TITLE, T_END, XF = VIDEO["captions"]["title_card_s"], VIDEO["captions"]["end_card_s"], 0.5
CAP_SCALE = VIDEO["captions"]["scale"]            # caption size against the first draft
DISCLAIMER = VIDEO["captions"]["disclaimer"]

# The video's own story (captions, spoken lines, card text, numbers from its results): a story.py next to the
# video, e.g. docs/videos/quickstart/story.py (the default). CAPTIONS: [(anchor, heading, line under it)]; the
# anchor is an event, (type, label-or-name), and the caption shows from that event until the next one's anchor.
STORY = None
CAPTIONS: list = []
TITLE = ("", "")
END: list = []


def load_story(path=None):
    """Load a story.py and make it this run's captions and card text."""
    global STORY, CAPTIONS, TITLE, END
    import importlib.util
    p = Path(path) if path else Path(__file__).resolve().parent.parent / "quickstart" / "story.py"
    spec = importlib.util.spec_from_file_location("story_" + p.parent.name, p)
    STORY = importlib.util.module_from_spec(spec); spec.loader.exec_module(STORY)
    CAPTIONS, TITLE, END = STORY.CAPTIONS, STORY.TITLE, STORY.END
    return STORY


load_story()

def _find(events, anchor, after):
    k, name = anchor
    for e in events:
        if e["t"] >= after and e["type"] == k and (e.get("label") == name or e.get("name") == name):
            return e
    return None


def caption_track(events, segs, ev_meta):
    """[(t_out_internal, heading, line)], in order; anchors not in this take are skipped."""
    waited = {e["name"]: e.get("s", 0) for e in events if e["type"] == "waited"}
    vals = {
        "mesh": f"Meshing takes about {waited.get('mesh', 0) / 60:.0f} min: sped up here" if waited.get("mesh") else "",
        "solve": f"Solved in {waited.get('solve', 0):.0f} s" if waited.get("solve") else "",
        **ev_meta,
    }
    out, after = [], 0.0
    for anchor, head, line in CAPTIONS:
        e = _find(events, anchor, after)
        if not e:
            continue
        # a click caption appears as the cursor heads for it, not on the click itself
        t = out_time(segs, e["t"] - (0.6 if anchor[0] == "click" else 0.0))
        if t is None:
            t = out_time(segs, e["t"])
        if t is None:
            continue
        out.append((t, head, line.format(**vals))); after = e["t"]
    return out


def results_meta(ev):
    """Numbers for the captions from the take's own results table (the story's results_meta)."""
    return STORY.results_meta(ev) if hasattr(STORY, "results_meta") else {}

_CAP = {}


def caption_image(head, line, scale):
    key = (head, line, scale)
    if key in _CAP:
        return _CAP[key]
    from PIL import ImageDraw, ImageFont
    import brand as B
    fh, fl = ImageFont.truetype(B.F_BOLD, int(40 * scale)), ImageFont.truetype(B.F_MED, int(28 * scale))
    pad, gap = int(26 * scale), int(10 * scale)
    wh, wl = fh.getlength(head), fl.getlength(line) if line else 0
    bar = int(8 * scale)
    w = int(max(wh, wl) + 2 * pad + bar)
    h = int(pad * 2 + 40 * scale * 1.15 + ((28 * scale * 1.2 + gap) if line else 0))
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(14 * scale), fill=(*B.NAVY, 228))
    d.rounded_rectangle((0, 0, bar + int(14 * scale), h - 1), radius=int(14 * scale), fill=(*B.ORANGE, 255))
    d.rectangle((bar, 0, bar + int(14 * scale), h - 1), fill=(*B.NAVY, 228))
    x = bar + pad
    d.text((x, pad - int(4 * scale)), head, font=fh, fill=(*B.WHITE, 255))
    if line:
        d.text((x, pad + int(40 * scale * 1.15) + gap - int(4 * scale)), line, font=fl, fill=(*B.SLATE, 255))
    _CAP[key] = im
    return im


def draw_caption(img: Image.Image, caps, t, fade=0.35):
    i = bisect.bisect_right([c[0] for c in caps], t) - 1
    if i < 0:
        return img
    t0, head, line = caps[i]
    t1 = caps[i + 1][0] if i + 1 < len(caps) else 1e9
    a = min(1.0, (t - t0) / fade, (t1 - t) / fade if t1 < 1e8 else 1.0)
    # a change of line only under the same heading: no fade of the box, it just swaps
    if i > 0 and caps[i - 1][1] == head and t - t0 < fade:
        a = 1.0
    if i + 1 < len(caps) and caps[i + 1][1] == head and t1 - t < fade:
        a = 1.0
    a = max(0.0, a)
    if a <= 0:
        return img
    s = img.width / W
    c = caption_image(head, line, s * CAP_SCALE)
    if a < 1:
        c = c.copy(); c.putalpha(c.getchannel("A").point(lambda v: int(v * a)))
    out = img.convert("RGBA")
    out.alpha_composite(c, ((img.width - c.width) // 2, img.height - c.height - int(40 * s)))   # bottom centre
    return out.convert("RGB")


def card(kind, size, t):
    import make_promo as MP
    import brand as B
    w, h = size; s = w / W
    bg = Image.fromarray(MP.brand_bg(w, h, t)).convert("RGBA")
    if kind == "title":
        wm = B.wordmark(int(120 * s))
        bg.alpha_composite(wm, ((w - wm.width) // 2, int(h * 0.30)))
        t1 = MP.text_image(TITLE[0], B.F_XBOLD, int(84 * s), B.WHITE, "center")
        bg.alpha_composite(t1, ((w - t1.width) // 2, int(h * 0.30) + wm.height + int(30 * s)))
        t2 = MP.text_image(TITLE[1], B.F_MED, int(38 * s), B.SLATE, "center")
        bg.alpha_composite(t2, ((w - t2.width) // 2, int(h * 0.30) + wm.height + t1.height + int(50 * s)))
        t3 = MP.text_image(DISCLAIMER, B.F_MED, int(26 * s),
                           (120, 134, 156), "center")
        bg.alpha_composite(t3, ((w - t3.width) // 2, h - t3.height - int(56 * s)))
    else:
        wm = B.wordmark(int(110 * s))
        bg.alpha_composite(wm, ((w - wm.width) // 2, int(h * 0.24)))
        y = int(h * 0.24) + wm.height + int(40 * s)
        for txt, f, px, col in zip(END, [B.F_BOLD, B.F_MED, B.F_SEMI], [52, 34, 40], [B.WHITE, B.SLATE, B.AMBER]):
            ti = MP.text_image(txt, f, int(px * s), col, "center")
            bg.alpha_composite(ti, ((w - ti.width) // 2, y)); y += ti.height + int(26 * s)
    return bg.convert("RGB")


# ---------------------------------------------------------------- pace: quiet holds play faster
@dataclass
class Warp:
    """The recording's own time tv -> video time (after the title card). Busy spans (the cursor moving, typing,
    turning a view, scrolling, and each voice line) play at SPEED; quiet holds play at IDLE_SPEED, and no quiet
    stretch lasts longer than IDLE_MAX in the video."""
    segs: list          # [(tv_a, tv_b, speed, out_a)]
    total: float
    # slides (the story's SLIDES): the recording holds still at tv for L seconds while a slide shows
    freezes: list = field(default_factory=list)     # [(tv, L, name)], in order

    def _to_out(self, tv):
        for a, b, sp, o in self.segs:
            if tv <= b:
                return o + (max(tv, a) - a) / sp
        return self.segs[-1][3] + (self.segs[-1][1] - self.segs[-1][0]) / self.segs[-1][2] if self.segs else 0.0

    def _to_tv(self, t):
        for a, b, sp, o in self.segs:
            if t <= o + (b - a) / sp:
                return a + (t - o) * sp
        return self.segs[-1][1]

    def to_out(self, tv):
        """Video time of the recording's tv; an event at or after a slide's tv comes after the slide."""
        return self._to_out(tv) + sum(L for f, L, _ in self.freezes if tv >= f)

    def slide_at(self, t):
        """(name, seconds into the slide, its length) if a slide shows at video time t, else None."""
        shift = 0.0
        for f, L, name in self.freezes:
            s0 = self._to_out(f) + shift
            if s0 <= t < s0 + L:
                return name, t - s0, L
            shift += L
        return None

    def slide_start(self, name):
        shift = 0.0
        for f, L, n in self.freezes:
            if n == name:
                return self._to_out(f) + shift
            shift += L
        return None

    def to_tv(self, t):
        shift = 0.0
        for f, L, _ in self.freezes:
            s0 = self._to_out(f) + shift
            if t < s0:
                break
            if t < s0 + L:
                return f
            shift += L
        return self._to_tv(t - shift)


IDLE_SPEED, IDLE_MAX = VIDEO["pace"]["idle_speed"], VIDEO["pace"]["idle_max_s"]


def busy_spans(events, segs, voice=()):
    """[(tv_a, tv_b)] in the recording's time where something happens. voice: [(tv_anchor, seconds in the video)]."""
    sp = []
    typing = list(zip([e for e in events if e["type"] == "type"], [e for e in events if e["type"] == "typed"]))
    for e in events:
        k, t = e["type"], out_time(segs, e["t"])
        if t is None:
            continue
        if k in ("move", "click", "key"):
            sp.append((t - 0.3, t + 0.6))
        elif k == "drag":
            te = out_time(segs, drag_end(events, e))
            sp.append((t - 0.2, (te if te is not None else t + e["ms"] / 1000) + 0.2))
        elif k == "view" and e["name"].startswith("point "):
            sp.append((t, t + e["ms"] / 1000))
    for a, b in typing:
        ta, tb = out_time(segs, a["t"]), out_time(segs, b["t"])
        if ta is not None and tb is not None:
            sp.append((ta, tb + 0.4))
    for tv, secs in voice:
        sp.append((tv, tv + (secs + 0.4) * SPEED))
    sp.sort()
    merged = []
    for a, b in sp:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


SCROLL_SPEED = VIDEO["pace"]["scroll_speed"]     # wheel scrolls through a page, when no line is being spoken over them


def scroll_spans(events, segs):
    sp = []
    for e in events:
        if e["type"] == "view" and e["name"] == "scroll":
            t = out_time(segs, e["t"])
            if t is not None:
                sp.append((t, t + e["ms"] / 1000))
    return sp


def slide_list(events, segs, secs=None):
    """The story's SLIDES in this take: [(tv, L, name)]. Each holds the recording still just before its anchor
    event (or "end": after the recording) for its spoken line's length (secs: {name: seconds} from lines.json)
    plus a beat, or `hold` seconds."""
    out, secs = [], secs or {}
    for s in getattr(STORY, "SLIDES", []):
        if s["anchor"] == "end":                       # after the recording, before the end card
            o, a, b, sp = segs[-1]
            tv = o + (b - a) / sp
        else:
            e = _find(events, s["anchor"], 0.0)
            tv = out_time(segs, e["t"]) if e else None
        if tv is None:
            continue
        L = max(s.get("hold", 8.0), secs.get(s["name"], 0.0) + 1.5)
        out.append((max(0.0, tv - 0.05), L, s["name"]))
    return sorted(out)


def build_warp(events, segs, dur, voice=None, flat=False, slides=None):
    w = _build_warp(events, segs, dur, voice, flat)
    if slides:
        w.freezes = list(slides)
        w.total += sum(L for _, L, _ in slides)
    return w


def _build_warp(events, segs, dur, voice=None, flat=False):
    if flat or voice is None:
        return Warp([(0.0, dur, SPEED, 0.0)], dur / SPEED)
    scrolls = scroll_spans(events, segs)
    out, o, t = [], 0.0, 0.0

    def quiet(t, a, o):                                   # a quiet stretch: scrolls at SCROLL_SPEED, holds squeezed
        cuts = sorted({t, a, *[x for s_ in scrolls for x in s_ if t < x < a]})
        for x, y in zip(cuts, cuts[1:]):
            L = y - x
            if any(sa <= x and y <= sb for sa, sb in scrolls):
                spd = SCROLL_SPEED
            else:
                spd = max(IDLE_SPEED, L / IDLE_MAX) if L > 0.3 else SPEED
            out.append((x, y, spd, o)); o += L / spd
        return o

    for a, b in busy_spans(events, segs, voice) + [[dur, dur]]:
        a, b = max(0.0, min(a, dur)), max(0.0, min(b, dur))
        if a > t:
            o = quiet(t, a, o); t = a
        if b > t:
            out.append((t, b, SPEED, o)); o += (b - t) / SPEED; t = b
    return Warp(out, o)


def load_voice(path):
    """lines.json from make_voice.py: [{"tv": anchor in the recording's time, "secs": the line's length}]."""
    if not path:
        return None
    return [(d["tv"], d["secs"]) for d in json.loads(Path(path).read_text()) if d.get("tv") is not None]


def load_slide_secs(path):
    """{slide name: its spoken line's length} from lines.json (lines spoken over a slide carry "slide")."""
    if not path:
        return {}
    return {d["slide"]: d["secs"] for d in json.loads(Path(path).read_text()) if d.get("slide")}


_SLIDE_IMG = {}


def slide_image(name, size):
    """A slide's picture (the story's SLIDES "image", next to its story.py), at the video's size."""
    key = (name, size)
    if key not in _SLIDE_IMG:
        s = next(x for x in STORY.SLIDES if x["name"] == name)
        p = Path(STORY.__file__).parent / s["image"]
        _SLIDE_IMG[key] = Image.open(p).convert("RGB").resize(size, Image.LANCZOS)
    return _SLIDE_IMG[key]

# ---------------------------------------------------------------- render
def render(take: Path, out: Path, half=False, t_from=0.0, t_to=None, raw=False, meta=None, voice=None,
           slide_secs=None):
    """raw: the recording only, at real pace (the cut checked at CP3). Otherwise the tutorial: a title card, the
    recording SPEED times faster with captions, and an end card."""
    ev = json.loads((take / "events.json").read_text())
    frames = json.loads((take / "frames.json").read_text())
    fts = [f[0] for f in frames]
    events = ev["events"]
    t0 = next(e["t"] for e in events if e["type"] == "start")
    t_end = next((e["t"] for e in events if e["type"] == "end"), fts[-1])
    spans = keep_spans(events, t0, t_end)
    segs, dur = build_timemap(spans, events=events)
    shots = camera_shots(events, segs)
    caps = [] if raw else caption_track(events, segs, {**results_meta(ev), **(meta or {})})
    t_title, t_endc = (0.0, 0.0) if raw else (T_TITLE, T_END)
    warp = Warp([(0.0, dur, 1.0, 0.0)], dur) if raw else build_warp(events, segs, dur, voice,
                                                                    slides=slide_list(events, segs, slide_secs))
    vid = warp.total
    total = t_title + vid + t_endc
    t_to = min(total, t_to if t_to else total)
    size = (W // 2, H // 2) if half else (W, H)
    print(f"source {t_end - t0:.1f}s -> recording {dur:.1f}s -> video {total:.1f}s; {len(shots)} zooms; "
          f"{len(caps)} captions; rendering {t_from:.1f}-{t_to:.1f}s")
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{size[0]}x{size[1]}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                           "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    cache = {}

    def rec(tv):                                   # the recording at its own (internal) time tv
        tv = min(max(tv, 0.0), dur - 1e-3)
        j = max(0, bisect.bisect_right(fts, src_time(segs, tv)) - 1)
        name = frames[j][1]
        if name not in cache:
            cache.clear()
            cache[name] = Image.open(take / "frames" / name).convert("RGB")
        img = cache[name]
        if img.size != (W, H):
            img = img.resize((W, H))
        fr = crop(img, *camera_at(shots, tv), size)
        return draw_caption(fr, caps, tv) if caps else fr

    n = int((t_to - t_from) * FPS)
    for i in range(n):
        t = t_from + i / FPS
        if t < t_title:                                    # title card, cross-fading into the recording
            fr = card("title", size, t)
            if t > t_title - XF:
                fr = Image.blend(fr, rec(0.0), (t - (t_title - XF)) / XF)
        elif t < t_title + vid:
            fr = rec(warp.to_tv(t - t_title))
            sl = warp.slide_at(t - t_title)
            if sl:                                         # a slide over the held recording, faded in and out
                name, u, L = sl
                a = min(1.0, u / XF, (L - u) / XF)
                img = slide_image(name, size)
                fr = img if a >= 1 else Image.blend(fr, img, max(0.0, a))
        else:                                              # end card, faded in from the last frame
            fr = card("end", size, t)
            u = (t - t_title - vid) / XF
            if u < 1:
                fr = Image.blend(rec(dur), fr, u)
        ff.stdin.write(fr.tobytes())
    ff.stdin.close(); ff.wait()
    print(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("take"); ap.add_argument("out")
    ap.add_argument("--half", action="store_true")
    ap.add_argument("--from", dest="t_from", type=float, default=0.0)
    ap.add_argument("--to", dest="t_to", type=float, default=None)
    ap.add_argument("--raw", action="store_true", help="the recording only: no cards, captions or speed-up")
    ap.add_argument("--voice-lengths", help="lines.json from make_voice.py: quiet holds between the lines play faster")
    ap.add_argument("--meta", action="append", default=[], help="caption values, key=value (e.g. tets=679 k)")
    ap.add_argument("--story", help="the video's story.py (captions, card text); default: docs/videos/quickstart/story.py")
    a = ap.parse_args(argv)
    load_story(a.story)
    render(Path(a.take), Path(a.out), a.half, a.t_from, a.t_to, a.raw, dict(m.split("=", 1) for m in a.meta),
           load_voice(a.voice_lengths), load_slide_secs(a.voice_lengths))


if __name__ == "__main__":
    main()
