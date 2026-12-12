"""Solve a KiTherm project's conduction case on the voxel grid.

The structure mirrors KiTherm (elmer._natural_iterations + fem.solve_system):
  outer loop  natural-convection h per surface group from its mean surface
              temperature, until every h moves < 1 % (natural.TOL), at most
              natural.MAX_SOLVES solves;
  inner loop  radiation to ambient (grey, no view factors), here by Picard
              on h_rad = eps sigma (Tf^2 + Ta^2)(Tf + Ta) at the face
              temperature, until the largest face-temperature change < 1e-4 K.
Each face: conductance A / (rhalf + 1 / (h + h_rad)) to ambient, where h is
KiTherm's (mask resistance in series already, elmer.bc_parts).

    python -m voxel.drive examples/buck_dcdc/buck_dcdc.thermal.json --h 0.2 [--solver amg]
"""
import argparse, json, time

import numpy as np

from . import raster as RA, surfaces as SU
from .fv import assemble, energy_balance
from .solve import ZLine, amg_solve, direct_solve, pcg

SIGMA = SU.SIGMA


_AMG = None
_NATIVE = {}


def _solve(op, b, x0, solver, tol):
    global _AMG
    if callable(solver):
        return solver(op, b, x0, tol)
    if solver in ("native", "native-shim"):           # GPU without PyTorch (Metal); shim = CPU test build
        from . import native
        key = "metal" if solver == "native" else "shim"
        be = _NATIVE.get(key) or _NATIVE.setdefault(key, native.make_backend(key))
        return native.solve_refined_native(op, b, backend=be, x0=x0, tol=tol, pre=2, post=2)
    if solver == "gmg":
        from .device import solve_refined
        return solve_refined(op, b, "cpu", x0=x0, tol=tol, pre=2, post=2)
    if solver == "amg":
        if _AMG is None:
            from .solve import AMGCache
            _AMG = AMGCache()
        return _AMG.solve(op, b, x0=x0, tol=tol)
    if solver == "direct":
        return direct_solve(op, b)
    if solver == "sparta":
        return direct_solve(op, b, engine="sparta")
    x, info = pcg(op, b, ZLine(op), x0=x0, tol=tol, maxit=100000)
    info.pop("history", None)
    return x, info


def face_theta(f, theta, p):
    """theta on the face: from (tc - tf) / rhalf = h (tf - theta_ref)."""
    tc = theta.ravel()[f.cell]
    h = np.broadcast_to(np.asarray(p["h"], float), tc.shape)
    th = np.broadcast_to(np.asarray(p.get("theta", 0.0), float), tc.shape)
    rh = f.rhalf
    fin = np.isfinite(rh)
    rhf = np.where(fin, rh, 0.0)
    return np.where(fin, (tc + rhf * h * th) / (1.0 + rhf * h), th)      # no conduction to the face: it sits at theta_ref


def solve_project(proj, h=0.2e-3, solver="amg", tol=1e-9, log=print, frozen_h=None, rad_tol=1e-4,
                  max_rad=30, raster_kw=None):
    from kitherm import natural as N
    t0 = time.perf_counter()
    r = RA.build(proj, h=h, **(raster_kw or {}))
    t1 = time.perf_counter()
    groups = SU.classify(r)
    groups, split, op_mask = SU.split_mask(groups, proj, r.frame, log=log)
    info = SU.board_info(r, proj)
    t2 = time.perf_counter()
    ta = float(proj.get("ambient_C", 25.0))
    Ta = ta + 273.15
    nat_h = dict(frozen_h) if frozen_h else None
    theta = np.zeros(r.model.grid.shape)
    hist, solves, timing = [], [], {"raster": t1 - t0, "surfaces": t2 - t1, "assemble": 0.0, "solve": 0.0}
    n_solve = 0
    while True:
        prts = SU.parts(proj, groups, split, op_mask, info, nat_h)
        # radiation by Newton on the face temperature: about T0 the face flux
        #   h (Tf - Ta) + eps sigma (Tf^4 - Ta^4)  ~=  hN (Tf - Tref),
        #   hN = h + 4 eps sigma T0^3,  Tref = [h Ta + eps sigma (3 T0^4 + Ta^4)] / hN
        tf0, last_tf = {}, {}
        for it_rad in range(max_rad):
            bcs = []
            for ip, p in enumerate(prts):
                for gname in p["groups"]:
                    f = groups.get(gname)
                    if f is None:
                        continue
                    if p["type"] == "flux":
                        bcs.append((f, "flux", {"q": float(p.get("q", 0.0)), "name": gname}))
                        continue
                    hc = float(p.get("h") or 0.0)
                    eps = float(p.get("emissivity") or 0.0)
                    th = float(p.get("T", ta)) - ta
                    if p["type"] == "fixed" and not p.get("via_interface"):
                        bcs.append((f, "fixed", {"theta": th, "name": gname}))
                        continue
                    key = (ip, gname)
                    if eps > 0:
                        T0 = tf0.get(key, np.full(len(f.cell), Ta + 20.0))
                        hn = hc + 4 * eps * SIGMA * T0 ** 3
                        tref = (hc * (th + Ta) + eps * SIGMA * (3 * T0 ** 4 + Ta ** 4)) / hn
                        bcs.append((f, "conv", {"h": hn, "theta": tref - Ta, "name": gname, "eps": eps, "hc": hc,
                                                "key": key}))
                    else:
                        bcs.append((f, "conv", {"h": hc, "theta": th, "name": gname, "eps": 0.0, "hc": hc, "key": key}))
            ta0 = time.perf_counter()
            op, b, recs = assemble(r.model, bcs)
            ta1 = time.perf_counter()
            theta, sinfo = _solve(op, b, theta, solver, tol)
            ta2 = time.perf_counter()
            timing["assemble"] += ta1 - ta0; timing["solve"] += ta2 - ta1
            solves.append({k: v for k, v in sinfo.items() if isinstance(v, (int, float))})
            worst = 0.0
            for f, kind, p, G in recs:
                if kind != "conv" or p.get("eps", 0) <= 0:
                    continue
                tf = face_theta(f, theta, p) + Ta
                key = p["key"]
                worst = max(worst, float(np.abs(tf - last_tf[key]).max()) if key in last_tf else 1e9)
                last_tf[key] = tf
                tf0[key] = tf
            if worst < rad_tol or not any(p.get("eps", 0) > 0 for _, k, p, _ in recs if k == "conv"):
                break
        n_solve += 1
        # natural convection update (KiTherm's rule)
        nat_parts = [p for p in prts if p.get("nat_key")]
        if not nat_parts or frozen_h:
            break
        temps = group_surface_temps(recs, theta, ta)
        cur = {p["nat_key"]: p["h_natural"] for p in nat_parts}
        new, worst, lines = {}, 0.0, []
        for p in nat_parts:
            key = p["nat_key"]; gname = key.split(":", 1)[1]
            if gname not in temps:
                new[key] = cur[key]; continue
            kind, L = N.group_geometry(gname, proj, info)
            hn = N.mixed(N.h_value(kind, L, temps[gname] - ta, ta), p.get("h_forced"))
            new[key] = hn
            worst = max(worst, abs(hn / cur[key] - 1))
            lines.append(f"{gname} {temps[gname]-ta:+.1f}K->{hn:.2f}")
        hist.append(dict(solve=n_solve, worst=worst, h=new))
        log(f"natural, solve {n_solve}: largest h change {100*worst:.1f} % ({len(solves)} linear solves so far)")
        if worst < N.TOL or n_solve >= N.MAX_SOLVES:
            break
        nat_h = new
    eb = energy_balance(r.model, recs, theta)
    res = report(r, theta, ta)
    gs = {}
    for f, kind, p, G in recs:
        if kind != "conv":
            continue
        tf = face_theta(f, theta, p)
        q = G * (theta.ravel()[f.cell] - np.broadcast_to(np.asarray(p.get("theta", 0.0), float), f.cell.shape))
        a = gs.setdefault(p["name"], [0.0, 0.0, 0.0, 0.0])
        a[0] += float(f.area.sum()); a[1] += float((tf * f.area).sum()); a[2] += float(q.sum())
        a[3] = max(a[3], float(tf.max()) if len(tf) else 0.0)
    res["surfaces"] = {k: dict(area_mm2=v[0] * 1e6, T_mean_C=v[1] / v[0] + ta if v[0] else None, heat_out_W=v[2],
                               T_max_C=v[3] + ta) for k, v in gs.items()}
    res.update(energy=eb, natural=hist, linear_solves=len(solves), solves=solves, timing=timing,
               grid=r.model.grid.describe(), cells=r.model.grid.size, active=int(r.model.active.sum()),
               raster_timings=r.timings, groups={g: float(f.area.sum() * 1e6) for g, f in groups.items()},
               nat_h=nat_h, total_s=time.perf_counter() - t0)
    return res, r, theta


def group_surface_temps(recs, theta, ta):
    acc = {}
    for f, kind, p, G in recs:
        if kind != "conv":
            continue
        tf = face_theta(f, theta, p) + ta
        a, s = acc.get(p["name"], (0.0, 0.0))
        acc[p["name"]] = (a + float(f.area.sum()), s + float((tf * f.area).sum()))
    return {k: s / a for k, (a, s) in acc.items() if a > 0}


def report(r, theta, ta):
    m = r.model
    vol = m.grid.volumes()
    out = {"sources": {}}
    for ref, s in r.sources.items():
        body = s["body"]
        if not body.any():
            continue
        t = theta[body] + ta
        out["sources"][ref] = dict(power_W=s["power"], T_max_C=float(t.max()),
                                   T_mean_C=float((theta[body] * vol[body]).sum() / vol[body].sum() + ta))
        if s.get("solids"):                  # a real part: every solid on its own
            out["sources"][ref]["solids"] = {
                i: dict(T_max_C=float(theta[c].max() + ta), T_mean_C=float((theta[c] * vol[c]).sum() / vol[c].sum() + ta),
                        volume_mm3=float(vol[c].sum() * 1e9)) for i, c in s["solids"].items() if c.any()}
    out["T_max_C"] = float(theta[m.active].max() + ta)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--h", type=float, default=0.2, help="in-plane cell size, mm")
    ap.add_argument("--solver", default="amg")
    ap.add_argument("--dz-diel", type=float, default=0.2, help="dielectric cell height, mm")
    ap.add_argument("--nz-cu", type=int, default=1)
    ap.add_argument("--frozen", default=None, help="KiTherm case.json whose natural_h to freeze")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    from kitherm import project as P
    proj = P.load(a.project)
    frozen = json.load(open(a.frozen))["natural_h"] if a.frozen else None
    res, r, theta = solve_project(proj, h=a.h * 1e-3, solver=a.solver, frozen_h=frozen,
                                  raster_kw=dict(dz_diel=a.dz_diel * 1e-3, nz_cu=a.nz_cu))
    for ref, s in res["sources"].items():
        print(f"  {ref}: Tmax {s['T_max_C']:.2f} C  Tmean {s['T_mean_C']:.2f} C")
    print(f"  energy: in {res['energy']['q_in']:.4f} W, out {res['energy']['q_out']:.4f} W, error {res['energy']['error']:.2e}")
    print(f"  {res['grid']}; active {res['active']:,}; {res['linear_solves']} linear solves; "
          + ", ".join(f"{k} {v:.1f} s" for k, v in res["timing"].items()) + f"; total {res['total_s']:.1f} s")
    if a.out:
        res.pop("solves", None)
        json.dump(res, open(a.out, "w"), indent=1, default=float)


if __name__ == "__main__":
    main()
