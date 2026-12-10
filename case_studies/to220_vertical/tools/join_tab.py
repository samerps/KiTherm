"""Make TO-220-3_Vertical_edited.step: the KiCad library TO-220-3_Vertical
model with its tab joined to the centre lead and the leads trimmed.

In the library model the centre lead stops 1.26 mm below the tab, with
moulding in between; in a real TO-220 the tab and the centre (drain) lead are
one piece of copper. Its leads also hang 8.15 mm below a 1.6 mm board;
assembled boards trim them, here to LEAD_OUT below the board. A box of lead frame (the lead's width, from the lead to
the back of the tab, from the body's bottom to 0.6 mm up the tab) joins them,
cut out of the body. The result has four solids, no colours: the body
(moulding), the tab with the bridge and the centre lead, and the two outer
leads.

    python case_studies/to220_vertical/tools/join_tab.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOARD_T = 1.6          # mm, the board the model sits on (model z = 0 is the board's top)
LEAD_OUT = 2.0         # mm of lead left below the board
sys.path.insert(0, str(HERE.parents[2]))


def main():
    import gmsh
    from kitherm import parts3d
    gmsh.initialize(readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    occ = gmsh.model.occ
    rows = parts3d.load_shapes(gmsh, HERE / "TO-220-3_Vertical.step", {"1": ["d2d1c7"]})
    body = next(r for r in rows if r["split_colour"] is None)["vols"]
    metal = next(r for r in rows if r["split_colour"])["vols"]
    bb = {v: gmsh.model.getBoundingBox(3, v) for v in metal}
    tab = max(metal, key=lambda v: occ.getMass(3, v))
    leads = sorted((v for v in metal if v != tab), key=lambda v: bb[v][0])
    mid = leads[1]
    lb, tb = bb[mid], bb[tab]
    z_body = min(gmsh.model.getBoundingBox(3, v)[2] for v in body) + 1e-7   # bbox padding
    z_body = round(z_body, 6)
    bridge = occ.addBox(lb[0] + 1e-7, lb[1] + 1e-7, z_body, (lb[3] - lb[0]) - 2e-7, (tb[4] - 1e-7) - (lb[1] + 1e-7),
                        (tb[2] + 1e-7 + 0.6) - z_body)
    occ.synchronize()
    body2, _ = occ.cut([(3, v) for v in body], [(3, bridge)], removeObject=True, removeTool=False)
    joined, _ = occ.fuse([(3, tab)], [(3, bridge), (3, mid)])
    occ.synchronize()
    z_cut = -(BOARD_T + LEAD_OUT)
    cutter = occ.addBox(-50, -50, -100, 100, 100, 100 + z_cut)
    metal2, _ = occ.cut(joined + [(3, leads[0]), (3, leads[2])], [(3, cutter)])
    occ.synchronize()
    joined = metal2
    for d, t in body2 + joined:
        print(d, t, round(occ.getMass(d, t), 3), [round(x, 3) for x in gmsh.model.getBoundingBox(d, t)])
    out = HERE / "TO-220-3_Vertical_edited.step"
    gmsh.write(str(out))
    gmsh.finalize()
    print("wrote", out)


if __name__ == "__main__":
    main()
