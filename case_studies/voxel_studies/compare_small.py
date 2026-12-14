"""The studies on the voxel grid against the mesh method, on a small board.

    python case_studies/voxel_studies/compare_small.py [--work DIR] [--cell 0.25]

The two-pad board of case_studies/coupling_radiation (30 x 20 mm, 2 layers,
two 5 x 5 mm box parts on their own copper islands, Q1 1 W, Q2 0.5 W) with
three boundary sets: h 10 + radiation (rad), natural h + radiation (natrad)
and a 50 C cold plate under h 10 + radiation on top (fixed). For each, the
case is solved with the mesh method (Gmsh + KiTherm's own solver) and with
the voxel method, then both run the coupling matrix, the thermal network and
the heat paths. Writes results_small.json next to this file.

Without a GPU, KITHERM_VOXEL_BACKEND=shim runs the voxel kernels on the CPU
(same numbers, slower).
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "case_studies" / "coupling_radiation"))

FIXED = [dict(name="plate", type="fixed", T=50.0, surfaces=["bottom_cu", "bottom_bare"]),
         dict(name="air", type="convection", h=10.0, T=25.0, emissivity=0.9,
              surfaces=["top", "edges", "sources_top", "sources_sides"])]


def summary(cp, nw, hp, res):
    out = dict(T_max_C={s["ref"]: s["T_max_C"] for s in res["sources"]},
               theta=cp["theta"], check_K=cp["check"]["max_diff_K"],
               network={r: dict(R_ja=s["elements"]["R_ja"],
                                series={e["key"]: e["R"] for e in s["elements"]["series"]},
                                Q_down_share=s["elements"]["Q_down_share"],
                                Tj=s["unit"]["Tj"], Tc=s["unit"]["Tc"], Tb=s["unit"]["Tb"], Tx=s["unit"]["Tx"])
                        for r, s in nw["sources"].items()},
               heatpaths={l["name"]: dict(down_W=l["down_W"], by=l["by"]) for l in hp["layers"]},
               boundaries={b["name"]: b["heat_out_W"] for b in res["boundaries"]})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=str(Path(tempfile.gettempdir()) / "kitherm_voxel_studies_small"))
    ap.add_argument("--cell", type=float, default=0.25, help="voxel in-plane cell (mm)")
    ap.add_argument("--cases", default="rad,natrad,fixed")
    ap.add_argument("--mesh", default="", help="mesh sizes fine,copper,max (mm); default the check's 0.25,0.6,2.5")
    ap.add_argument("--dz", type=float, default=0.1, help="voxel dielectric and part cell height (mm)")
    ap.add_argument("--out", default="results_small.json")
    a = ap.parse_args(argv)
    import check as C
    from kitherm import analysis as A, elmer, model, project as P
    from kitherm.voxel.solve import run as vrun
    work = Path(a.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    board = work / "check.kicad_pcb"
    board.write_text(C.board_text())
    mesh = C.project(board, work, "own")
    if a.mesh:
        f, c_, m_ = (float(v) for v in a.mesh.split(","))
        mesh["mesh"] = {"fine": f, "copper": c_, "max": m_}
    t = time.time()
    model.build(mesh, log=lambda m: None)
    print(f"mesh built in {time.time() - t:.0f} s")
    vox = copy.deepcopy(mesh)
    vox.update(method="voxel", voxel={"cell_mm": a.cell, "dz_part_mm": a.dz, "dz_dielectric_mm": a.dz},
               output_dir=str(work / "thermal_sim_voxel"))
    out = {"cell_mm": a.cell, "dz_mm": a.dz, "mesh": mesh["mesh"], "cases": {}}
    for kind in a.cases.split(","):
        bcs = FIXED if kind == "fixed" else C.boundaries(kind)
        row = {}
        for name, proj in (("mesh", mesh), ("voxel", vox)):
            q = dict(proj, boundaries=bcs)
            t = time.time()
            if name == "mesh":
                elmer.solve(q, kind, log=lambda m: None)
            else:
                vrun(q, kind, log=lambda m: None)
            ts = time.time() - t
            res = A._case(q, kind).analyse()
            t = time.time()
            cp = A.coupling(q, kind, log=lambda m: None)
            nw = A.network(q, kind, log=lambda m: None)
            hp = A.heatpaths(q, kind)
            row[name] = dict(summary(cp, nw, hp, res), solve_s=round(ts, 1), studies_s=round(time.time() - t, 1))
            print(kind, name, json.dumps(row[name]["T_max_C"]), "Rja", {r: round(v["R_ja"], 2) for r, v in row[name]["network"].items()},
                  flush=True)
        out["cases"][kind] = row
    (HERE / a.out).write_text(json.dumps(out, indent=1))
    print("wrote", HERE / a.out)


if __name__ == "__main__":
    main()
