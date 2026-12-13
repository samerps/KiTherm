"""Grid check: the voxel method's counterpart of the adaptive mesh.

The case is solved on the project's grid, then again with every cell size
(in-plane, dielectric, part, and the local refinement's when set) times
`factor` (1/sqrt(2) by default: about 2.8 x the cells a pass), until every
source's Tmax settles, by kitherm.adapt's rule: two passes in a row within
tolerance (0.5 % of the source's rise, at least 0.05 K), or from the third
refinement on, a change within tolerance and the rest predicted from the
last two changes (they shrink geometrically) within it too. A pass whose
grid would pass `max_cells` is not run.

Settings (project "solver" > "adapt", shared with the mesh method's
adaptive mesh): enabled, passes (3), tol_pct (0.5), tol_K (0.05), and for the
grid check grid_factor (0.7071) and max_cells (40 M).

The case folder holds the last (finest) pass; results.json gets "adapt"
(kind "grid": the history, the factor, the final cell sizes) for the Results
step. Later studies on the case read its grid from case.json.
"""
from __future__ import annotations

import copy
import json
import time

from .. import project as P

SCALED = ("cell_mm", "dz_dielectric_mm", "dz_part_mm", "cell_part_mm", "dz_part_max_mm")


def run(proj: dict, case: str | None = None, passes: int | None = None, log=print, solver=None) -> list[dict]:
    from .. import adapt as AD
    from . import solve as S
    cfg = (proj.get("solver") or {}).get("adapt") or {}
    passes = int(passes if passes is not None else cfg.get("passes", 3))
    tol_pct = float(cfg.get("tol_pct", 0.5))
    tol_K = float(cfg.get("tol_K", 0.05))
    factor = float(cfg.get("grid_factor", 0.5 ** 0.5))
    max_cells = float(cfg.get("max_cells", 40e6))
    if not 0.3 <= factor < 1.0:
        raise ValueError("grid_factor: between 0.3 and 1 (each pass multiplies the cell sizes by it)")
    if (proj.get("airflow") or {}).get("enabled"):
        raise RuntimeError("grid check: the voxel grid with the air simulated is not refined yet; "
                           "turn the grid check off (Solve step) or the airflow off")
    case = P.safe(case or proj.get("case") or "baseline")
    base = S.settings(proj)
    if solver is None or isinstance(solver, str):
        from .native import backend
        solver = backend(solver)
    history: list[dict] = []
    converged, stopped = False, None
    out = None
    for i in range(passes + 1):
        sizes = {k: base[k] * factor ** i for k in SCALED if k in base and base[k]}
        q = copy.deepcopy(proj)
        q["voxel"] = dict(q.get("voxel") or {}, **sizes)
        label = "the project's grid" if i == 0 else f"refinement {i}"
        log(f"=== grid check: pass {i} ({label}): cells {sizes['cell_mm']:.3g} mm in-plane, "
            f"{sizes['dz_dielectric_mm']:.3g} mm in the dielectric, {sizes['dz_part_mm']:.3g} mm in the parts ===")
        t0 = time.time()
        _, out = S.run(q, case, log=log, solver=solver)
        r_ = {s["ref"]: s for s in out["sources"]}
        row = dict(pass_=i, cells=out["cells"], active=out["active_cells"], grid=out["grid"],
                   sizes={k: round(v, 5) for k, v in sizes.items()}, solve_s=round(time.time() - t0, 1),
                   T_max={k: round(s["T_max_C"], 3) for k, s in r_.items()},
                   rise={k: round(s["rise_K"], 3) for k, s in r_.items()})
        tol = {k: max(tol_K, tol_pct / 100 * max(row["rise"].get(k, 0), 1e-9)) for k in row["T_max"]}
        done = False
        if history:
            prev = history[-1]
            d = {k: v - prev["T_max"].get(k, v) for k, v in row["T_max"].items()}
            row["change_K"] = round(max(abs(x) for x in d.values()), 4) if d else 0.0
            small = all(abs(dv) <= tol[k] for k, dv in d.items())
            row["small"] = small
            done = small and bool(prev.get("small"))
            rest = AD.remaining(history, row)
            if rest is not None:
                row["remaining_K"] = round(max(abs(x) for x in rest.values()), 4)
                if not done and small and len(history) >= 3 and all(abs(rest[k]) <= tol[k] for k in rest):
                    done = True
                    row["stopped_by"] = "predicted"
        history.append(row)
        # the history so far, kept with the case after every pass: a check stopped later still
        # says which passes it made (the case folder holds this pass's grid until the next one ends)
        _save(proj, case, dict(kind="grid", history=history, factor=factor, tol_pct=tol_pct, tol_K=tol_K,
                               converged=False, stopped=f"after pass {i}, before it settled",
                               cells=out["cells"], sizes=row["sizes"], partial=True))
        log(f"pass {i}: {row['active']:,} active cells, {row['solve_s']} s"
            + (f", Tmax changed {row['change_K']} K" if "change_K" in row else "")
            + (f" (further passes would move it about {row['remaining_K']} K more)" if "remaining_K" in row else "")
            + "; Tmax " + ", ".join(f"{k} {v:.2f} C" for k, v in row["T_max"].items()))
        if done:
            converged = True
            log(f"grid check: settled after {i} refinement pass(es)")
            break
        if i == passes:
            log(f"grid check: stopped after {passes} refinement pass(es) (not settled to {tol_pct} % / {tol_K} K)")
            break
        grow = (1 / factor) ** 3
        if row["cells"] * grow > max_cells:
            stopped = f"the next grid would hold about {row['cells'] * grow / 1e6:.0f} M cells (max_cells {max_cells / 1e6:.0f} M)"
            log(f"grid check: stopped: {stopped}")
            break
    summary = dict(kind="grid", history=history, factor=factor, tol_pct=tol_pct, tol_K=tol_K, converged=converged,
                   stopped=stopped, cells=out["cells"] if out else None, sizes=history[-1]["sizes"] if history else None)
    _save(proj, case, summary)
    return history


def _save(proj: dict, case: str, summary: dict):
    """adapt.json and results.json["adapt"] of the case folder."""
    d = P.output_dir(proj) / case
    (d / "adapt.json").write_text(json.dumps(summary, indent=1))
    f = d / "results.json"
    res = json.loads(f.read_text())
    res["adapt"] = summary
    f.write_text(json.dumps(res, indent=1))
