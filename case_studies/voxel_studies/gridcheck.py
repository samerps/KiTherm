"""The grid check (`kitherm adapt` on a voxel project) on the buck board.

    python case_studies/voxel_studies/gridcheck.py [--cell 1.0] [--passes 2] [--tag _shim]

Natural convection + radiation, built-in copper, starting from --cell mm
in-plane cells; each pass multiplies every cell size by 1/sqrt(2). Writes
results_gridcheck<tag>.json (the pass history) next to this file.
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


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=str(Path(tempfile.gettempdir()) / "kitherm_voxel_gridcheck"))
    ap.add_argument("--cell", type=float, default=1.0)
    ap.add_argument("--passes", type=int, default=2)
    ap.add_argument("--tag", default="")
    a = ap.parse_args(argv)
    from kitherm import project as P
    from kitherm.voxel import refine
    work = Path(a.work).resolve()
    if not (work / "buck_dcdc.thermal.json").exists():
        shutil.copytree(ROOT / "examples" / "buck_dcdc", work, ignore=shutil.ignore_patterns("thermal_sim"),
                        dirs_exist_ok=True)
    pp = work / "buck_dcdc.thermal.json"
    d = json.loads(pp.read_text())
    d["geometry"]["copper_source"] = "builtin"
    d.update(method="voxel", voxel={"cell_mm": a.cell})
    pp.write_text(json.dumps(d, indent=1))
    proj = P.load(pp)
    t0 = time.time()
    hist = refine.run(proj, "grid", passes=a.passes, log=lambda m: print("  |", m, flush=True))
    res = json.loads((P.output_dir(proj) / "grid" / "results.json").read_text())
    out = dict(start_cell_mm=a.cell, passes=a.passes, total_s=round(time.time() - t0, 1), backend=res.get("gpu"),
               machine=f"{platform.system()} {platform.machine()}", converged=res["adapt"]["converged"],
               history=hist)
    f = HERE / f"results_gridcheck{a.tag}.json"
    f.write_text(json.dumps(out, indent=1))
    print("wrote", f)


if __name__ == "__main__":
    main()
