"""Regression check: the coupling matrix reproduces its case at the case's own
powers when radiation is on.

    python case_studies/coupling_radiation/check.py [--engine own|elmer] [--work DIR] [--contrast]

A small generated board (30 x 20 mm, 2 layers, 1.6 mm FR4, 1 oz copper)
carries two box-part heat sources, Q1 at 1 W and Q2 at 0.5 W, each on its own
top copper island, with a full copper pour on the bottom. Every surface
(board top, bottom, edges, the parts' tops and sides) loses heat to 25 C air.
Three cases on one mesh (only the boundaries change):

  rad      h 10 W/m2K and radiation, emissivity 0.9
  natrad   natural convection (h_mode "natural") and radiation, emissivity 0.9
  conv     h 10 W/m2K, no radiation (the control: exactly linear anyway)

Each case is solved, then analysis.coupling runs one solve per source at 1 W
with radiation (and natural h) linearised at the case's temperatures. The
check is that the superposed fields at the case's own powers reproduce the
solved Tmax within 0.1 K (coupling["check"]["max_diff_K"]).

--contrast also runs the coupling with radiation left non-linear in the unit
solves (the behaviour before the fix), to show what the linearisation fixes.

Results: results_<engine>.json next to this file. Exit code 1 on a failure.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

ORIGIN = (100.0, 100.0)               # board centre in KiCad coordinates (mm)
BOARD = (-15.0, -10.0, 15.0, 10.0)
THICK, CU = 1.6, 0.035
PARTS = {"Q1": (-7.0, 0.0, 1.0), "Q2": (7.0, 0.0, 0.5)}     # ref: x, y (mm, from the centre), W
PAD = (5.0, 5.0)                      # exposed pad under each part (mm)
ISLAND = (12.0, 16.0)                 # top copper island around each part (mm)
TOL_K = 0.1
CASES = ("rad", "natrad", "conv")
SURFACES = ["top", "bottom_cu", "bottom_bare", "edges", "sources_top", "sources_sides"]


def _u():
    return str(uuid.uuid4())


def _rect_pts(cx, cy, w, h):
    ox, oy = ORIGIN
    x0, y0, x1, y1 = cx - w / 2 + ox, cy - h / 2 + oy, cx + w / 2 + ox, cy + h / 2 + oy
    return f"(xy {x0:.4f} {y0:.4f}) (xy {x1:.4f} {y0:.4f}) (xy {x1:.4f} {y1:.4f}) (xy {x0:.4f} {y1:.4f})"


def _zone(net, layer, pts):
    return f"""	(zone
		(net "{net}")
		(layer "{layer}")
		(uuid "{_u()}")
		(hatch edge 0.5)
		(connect_pads yes (clearance 0.2))
		(min_thickness 0.2)
		(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3))
		(polygon (pts {pts}))
		(filled_polygon (layer "{layer}") (pts {pts}))
	)
"""


def _footprint(ref, x, y):
    ox, oy = ORIGIN
    return f"""	(footprint "KiTherm:PowerPad_5x5"
		(layer "F.Cu")
		(uuid "{_u()}")
		(at {x + ox:.4f} {y + oy:.4f})
		(descr "generated: one 5 x 5 mm exposed pad")
		(property "Reference" "{ref}"
			(at 0 -4 0)
			(layer "F.SilkS")
			(effects (font (size 1 1) (thickness 0.15)))
		)
		(property "Value" "PWR"
			(at 0 4 0)
			(layer "F.Fab")
			(effects (font (size 1 1) (thickness 0.15)))
		)
		(attr smd)
		(pad "1" smd rect
			(at 0 0)
			(size {PAD[0]:.4f} {PAD[1]:.4f})
			(layers "F.Cu" "F.Mask" "F.Paste")
			(net "N_{ref}")
			(uuid "{_u()}")
		)
		(fp_rect
			(start {-PAD[0] / 2:.4f} {-PAD[1] / 2:.4f})
			(end {PAD[0] / 2:.4f} {PAD[1] / 2:.4f})
			(stroke (width 0.1) (type solid))
			(fill no)
			(layer "F.Fab")
			(uuid "{_u()}")
		)
	)
"""


def board_text() -> str:
    ox, oy = ORIGIN
    x0, y0, x1, y1 = BOARD
    fps = "".join(_footprint(r, x, y) for r, (x, y, _) in PARTS.items())
    zones = "".join(_zone(f"N_{r}", "F.Cu", _rect_pts(x, y, *ISLAND)) for r, (x, y, _) in PARTS.items())
    zones += _zone("GND", "B.Cu", _rect_pts(0, 0, x1 - x0 - 1, y1 - y0 - 1))
    return f"""(kicad_pcb
	(version 20260206)
	(generator "kitherm_coupling_radiation_check")
	(generator_version "10.0")
	(general (thickness {THICK}) (legacy_teardrops no))
	(paper "A4")
	(title_block (title "Coupling with radiation: two 5 x 5 mm pads on a 30 x 20 mm board"))
	(layers
		(0 "F.Cu" signal)
		(2 "B.Cu" signal)
		(13 "F.Paste" user)
		(15 "B.Paste" user)
		(5 "F.SilkS" user "F.Silkscreen")
		(7 "B.SilkS" user "B.Silkscreen")
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(25 "Edge.Cuts" user)
		(31 "F.CrtYd" user "F.Courtyard")
		(29 "B.CrtYd" user "B.Courtyard")
		(35 "F.Fab" user)
		(33 "B.Fab" user)
	)
	(setup
		(stackup
			(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
			(layer "F.Cu" (type "copper") (thickness {CU}))
			(layer "dielectric 1" (type "core") (thickness {THICK - 2 * CU:.4f}) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "B.Cu" (type "copper") (thickness {CU}))
			(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
			(copper_finish "None")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
	)
{fps}	(gr_rect
		(start {x0 + ox:.4f} {y0 + oy:.4f})
		(end {x1 + ox:.4f} {y1 + oy:.4f})
		(stroke (width 0.05) (type solid))
		(fill no)
		(layer "Edge.Cuts")
		(uuid "{_u()}")
	)
{zones}	(embedded_fonts no)
)
"""


def boundaries(kind: str) -> list[dict]:
    if kind == "rad":
        return [dict(name="air", type="convection", h=10.0, T=25.0, emissivity=0.9, surfaces=SURFACES)]
    if kind == "natrad":
        return [dict(name="still air", type="convection", h_mode="natural", h=0.0, T=25.0, emissivity=0.9,
                     surfaces=SURFACES)]
    return [dict(name="air", type="convection", h=10.0, T=25.0, emissivity=0.0, surfaces=SURFACES)]


def project(board_file: Path, work: Path, engine: str) -> dict:
    from kitherm import project as P
    proj = P.default_project(board_file)
    proj["_path"] = str(work / "check.thermal.json")
    proj["output_dir"] = str(work / f"thermal_sim_{engine}")
    proj["materials"].update({"dielectric_k": {"dielectric 1": 0.3}})
    proj["geometry"].update(copper_source="builtin", solder_mask="none", include_vias=False)
    B = P.load_board(proj)
    srcs = []
    for ref, (_, _, w) in PARTS.items():
        s = P.new_source(B.footprint(ref), "custom", w)
        s["body"].update(w=PAD[0], h=PAD[1], cx=0.0, cy=0.0, t=1.0, k=20.0)
        s["contact"] = "pads"
        s["attach"] = {"t": 0.05, "k": 58.0}
        srcs.append(s)
    proj["sources"] = srcs
    proj["boundaries"] = boundaries("rad")
    proj["ambient_C"] = 25.0
    proj["mesh"] = {"fine": 0.25, "copper": 0.6, "max": 2.5}
    proj["solver"] = {"linear_tolerance": "auto", "engine": engine}
    return proj


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--engine", default="own", choices=("own", "elmer"))
    ap.add_argument("--work", default=str(Path(tempfile.gettempdir()) / "kitherm_coupling_radiation"),
                    help="scratch folder (board, mesh, cases)")
    ap.add_argument("--contrast", action="store_true", help="also run the coupling without the linearisation")
    ap.add_argument("--cases", default=",".join(CASES))
    a = ap.parse_args(argv)
    from kitherm import analysis, elmer, model
    from kitherm import project as P
    from kitherm.results import Case
    work = Path(a.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    board = work / "check.kicad_pcb"
    board.write_text(board_text())
    proj = project(board, work, a.engine)
    errs = P.validate(proj)
    if errs:
        sys.exit("project problems: " + "; ".join(errs))
    log = lambda m: None                                  # noqa: E731
    t0 = time.time()
    model.build(proj, log=log)
    out = dict(engine=a.engine, tolerance_K=TOL_K, board=dict(size_mm=[30, 20], parts={r: w for r, (_, _, w) in PARTS.items()}),
               mesh_s=round(time.time() - t0, 1), cases={})
    ok = True
    for kind in a.cases.split(","):
        q = dict(proj, boundaries=boundaries(kind))
        t1 = time.time()
        elmer.solve(q, kind, log=log)
        res = Case(P.output_dir(q), kind).analyse()
        cp = analysis.coupling(q, kind, log=log)
        r = dict(Tmax_C={s["ref"]: round(s["T_max_C"], 3) for s in res["sources"]},
                 whatif_Tmax_C={s["ref"]: round(s["T_max_C"], 3) for s in cp["check"]["sources"]},
                 max_diff_K=cp["check"]["max_diff_K"], theta_K_per_W=cp["theta"],
                 radiation=cp["radiation"], natural=cp["natural"], seconds=round(time.time() - t1, 1))
        if a.contrast and cp["radiation"]:
            old = analysis.coupling(q, kind, log=log, linearise_radiation=False)
            r["unlinearised"] = dict(max_diff_K=old["check"]["max_diff_K"],
                                     whatif_Tmax_C={s["ref"]: round(s["T_max_C"], 3) for s in old["check"]["sources"]})
            analysis.coupling(q, kind, log=log)           # leave the linearised result stored
        passed = r["max_diff_K"] is not None and r["max_diff_K"] < TOL_K
        r["pass"] = passed
        ok &= passed
        out["cases"][kind] = r
        print(f"{kind:7s} solved Tmax {r['Tmax_C']}  what-if {r['whatif_Tmax_C']}  "
              f"max diff {r['max_diff_K']:.4f} K  {'PASS' if passed else 'FAIL'}"
              + (f"  (unlinearised: {r['unlinearised']['max_diff_K']:.3f} K)" if "unlinearised" in r else ""),
              flush=True)
    out["pass"] = ok
    (HERE / f"results_{a.engine}.json").write_text(json.dumps(out, indent=1) + "\n")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
