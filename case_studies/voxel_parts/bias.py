"""Where does the voxel method's 2-3 % over the mesh method come from? The
spokes board (make_fine_boards.py), stripped down step by step, solved by
both methods:

  full         the board as it is (thermal relief, natural convection + radiation)
  fixed_h      the same with a fixed h = 10 W/m2K everywhere, no radiation
  nocu_fixed   no copper at all (the part's whole underside on the laminate), fixed h, no radiation
  nocu_slab    as nocu_fixed, the part a plain slab: no attach layer

    python case_studies/voxel_parts/bias.py [variant ...] [--voxel-grid uniform conv_0p1 ...] [--no-mesh] [--mesh-fine 0.1 0.05]
    KITHERM_VOXEL_BACKEND=shim ...   (no GPU)

Results: results/bias.json. One run at a time.
"""
import argparse
import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from study import GRIDS  # noqa: E402

# convergence: fine cells under the part, laminate and part cells as thin (graded to 0.8 mm outside)
GRIDS.update({f"conv_{h:g}".replace(".", "p"): {"cell_mm": 0.8, "cell_part_mm": h, "dz_dielectric_mm": h, "dz_part_mm": h}
              for h in (0.1, 0.05, 0.025)})


def mesh_fine(f):
    """The mesh method with the per-part sizes off and size f next to the part (its own sizes
    near a part, "near 0.35 inside 0.25" here, do not follow the mesh card's sizes)."""
    return {"fine": f, "source": 2 * f, "copper": 0.1, "max": 0.8, "per_part": False}

FIXED = [{"name": "Fixed h", "type": "convection", "h_mode": "fixed", "h": 10.0, "emissivity": 0.0,
          "surfaces": ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges", "sources_top", "sources_sides"]}]


def variant(name):
    p = json.loads((HERE / "spokes.thermal.json").read_text())
    if name in ("fixed_h", "nocu_fixed", "nocu_slab"):
        p["boundaries"] = copy.deepcopy(FIXED)
    if name in ("nocu_fixed", "nocu_slab"):
        p["geometry"]["nets"] = {"mode": "custom", "list": ["NO_SUCH_NET"]}
        p["sources"][0]["contact"] = "body"
    if name == "nocu_slab":
        p["sources"][0]["attach"] = {"t": 0.0, "k": 58.0}
    p["output_dir"] = f"thermal_sim/bias_{name}"
    return p


def run(name, method, grid=None, fine=None):
    p = variant(name)
    p["method"] = method
    p["case"] = f"{method}_{grid or (f'fine_{fine:g}' if fine else 'adapt')}"
    if fine:
        p["mesh"] = mesh_fine(fine)
    if grid:
        p["voxel"] = dict(GRIDS[grid])
    tmp = HERE / f"_bias_{name}_{p['case']}.thermal.json"
    tmp.write_text(json.dumps(p, indent=1))
    log = HERE / "results" / "bias_logs" / f"{name}_{p['case']}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = (["run", str(tmp), "--method", "voxel"] if method == "voxel" else
           ["run", str(tmp)] if fine else ["adapt", str(tmp), "--passes", "3"])
    t0 = time.time()
    try:
        with open(log, "w") as fh:
            r = subprocess.run([sys.executable, "-u", "-m", "kitherm"] + cmd, cwd=ROOT, stdout=fh,
                               stderr=subprocess.STDOUT, text=True)
    finally:
        tmp.unlink()
    if r.returncode:
        raise SystemExit(f"{name} {p['case']} failed; see {log}")
    res = json.loads((HERE / p["output_dir"] / p["case"] / "results.json").read_text())
    s = res["sources"][0]
    out = dict(rise_K=round(s["rise_K"], 4), T_mean_C=round(s.get("T_mean_C") or 0, 4), seconds=round(time.time() - t0, 1),
               surfaces={k: dict(q=round(v["heat_out_W"], 5), T_mean=round(v.get("T_mean_C") or 0, 3))
                         for k, v in res["surfaces"].items()})
    if method == "mesh" and not fine:
        import mesh_refs
        out["further_K"] = mesh_refs.further(log)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variants", nargs="*", default=["full", "fixed_h", "nocu_fixed", "nocu_slab"])
    ap.add_argument("--voxel-grid", nargs="*", default=["uniform", "uniform_fine"])
    ap.add_argument("--no-mesh", action="store_true")
    ap.add_argument("--mesh-fine", nargs="*", type=float, default=[], help="also the mesh method at these sizes near the part (mm)")
    a = ap.parse_args()
    f = HERE / "results" / "bias.json"
    data = json.loads(f.read_text()) if f.exists() else {}
    tag = "cloud_shim" if os.environ.get("KITHERM_VOXEL_BACKEND") == "shim" else "gpu"
    for v in a.variants:
        d = data.setdefault(v, {})
        runs = (([] if a.no_mesh else [("mesh", None, None)]) + [("mesh", None, f) for f in a.mesh_fine]
                + [("voxel", g, None) for g in a.voxel_grid])
        for method, grid, fine in runs:
            key = (f"mesh_fine_{fine:g}" if fine else "mesh_adapt") if method == "mesh" else f"voxel_{grid}_{tag}"
            d[key] = run(v, method, grid, fine)
            f.write_text(json.dumps(data, indent=1) + "\n")
            print(f"{v:12s} {key:28s} rise {d[key]['rise_K']:.3f} K"
                  + (f" (+{d[key]['further_K']} K to come)" if d[key].get("further_K") else "")
                  + f"  {d[key]['seconds']} s", flush=True)


if __name__ == "__main__":
    main()
