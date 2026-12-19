"""Pad-contact attach on a footprint with many overlapping pads: builds in
seconds and covers the union of the pads.

    python case_studies/attach_pads_check/attach_pads_check.py [--work <scratch dir>] [--no-build]

A TOLL-like footprint (generated here, not a vendor footprint):
- a drain tab drawn as a custom pad: anchor rectangle plus two rectangle
  primitives that touch it (8.7 x 2.9, 10.1 x 1.4 and 9.7 x 3.7 mm);
- 42 plated-hole circles (0.6 mm, drill 0.3) inside the tab, all pad "3"
  like the tab; 14 of them straddle the edges where the tab's rectangles
  touch;
- 8 pins (0.8 x 2.8 mm) clear of the tab.
The union of the pads is 75.26 + 8 x 2.24 = 93.18 mm².

Checks:
1. `model._drop_contained` keeps a pad that pokes out of a concave pad and
   drops one inside it (pure Python).
2. `model._pad_attach` in a bare Gmsh session: the attach area equals the
   union (and a plain 2D fuse of all 53 shapes); time printed.
3. `model.build` on a 40 x 30 mm 2-layer board with the footprint (copper
   zones under it on both layers) as an `exposed_pad` source with contact
   "pads": the heat-source stage takes seconds and logs the union's area.
4. `model.build` with a footprint of four pads forming a frame (their union
   has a hole) and the copper's vertices shifted 1 nm, as KiCad's are: every
   vertex of the attach, the hole's corners included, snaps onto the copper.
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import kicad, model, project as P     # noqa: E402

FX, FY = 20.0, 15.0            # footprint position (board mm)
TAB = (3.8, 0.0)               # tab pad centre in the footprint
ROWS = [1.45, 0.25, -1.45, -2.65, -3.85, -4.75]     # circle rows, relative to the tab centre
COLS = [-3.6 + 1.2 * k for k in range(7)]
PINS_Y = -7.6
UNION_MM2 = 8.7 * 2.9 + 10.1 * 1.4 + 9.7 * 3.7 + 8 * 0.8 * 2.8
HEAT_STAGE_MAX_S = 15.0        # the old 3D fuse took minutes on the real TOLL board


def u():
    return str(uuid.uuid4())


def rect_xy(x0, y0, x1, y1):
    return f"(xy {x0:g} {y0:g}) (xy {x1:g} {y0:g}) (xy {x1:g} {y1:g}) (xy {x0:g} {y1:g})"


def footprint() -> str:
    tx, ty = TAB
    pads = [f"""		(pad "3" smd custom
			(at {tx:g} {ty:g})
			(size 8.7 2.9)
			(layers "F.Cu" "F.Mask")
			(net "D")
			(options
				(clearance outline)
				(anchor rect)
			)
			(primitives
				(gr_poly
					(pts {rect_xy(-5.05, 1.45, 5.05, 2.85)})
					(width 0)
					(fill yes)
				)
				(gr_poly
					(pts {rect_xy(-4.85, -5.15, 4.85, -1.45)})
					(width 0)
					(fill yes)
				)
			)
			(uuid "{u()}")
		)
"""]
    for y in ROWS:
        for x in COLS:
            pads.append(f"""		(pad "3" thru_hole circle
			(at {tx + x:g} {ty + y:g})
			(size 0.6 0.6)
			(drill 0.3)
			(layers "*.Cu")
			(net "D")
			(uuid "{u()}")
		)
""")
    for k in range(8):
        num, net = ("1", "G") if k == 0 else ("2", "S")
        pads.append(f"""		(pad "{num}" smd rect
			(at {tx - 4.2 + 1.2 * k:g} {PINS_Y:g})
			(size 0.8 2.8)
			(layers "F.Cu" "F.Mask")
			(net "{net}")
			(uuid "{u()}")
		)
""")
    return f"""	(footprint "attach_check:TOLL_like_ThermalVias"
		(layer "F.Cu")
		(uuid "{u()}")
		(at {FX:g} {FY:g})
		(property "Reference" "Q1"
			(at 0 -11 0)
			(layer "F.SilkS")
			(uuid "{u()}")
		)
		(property "Value" "TOLL_like"
			(at 0 11 0)
			(layer "F.Fab")
			(uuid "{u()}")
		)
{"".join(pads)}	)
"""


def zone(net, layer, x0, y0, x1, y1) -> str:
    xy = rect_xy(x0, y0, x1, y1)
    return f"""	(zone
		(net "{net}")
		(layer "{layer}")
		(uuid "{u()}")
		(hatch edge 0.5)
		(connect_pads yes
			(clearance 0.2)
		)
		(min_thickness 0.25)
		(fill yes
			(thermal_gap 0.5)
			(thermal_bridge_width 0.5)
		)
		(polygon
			(pts {xy})
		)
		(filled_polygon
			(layer "{layer}")
			(pts {xy})
		)
	)
"""


def board_text(fp_text: str | None = None, zones_text: str | None = None) -> str:
    tx, ty = FX + TAB[0], FY + TAB[1]
    if fp_text is None:
        fp_text = footprint()
    if zones_text is None:
        zones_text = zone("D", "F.Cu", tx - 7, ty - 5.8, tx + 7, ty + 5) + zone("D", "B.Cu", 1, 1, 39, 29)
    return f"""(kicad_pcb
	(version 20260206)
	(generator "kitherm_attach_pads_check")
	(generator_version "10.0")
	(general
		(thickness 1.6)
		(legacy_teardrops no)
	)
	(paper "A4")
	(layers
		(0 "F.Cu" signal)
		(2 "B.Cu" signal)
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(5 "F.SilkS" user "F.Silkscreen")
		(7 "B.SilkS" user "B.Silkscreen")
		(25 "Edge.Cuts" user)
		(35 "F.Fab" user)
	)
	(setup
		(stackup
			(layer "F.Mask"
				(type "Top Solder Mask")
				(thickness 0.01)
			)
			(layer "F.Cu"
				(type "copper")
				(thickness 0.035)
			)
			(layer "dielectric 1"
				(type "core")
				(thickness 1.51)
				(material "FR4")
				(epsilon_r 4.5)
				(loss_tangent 0.02)
			)
			(layer "B.Cu"
				(type "copper")
				(thickness 0.035)
			)
			(layer "B.Mask"
				(type "Bottom Solder Mask")
				(thickness 0.01)
			)
			(copper_finish "None")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
	)
	(net 0 "")
	(net 1 "D")
	(net 2 "G")
	(net 3 "S")
{fp_text}	(gr_rect
		(start 0 0)
		(end 40 30)
		(stroke
			(width 0.05)
			(type solid)
		)
		(fill no)
		(layer "Edge.Cuts")
		(uuid "{u()}")
	)
{zones_text}	(embedded_fonts no)
)
"""


def tab_pads(board):
    fp = board.footprint("Q1")
    return [pts for p in fp.pads if "F.Cu" in p.layers for pts in kicad.pad_polygons(p)]


def check_drop_contained():
    L = [(0, 0), (10, 0), (10, 2), (2, 2), (2, 10), (0, 10)]      # concave: an L
    inside = [(0.5, 0.5), (1.5, 0.5), (1.5, 1.5), (0.5, 1.5)]
    pokes = [(1, 1), (4, 1), (4, 4), (1, 4)]                      # bbox inside the L's, crosses its inner corner
    on_edge = [(0, 3), (1, 3), (1, 4), (0, 4)]                    # touches the L's outer edge: kept
    kept = model._drop_contained([inside, L, pokes, on_edge])
    assert kept == [L, pokes, on_edge], kept
    print("1. _drop_contained: inner square dropped; square poking out of the L and one on its edge kept: OK")


def check_helper(board):
    import gmsh
    pads = tab_pads(board)
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("board")
    occ = gmsh.model.occ

    def loop(pts, z):
        pp = [occ.addPoint(x, y, z) for x, y in pts]
        return occ.addCurveLoop([occ.addLine(pp[i], pp[(i + 1) % len(pp)]) for i in range(len(pp))])

    def poly_surface(pts, z, holes=(), snap=None):
        pts = [snap(p) if snap else p for p in pts]
        return occ.addPlaneSurface([loop(pts, z)] + [loop(h, z) for h in holes])

    def extrude(s, dz):
        return [e for e in occ.extrude([(2, s)], 0, 0, dz) if e[0] == 3]

    # "copper" vertices 1 nm off the tab's corners, as KiCad's are: the attach must snap onto them
    tab = pads[0]
    cxs = sorted({round(x + 1e-6, 9) for x, _ in tab})
    cys = sorted({round(y + 1e-6, 9) for _, y in tab})

    def snap(q):
        return (model._near(cxs, q[0]), model._near(cys, q[1]))

    def no_fallback(*a, **k):
        raise AssertionError("_pad_attach fell back to fusing in the board model")
    # (patched where _pad_attach calls it: kitherm/model/pads.py)
    merge_extrude, model.pads._merge_extrude = model.pads._merge_extrude, no_fallback
    ta = 0.05
    t = time.perf_counter()
    try:
        att, n_kept = model._pad_attach(gmsh, pads, 1.6, ta, poly_surface, extrude, snap)
    finally:
        model.pads._merge_extrude = merge_extrude
    dt = time.perf_counter() - t
    assert gmsh.model.getCurrent() == "board"
    area = sum(occ.getMass(*e) for e in att) / ta
    occ.synchronize()
    xs = {round(gmsh.model.getValue(0, p, [])[0], 9) for _, p in gmsh.model.getBoundary(att, recursive=True)}
    snapped = set(cxs) <= xs
    n_vol = len(gmsh.model.getEntities(3))
    faces = [(2, poly_surface(p, 5.0)) for p in pads]        # reference: plain 2D fuse of every shape
    ref, _ = occ.fuse(faces[:1], faces[1:])
    ref_area = sum(occ.getMass(*f) for f in ref if f[0] == 2)
    gmsh.finalize()
    print(f"2. _pad_attach: {len(pads)} shapes -> {n_kept} kept, {len(att)} solid(s), {area:.4f} mm² "
          f"(union {UNION_MM2:.4f}, 2D fuse of all {ref_area:.4f}) in {dt:.2f} s; "
          f"tab corners snapped onto the copper's vertices: {snapped}")
    assert len(pads) == 53 and n_kept == 53 - 28, (len(pads), n_kept)
    assert n_vol == len(att)              # nothing left over in the board model
    assert abs(area - UNION_MM2) < 1e-4 * UNION_MM2 and abs(ref_area - UNION_MM2) < 1e-6 * UNION_MM2
    assert snapped
    assert dt < 5.0


def check_union_hole():
    import gmsh
    frame = [[(0, 0), (10, 0), (10, 2), (0, 2)], [(0, 8), (10, 8), (10, 10), (0, 10)],
             [(0, 0), (2, 0), (2, 10), (0, 10)], [(8, 0), (10, 0), (10, 10), (8, 10)]]
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("board")
    out = model._union_polys(gmsh, frame)
    cur = gmsh.model.getCurrent()
    gmsh.finalize()
    (outer, holes), = out
    a_out, a_holes = abs(kicad.poly_area(outer)), [abs(kicad.poly_area(h)) for h in holes]
    print(f"2b. _union_polys on a frame of 4 pads: outer {a_out:g} mm², holes {a_holes} mm²")
    assert cur == "board" and abs(a_out - 100) < 1e-9 and len(holes) == 1 and abs(a_holes[0] - 36) < 1e-9


def check_build(board_file: Path, work: Path):
    pr = P.default_project(board_file)
    pr["_path"] = str(board_file.with_suffix(".thermal.json"))
    pr["output_dir"] = str(work / "out")
    pr["geometry"]["copper_source"] = "builtin"      # no kicad-cli needed
    b = kicad.load_board(board_file)
    pr["sources"] = [P.new_source(b.footprint("Q1"), "exposed_pad", 2.0)]
    assert pr["sources"][0]["contact"] == "pads"
    pr["mesh"] = dict(pr["mesh"], fine=0.3, copper=1.0, max=4.0)
    stamps = []

    def log(msg):
        stamps.append((time.perf_counter(), str(msg)))
        print("   ", msg)
    t0 = time.perf_counter()
    model.build(pr, work / "out", log=log, _use_cache=False)
    total = time.perf_counter() - t0
    t_cu = max(t for t, m in stamps if re.search(r"copper \S+: ", m))
    t_src = next(t for t, m in stamps if "heat sources:" in m)
    line = next(m for _, m in stamps if "Q1: attach on" in m)
    area = float(re.search(r", ([\d.]+) mm²", line).group(1))
    print(f"3. build: heat-source stage {t_src - t_cu:.1f} s, whole build {total:.1f} s; {line.split('] ')[-1]}")
    assert t_src - t_cu < HEAT_STAGE_MAX_S
    assert "28 inside larger pads left out" in line
    assert abs(area - UNION_MM2) < 0.01, area


def frame_footprint() -> str:
    """Four pads forming a 10 x 10 mm frame: their union has a 6 x 6 mm hole."""
    pads = []
    for x, y, w, h in ((0, -4, 10, 2), (0, 4, 10, 2), (-4, 0, 2, 10), (4, 0, 2, 10)):
        pads.append(f"""		(pad "3" smd rect
			(at {x:g} {y:g})
			(size {w:g} {h:g})
			(layers "F.Cu" "F.Mask")
			(net "D")
			(uuid "{u()}")
		)
""")
    return f"""	(footprint "attach_check:Frame_pads"
		(layer "F.Cu")
		(uuid "{u()}")
		(at {FX:g} {FY:g})
		(property "Reference" "Q1"
			(at 0 -7 0)
			(layer "F.SilkS")
			(uuid "{u()}")
		)
		(property "Value" "Frame"
			(at 0 7 0)
			(layer "F.Fab")
			(uuid "{u()}")
		)
{"".join(pads)}	)
"""


def check_hole_snap(work: Path):
    """In a real build, the hole of a merged outline snaps onto the copper's
    vertices like the outer loop. The copper's vertices are shifted 1 nm, as
    KiCad's sit about 1 nm off the board file's coordinates."""
    import gmsh
    board_file = work / "attach_hole_snap.kicad_pcb"
    board_file.write_text(board_text(frame_footprint(), zone("D", "B.Cu", 1, 1, 39, 29)))   # no F.Cu zone
    pr = P.default_project(board_file)
    pr["_path"] = str(board_file.with_suffix(".thermal.json"))
    pr["output_dir"] = str(work / "out_hole")
    pr["geometry"]["copper_source"] = "builtin"
    pr["sources"] = [P.new_source(kicad.load_board(board_file).footprint("Q1"), "exposed_pad", 2.0)]
    shifted, seen = {}, []
    plane_vertices, pad_attach = model._plane_vertices, model._pad_attach

    def shifted_vertices(gmsh_, dts, z):
        xs, ys = plane_vertices(gmsh_, dts, z)
        shifted["x"] = [round(x + 1e-6, 9) for x in xs]
        shifted["y"] = [round(y + 1e-6, 9) for y in ys]
        return shifted["x"], shifted["y"]

    def recording_attach(gmsh_, pads, z, dz, poly_surface, extrude, snap=None):
        solids, n = pad_attach(gmsh_, pads, z, dz, poly_surface, extrude, snap)
        gmsh_.model.occ.synchronize()
        seen.extend(tuple(gmsh_.model.getValue(0, p, [])[:2])
                    for _, p in gmsh_.model.getBoundary(solids, combined=False, recursive=True))
        seen.append(("area", sum(gmsh_.model.occ.getMass(*e) for e in solids) / abs(dz)))
        return solids, n

    class Stop(Exception):
        pass

    def log(msg):
        if "heat sources:" in str(msg):
            raise Stop
    # (patched where the box source calls them: kitherm/model/construct.py)
    model.construct._plane_vertices, model.construct._pad_attach = shifted_vertices, recording_attach
    try:
        model.build(pr, work / "out_hole", log=log, _use_cache=False)
    except Stop:
        pass
    finally:
        model.construct._plane_vertices, model.construct._pad_attach = plane_vertices, pad_attach
        if gmsh.isInitialized():
            gmsh.finalize()
    area = next(a for k, a in seen if k == "area")
    pts = {(round(x, 9), round(y, 9)) for x, y in seen if x != "area"}
    sx, sy = set(shifted["x"]), set(shifted["y"])
    off = sorted(p for p in pts if p[0] not in sx or p[1] not in sy)
    # the hole's corners: 3 mm from the frame's centre on both axes (the frame's centre is the
    # midpoint of its outer corners)
    xs_, ys_ = sorted({p[0] for p in pts}), sorted({p[1] for p in pts})
    cx, cy = (xs_[0] + xs_[-1]) / 2, (ys_[0] + ys_[-1]) / 2
    hole = [p for p in pts if abs(abs(p[0] - cx) - 3) < 1e-3 and abs(abs(p[1] - cy) - 3) < 1e-3]
    print(f"4. hole snapping in a build: attach {area:.4f} mm² (frame 100 - hole 36 = 64), {len(pts)} vertices, "
          f"{len(hole)} hole corners, {len(off)} off the copper's (shifted) vertices")
    assert abs(area - 64) < 1e-3, area
    assert len(hole) == 4, hole
    assert not off, f"vertices not snapped onto the copper: {off}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--work", type=Path, help="scratch folder for the board and the build (default: a temp dir)")
    ap.add_argument("--no-build", action="store_true", help="skip checks 3 and 4 (the board builds)")
    a = ap.parse_args()
    work = a.work or Path(tempfile.mkdtemp(prefix="attach_pads_check_"))
    work.mkdir(parents=True, exist_ok=True)
    board_file = work / "attach_pads_check.kicad_pcb"
    board_file.write_text(board_text())
    board = kicad.load_board(board_file)
    check_drop_contained()
    check_helper(board)
    check_union_hole()
    if not a.no_build:
        check_build(board_file, work)
        check_hole_snap(work)
    print("all checks passed")


if __name__ == "__main__":
    main()
