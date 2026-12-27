"""Adaptive mesh refinement: solve, estimate where the mesh is too coarse
(or needlessly fine), re-mesh with sizes from that estimate, solve again.

Error estimate: Zienkiewicz-Zhu. The heat flux q = -k grad T is constant in
each linear tetrahedron and jumps between them; a smoothed flux q* is
recovered at the nodes by volume-weighted averaging, separately for each
body (k jumps at material boundaries, so only the normal flux is continuous
there). Per element, in the energy norm:

    eta_e^2 = V_e |q*_e - q_e|^2 / k_e

The relative error is sqrt(sum eta^2 / sum V |q|^2 / k).

New sizes: the error of a region meshed at size h scales as h (linear
elements), its element count as 1 / h^3. The least total error for a given
number of elements gives h_new = h (eta_t / eta_e)^(2/5); eta_t is set so
the predicted element count is `growth` times the current one (an element
budget, not an error target: the energy-norm error is dominated by the
singular corners of the heat sources and barely moves Tmax). Each pass may
refine by at most 2x and coarsen by at most 3x; the passes stop when every
source's Tmax settles: its last change, or the change still to come
predicted from the last two (they shrink geometrically), within tolerance.

The sizes go to Gmsh as a background field on the old mesh (model.build's
size_map); the geometry comes from the cache (geometry.brep), so a pass
costs one mesh and one solve.

The final mesh is kept (adapt_state.json): later runs with the same
geometry, parts and mesh settings solve on it directly, whatever the powers,
conductivities and boundaries.
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

from . import project as P


def estimate(case) -> dict:
    """Per-element error indicators for a solved case (results.Case)."""
    import numpy as np
    X, T = case.X, case.T
    cond = case.meta["conductivity"]
    k = np.array([float(cond.get(b, 0.0) or 0.0) for b in case.body])
    P4 = X[T]
    E = P4[:, [1, 2, 3, 2, 3, 3]] - P4[:, [0, 0, 0, 1, 1, 2]]
    h = np.linalg.norm(E, axis=2).mean(axis=1)                     # mean edge length, mm
    V = np.abs(np.einsum("ij,ij->i", np.cross(E[:, 0], E[:, 1]), E[:, 2])) / 6
    G = case.gradients(np.arange(len(T)))                          # K/mm
    q = -k[:, None] * G
    qs = np.zeros_like(q)
    n = len(X)
    for b in np.unique(case.body):
        m = case.body == b
        idx = T[m].ravel()
        w = np.repeat(V[m], 4)
        ws = np.bincount(idx, weights=w, minlength=n)
        nodal = np.stack([np.bincount(idx, weights=w * np.repeat(q[m, c], 4), minlength=n) for c in range(3)], axis=1)
        nodal /= np.maximum(ws, 1e-300)[:, None]
        qs[m] = nodal[T[m]].mean(axis=1)
    kk = np.maximum(k, 1e-12)
    eta2 = V * np.sum((qs - q) ** 2, axis=1) / kk
    energy = V * np.sum(q ** 2, axis=1) / kk
    rel = float(np.sqrt(eta2.sum() / max(energy.sum(), 1e-300)))
    return dict(eta2=eta2, energy=energy, h=h, V=V, rel=rel)


def new_sizes(est: dict, growth: float, h_min: float, h_max: float,
              refine: float = 2.0, coarsen: float = 3.0):
    """Element sizes (per old element) for about `growth` x the elements,
    placed where the error is. -> (h_new, predicted growth, predicted
    relative error)"""
    import numpy as np
    eta = np.sqrt(est["eta2"]) + 1e-300
    h = est["h"]

    def sizes(eta_t):
        r = np.clip((eta_t / eta) ** 0.4, 1 / refine, coarsen)
        return np.clip(h * r, h_min, h_max)

    def count(eta_t):
        return float(((h / sizes(eta_t)) ** 3).mean())
    lo, hi = float(eta.min()) * 1e-3, float(eta.max()) * 1e3
    for _ in range(100):                       # bisection on log eta_t: smaller eta_t = finer
        mid = (lo * hi) ** 0.5
        if count(mid) > growth:
            lo = mid
        else:
            hi = mid
    hn = sizes(hi)
    err = float(np.sqrt((est["eta2"] * (hn / h) ** 2).sum() / max(est["energy"].sum(), 1e-300)))
    return hn, count(hi), err


def size_map(case, h_elem, capped=None, cap=None) -> dict:
    """Nodal sizes (average of the adjacent elements') on the old mesh;
    nodes of the `capped` elements no larger than `cap`."""
    import numpy as np
    n = len(case.X)
    idx = case.T.ravel()
    s = np.bincount(idx, weights=np.repeat(h_elem, 4), minlength=n)
    c = np.bincount(idx, minlength=n)
    hn = s / np.maximum(c, 1)
    if capped is not None and cap is not None and capped.any():
        nodes = np.unique(case.T[capped])
        hn[nodes] = np.minimum(hn[nodes], cap)
    return dict(X=case.X, T=case.T, h=hn)


CRASH_CODES = (-6, -11, 134, 139, 3221225477)    # abort / segfault (Windows: access violation)


def _child_build(spec_path: str):
    """Entry point of the build child process (see _build)."""
    import numpy as np
    from . import model
    spec = json.loads(Path(spec_path).read_text())
    proj = P.load(spec["project"])
    sm = None
    if spec.get("sizes"):
        z = np.load(spec["sizes"])
        sm = dict(X=z["X"], T=z["T"], h=z["h"])
    model.build(proj, log=lambda m: print(m, flush=True), mesh_override=spec.get("mesh_override"),
                size_map=sm, adapt=spec.get("adapt"))


def _build(proj: dict, out: Path, log, mesh_override=None, smap=None, adapt=None) -> dict:
    """model.build in a child process: Gmsh's volume meshers can crash on
    large boards (heap corruption, which kills the process). A crash is
    retried once with the other volume mesher, single-threaded; the merged
    geometry is cached, so a retry starts meshing within seconds."""
    import os
    import subprocess
    import sys
    import numpy as np
    spec = dict(project=str(proj["_path"]), mesh_override=mesh_override, adapt=adapt)
    if smap is not None:
        np.savez(out / "adapt_sizes.npz", X=smap["X"], T=smap["T"], h=smap["h"])
        spec["sizes"] = str(out / "adapt_sizes.npz")
    (out / "adapt_pass.json").write_text(json.dumps(spec))
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUNBUFFERED"] = "1"
    for attempt in range(2):
        if attempt:
            env["KT_THREADS"] = "1"
            env["KT_ALGO3D_RETRY"] = "1"
        proc = subprocess.Popen([sys.executable, "-c", "import sys; from kitherm import adapt; "
                                 "adapt._child_build(sys.argv[1])", str(out / "adapt_pass.json")],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, bufsize=1)
        for line in proc.stdout:
            log(line.rstrip())
        rc = proc.wait()
        if rc == 0:
            return json.loads((out / "model.json").read_text())
        if rc not in CRASH_CODES or attempt:
            raise RuntimeError(f"meshing failed (exit code {rc})")
        log(f"Gmsh crashed (exit code {rc}); meshing this pass again with the other volume mesher")
    raise RuntimeError("meshing failed")


COPPER = "copper"        # the copper's key beside the sources in a pass's T_max and rise (current in copper)
STATE = "adapt_state.json"


def remaining(history: list[dict], row: dict) -> dict | None:
    """How much further passes would still move each source's Tmax, from the
    last two changes when they shrink geometrically (same sign, ratio r < 0.7):
    d * r / (1 - r). On the boards measured the changes shrank 2.5-5x per pass
    and this predicted the next pass's change within 0.03 K, always above it.
    None when there are not two changes yet or they do not shrink steadily."""
    if len(history) < 2:
        return None
    a, b = history[-2]["T_max"], history[-1]["T_max"]
    out = {}
    for k, v in row["T_max"].items():
        if k not in a or k not in b:
            return None
        d1, d2 = b[k] - a[k], v - b[k]
        if abs(d2) < 1e-4:
            out[k] = 0.0
            continue
        r = d2 / d1 if abs(d1) > 1e-12 else 9.0
        if not 0 < r < 0.7:
            return None
        out[k] = d2 * r / (1 - r)
    return out


def adapted_mesh(proj: dict) -> dict | None:
    """The last adaptive run's state when model.msh is still its final mesh
    and up to date (same geometry, parts and mesh settings), else None.
    Later runs solve on that mesh instead of adapting all over again: powers,
    conductivities and boundaries do not change the mesh."""
    from .model import geometry_hash
    out = P.output_dir(proj)
    try:
        st = json.loads((out / STATE).read_text())
        info = json.loads((out / "model.json").read_text())
        h = geometry_hash(proj, P.board_path(proj))
    except (OSError, ValueError):
        return None
    if not (out / "model.msh").exists():
        return None
    if info.get("hash") != h or st.get("hash") != h or st.get("elements") != info.get("elements"):
        return None
    return st


def run(proj: dict, case: str | None = None, passes: int | None = None, log=print,
        again: bool = False) -> list[dict]:
    """Build (coarse start), solve, then refine up to `passes` times, until
    every source's Tmax moves by less than tol. Returns the pass history.

    When the mesh on disk is the final mesh of an earlier adaptive run and
    still up to date, it is reused: one solve. A run that stopped before
    converging carries on from there (same case, more passes allowed).
    again=True starts over from the coarse mesh."""
    from . import elmer, results
    import numpy as np
    cfg = (proj.get("solver") or {}).get("adapt") or {}
    passes = int(passes if passes is not None else cfg.get("passes", 3))
    growth = float(cfg.get("growth", 1.8))
    tol_pct = float(cfg.get("tol_pct", 0.5))
    tol_K = float(cfg.get("tol_K", 0.05))
    case = P.safe(case or proj.get("case") or "baseline")
    out = P.output_dir(proj)
    out.mkdir(parents=True, exist_ok=True)
    m0 = proj["mesh"]
    h_min = 0.5 * float(m0["fine"])
    h_max = float(m0["max"])
    # coarse start: twice the near and copper sizes (the parts keep theirs).
    # Not copper_far: it is already capped by the copper thickness, and
    # flatter copper elements stall the solver and upset Gmsh's mesher
    start = copy.deepcopy(m0)
    for key in ("fine", "copper"):
        if start.get(key):
            start[key] = min(h_max, 2 * float(start[key]))
    if start.get("copper_far"):
        start["copper_far"] = max(float(start["copper_far"]), start["copper"])
    history: list[dict] = []
    smap = None
    first = 0
    reuse = None if again else adapted_mesh(proj)
    if again:
        (out / STATE).unlink(missing_ok=True)
    if reuse:
        done_passes = len(reuse["history"]) - 1
        go_on = (not reuse.get("converged") and reuse.get("case") == case and passes > done_passes)
        log(f"=== adaptive mesh: reusing the adapted mesh ({reuse['elements']} tets, {done_passes} refinement "
            f"pass(es), {'converged' if reuse.get('converged') else 'not converged'}, adapted for case "
            f"'{reuse.get('case')}') ===")
        log("the geometry, parts and mesh settings are unchanged since; to start over use Adapt again "
            "(Run step) or the --again option")
        if not go_on:
            t1 = time.time()
            elmer.solve(proj, case, log=log)
            info = json.loads((out / "model.json").read_text())
            log(f"solved on the adapted mesh in {time.time() - t1:.1f} s")
            (out / case / "adapt.json").write_text(json.dumps(dict(
                history=reuse["history"], growth=reuse.get("growth"), tol_pct=reuse.get("tol_pct"),
                tol_K=reuse.get("tol_K"), converged=reuse.get("converged"), elements=info.get("elements"),
                reused=dict(case=reuse.get("case"), solve_s=round(time.time() - t1, 1))), indent=1))
            results.Case(out, case).analyse()
            return reuse["history"]
        log(f"not converged after {done_passes} pass(es): carrying on, up to {passes}")
        history = list(reuse["history"][:-1])
        first = len(history)
    converged = False
    for i in range(first, passes + 1):
        t0 = time.time()
        label = "coarse start" if i == 0 else f"refinement {i}"
        if reuse and i == first:
            log(f"=== adaptive mesh: pass {i} ({label}, mesh reused) ===")
            info = json.loads((out / "model.json").read_text())
        else:
            log(f"=== adaptive mesh: pass {i} ({label}) ===")
            info = _build(proj, out, log, mesh_override=start if i == 0 else None, smap=smap,
                          adapt=dict(pass_=i, passes=passes))
        t1 = time.time()
        elmer.solve(proj, case, log=log)
        t2 = time.time()
        c = results.Case(out, case)
        r = c.analyse()
        results.check(r)           # a non-physical solve stops the adaptive run
        est = estimate(c)
        row = dict(pass_=i, nodes=info["nodes"], elements=info["elements"], mesh_s=round(t1 - t0, 1),
                   solve_s=round(t2 - t1, 1), error_pct=round(100 * est["rel"], 2),
                   T_max={s["ref"]: round(s["T_max_C"], 3) for s in r["sources"]},
                   rise={s["ref"]: round(s["rise_K"], 3) for s in r["sources"]})
        # also the coolest point of each source, where it meets the board: the
        # board under a small part on its own copper converges more slowly
        # than the part's Tmax (analytic verification study)
        row["T_base"] = {}
        vols = c.model.get("volumes", {})
        for s in r["sources"]:
            names = [n for n, v in vols.items() if v.get("ref") == s["ref"] and v.get("kind") in ("source", "attach")]
            m = np.isin(c.body, names)
            if m.any():                # its attach / solder sits on the board: its coolest point is the board under it
                row["T_base"][s["ref"]] = round(float(c.temp[np.unique(c.T[m])].min()), 3)
        if r.get("copper"):            # current in copper: the hottest copper settles too (the project may have no other heat)
            row["T_max"][COPPER] = round(r["copper"]["T_max_C"], 3)
            row["rise"][COPPER] = round(r["copper"]["T_max_C"] - r["T_ref_C"], 3)
        done = False
        tol = {k: max(tol_K, tol_pct / 100 * max(row["rise"].get(k, 0), 1e-9)) for k in row["T_max"]}
        if history:
            prev = history[-1]
            d = {k: v - prev["T_max"].get(k, v) for k, v in row["T_max"].items()}
            d.update({f"{k} base": v - (prev.get("T_base") or {}).get(k, v) for k, v in row["T_base"].items()})
            row["change_K"] = round(max(abs(x) for x in d.values()), 4) if d else 0.0
            tol_ = {k: tol[k.split(" ")[0]] for k in d}
            small = all(abs(dv) <= tol_[k] for k, dv in d.items())
            row["small"] = small
            # converged: two passes in a row within tolerance (one small change
            # can be a pause, not convergence) ...
            done = small and bool(prev.get("small"))
            rest = remaining(history, row)
            if rest is not None:
                row["remaining_K"] = round(max(abs(x) for x in rest.values()), 4)
                # ... or, from the third refinement on, this change within
                # tolerance and the predicted rest too
                if not done and small and len(history) >= 3 and all(abs(rest[k]) <= tol[k] for k in rest):
                    done = True
                    row["stopped_by"] = "predicted"
        history.append(row)
        log(f"pass {i}: {row['elements']} tets, {row['nodes']} nodes, mesh {row['mesh_s']} s, solve {row['solve_s']} s, "
            f"estimated error {row['error_pct']} %" + (f", Tmax changed {row['change_K']} K" if "change_K" in row else "")
            + (f" (further passes would move it about {row['remaining_K']} K more)" if "remaining_K" in row else "")
            + "; Tmax " + ", ".join(f"{k} {v:.2f} C" for k, v in row["T_max"].items()))
        if done:
            converged = True
            log(f"adaptive mesh converged after {i} refinement pass(es)" +
                (": the changes shrink geometrically and the rest is predicted within tolerance"
                 if row.get("stopped_by") else ""))
            break
        if i == passes:
            log(f"adaptive mesh: stopped after {passes} refinement pass(es) (not converged to {tol_pct} % / {tol_K} K)")
            break
        # copper and vias no coarser than 15 x the thinnest copper layer:
        # flatter elements in the thin layers stall the iterative solvers
        t_cu = min([lv["z1"] - lv["z0"] for lv in info.get("levels") or [] if lv.get("type") == "copper"] or [0.035])
        cu_cap = max(float(m0["copper"]), min(h_max, 15 * t_cu))
        is_cu = np.array([str(b).startswith(("cu_", "via_")) for b in c.body])
        hn, g, err = new_sizes(est, growth, h_min, np.where(is_cu, cu_cap, h_max))
        log(f"next sizes: {np.percentile(hn, 5):.3g}..{np.percentile(hn, 95):.3g} mm (5-95 %), "
            f"about {g:.2f} x the elements, estimated error {100 * est['rel']:.1f} -> {100 * err:.1f} %")
        smap = size_map(c, hn, is_cu, cu_cap)
    for f in ("adapt_sizes.npz", "adapt_pass.json"):
        (out / f).unlink(missing_ok=True)
    summary = dict(history=history, growth=growth, tol_pct=tol_pct, tol_K=tol_K, converged=converged,
                   elements=info["elements"])
    (out / case / "adapt.json").write_text(json.dumps(summary, indent=1))
    # the final mesh is kept for later runs (adapted_mesh)
    (out / STATE).write_text(json.dumps(dict(summary, hash=info.get("hash"), nodes=info["nodes"], case=case,
                                             passes=passes), indent=1))
    results.Case(out, case).analyse()           # results.json picks up the history
    return history
