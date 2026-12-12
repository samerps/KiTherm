"""The buck with Q2 as a real part, on the voxel grid: the STEP model's
moulding and lead frame, plus KiTherm's default die and die attach.

    python voxel_gpu_part.py --step TDSON-8-1.step [--h 0.2] [--dz-part 0.1] [--save project.json]

The STEP file is KiCad's Package_TO_SOT_SMD/TDSON-8-1.step. KiTherm reads it
with Gmsh once and caches the solids; --save writes the project for a KiTherm
run of the same model (python -m kitherm adapt project.json --passes 3).
"""
import argparse
import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(REPO), str(HERE)]
PROJECT = REPO / "examples/buck_dcdc/buck_dcdc.thermal.json"
SPLIT = {"1": ["d2d1c7"], "die": {}}             # the silver faces are the lead frame; {} = KiTherm's default die


def body_model(proj, step, ref="Q2"):
    """KiTherm's suggested roles and materials for the part, all its power in the die."""
    from kitherm import parts3d as X, project as P
    info = X.part_info(proj, ref, str(step), split=SPLIT, log=lambda *a: None)
    if not info["ok"]:
        raise SystemExit(f"{step}: cannot be read ({info['note']})")
    power = float(next(s for s in proj["sources"] if s["ref"] == ref)["power"])
    solids = []
    for r in info["rows"]:
        g = info["suggest"][r["id"]]
        k = P.MATERIALS[g["material"]]
        k = k["k"] if isinstance(k, dict) else k[0] if isinstance(k, (list, tuple)) else k
        solids.append(dict(id=r["id"], name=r["name"], rgb=r["rgb"], volume_mm3=r["volume"], role=g["role"],
                           material=g["material"], k=float(k), power=power if g["role"] == "source" else 0.0))
    return dict(enabled=True, file=str(step), split=SPLIT, solids=solids, path="")


def with_part(proj, bm, ref="Q2"):
    proj = copy.deepcopy(proj)
    next(s for s in proj["sources"] if s["ref"] == ref)["body_model"] = bm
    return proj


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", required=True)
    ap.add_argument("--h", type=float, default=0.2, help="cell width (mm)")
    ap.add_argument("--dz-part", type=float, default=0.1, help="cell height inside the parts (mm)")
    ap.add_argument("--solver", default="native", help="native (Metal) or direct / native-shim (CPU)")
    ap.add_argument("--save", help="write the project with the part here (beside a copy of the board)")
    a = ap.parse_args()
    from kitherm import project as P
    from voxel import drive
    base = P.load(str(PROJECT))
    bm = body_model(base, Path(a.step).resolve())
    if a.save:
        Path(a.save).write_text(json.dumps(with_part(json.loads(PROJECT.read_text()), bm), indent=1))
    res, _, _ = drive.solve_project(with_part(base, bm), h=a.h * 1e-3, solver=a.solver, tol=1e-8, log=lambda *x: None,
                                    raster_kw=dict(dz_body=a.dz_part * 1e-3))
    print(f"{res['cells']} cells, {res['total_s']:.1f} s")
    for ref, s in res["sources"].items():
        print(f"{ref}: Tmax {s['T_max_C']:.2f} °C")
        for i, v in s.get("solids", {}).items():
            print(f"    {i}: {v['volume_mm3']:.3f} mm3, max {v['T_max_C']:.2f} °C, mean {v['T_mean_C']:.2f} °C")


if __name__ == "__main__":
    main()
