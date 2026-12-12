"""Rung 2: via unit cells on the voxel grid against case_studies/via_validation.

One via in a pitch x pitch cell of the board (copper planes and FR-4, KiTherm's
cells.py stack-up: `layers`), capped by a 50 um solder pad (k 58); 1 W into the
pad's top, the bottom at a fixed temperature; R = mean top temperature rise.
Two voxel models of the via:
  keff    KiTherm's via model on voxels: a column of drill area fraction phi in
          the FR-4 cells, kz = phi k_eff + (1 - phi) k_FR4 (via_k_eff), in-plane
          Maxwell-Garnett (as raster.py does on boards);
  barrel  the real plated barrel resolved by small cells (copper annulus, the
          fill in the core), each cell's k a parallel mix of its fractions.
Reference: the detailed-barrel Elmer runs (cells_results.json, z_ref_L1).

    python -m voxel.check_vias [--cases baseline,drill_0.2,...] [--out results/vias.json]
"""
import argparse, json, time
from pathlib import Path

import numpy as np

from . import grid as G
from .fv import Model, assemble, boundary_faces, energy_balance
from .raster import coverage
from .solve import amg_solve

K_CU, K_FR4 = 398.0, 0.3
FILL_K = {"air": 0.026, "epoxy": 0.25, "epoxy_hi": 3.0, "copper": K_CU}
BASE = dict(drill=0.3, plating=0.025, pitch=1.0, H=1.6, tcu=0.035, fill="air", inner=0, lid=0.05, k_lid=58.0)
SWEEP = [("baseline", {})]
SWEEP += [(f"drill_{d}", dict(drill=d)) for d in (0.2, 0.45, 0.6)]
SWEEP += [(f"plating_{int(t * 1000)}um", dict(plating=t)) for t in (0.015, 0.035)]
SWEEP += [(f"pitch_{p}", dict(pitch=p)) for p in (0.8, 1.5, 2.5)]
SWEEP += [("board_0.8", dict(H=0.8)), ("copper_70um", dict(tcu=0.070))]
SWEEP += [(f"fill_{f}", dict(fill=f)) for f in ("epoxy", "epoxy_hi", "copper")]
SWEEP += [("inner_planes_2", dict(inner=2)), ("inner_planes_4", dict(inner=4))]
REF = Path(__file__).resolve().parents[2] / "via_validation" / "cells_results.json"


def layers(c):
    H, t, n = c["H"], c["tcu"], c["inner"]
    zs = [0.0] + [H * (i + 1) / (n + 1) - t / 2 for i in range(n)] + [H - t]
    out = []
    for i, z in enumerate(zs):
        out.append((z, z + t, "cu"))
        if i + 1 < len(zs):
            out.append((z + t, zs[i + 1], "fr4"))
    top = out[-1][1]
    out.append((top, top + c["lid"], "lid"))
    return out


def disk(r, n=96, cx=0.0, cy=0.0):
    a = 2 * np.pi * np.arange(n) / n
    return np.column_stack([cx + r * np.cos(a), cy + r * np.sin(a)])


def build(c, model, h, dz_fr4=0.1, s=4):
    p = c["pitch"] * 1e-3
    xf = G.uniform(-p / 2, p / 2, h * 1e-3)
    yf = xf.copy()
    lay = layers(c)
    zl = []
    for z0, z1, mat in lay:
        t = (z1 - z0) * 1e-3
        zl.append((t, 1 if mat != "fr4" else max(1, int(np.ceil(t / (dz_fr4 * 1e-3) - 1e-9)))))
    zf = G.layered(zl)
    g = G.Grid(xf, yf, zf)
    nz, ny, nx = g.shape
    kx = np.zeros(g.shape); ky = np.zeros(g.shape); kz = np.zeros(g.shape)
    r = c["drill"] / 2 * 1e-3
    tpl = min(c["plating"] * 1e-3, r)
    kf = FILL_K[c["fill"]]
    if model == "keff":
        from kitherm.model import via_k_eff
        kv = via_k_eff(c["drill"], c["plating"], K_CU, kf if c["fill"] != "air" else 0.0)
        Lx, _ = coverage([[disk(r)]], xf, yf, s)
        phi = np.clip(Lx / g.dx[None, :], 0, 1).reshape(ny, s, nx).mean(axis=1)
    else:
        Lo, _ = coverage([[disk(r)]], xf, yf, s)
        Li, _ = coverage([[disk(r - tpl)]], xf, yf, s)
        fo = np.clip(Lo / g.dx[None, :], 0, 1).reshape(ny, s, nx).mean(axis=1)
        fi = np.clip(Li / g.dx[None, :], 0, 1).reshape(ny, s, nx).mean(axis=1)
        fb, fc = fo - fi, fi
    k = 0
    for (z0, z1, mat), (t, n) in zip(lay, zl):
        for _ in range(n):
            if mat == "cu":
                kx[k] = ky[k] = kz[k] = K_CU
            elif mat == "lid":
                kx[k] = ky[k] = kz[k] = c["k_lid"]
            elif model == "keff":
                beta = (kv - K_FR4) / (kv + K_FR4)
                kz[k] = phi * kv + (1 - phi) * K_FR4
                kx[k] = ky[k] = K_FR4 * (1 + phi * beta) / (1 - phi * beta)
            else:
                kk = fb * K_CU + fc * kf + (1 - fb - fc) * K_FR4
                kx[k] = ky[k] = kz[k] = kk
            k += 1
    m = Model(g, kx, ky, kz, np.zeros(g.shape))
    faces = boundary_faces(m)
    q = 1.0 / (p * p)
    bcs = [(faces["-z"], "fixed", {"theta": 0.0, "name": "bottom"}),
           (faces["+z"], "flux", {"q": q, "name": "pad"})]
    return m, bcs, faces["+z"], q


def run(name, over, model, h):
    c = dict(BASE, **over)
    t0 = time.perf_counter()
    m, bcs, top, q = build(c, model, h)
    op, b, recs = assemble(m, bcs)
    th, info = amg_solve(op, b, tol=1e-11)
    tf = th.ravel()[top.cell] + q * top.rhalf
    R = float((tf * top.area).sum() / top.area.sum())
    eb = energy_balance(m, recs, th)
    return dict(case=name, model=model, h_mm=h, cells=m.grid.size, R=R, energy_err=eb["error"],
                time_s=time.perf_counter() - t0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=",".join(n for n, _ in SWEEP))
    ap.add_argument("--keff-h", default="0.2,0.1,0.05")
    ap.add_argument("--barrel-h", default="0.02,0.01")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    ref = json.loads(REF.read_text()) if REF.exists() else {}
    rows = []
    for name, over in SWEEP:
        if name not in a.cases.split(","):
            continue
        Rref = (ref.get(name) or {}).get("z_ref_L1", {}).get("R_cell")
        Rk = (ref.get(name) or {}).get("z_ours_fine_L1", {}).get("R_cell")
        line = [f"{name:16s} ref {Rref if Rref else float('nan'):7.2f}  KiTherm fine {Rk if Rk else float('nan'):7.2f} |"]
        for model, hs in (("keff", a.keff_h), ("barrel", a.barrel_h)):
            for h in [float(v) for v in hs.split(",") if v]:
                r = run(name, over, model, h)
                r["R_ref"] = Rref; r["R_kitherm_fine"] = Rk
                r["err_vs_ref"] = (r["R"] - Rref) / Rref if Rref else None
                rows.append(r)
                line.append(f" {model}@{h}: {r['R']:7.2f} ({100 * r['err_vs_ref']:+.2f}%)" if Rref else f" {model}@{h}: {r['R']:.2f}")
        print("".join(line), flush=True)
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
