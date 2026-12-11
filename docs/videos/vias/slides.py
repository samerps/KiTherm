"""The vias video's opening and closing slides.

    python docs/videos/vias/slides.py [--take <take dir>]

- slide_q2_vias.png: Q2 (SO-8FL, 2 W) on its drain pad with the 8 vias under it, drawn from the board file
  (examples/buck_dcdc), and a section through one row of vias down to the cold plate.
- slide_cases.png: the three cases (plated, no vias, copper-filled) compared: T max per part, and the two cross-sections through Q2 (cropped from
  the take's frames, on the shared 25 to 61 °C scale). Without --take, the numbers are take 6's and the
  section pictures are left out.

story.py's SLIDES show them full screen while the recording holds still. Colours: the house palette
(docs/videos/tools/brand.py) and, for the three cases, categorical slots 1-3 (dark steps), checked for colour
vision deficiency against the panel colour.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt                     # noqa: E402
import numpy as np                                  # noqa: E402
from matplotlib import font_manager                 # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle, Polygon, FancyArrowPatch  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
import sys  # noqa: E402
sys.path.insert(0, str(ROOT))
FONTS = Path("/usr/share/fonts/opentype/inter")
for f in ("InterDisplay-Bold.otf", "InterDisplay-Medium.otf", "InterDisplay-SemiBold.otf"):
    if (FONTS / f).exists():
        font_manager.fontManager.addfont(str(FONTS / f))
plt.rcParams.update({"font.family": "Inter Display"})

NAVY, PANEL, EDGE, ORANGE, AMBER, SLATE, WHITE = "#0b1220", "#141d30", "#26324a", "#f97316", "#fbbf24", "#94a3b8", "#f8fafc"
CU, CU_DARK, FR4, MOLD, SOLDER, PLATE = "#c97b2b", "#8a4b14", "#3f8f45", "#2a2f3a", "#9aa0aa", "#7d8796"
CASE_COL = {"plated": "#338ced", "no_vias": "#e76624", "filled": "#00a888"}
CASE_NAME = {"plated": "plated, as on the board", "no_vias": "no vias", "filled": "copper-filled"}
# take 6 (KiTherm main 70bbf2f): T max per part, °C
TAKE6 = {"plated": {"Q1": 35.85, "U1": 32.41, "Q2": 41.21, "L4": 35.23},
         "no_vias": {"Q1": 52.57, "U1": 42.36, "Q2": 60.92, "L4": 50.80},
         "filled": {"Q1": 35.64, "U1": 32.30, "Q2": 40.95, "L4": 35.06}}


def fig_base(eyebrow, title):
    fig = plt.figure(figsize=(19.2, 10.8), dpi=100, facecolor=NAVY)
    fig.text(0.045, 0.905, eyebrow, color=ORANGE, fontsize=22, weight="bold")
    fig.text(0.045, 0.835, title, color=WHITE, fontsize=40, weight="bold")
    return fig


def card(fig, x, y, w, h, edge=EDGE):
    fig.patches.append(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.012",
                                      transform=fig.transFigure, fc=PANEL, ec=edge, lw=2.2, zorder=-5))


# ------------------------------------------------------------------ Q2 and its vias, from the board
def q2_geometry():
    """Q2's drain pad, source/gate pads and the vias under the pad, in mm about the pad's centre."""
    from kitherm import kicad
    b = kicad.load_board(str(ROOT / "examples/buck_dcdc/buck_dcdc.kicad_pcb"))
    q = next(f for f in b.footprints if f.ref == "Q2")
    pad = max((p for p in q.pads if p.shape == "rect"), key=lambda p: p.w * p.h)
    cx, cy = pad.x, pad.y
    w, h = (pad.w, pad.h) if round(pad.angle) % 180 == 0 else (pad.h, pad.w)
    small = [(p.x - cx, p.y - cy, p.w, p.h) for p in q.pads if p.shape == "rect" and p is not pad]
    vias = [(v.x - cx, v.y - cy, v.drill, v.size) for v in b.vias if abs(v.x - cx) <= w / 2 and abs(v.y - cy) <= h / 2]
    fx0, fy0, fx1, fy1 = q.fab                          # the package outline (fab), turned with the footprint
    a = math.radians(q.angle)
    pts = [(q.x + x * math.cos(a) + y * math.sin(a) - cx, q.y - x * math.sin(a) + y * math.cos(a) - cy)
           for x, y in ((fx0, fy0), (fx1, fy1))]
    body = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    return dict(pad=(w, h), small=small, vias=vias, body=body, value=q.value, lib=q.lib_id.split(":")[-1])


def slide_q2(out: Path):
    g = q2_geometry()
    fig = fig_base("THIS VIDEO", "How much heat goes down the vias?")
    card(fig, 0.045, 0.1, 0.44, 0.68)
    card(fig, 0.51, 0.1, 0.445, 0.68)
    fig.text(0.265, 0.735, f"Q2 lifted off its pad", color=WHITE, fontsize=26, weight="bold", ha="center")
    fig.text(0.7325, 0.735, "A section through one row of vias", color=WHITE, fontsize=26, weight="bold", ha="center")

    # left: the pad with its vias, and the package exploded above it (y flipped: KiCad's y points down)
    ax = fig.add_axes([0.05, 0.14, 0.43, 0.58], projection="3d", zorder=2)
    ax.computed_zorder = False
    W, Hh = g["pad"]
    ext = 4.6
    top = 0.0

    def quad(pts, z, fc, ec="none", lw=0.6, alpha=1.0):
        ax.add_collection3d(Poly3DCollection([[(x, -y, z) for x, y in pts]], fc=fc, ec=ec, lw=lw, alpha=alpha))

    def boxp(x0, y0, x1, y1, z0, z1, fc, ec="#0b1220", alpha=1.0):
        P = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        faces = [[(*P[i][:1], -P[i][1], z0), (P[(i + 1) % 4][0], -P[(i + 1) % 4][1], z0),
                  (P[(i + 1) % 4][0], -P[(i + 1) % 4][1], z1), (P[i][0], -P[i][1], z1)] for i in range(4)]
        faces += [[(x, -y, z1) for x, y in P]]
        ax.add_collection3d(Poly3DCollection(faces, fc=fc, ec=ec, lw=0.6, alpha=alpha))

    boxp(-ext, -ext, ext, ext + 1.0, -1.0, top, FR4, ec="#2d6b33")            # the board, cut out around Q2
    quad([(-W / 2, -Hh / 2), (W / 2, -Hh / 2), (W / 2, Hh / 2), (-W / 2, Hh / 2)], top + 0.01, CU, ec=CU_DARK, lw=1)
    for x, y, w, h in g["small"]:
        quad([(x - w / 2, y - h / 2), (x + w / 2, y - h / 2), (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)], top + 0.01, CU,
             ec=CU_DARK)
    th = np.linspace(0, 2 * np.pi, 24)
    for x, y, d, s in g["vias"]:
        quad([(x + s / 2 * math.cos(t), y + s / 2 * math.sin(t)) for t in th], top + 0.02, "#e0a060", ec=CU_DARK)
        quad([(x + d / 2 * math.cos(t), y + d / 2 * math.sin(t)) for t in th], top + 0.03, "#0b0f18")
    bx0, by0, bx1, by1 = g["body"]
    zb = 3.4
    boxp(bx0, by0, bx1, by1, zb, zb + 1.0, MOLD, ec="#5b6472", alpha=0.9)
    for x0, y0 in ((bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)):
        ax.plot([x0, x0], [-y0, -y0], [top + 0.05, zb], color=SLATE, lw=1, ls=(0, (3, 3)))
    ax.text(0, -(by0 + by1) / 2, zb + 1.35, f"Q2 · {g['lib']} · 2 W", color=WHITE, fontsize=17, ha="center",
            weight="bold")
    ax.set_xlim(-ext, ext); ax.set_ylim(-ext - 1.0, ext); ax.set_zlim(-1.0, 5.2)
    ax.set_box_aspect((2 * ext, 2 * ext + 1, 6.2))
    ax.view_init(elev=30, azim=-62)
    ax.set_axis_off(); ax.patch.set_alpha(0)
    n = len(g["vias"]); d = g["vias"][0][2]
    fig.text(0.265, 0.13, f"Drain pad {W:.1f} × {Hh:.1f} mm  ·  {n} vias of {d:.1f} mm under it", color=SLATE,
             fontsize=19, ha="center")

    # right: a section through a row of vias (thicknesses drawn 3x so the copper shows)
    ax = fig.add_axes([0.525, 0.15, 0.415, 0.56], zorder=2)
    ax.set_xlim(-3.6, 3.6); ax.set_ylim(-1.3, 7.0); ax.axis("off")
    zs = 3.0                                                  # the vertical scale
    stack = [("B.Cu", 0.071, CU), ("", 0.152, FR4), ("In2.Cu", 0.071, CU), ("", 0.965, FR4),
             ("In1.Cu", 0.071, CU), ("", 0.152, FR4), ("F.Cu", 0.071, CU)]
    z = 0.0
    ax.add_patch(Rectangle((-3.5, -1.2), 7.0, 1.2, fc=PLATE, ec="none"))
    ax.text(0, -0.65, "cold plate, 25 °C", color=NAVY, fontsize=17, ha="center", va="center", weight="bold")
    xs = sorted({round(x, 2) for x, y, *_ in g["vias"]})
    for name, t, col in stack:
        ax.add_patch(Rectangle((-3.5, z), 7.0, t * zs, fc=col, ec="none"))
        if name:
            ax.text(3.45, z + t * zs / 2, name, color=WHITE, fontsize=13, ha="right", va="center")
        z += t * zs
    zt = z
    for x in xs:                                              # barrels and empty cores
        ax.add_patch(Rectangle((x - 0.15, 0), 0.3, zt, fc="#0b0f18", ec="none"))
        for sx in (-0.15, 0.125):
            ax.add_patch(Rectangle((x + sx, 0), 0.025 * 1.0, zt, fc="#f0b070", ec="none"))
    ax.add_patch(Rectangle((-W / 2, zt), W, 0.12, fc=SOLDER, ec="none"))   # solder
    ax.add_patch(Rectangle((-2.6, zt + 0.12), 5.2, 0.5, fc=CU_DARK, ec="none"))  # lead frame
    ax.add_patch(Rectangle((-2.6, zt + 0.62), 5.2, 1.6, fc=MOLD, ec="#5b6472"))
    ax.add_patch(Rectangle((-1.2, zt + 0.62), 2.4, 0.35, fc="#6b7280", ec="none"))
    ax.text(0, zt + 1.55, "Q2: die in the package", color=WHITE, fontsize=17, ha="center", weight="bold")
    for x in (xs[0], xs[len(xs) // 2], xs[-1]):               # heat: down the vias
        ax.add_patch(FancyArrowPatch((x, zt + 0.55), (x, 0.15), arrowstyle="-|>,head_length=10,head_width=6",
                                     color=ORANGE, lw=3.2, zorder=5))
    ax.add_patch(FancyArrowPatch((2.0, zt - 0.3), (3.0, zt - 1.1), arrowstyle="-|>,head_length=8,head_width=5",
                                 color=AMBER, lw=2.2, zorder=5, connectionstyle="arc3,rad=-0.2"))
    ax.text(3.0, zt - 1.35, "and sideways\nin the copper", color=AMBER, fontsize=14, ha="center", va="top")
    fig.text(0.7325, 0.13, "Plated barrels (25 µm), empty holes  ·  1.55 mm, 4 layers, drawn 3× thicker",
             color=SLATE, fontsize=17, ha="center")
    fig.savefig(out, dpi=100, facecolor=NAVY)
    print(out)


# ------------------------------------------------------------------ the three cases
def take_numbers(take: Path | None):
    if not take:
        return TAKE6, None
    ev = json.loads((take / "events.json").read_text())
    tb = ev.get("tables") or {}
    num = {}
    for other in ("no_vias", "filled"):
        txt = tb.get("compare_" + other, "")
        for ref, a, b in re.findall(r"\b([A-Z]+\d+)\s+([\d.]+)\s+([\d.]+)\s+[-+]?[\d.]+", txt):
            num.setdefault("plated", {})[ref] = float(a)
            num.setdefault(other, {})[ref] = float(b)
    return (num if len(num) == 3 else TAKE6), ev


def section_crops(sections: Path):
    """The three sections (grab_sections.js: the map only, no cursor, on the shared scale)."""
    from PIL import Image
    out = {}
    for c in ("no_vias", "plated", "filled"):
        p = sections / f"section_{c}.png"
        if p.exists():
            im = Image.open(p).convert("RGB")
            w, h = im.size
            out[c] = im.crop((0, int(h * 0.15), w, int(h * 0.83)))   # the board and parts, not the empty top
    return out


def slide_cases(out: Path, take: Path | None, sections: Path | None):
    num, ev = take_numbers(take)
    cases = ["no_vias", "plated", "filled"]                 # from none, to as built, to the best
    d_nv = num["no_vias"]["Q2"] - num["plated"]["Q2"]
    d_fl = num["filled"]["Q2"] - num["plated"]["Q2"]
    fig = fig_base("THREE CASES, ONE BOARD", "No vias, plated, copper-filled")
    card(fig, 0.045, 0.1, 0.44, 0.68)
    fig.text(0.065, 0.73, "T max per part, °C", color=WHITE, fontsize=26, weight="bold")
    sg = lambda d: f"{d:+.1f}".replace("-", "−")  # noqa: E731
    fig.text(0.065, 0.69, f"Q2 against plated: no vias {sg(d_nv)} K, copper-filled {sg(d_fl)} K",
             color=AMBER, fontsize=19, weight="bold")
    ax = fig.add_axes([0.085, 0.2, 0.38, 0.44], facecolor=PANEL)
    parts = ["Q2", "Q1", "L4", "U1"]
    bw, gap = 0.26, 0.02
    for k, c in enumerate(cases):
        xs = np.arange(len(parts)) + (k - 1) * (bw + gap)
        vals = [num[c][p] for p in parts]
        ax.bar(xs, [v - 25 for v in vals], bw, bottom=25, color=CASE_COL[c], label=CASE_NAME[c], zorder=3)
        v = num[c]["Q2"]
        ax.text(xs[0], v + 0.6, f"{v:.1f}", color=WHITE, fontsize=16, ha="center", weight="bold")
    ax.set_xticks(range(len(parts)), parts, color=WHITE, fontsize=19)
    ax.set_ylim(25, 65); ax.set_yticks(range(25, 66, 10))
    ax.tick_params(axis="y", colors=SLATE, labelsize=15, length=0)
    ax.tick_params(axis="x", length=0)
    ax.grid(axis="y", color="#26324a", lw=1, zorder=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.legend(loc="upper right", frameon=False, fontsize=16, labelcolor=WHITE, handlelength=1.1)
    fig.text(0.065, 0.13, "Cold plate under the board at 25 °C  ·  Q2 2 W, Q1, U1, L4 0.5 W each",
             color=SLATE, fontsize=16)

    card(fig, 0.51, 0.1, 0.445, 0.68)
    fig.text(0.53, 0.73, "Through Q2: one colour scale, 25 to 61 °C", color=WHITE, fontsize=24, weight="bold")
    fig.text(0.53, 0.695, "Drawn 6× thicker vertically, so the vias and layers show", color=SLATE, fontsize=17)
    crops = section_crops(sections) if sections else {}
    hh = 0.185
    for k, c in enumerate(cases):
        y0 = 0.487 - k * 0.19                        # the picture's bottom
        ww = 0.15
        if c in crops:
            im = crops[c]
            ww = hh * im.width / im.height * 1080 / 1920
            a2 = fig.add_axes([0.53, y0, ww, hh], zorder=2)
            a2.imshow(np.asarray(im), aspect="auto"); a2.axis("off")
            a2.text(0.555, 0.47, "Q2", color=WHITE, fontsize=13, weight="bold", ha="center", transform=a2.transAxes)
        xl = 0.53 + ww + 0.02
        fig.patches.append(Rectangle((xl, y0 + hh * 0.62), 0.009, 0.016, transform=fig.transFigure, fc=CASE_COL[c]))
        fig.text(xl + 0.015, y0 + hh * 0.62, CASE_NAME[c], color=WHITE, fontsize=19, weight="bold")
        fig.text(xl, y0 + hh * 0.3, f"Q2 {num[c]['Q2']:.1f} °C", color=WHITE, fontsize=28, weight="bold")
    fig.savefig(out, dpi=100, facecolor=NAVY)
    print(out)


def thumbnail(out: Path, take: Path | None, sections: Path | None, W=1280, H=720):
    """A results card (for a short or a post): the question in the heat gradient, and Q2's section in the three
    cases. The YouTube thumbnail is make_thumbnail.py --pair (see README.md)."""
    import sys as _s
    from PIL import Image, ImageDraw, ImageFont
    _s.path.insert(0, str(ROOT / "docs/videos/tools"))
    import brand as B
    import make_promo as MP
    from make_thumbnail import text as ttext
    num, _ = take_numbers(take)
    bg = Image.fromarray(MP.brand_bg(W, H, 2.0)).convert("RGBA")
    wm = B.wordmark(56)
    bg.alpha_composite(wm, (56, 40))
    ttext(bg, (56, 170), "Do vias", ImageFont.truetype(B.F_XBOLD, 118), "heat")
    ttext(bg, (56, 300), "matter?", ImageFont.truetype(B.F_XBOLD, 118), "heat")
    f2 = ImageFont.truetype(B.F_BOLD, 44)
    ttext(bg, (60, 470), "A 2 W MOSFET on 8 vias", f2, B.WHITE)
    ttext(bg, (60, 535), "no vias · plated · copper-filled", ImageFont.truetype(B.F_MED, 32), B.SLATE)
    ttext(bg, (60, 640), "3D thermal simulation for KiCad", ImageFont.truetype(B.F_SEMI, 28), B.AMBER, shadow=False)
    if sections:
        fl = ImageFont.truetype(B.F_BOLD, 26)
        rh, rw, x0, y = 196, 380, W - 380 - 44, 30
        for c in ("no_vias", "plated", "filled"):
            im = Image.open(sections / f"section_{c}.png").convert("RGB")
            w, h = im.size
            im = im.crop((int(w * 0.25), int(h * 0.43), int(w * 0.93), int(h * 0.82))).resize((rw, rh), Image.LANCZOS)
            panel = Image.new("RGBA", (rw + 8, rh + 8), (*bytes.fromhex(CASE_COL[c][1:]), 255))
            bg.alpha_composite(panel, (x0 - 4, y - 4))
            bg.paste(im, (x0, y))
            name = {"no_vias": "no vias", "plated": "plated", "filled": "copper"}[c]
            d = ImageDraw.Draw(bg)
            fT = ImageFont.truetype(B.F_XBOLD, 46)
            t1, t2 = f"{num[c]['Q2']:.0f} °C", name
            r1 = d.textbbox((0, 0), t1, font=fT); r2 = d.textbbox((0, 0), t2, font=fl)
            ttext(bg, (x0 - 28 - (r1[2] - r1[0]) - r1[0], y + rh / 2 - 50), t1, fT, B.WHITE)
            d.text((x0 - 28 - (r2[2] - r2[0]) - r2[0], y + rh / 2 + 12), t2, font=fl, fill=CASE_COL[c])
            y += rh + 34
    bg.convert("RGB").save(out)
    print(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--take", help="a take dir (its events.json) for the numbers")
    ap.add_argument("--sections", help="grab_sections.js's out dir (section_no_vias.png, _plated, _filled)")
    a = ap.parse_args()
    slide_q2(HERE / "slide_q2_vias.png")
    slide_cases(HERE / "slide_cases.png", Path(a.take) if a.take else None, Path(a.sections) if a.sections else None)
    thumbnail(HERE / "kitherm_vias_results_card.png", Path(a.take) if a.take else None,
              Path(a.sections) if a.sections else None)
