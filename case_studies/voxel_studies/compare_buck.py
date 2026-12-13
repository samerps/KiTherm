"""The studies on the 4-layer buck DC-DC board (examples/buck_dcdc): mesh vs voxel.

    python case_studies/voxel_studies/compare_buck.py --method mesh  [--work DIR]
    python case_studies/voxel_studies/compare_buck.py --method voxel [--work DIR] [--cell 0.2]

Natural convection + radiation (the example's own boundary), copper from
KiTherm's built-in reader in both methods. Solves the case, then the
coupling matrix, the thermal network and the heat paths; writes
results_buck_<method>.json next to this file (times included). One method a
run, so the mesh side can run in the cloud and the voxel side on a Mac GPU.
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--method", choices=("mesh", "voxel"), required=True)
    ap.add_argument("--work", default=str(Path(tempfile.gettempdir()) / "kitherm_voxel_studies_buck"))
    ap.add_argument("--cell", type=float, default=0.2)
    ap.add_argument("--tag", default="")
    a = ap.parse_args(argv)
    from compare_small import summary
    from kitherm import analysis as A, elmer, model, project as P
    work = Path(a.work).resolve() / a.method
    if not (work / "buck_dcdc.thermal.json").exists():
        shutil.copytree(ROOT / "examples" / "buck_dcdc", work, ignore=shutil.ignore_patterns("thermal_sim"),
                        dirs_exist_ok=True)
    pp = work / "buck_dcdc.thermal.json"
    d = json.loads(pp.read_text())
    d["geometry"]["copper_source"] = "builtin"
    if a.method == "voxel":
        d.update(method="voxel", voxel={"cell_mm": a.cell})
    pp.write_text(json.dumps(d, indent=1))
    proj = P.load(pp)
    log = lambda m: print("  |", m, flush=True)
    t0 = time.time()
    if a.method == "mesh":
        model.build(proj, log=lambda m: None)
        tb = time.time() - t0
        elmer.solve(proj, "base", log=lambda m: None)
    else:
        from kitherm.voxel.solve import run
        tb = 0.0
        run(proj, "base", log=lambda m: None)
    ts = time.time() - t0
    res = A._case(proj, "base").analyse()
    t = time.time()
    cp = A.coupling(proj, "base", log=log)
    tc = time.time() - t
    nw = A.network(proj, "base", log=log)
    tn = time.time() - t - tc
    hp = A.heatpaths(proj, "base")
    th = time.time() - t - tc - tn
    out = dict(summary(cp, nw, hp, res), method=a.method, cell_mm=a.cell if a.method == "voxel" else None,
               size=res.get("elements") or res.get("active_cells"), build_s=round(tb, 1), solve_s=round(ts, 1),
               coupling_s=round(tc, 1), network_s=round(tn, 1), heatpaths_s=round(th, 1),
               machine=f"{platform.system()} {platform.machine()}",
               backend=res.get("gpu") if a.method == "voxel" else "own")
    f = HERE / f"results_buck_{a.method}{a.tag}.json"
    f.write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("T_max_C", "check_K", "solve_s", "coupling_s", "network_s")}, indent=1))
    print("wrote", f)


if __name__ == "__main__":
    main()
