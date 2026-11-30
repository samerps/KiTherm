"""Extract the LM1117 thermal test pattern (National datasheet, Oct 2002,
Figures 13 and 14, "in actual scale") into reference.json.

    python case_studies/lm1117_to252/tools/extract_pattern.py LM1117.pdf

Needs poppler's pdfimages, numpy, pillow and scipy. The figures are 1-bit
bitmaps at 758 ppi; the copper of each test site is decomposed into
rectangles (in mm, from the site's top-left corner).

Figure 14 ("bottom view") carries the device lands: it is the side the table
calls "top side" ("*Tab of device attached to topside copper"). Figure 13 is
the other side, drawn mirrored (columns 13/7/1 instead of 1/7/13); its x is
mirrored back so both sides share one frame.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

PPI = 758.0
PX = 25.4 / PPI                      # mm per pixel

# LM1117 Table 1 (page 11-12): layout -> (top in2, bottom in2, theta SOT-223, theta TO-252)
TABLE = {
    1: (0.0123, 0, 136, 103), 2: (0.066, 0, 123, 87), 3: (0.3, 0, 84, 60), 4: (0.53, 0, 75, 54),
    5: (0.76, 0, 69, 52), 6: (1.0, 0, 66, 47), 7: (0, 0.2, 115, 84), 8: (0, 0.4, 98, 70),
    9: (0, 0.6, 89, 63), 10: (0, 0.8, 82, 57), 11: (0, 1.0, 79, 57), 12: (0.066, 0.066, 125, 89),
    13: (0.175, 0.175, 93, 72), 14: (0.284, 0.284, 83, 61), 15: (0.392, 0.392, 75, 55),
    16: (0.5, 0.5, 70, 53),
}
# site order per column of Figure 14, left to right, top to bottom
COLUMNS = [[1, 2, 3, 4, 5, 12], [7, 8, 9, 10, 11], [13, 14, 15, 16, 6]]


def load(pdf, page):
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdfimages", "-png", "-f", str(page), "-l", str(page), str(pdf), f"{d}/p"], check=True)
        f = sorted(Path(d).glob("p-*.png"))[0]
        ink = np.array(Image.open(f).convert("L")) < 128
    return ~ink if ink.mean() > 0.5 else ink


def groups(idx, gap=3):
    out = []
    for i in idx:
        if out and i - out[-1][-1] <= gap:
            out[-1].append(i)
        else:
            out.append([i])
    return [int(round(np.mean(g))) for g in out]


def frame(ink):
    """Solid vertical column borders and, per column, the dashed cut lines (px)."""
    xs = groups([x for x in range(ink.shape[1]) if ink[:, x].mean() > 0.9])
    cols = []
    for a, b in zip(xs, xs[1:]):
        band = ink[:, a + 8:b - 8]
        runs = (np.diff(band.astype(np.int8), axis=1) == 1).sum(1)   # dashes: many short runs
        ys = groups([y for y in range(ink.shape[0]) if runs[y] >= 8])
        cols.append((a, b, [0] + ys + [ink.shape[0]]))
    return cols


def rects(mask):
    """Rectilinear mask -> rectangles [x0, y0, x1, y1] (px), by bands of equal row runs."""
    out, prev, start = [], None, 0
    rows = []
    for y in range(mask.shape[0] + 1):
        r = mask[y] if y < mask.shape[0] else np.zeros(mask.shape[1], bool)
        d = np.diff(np.concatenate([[0], r.astype(np.int8), [0]]))
        runs = tuple(zip(np.where(d == 1)[0], np.where(d == -1)[0]))
        if runs != prev:
            if prev:
                rows.append((start, y, prev))
            prev, start = runs, y
    for y0, y1, runs in rows:
        if y1 - y0 < 3:            # anti-aliasing / jagged edge rows: merge into the neighbour
            continue
        for x0, x1 in runs:
            out.append([int(x0), int(y0), int(x1), int(y1)])
    return out


def site_copper(ink, x0, x1, y0, y1):
    m = 12                                     # keep clear of borders and dashes (0.4 mm)
    cell = ink[y0 + m:y1 - m, x0 + m:x1 - m].copy()
    lab, n = ndimage.label(cell)
    sizes = ndimage.sum(cell, lab, range(1, n + 1))
    for i, s in enumerate(sizes, 1):
        if s * PX * PX < 3.0:                   # site number, "J1" label
            cell[lab == i] = False
    cell = ndimage.binary_closing(cell, np.ones((9, 9)))     # drawn separator lines inside a shape
    rs = rects(cell)
    area = float(cell.sum()) * PX * PX
    mm = [[round((a + m) * PX, 3), round((b + m) * PX, 3), round((c + m) * PX, 3), round((d + m) * PX, 3)]
          for a, b, c, d in rs]
    return mm, area


def main(pdf):
    dev, oth = load(pdf, 15), load(pdf, 14)      # Figure 14 (device side), Figure 13 (other side)
    W = dev.shape[1]
    oth = oth[:, ::-1]                           # mirror Figure 13 into Figure 14's frame
    sites = {}
    for (a, b, ys), lay in zip(frame(dev), COLUMNS):
        cuts = list(zip(ys, ys[1:]))
        if len(cuts) != len(lay):
            raise SystemExit(f"column {lay}: found {len(cuts)} cells, expected {len(lay)}")
        for (y0, y1), n in zip(cuts, lay):
            top, a_top = site_copper(dev, a, b, y0, y1)
            bot, a_bot = site_copper(oth, a, b, y0, y1)
            t = TABLE[n]
            sites[n] = dict(
                cell_mm=[round((b - a) * PX, 3), round((y1 - y0) * PX, 3)],
                cell_origin_mm=[round(a * PX, 3), round(y0 * PX, 3)],
                device_side_rects=top, other_side_rects=bot,
                device_side_drawn_in2=round(a_top / 645.16, 4), other_side_drawn_in2=round(a_bot / 645.16, 4),
                table_top_in2=t[0], table_bottom_in2=t[1], theta_ja_sot223=t[2], theta_ja_to252=t[3])
    ref = dict(
        source="LM1117/LM1117I datasheet, National Semiconductor, October 2002: Table 1 (pages 11-12), "
               "Figures 8 and 10 (TO-252 on 2 oz copper, T_A 25 C, still air), Figures 13 and 14 (test pattern "
               "'in actual scale', page 14-15). Figure 14 holds the device lands = table 'top side'.",
        units="mm from each test site's top-left corner (Figure 14 frame, y down); areas in in2",
        panel_mm=[round(W * PX, 2), round(dev.shape[0] * PX, 2)],
        copper_oz=2, sites={str(k): sites[k] for k in sorted(sites)})
    out = Path(__file__).resolve().parent.parent / "reference.json"
    out.write_text(json.dumps(ref, indent=1))
    for k in sorted(sites):
        s = sites[k]
        print(f"layout {k:2d}: cell {s['cell_mm'][0]:5.1f} x {s['cell_mm'][1]:5.1f} mm  device side drawn "
              f"{s['device_side_drawn_in2']:.3f} in2 (table {s['table_top_in2']})  other side drawn "
              f"{s['other_side_drawn_in2']:.3f} in2 (table {s['table_bottom_in2']})  rects {len(s['device_side_rects'])}"
              f"/{len(s['other_side_rects'])}")
    print("wrote", out)


if __name__ == "__main__":
    main(sys.argv[1])
