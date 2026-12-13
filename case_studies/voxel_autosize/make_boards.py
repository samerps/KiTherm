"""Calibration boards for the automatic cell size (case_studies/voxel_autosize).

    python case_studies/voxel_autosize/make_boards.py

The same 30 x 30 mm, 1.6 mm FR4, two-layer, still-air boards as
case_studies/voxel_parts/make_fine_boards.py (whose writers this uses):

  spokes45  the spokes board with its four 0.4 mm spokes at 45 degrees,
            from the pad's corners across the corners of the clearance
  trace0    a 2.5 x 2.5 mm part (0.3 W) on a 2 x 2 mm pad, joined to a
            20 x 20 mm top pour only by one 0.25 mm track, 3 mm long,
            along x
  trace45   the same track at 45 degrees

Writes <name>.kicad_pcb and <name>.thermal.json here.
"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parent / "voxel_parts"))

import make_fine_boards as F  # noqa: E402


def pour_with_hole(cx, cy, P, a):
    """A P-half-size square pour round a square hole of half-size a, as four zones."""
    return [F.zone("F.Cu", F.rect_pts(x0, y0, x1, y1)) for x0, y0, x1, y1 in
            ((cx - P, cy - P, cx - a, cy + P), (cx + a, cy - P, cx + P, cy + P),
             (cx - a, cy - P, cx + a, cy - a), (cx - a, cy + a, cx + a, cy + P))]


def spokes45_board():
    cx, cy = F.C
    pad, gap, sw, pour = 3.0, 0.4, 0.4, 20.0
    a = pad / 2 + gap
    parts = [F.HEAD.format(THICK=F.THICK, CU=F.CU, diel=F.THICK - 2 * F.CU), F.outline(),
             F.footprint("U1", "Pad3x3", [("1", 0, 0, pad, pad, "GND")], (4.0, 4.0))]
    parts += pour_with_hole(cx, cy, pour / 2, a)
    r0, r1 = pad / 2 - 0.3, a + 0.3          # from inside the pad's corner to inside the pour's corner
    for dx, dy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        parts.append(F.segment(cx + dx * r0, cy + dy * r0, cx + dx * r1, cy + dy * r1, sw))
    parts.append(")\n")
    return "".join(parts)


def trace_board(angle):
    cx, cy = F.C
    pad, body, w, L, pour = 2.0, 2.5, 0.25, 3.0, 20.0
    # the pad sits in a hole of the pour; the track leaves the pad's centre at `angle` and ends L
    # beyond the pad's edge, where the pour starts (a hole of half-size a round the pad)
    t = math.radians(angle)
    ux, uy = math.cos(t), math.sin(t)
    edge = pad / 2 / max(abs(ux), abs(uy))            # pad centre -> pad edge along the track
    a = pad / 2 + L * max(abs(ux), abs(uy))           # the hole: the track crosses L of bare laminate
    parts = [F.HEAD.format(THICK=F.THICK, CU=F.CU, diel=F.THICK - 2 * F.CU), F.outline(),
             F.footprint("U1", "Pad2x2", [("1", 0, 0, pad, pad, "GND")], (body, body))]
    parts += pour_with_hole(cx, cy, pour / 2, a)
    r1 = edge + L + 0.3 / max(abs(ux), abs(uy))
    parts.append(F.segment(cx, cy, cx + ux * r1, cy + uy * r1, w))
    parts.append(")\n")
    return "".join(parts)


def project(name, power):
    F.HERE = HERE                                   # write here, not in voxel_parts
    return F.project(name, power)


def main():
    for name, text, power in (("spokes45", spokes45_board(), 0.5), ("trace0", trace_board(0), 0.3),
                              ("trace45", trace_board(45), 0.3)):
        (HERE / f"{name}.kicad_pcb").write_text(text)
        p = project(name, power)
        s = p["sources"][0]
        print(f"{name}: body {s['body']['w']} x {s['body']['h']} x {s['body']['t']} mm, {s['power']} W")


if __name__ == "__main__":
    main()
