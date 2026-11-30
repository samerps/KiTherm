"""Extract the eight PCB layouts of GaN Systems GN005 Figure 4 (page 7,
vector graphics) into reference.json.

    python case_studies/gn005_gs66508p/tools/extract_layouts.py GN005.pdf

Needs poppler's pdftocairo. The figure is read as SVG paths:
  white-filled circles       thermal vias
  orange fills               device pads (drain bar, source bar, gate, source sense)
  magenta fills              heat-spreading copper (same on all layers)
  red stroked rectangles     package thermal-pad outline
Figure 4 draws fewer vias than Table 1 lists from layout 4 on (90 vs 96 ...
210 vs 200); the drawing is what gets modelled, and both counts are kept.
The scale comes from the via grid (0.64 mm pitch, section 3.1) and is
checked against the drain bar (pad A, 10 x 1 mm, Figure 11). Coordinates
are mm in a frame centred on the thermal pad, x right, y down (KiCad).
"""
import json
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

TABLE1 = {  # layout: (vias, R_PCB, R_TIM, R_JHS)  -- GN005 Table 1, pages 8-9
    1: (30, 11.54, 5.25, 17.29), 2: (48, 7.97, 3.98, 12.45), 3: (70, 6.46, 2.83, 9.79),
    4: (96, 5.65, 2.13, 8.46), 5: (123, 5.13, 1.95, 7.58), 6: (150, 5.05, 1.92, 7.47),
    7: (179, 4.91, 1.85, 7.29), 8: (210, 4.87, 1.80, 7.18)}
WHITE, ORANGE, MAGENTA, RED = "rgb(100%, 100%, 100%)", "rgb(100%, 59.999084%, 0%)", "rgb(100%, 0%, 100%)", \
    "rgb(100%, 0%, 0%)"
PITCH_MM = 0.64


def attr(p, a):
    m = re.search(a + r'="([^"]+)"', p)
    return m.group(1) if m else None


def points(p):
    v = [float(x) for x in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", attr(p, "d"))]
    pts = list(zip(v[0::2], v[1::2]))
    t = attr(p, "transform")
    if t:
        a, b, c, d, e, f = [float(x) for x in re.findall(r"-?\d+\.?\d*", t)]
        pts = [(a * x + c * y + e, b * x + d * y + f) for x, y in pts]
    return pts


def bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def main(pdf):
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdftocairo", "-svg", "-f", "7", "-l", "7", str(pdf), f"{d}/p7.svg"], check=True)
        svg = Path(d, "p7.svg").read_text()
    paths = re.findall(r"<path ([^>]*)/>", svg)
    vias, pads, cu, tpad = [], [], [], []
    for p in paths:
        fill, stroke = attr(p, "fill"), attr(p, "stroke")
        b = bbox(points(p))
        w, h = b[2] - b[0], b[3] - b[1]
        if fill == WHITE and 1.4 < w < 2.0 and 1.4 < h < 2.0:
            vias.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
        elif fill == ORANGE:
            pads.append(b)
        elif fill == MAGENTA:
            cu.append(b)
        elif stroke == RED and w > 20:
            tpad.append(b)
    # panels: 16 wide bars = 8 drain (upper) + 8 source (lower) pairs, matched by x
    bars = [b for b in pads if b[2] - b[0] > 40]
    pairs = []
    for b in bars:
        below = [o for o in bars if abs(o[0] - b[0]) < 1 and 40 < o[1] - b[1] < 55]
        if below:
            pairs.append((b, below[0]))
    pairs.sort(key=lambda pr: (round(pr[0][1] / 40), pr[0][0]))
    if len(pairs) != 8:
        raise SystemExit(f"found {len(pairs)} panels, expected 8")
    drains = [pr[0] for pr in pairs]
    layouts = {}
    for n, dr in enumerate(drains, 1):
        src = pairs[n - 1][1]
        y0, y1 = dr[1] - 2, src[3] + 12
        x0 = dr[0] - 8
        nxt = [o for o in drains if abs(o[1] - dr[1]) < 5 and o[0] > dr[0]]
        x1 = (min(o[0] for o in nxt) - 12) if nxt else dr[2] + 60
        inside = lambda x, y: x0 <= x <= x1 and y0 <= y <= y1
        tp = [b for b in tpad if inside((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)]
        if len(tp) != 1:
            raise SystemExit(f"layout {n}: {len(tp)} thermal pad outlines")
        tp = tp[0]
        cx, cy = (tp[0] + tp[2]) / 2, (tp[1] + tp[3]) / 2
        vs = [v for v in vias if inside(*v)]
        # pitch from nearest neighbours in this panel
        dists = []
        for i, (x, y) in enumerate(vs):
            dd = min(((x - a) ** 2 + (y - b) ** 2) ** 0.5 for j, (a, b) in enumerate(vs) if j != i)
            dists.append(dd)
        pitch_pt = statistics.median(dists)
        s = PITCH_MM / pitch_pt                       # mm per pt
        mm = lambda x, y: (round((x - cx) * s, 3), round((y - cy) * s, 3))
        rect = lambda b: [*mm(b[0], b[1]), *mm(b[2], b[3])]
        pp = [b for b in pads if inside((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)]
        small = sorted([b for b in pp if b[2] - b[0] < 20], key=lambda b: b[1])
        layouts[n] = dict(
            vias_table=TABLE1[n][0], vias_found=len(vs),
            vias=[list(mm(*v)) for v in sorted(vs, key=lambda v: (round(v[1], 1), v[0]))],
            copper_rects=[rect(b) for b in cu if inside((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)],
            thermal_pad=rect(tp),
            drain=rect(dr), source=rect(src),
            gate=rect(small[0]) if small else None, source_sense=rect(small[1]) if len(small) > 1 else None,
            scale_mm_per_pt=round(s, 5), pitch_pt=round(pitch_pt, 4),
            r_pcb=TABLE1[n][1], r_tim=TABLE1[n][2], r_jhs=TABLE1[n][3])
    bad = [n for n, l in layouts.items() if l["vias_found"] != l["vias_table"]]
    for n, l in layouts.items():
        dw = l["drain"][2] - l["drain"][0]
        tw, th = l["thermal_pad"][2] - l["thermal_pad"][0], l["thermal_pad"][3] - l["thermal_pad"][1]
        print(f"layout {n}: vias {l['vias_found']:3d} (table {l['vias_table']:3d})  drain bar {dw:.2f} mm  "
              f"thermal pad {tw:.2f} x {th:.2f} mm  copper rects {len(l['copper_rects'])}  "
              f"scale {l['scale_mm_per_pt']:.4f} mm/pt")
    ref = dict(source="GaN Systems GN005 'PCB Thermal Design Guide for GaN Enhancement Mode Power Transistors', "
                      "rev 150318: Figure 4 (page 7, layouts), Table 1 (pages 8-9), Figure 11 (page 15, footprint), "
                      "section 3.1 (vias 0.3 mm on 0.64 mm grid, 25 um plating, unfilled; 1.6 mm FR4, 2 layers 2 oz; "
                      "10 W; TIM 0.25 mm k 3 W/mK onto a 25 C heatsink surface)",
               units="mm, frame centred on the package thermal pad, x right, y down",
               figure11=dict(pad_A=[10, 1], pad_B=[7.5, 2.2], pad_C=[1.2, 0.7], d=10.9, e=4.22, f=1.6, g=4.7,
                             h=1.2, i=0.25, j=5.84, k=3.42, m=12.3),
               layouts={str(k): v for k, v in layouts.items()})
    out = Path(__file__).resolve().parent.parent / "reference.json"
    out.write_text(json.dumps(ref, indent=1))
    print("wrote", out)
    if bad:
        # Figure 4 is simplified: from layout 4 on it draws 6-10 fewer vias than
        # Table 1 counts (layout 4: a 15 x 6 grid = 90 drawn, 96 in the table).
        # The model uses the drawing; plots show both counts.
        print(f"note: Figure 4 draws fewer vias than Table 1 for layouts {bad}")


if __name__ == "__main__":
    main(sys.argv[1])
