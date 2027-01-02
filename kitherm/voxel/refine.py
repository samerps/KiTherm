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
        solver = backend(solver if isinstance(solver, str) else (proj.get("voxel") or {}).get("backend", "auto"),
                         opencl_device=(proj.get("voxel") or {}).get("opencl_device"))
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


# ------------------------------------------------------------------ the check of one size
CHECK_FACTORS = (1.5, 0.75)        # coarser and finer than the project's grid
CHECK_TOL_PCT = 1.0                # fine when the finer grid moves every source's Tmax by at most this % of its rise


def estimate(tc, t0, tf):
    """(the grid error of T(h), how it was found, steady) from Tmax on cells x 1.5 (tc),
    x 1 (t0) and x 0.75 (tf): the change to the finer grid, t0 - tf. On boards
    the answer does not converge smoothly with the cell size: it jumps up and down
    by about as much as the error itself, as copper edges fall on one side of a
    cell face or the other (case_studies/voxel_autosize: spokes, a narrow track,
    a DPAK). Richardson extrapolation from three such grids over- or under-shoots
    by several times; the change to the next finer grid is about the size of the
    error left, so that is what is reported. steady: the coarser grid's change is
    larger and of the same sign (the answer is settling, not jumping)."""
    d_f, d_c = t0 - tf, tc - t0
    steady = d_f * d_c > 0 and abs(d_c) >= abs(d_f)
    return d_f, "change to the finer grid", steady


def check(proj: dict, case: str | None = None, factors=CHECK_FACTORS, tol_pct=CHECK_TOL_PCT, log=print,
          solver=None) -> dict:
    """Is the project's grid fine enough? Solve the case on grids with every cell
    size x factors[0] (coarser) and x factors[1] (finer), then on the project's own
    grid (last, so the case folder holds it). A source is fine when the finer
    grid moves its Tmax by at most tol_pct of its rise (estimate()).
    results.json gets "grid_check"."""
    from . import solve as S
    if (proj.get("airflow") or {}).get("enabled"):
        raise RuntimeError("grid check: the voxel grid with the air simulated is not checked yet; turn the airflow off")
    case = P.safe(case or proj.get("case") or "baseline")
    base = S.settings(proj, log=log)
    auto = base.get("auto")
    if solver is None or isinstance(solver, str):
        from .native import backend
        solver = backend(solver if isinstance(solver, str) else (proj.get("voxel") or {}).get("backend", "auto"),
                         opencl_device=(proj.get("voxel") or {}).get("opencl_device"))
    a, b = factors
    rows = {}
    for f in (a, b, 1.0):
        sizes = {k: base[k] * f for k in SCALED if k in base and base[k]}
        q = copy.deepcopy(proj)
        q["voxel"] = dict(q.get("voxel") or {}, **sizes)
        what = "the project's grid" if f == 1.0 else f"cells x {f:g}"
        log(f"=== grid check: {what}: cells {sizes['cell_mm']:.3g} mm in-plane, {sizes['dz_dielectric_mm']:.3g} mm in the "
            f"dielectric, {sizes['dz_part_mm']:.3g} mm in the parts ===")
        t0 = time.time()
        if f == 1.0:
            q["voxel"] = dict(proj.get("voxel") or {})   # as the project has it (auto stays auto)
        _, out = S.run(q, case, log=log, solver=solver)
        rows[f] = dict(factor=f, cells=out["cells"], active=out["active_cells"], grid=out["grid"],
                       sizes={k: round(v, 5) for k, v in sizes.items()}, solve_s=round(time.time() - t0, 1),
                       T_max={s["ref"]: round(s["T_max_C"], 3) for s in out["sources"]},
                       rise={s["ref"]: round(s["rise_K"], 3) for s in out["sources"]})
    srcs = []
    for ref, t0_ in rows[1.0]["T_max"].items():
        tc, tf = rows[a]["T_max"].get(ref, t0_), rows[b]["T_max"].get(ref, t0_)
        err, how, steady = estimate(tc, t0_, tf)
        rise = rows[1.0]["rise"].get(ref) or 0.0
        pct = 100 * err / rise if rise > 1e-9 else 0.0
        srcs.append(dict(ref=ref, T_coarse=tc, T=t0_, T_fine=tf, rise=rise, error_K=round(err, 3), error_pct=round(pct, 2),
                         how=how, steady=steady, ok=abs(pct) <= tol_pct))
    ok = all(s["ok"] for s in srcs)
    worst = max(srcs, key=lambda s: abs(s["error_pct"])) if srcs else None
    summary = dict(kind="sizes", factors=[a, b], tol_pct=tol_pct, ok=ok, cell_mm=base["cell_mm"],
                   auto=bool(auto), sizes={k: base[k] for k in SCALED if k in base and base[k]},
                   rows=[rows[a], rows[1.0], rows[b]], sources=srcs,
                   seconds=round(sum(r["solve_s"] for r in rows.values()), 1))
    for s in srcs:
        log(f"{s['ref']}: Tmax {s['T_coarse']:.2f} / {s['T']:.2f} / {s['T_fine']:.2f} C (cells x {a:g} / x 1 / x {b:g}); "
            f"the finer grid moves it {-s['error_K']:+.2f} K ({-s['error_pct']:+.1f} % of the rise"
            + ("" if s["steady"] else "; the three grids jump rather than settle") + ")")
    if worst:
        log(f"grid check: {'fine' if ok else 'too coarse'}: the finer grid moves {worst['ref']}'s Tmax most, by "
            f"{abs(worst['error_pct']):.1f} % of its rise (limit {tol_pct:g} %)")
    d = P.output_dir(proj) / case
    (d / "grid_check.json").write_text(json.dumps(summary, indent=1))
    f_ = d / "results.json"
    res = json.loads(f_.read_text())
    res["grid_check"] = summary
    f_.write_text(json.dumps(res, indent=1))
    return summary
