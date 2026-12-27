"""The test boards of the current-in-copper study, as KiCad files.

    python case_studies/current_in_copper/make_boards.py

  via_board      Brooks and Adam's via test board (TRM Case Study No. 2, 2016):
                 165 x 53 mm, 60 mil FR4, one 27 mil and one 200 mil track, each
                 6 in long, half on top and half on the bottom, joined by one
                 10 mil via. Copper as micro-sectioned: 2.1 mil top, 2.9 mil
                 bottom. Positions read off the paper's Figures 1 and 3.
  ipc_2oz, ipc_3oz
                 the coupon of IPC-TM-650 2.5.4.1A, Figure 1, which IPC-2152
                 names as its baseline: 365.7 x 142.2 mm, 0.07 in thick, tracks
                 of 25, 50, 75 and 100 mil, 304.8 mm long. The voltage tabs (no
                 current in them) are left out.
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIL = 0.0254
OZ = 0.0347                        # mm of copper per oz/ft2

VIA = dict(size=(165.0, 53.0), x=(10.0, 86.2, 162.4), y={27: 14.0, 200: 25.0}, thick=60 * MIL, top=2.1 * MIL, bottom=2.9 * MIL,
           drill=10 * MIL)
IPC = dict(size=(365.7, 142.2), x=(30.5, 335.3), tabs=(106.7, 259.1), y={25: 25.4, 50: 55.9, 75: 86.4, 100: 116.9}, thick=70 * MIL)


def _head(size, top, core, bottom):
    return (f'(kicad_pcb (version 20260206) (generator "current_in_copper") (general (thickness {top + core + bottom:.4f}))\n'
            '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user) (35 "F.Fab" user))\n'
            f'(setup (stackup (layer "F.Cu" (type "copper") (thickness {top:.5f})) (layer "dielectric 1" (type "core") (thickness {core:.5f})'
            f' (material "FR4") (epsilon_r 4.5)) (layer "B.Cu" (type "copper") (thickness {bottom:.5f}))))\n'
            f'(gr_rect (start 0 0) (end {size[0]} {size[1]}) (stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts"))\n')


def _pad(ref, x, y, net, layer, w, h):
    return (f'(footprint "Study:pad" (layer "{layer}") (at {x} {y}) (property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab"))'
            f' (pad "1" smd rect (at 0 0) (size {w} {h}) (layers "{layer}") (net "{net}")))\n')


def _track(x0, x1, y, w, net, layer):
    return f'(segment (start {x0} {y}) (end {x1} {y}) (width {w:.4f}) (layer "{layer}") (net "{net}"))\n'


def via_board() -> str:
    b = VIA
    s = _head(b["size"], b["top"], b["thick"] - b["top"] - b["bottom"], b["bottom"])
    x0, xv, x1 = b["x"]
    for mil, y in b["y"].items():
        net, w = f"T{mil}", mil * MIL
        s += _pad(f"IN{mil}", x0, y, net, "F.Cu", 5.0, 6.0) + _pad(f"OUT{mil}", x1, y, net, "B.Cu", 3.0, 6.0)
        s += _track(x0, xv, y, w, net, "F.Cu") + _track(xv, x1, y, w, net, "B.Cu")
        s += f'(via (at {xv} {y}) (size {max(20 * MIL, 0.5):.3f}) (drill {b["drill"]:.4f}) (layers "F.Cu" "B.Cu") (net "{net}"))\n'
    return s + ")\n"


def ipc_board(oz: float) -> str:
    b, t = IPC, oz * OZ
    s = _head(b["size"], t, b["thick"] - t, 0.0347)
    for mil, y in b["y"].items():
        net = f"T{mil}"
        s += "".join(_pad(f"{r}{mil}", x, y, net, "F.Cu", 5.0, 5.0) for r, x in zip(("IN", "OUT"), b["x"]))
        s += _track(*b["x"], y, mil * MIL, net, "F.Cu")
    return s + ")\n"


BOARDS = {"via_board": via_board, "ipc_2oz": lambda: ipc_board(2), "ipc_3oz": lambda: ipc_board(3)}

if __name__ == "__main__":
    for name, make in BOARDS.items():
        (HERE / f"{name}.kicad_pcb").write_text(make())
        print(f"{name}.kicad_pcb")
