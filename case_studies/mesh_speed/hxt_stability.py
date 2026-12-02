"""Is HXT stable? N cached buck_dcdc builds per (Gmsh, 3D algorithm), one at
a time, each in its own process; records exit codes (134 / -6 = heap
corruption abort, -11 = segfault), times and tet counts.

    python case_studies/mesh_speed/hxt_stability.py <project> --out-dir <dir> --runs 5 \
        --variant g415_hxt:KT_ALGO3D=hxt \
        --variant g50_hxt:KT_ALGO3D=hxt,KT_STUDY_GMSH=/path/to/gmsh-git-Linux64-sdk/lib
        -> results/hxt_stability.json (merged with earlier variants)

Each run is a profile_build.py run (results/stab_<variant>_<i>.json). The
volume-mesher fallback in model.py would hide an HXT failure that raises, so
the log is also checked for "volume mesher raised" / "produced no tetrahedra".
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--variant", action="append", required=True, help="name:K=V,K=V")
    a = ap.parse_args()
    f = RES / "hxt_stability.json"
    allres = json.loads(f.read_text()) if f.exists() else {}
    for var in a.variant:
        name, _, envs = var.partition(":")
        rows = []
        for i in range(a.runs):
            label = f"stab_{name}_{i}"
            cmd = [sys.executable, str(HERE / "profile_build.py"), a.project, "--label", label, "--out-dir", a.out_dir]
            for kv in filter(None, envs.split(",")):
                cmd += ["--env", kv]
            subprocess.run(cmd)
            r = json.loads((RES / f"{label}.json").read_text())
            log = "\n".join(m for _, m in r.get("logs", []))
            rows.append(dict(run=i, returncode=r.get("returncode"), wall_s=r.get("wall_s") or r.get("wall_parent_s"),
                             elements=r.get("elements"), gmsh=r.get("gmsh_version"),
                             fallback="volume mesher raised" in log or "produced no tetrahedra" in log,
                             error=r.get("error")))
            print(name, rows[-1], flush=True)
        ok = [x for x in rows if x["returncode"] == 0 and not x["fallback"]]
        allres[name] = dict(env=envs, runs=rows, clean=len(ok), crashed=sum(x["returncode"] not in (0, None) for x in rows),
                            fell_back=sum(x["fallback"] for x in rows),
                            median_s=sorted(x["wall_s"] for x in ok)[len(ok) // 2] if ok else None)
        f.write_text(json.dumps(allres, indent=1))


if __name__ == "__main__":
    main()
