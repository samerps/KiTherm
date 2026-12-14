"""Rung 1: voxel FV against the analytic flux-channel series (KiTherm's analytic deck).

50 x 50 mm board on an isothermal base, uniform 1 W flux over the source on
the top face, everything else adiabatic. Reads the mean and centre rise on
the laminate's top face under the source.

    python -m voxel.check_analytic [--levels 4,8,16] [--cases sq02,sq10,...] [--out results/analytic.json]
"""
import argparse, json, time

import numpy as np

from . import analytic, grid as G
from .fv import Model, assemble, boundary_faces, energy_balance
from .solve import ZLine, amg_solve, pcg

BOARD = 50e-3


def build(stack, name, r, ratio=1.15):
    """Grid at refinement r (1, 2, 4 ...): every cell size divided by r.
    r = 1: source cells min(c/4, 0.4 mm), far cells up to 2 mm, FR-4 cells 0.2 mm, copper 1 cell."""
    c, d, X, Y = analytic.CASES[name]
    c, X, Y = c * 1e-3, X * 1e-3, Y * 1e-3
    strip = d is None
    d = BOARD if strip else d * 1e-3
    hmax = 2e-3 / r
    xf = G.graded(0, BOARD, X - c / 2, X + c / 2, min(c / 4, 0.4e-3) / r, ratio, hmax)
    yf = np.array([0.0, BOARD]) if strip else G.graded(0, BOARD, Y - d / 2, Y + d / 2, min(d / 4, 0.4e-3) / r, ratio, hmax)
    layers = analytic.STACKS[stack]
    zl = [(t, (int(np.ceil(t / 0.2e-3 - 1e-9)) if k < 10 else 1) * r) for t, k in layers]
    zf = G.layered(zl)
    g = G.Grid(xf, yf, zf)
    kz_layer = np.concatenate([[k] * n for (t, k), (_, n) in zip(layers, zl)])
    K = np.broadcast_to(kz_layer[:, None, None], g.shape).copy()
    m = Model(g, K, K.copy(), K.copy(), np.zeros(g.shape))
    faces = boundary_faces(m)
    top = faces["+z"]
    fx = G.overlap_1d(g.xf, X - c / 2, X + c / 2) / g.dx
    fy = np.ones(g.ny) if strip else G.overlap_1d(g.yf, Y - d / 2, Y + d / 2) / g.dy
    ii = top.cell % g.nx; jj = (top.cell // g.nx) % g.ny
    w = fx[ii] * fy[jj]
    sel = w > 0
    src = type(top)("+z", top.cell[sel], top.area[sel], top.rhalf[sel], top.x[sel], top.y[sel], top.z[sel])
    q = 1.0 / (c * d)
    bcs = [(faces["-z"], "fixed", {"theta": 0.0, "name": "base"}),
           (src, "flux", {"q": q, "weight": w[sel], "name": "source"})]
    return m, bcs, src, w[sel], q, (X, Y)


def read(m, src, w, q, theta, centre):
    g = m.grid
    tf = theta.ravel()[src.cell] + q * w * src.rhalf      # top-face temperature
    mean = float(np.sum(tf * src.area * w) / np.sum(src.area * w))
    # centre: bilinear interpolation of the top-face temperatures
    Tt = theta[-1].copy()
    Tt.ravel()[src.cell - (g.nz - 1) * g.nx * g.ny] += q * w * src.rhalf
    X, Y = centre
    cen = float(_bilinear(g.xc, g.yc, Tt, X, Y))
    return mean, cen


def _bilinear(xc, yc, F, X, Y):
    if len(yc) == 1:
        return np.interp(X, xc, F[0])
    i = np.clip(np.searchsorted(xc, X) - 1, 0, len(xc) - 2)
    j = np.clip(np.searchsorted(yc, Y) - 1, 0, len(yc) - 2)
    tx = (X - xc[i]) / (xc[i + 1] - xc[i]); ty = (Y - yc[j]) / (yc[j + 1] - yc[j])
    return ((1 - tx) * (1 - ty) * F[j, i] + tx * (1 - ty) * F[j, i + 1]
            + (1 - tx) * ty * F[j + 1, i] + tx * ty * F[j + 1, i + 1])


def run_case(stack, name, r, solver="amg"):
    t0 = time.perf_counter()
    m, bcs, src, w, q, centre = build(stack, name, r)
    op, b, recs = assemble(m, bcs)
    t1 = time.perf_counter()
    if solver == "amg":
        theta, info = amg_solve(op, b, tol=1e-10)
    else:
        theta, info = pcg(op, b, ZLine(op), tol=1e-11, maxit=50000)
        info.pop("history", None)
    eb = energy_balance(m, recs, theta)
    mean, cen = read(m, src, w, q, theta, centre)
    return {"stack": stack, "case": name, "refine": r,
            "cells": m.grid.size, "grid": m.grid.describe(), "mean": mean, "centre": cen,
            "energy_err": eb["error"], "assemble_s": t1 - t0, "solver": solver, **info}


def richardson(f1, f2, f3, r=2.0):
    """Observed order and extrapolated value from three grids (f3 finest)."""
    d1, d2 = f1 - f2, f2 - f3
    if d1 == 0 or d2 == 0 or d1 / d2 <= 0:
        return float("nan"), f3, float("nan")
    p = np.log(d1 / d2) / np.log(r)
    fe = f3 + (f3 - f2) / (r ** p - 1)
    gci = 1.25 * abs((f3 - f2) / f3) / (r ** p - 1)
    return float(p), float(fe), float(gci)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stacks", default="A,B")
    ap.add_argument("--cases", default=",".join(analytic.CASES))
    ap.add_argument("--levels", default="1,2,4", help="refinement factors (every cell size / r)")
    ap.add_argument("--solver", default="amg")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    levels = [int(v) for v in a.levels.split(",")]
    rows = []
    for st in a.stacks.split(","):
        for nm in a.cases.split(","):
            ref_mean, ref_cen = analytic.case(st, nm)
            runs = [run_case(st, nm, r, a.solver) for r in levels]
            for r in runs:
                r["ref_mean"], r["ref_centre"] = ref_mean, ref_cen
                r["err_mean"] = (r["mean"] - ref_mean) / ref_mean
                r["err_centre"] = (r["centre"] - ref_cen) / ref_cen
            row = {"stack": st, "case": nm, "ref_mean": ref_mean, "ref_centre": ref_cen, "runs": runs}
            if len(runs) >= 3:
                p, fe, gci = richardson(*[r["mean"] for r in runs[-3:]])
                row.update(order=p, extrapolated=fe, err_extrapolated=(fe - ref_mean) / ref_mean, gci=gci)
            rows.append(row)
            print(f"{st} {nm:6s} ref {ref_mean:9.4f} | " + " ".join(
                f"{r['err_mean']*100:+.3f}%({r['cells']/1e3:.0f}k,{r.get('iters','')})" for r in runs)
                + (f" | p {row.get('order', float('nan')):.2f} extrap {row.get('err_extrapolated', float('nan'))*100:+.3f}%"
                   if len(runs) >= 3 else "") + f" | E {runs[-1]['energy_err']:.1e}", flush=True)
    if a.out:
        with open(a.out, "w") as f:
            json.dump(rows, f, indent=1)


if __name__ == "__main__":
    main()
