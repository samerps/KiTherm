"""KiTherm's logo, drawn as SVG.

The mark is a thermometer whose outline is wired like a part on a board: pads
and traces with vias either side, ticks on the right, the liquid going from
orange to red. Coordinates are those of the 2048 px original artwork (Dec
2026); the SVGs crop to the drawing. The wordmark is Inter Bold, written out
as outlines, "Ki" in the ink colour and "Therm" in the liquid's orange.

    python docs/logo/make_logo.py          # the SVGs (needs fonttools, Inter)
    node docs/logo/render_png.js           # the PNGs and favicon.ico from them

Writes docs/logo/ (every version), and copies the ones the app and the
documentation site use to kitherm/web/ and manual/assets/logo/.
"""
import math, os, shutil, sys
from pathlib import Path
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

REPO = Path(__file__).resolve().parents[2]
OUT = sys.argv[1] if len(sys.argv) > 1 else str(REPO / "docs/logo")
INTER = os.environ.get("INTER_BOLD", "/usr/share/fonts/opentype/inter/Inter-Bold.otf")   # rsms.me/inter, SIL OFL
NAVY, NAVY_D = "#1d2b4c", "#e6e9ef"
ORANGE, RED = "#fe5e06", "#ff3744"           # fill top / bulb bottom, sampled
C = 1023.25                                   # axis
OUT_W, TR_W = 18, 11                           # outline / trace widths

def p(*pts): return " ".join(f"{x:g},{y:g}" for x, y in pts)

def thermo(ink):
    s = []
    # outer outline: tube x 914 / 1132.5, top arc r 109.25 about y 529.5, bulb r 185 about y 1167
    L, R = 914, 2 * C - 914
    ang = lambda x, r, cy: cy - math.sqrt(r * r - (x - C) ** 2)
    xo = 890; yo = ang(xo, 185, 1167)
    s.append(f'<path d="M{L},1008 V529.5 A109.25,109.25 0 0 1 {R},529.5 V1008 L{2*C-xo:.2f},{yo:.2f} '
             f'A185,185 0 1 1 {xo},{yo:.2f} Z" fill="none" stroke="{ink}" stroke-width="{OUT_W}" stroke-linejoin="round"/>')
    # inner outline: tube x 964 / 1082.5, top arc r 59; right side gives way to ticks y 580..950.5
    l, r = 964, 2 * C - 964
    xi = 945; yi = ang(xi, 134, 1167)
    s.append(f'<path d="M{r},580 V529.5 A59.25,59.25 0 0 0 {l},529.5 V1025 L{xi},{yi:.2f} '
             f'A134,134 0 1 0 {2*C-xi:.2f},{yi:.2f} L{r},1025 V950.5" fill="none" stroke="{ink}" stroke-width="{OUT_W}" stroke-linejoin="round"/>')
    ticks = [580 + k * (950.5 - 580) / 7 for k in range(8)]
    s.append(f'<path d="' + " ".join(f"M{r - 8.5},{y:.1f} H{R}" for y in ticks) + f'" stroke="{ink}" stroke-width="17"/>')
    # pads on the outside of the tube, 7 a side
    pads = [709, 749.5, 791, 831, 872, 913, 953.5]
    s.append(f'<path d="' + " ".join(f"M870,{y} H{L} M{R},{y} H{2*C-870:.1f}" for y in pads) + f'" stroke="{ink}" stroke-width="20"/>')
    # traces: (pad index, points..., end) ; end: ("o", x, y) open via or ("d", x, y) dot
    tr = [
        (0, [(852, 709), (835, 692), (835, 638)], ("d", 835, 638)),
        (1, [(830, 749.5), (776, 695.5), (776, 578)], ("o", 776, 577.5)),
        (2, [(801, 791), (733, 723), (655, 723)], ("o", 655, 723.5)),
        (3, [(655, 831.5)], ("o", 655, 831.5)),
        (4, [(780, 872), (731, 921)], ("d", 731, 921)),
        (5, [(812, 913), (701, 1025.5)], ("o", 701, 1025.5)),
        (6, [(836, 953.5), (769, 1020.5), (769, 1148)], ("o", 769, 1148)),
        (0, [(1196, 709), (1224, 681), (1224, 541.5)], ("o", 1224, 541.5), "R"),
        (1, [(1222, 749.5), (1334, 638)], ("o", 1334, 638), "R"),
        (2, [(1260, 791), (1308, 743)], ("d", 1308, 743), "R"),
        (3, [(1392, 831.5)], ("o", 1392, 831.5), "R"),
        (4, [(1252, 872), (1277, 897), (1333, 897)], ("o", 1333, 897), "R"),
        (5, [(1234, 913), (1296, 975), (1392, 975.5)], ("o", 1392, 975.5), "R"),
        (6, [(1209, 953.5), (1277, 1021.5), (1277, 1148.5)], ("o", 1277, 1148.5), "R"),
    ]
    d, ends = [], []
    for t in tr:
        i, pts, end = t[0], t[1], t[2]
        x0 = 870 if len(t) == 3 else 2 * C - 870
        pts = list(pts)
        # stop the line at the via ring / dot rim
        ex, ey = end[1], end[2]; px, py = pts[-2] if len(pts) > 1 else (x0, pads[i])
        k = (18.5 if end[0] == "o" else 10) / math.hypot(ex - px, ey - py)
        pts[-1] = (ex - (ex - px) * k, ey - (ey - py) * k)
        d.append(f"M{x0:g},{pads[i]} L" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts))
        ends.append(end)
    s.append(f'<path d="{" ".join(d)}" fill="none" stroke="{ink}" stroke-width="{TR_W}" stroke-linejoin="round"/>')
    s.append("".join(f'<circle cx="{x}" cy="{y}" r="18.5" fill="none" stroke="{ink}" stroke-width="10"/>' if k == "o"
                     else f'<circle cx="{x}" cy="{y}" r="16.5" fill="{ink}"/>' for k, x, y in ends))
    # the liquid: stem 54 wide from y 702, flaring into a bulb r 102.7 about y 1166.5
    a, b, cy, rr = 996.5, 2 * C - 996.5, 1166.5, 102.7
    xb = 968; yb = cy - math.sqrt(rr * rr - (xb - C) ** 2)
    s.append(f'<path d="M{a},1045 V729 A27,27 0 0 1 {b},729 V1045 Q{b},1068 {2*C-xb:.2f},{yb:.2f} '
             f'A{rr},{rr} 0 1 1 {xb},{yb:.2f} Q{a},1068 {a},1045 Z" fill="url(#kt-liquid)"/>')
    return "".join(s)

DEFS = (f'<defs><linearGradient id="kt-liquid" gradientUnits="userSpaceOnUse" x1="0" y1="702" x2="0" y2="1269">'
        f'<stop offset="0" stop-color="{ORANGE}"/><stop offset="1" stop-color="{RED}"/></linearGradient></defs>')

# wordmark: Liberation Sans Bold (the app and docs font; the original is set in it), as paths
FONT = TTFont(INTER)
# The original is set in Inter Bold (glyph widths match it to a pixel) with its own
# spacing: the left edges of the letters, at cap height 181, from the original.
LEFTS = [527, 697, 755, 921, 1066, 1221, 1323]
from fontTools.pens.boundsPen import BoundsPen
def wordmark(ki_ink, therm_ink, x, base, cap):
    gs, cmap = FONT.getGlyphSet(), FONT.getBestCmap()
    k = cap / 181; sc = cap / (FONT["OS/2"].sCapHeight or 1490); parts = ["", ""]
    for i, ch in enumerate("KiTherm"):
        g = cmap[ord(ch)]; bp = BoundsPen(gs); gs[g].draw(bp)
        gx = x + (LEFTS[i] - LEFTS[0]) * k - bp.bounds[0] * sc
        pen = SVGPathPen(gs); gs[g].draw(TransformPen(pen, (sc, 0, 0, -sc, gx, base)))
        parts[i >= 2] += pen.getCommands() + " "
    return (f'<path d="{parts[0].strip()}" fill="{ki_ink}"/><path d="{parts[1].strip()}" fill="{therm_ink}"/>',
            (1519 - LEFTS[0]) * k)

def svg(vb, body, w=None, h=None):
    x, y, W, H = vb
    size = f' width="{w}" height="{h}"' if w else ""
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x:g} {y:g} {W:g} {H:g}"{size}>{DEFS}{body}</svg>\n'

ICON_VB = (620, 400, 808, 972)
os.makedirs(OUT, exist_ok=True)
for name, ink, ki in (("", NAVY, NAVY), ("-dark", NAVY_D, NAVY_D)):
    open(f"{OUT}/kitherm-icon{name}.svg", "w").write(svg(ICON_VB, thermo(ink)))
    # stacked lockup as in the original: wordmark centred under the mark
    wfull = 1519 - 527
    wm, _ = wordmark(ki, ORANGE, 527, 1637, 181)
    x0 = min(620, C - wfull / 2 - 20)
    open(f"{OUT}/kitherm-logo{name}.svg", "w").write(svg((x0, 400, 2 * (C - x0), 1270), thermo(ink) + wm))
    # horizontal lockup for headers: mark left, wordmark right
    cap = 400
    wmh, ww = wordmark(ki, ORANGE, 1530, 1086, cap)
    open(f"{OUT}/kitherm-logo-horizontal{name}.svg", "w").write(svg((620, 400, 1530 - 620 + ww + 20, 972), thermo(ink) + wmh))

# ---------------------------------------------------------------- favicon
# A simplified mark for 16-48 px: one outline, the liquid, two traces a side.
def fav_body(ink_var):
    import math as m
    y_join = 23 - m.sqrt(6.8 ** 2 - 4.5 ** 2)

    s = (f'<path d="M11.5,{y_join:.2f} V7 A4.5,4.5 0 0 1 20.5,7 V{y_join:.2f} A6.8,6.8 0 1 1 11.5,{y_join:.2f} Z" '
         f'fill="none" stroke="{ink_var}" stroke-width="2.1"/>'
         f'<rect x="14.3" y="7" width="3.4" height="14" rx="1.7" fill="url(#kt-fav)"/><circle cx="16" cy="23" r="4.3" fill="url(#kt-fav)"/>'
         f'<path d="M11.5,11.5 H8.6 L6,8.9 M11.5,15.5 H4.6 M20.5,11.5 H23.4 L26,8.9 M20.5,15.5 H27.4" fill="none" stroke="{ink_var}" stroke-width="1.5" stroke-linejoin="round"/>'
         f'<g fill="none" stroke="{ink_var}" stroke-width="1.3"><circle cx="4.9" cy="7.8" r="1.55"/><circle cx="3.05" cy="15.5" r="1.55"/>'
         f'<circle cx="27.1" cy="7.8" r="1.55"/><circle cx="28.95" cy="15.5" r="1.55"/></g>')
    return s
FAV_DEFS = (f'<defs><linearGradient id="kt-fav" x1="0" y1="7" x2="0" y2="27.3" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{ORANGE}"/><stop offset="1" stop-color="{RED}"/></linearGradient></defs>')
def fav(ink, adaptive=False):
    style = (f'<style>.i{{color:{NAVY}}}@media (prefers-color-scheme: dark){{.i{{color:{NAVY_D}}}}}</style>' if adaptive else "")
    body = fav_body("currentColor")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">{style}{FAV_DEFS}'
            f'<g class="i" style="{"" if adaptive else "color:" + ink}">{body}</g></svg>\n')
open(f"{OUT}/favicon.svg", "w").write(fav(NAVY, adaptive=True))
open(f"{OUT}/favicon-light.svg", "w").write(fav(NAVY))
open(f"{OUT}/favicon-dark.svg", "w").write(fav(NAVY_D))

# the copies the app and the documentation site serve
for f in ("favicon.svg", "kitherm-icon.svg", "kitherm-icon-dark.svg"):
    shutil.copy(f"{OUT}/{f}", REPO / "kitherm/web" / f)
for f in ("favicon.svg", "kitherm-icon.svg", "kitherm-icon-dark.svg"):
    shutil.copy(f"{OUT}/{f}", REPO / "manual/assets/logo" / f)
print("wrote", OUT)
