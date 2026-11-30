"""Draw the generated test boards as kitherm reads them (outline,
F.Cu zones in copper, B.Cu zones outlined in blue, F.Cu pads) to boards.svg.

    python case_studies/lm1117_to252/tools/render_boards.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE.parents[1]))
from kitherm import kicad  # noqa: E402

SC, GAP, PAD = 8.0, 24, 10


def main():
    panels, x = [], PAD
    hmax = 0
    for n in (1, 3, 6, 9):
        B = kicad.load_board(HERE / f"lm1117_to252_L{n}.kicad_pcb")
        xs = [p[0] for l in B.outline for p in l]
        ys = [p[1] for l in B.outline for p in l]
        x0, y0 = min(xs), min(ys)
        w, h = (max(xs) - x0) * SC, (max(ys) - y0) * SC

        def P(pts, ox=x):
            return " ".join(f"{(px - x0) * SC + ox:.1f},{(py - y0) * SC + PAD + 18:.1f}" for px, py in pts)
        g = [f'<text x="{x}" y="{PAD + 12}" font-size="13">Layout {n}</text>']
        for l in B.outline:
            g.append(f'<polygon points="{P(l)}" fill="#e4efe2" stroke="#333" stroke-width="1"/>')
        for z in B.zones:
            if z.layer == "F.Cu":
                g.append(f'<polygon points="{P(z.pts)}" fill="#c87a2c"/>')
        for fp in B.footprints:
            for p in fp.pads:
                if "F.Cu" in p.layers:
                    for poly in kicad.pad_polygons(p):
                        g.append(f'<polygon points="{P(poly)}" fill="#e8bd3d" stroke="#333" stroke-width=".6"/>')
        for z in B.zones:
            if z.layer == "B.Cu":
                g.append(f'<polygon points="{P(z.pts)}" fill="none" stroke="#2a4fd0" stroke-width="2.5" '
                         f'stroke-dasharray="6 3"/>')
        panels += g
        x += w + GAP
        hmax = max(hmax, h)
    W, H = x - GAP + PAD, hmax + 2 * PAD + 40
    legend = (f'<text x="{PAD}" y="{H - 8}" font-size="11" fill="#444">copper top (device side) · '
              f'pads · <tspan fill="#2a4fd0">dashed blue: bottom copper</tspan> · scale {SC:g} px/mm</text>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" font-family="sans-serif">'
           f'<rect width="100%" height="100%" fill="white"/>' + "".join(panels) + legend + "</svg>")
    (HERE / "boards.svg").write_text(svg)
    print("wrote", HERE / "boards.svg")


if __name__ == "__main__":
    main()
