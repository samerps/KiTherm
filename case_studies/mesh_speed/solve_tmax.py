"""Solve the mesh currently in a project's output folder with the production
solver (elmer.solve: SPARTA by default) and record Tmax per heat source.

    python case_studies/mesh_speed/solve_tmax.py <project.thermal.json> --label buck_uniform
        -> results/tmax_<label>.json

`--compare <label>` prints the per-part difference against an earlier result
(the 0.02 K acceptance check of the prototypes).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
RESULTS = HERE / "results"


def solve(project: str, label: str, case: str | None = None) -> dict:
    from kitherm import project as P, elmer, results
    proj = P.load(project)
    case = P.safe(case or proj.get("case") or "baseline")
    out = P.output_dir(proj)
    model = json.loads((out / "model.json").read_text())
    t = time.time()
    elmer.solve(proj, case, log=lambda m: print(m, flush=True))
    dt = time.time() - t
    r = results.Case(out, case).analyse()
    res = dict(label=label, solve_s=round(dt, 1), elements=model.get("elements"), nodes=model.get("nodes"),
               engine=r.get("engine"), energy_error_pct=r.get("energy_error_pct"),
               T_max={s["ref"]: round(s["T_max_C"], 4) for s in r["sources"]},
               rise={s["ref"]: round(s["rise_K"], 4) for s in r["sources"]})
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"tmax_{label}.json").write_text(json.dumps(res, indent=1))
    return res


def compare(a: dict, b: dict, tol: float = 0.02) -> dict:
    d = {k: round(a["T_max"][k] - b["T_max"][k], 4) for k in a["T_max"] if k in b["T_max"]}
    return dict(diff_K=d, max_abs_K=max(abs(v) for v in d.values()) if d else None,
                within=all(abs(v) <= tol for v in d.values()), tol_K=tol)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--label", required=True)
    ap.add_argument("--case")
    ap.add_argument("--compare")
    a = ap.parse_args()
    r = solve(a.project, a.label, a.case)
    print(json.dumps({k: r[k] for k in ("solve_s", "elements", "T_max")}))
    if a.compare:
        ref = json.loads((RESULTS / f"tmax_{a.compare}.json").read_text())
        c = compare(r, ref)
        r["compare"] = dict(c, against=a.compare)
        (RESULTS / f"tmax_{a.label}.json").write_text(json.dumps(r, indent=1))
        print(f"vs {a.compare}: {c}")


if __name__ == "__main__":
    main()
