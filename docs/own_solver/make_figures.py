"""Temperature fields, Elmer vs own solver, on the same mesh: 3D surface (whole
board and around the hottest node) and a vertical section through the centre
of the heat sources, each as Elmer | own | own - Elmer.

    python docs/own_solver/make_figures.py <output dir> <elmer case> [--label NAME] [--zoom MM]

The own case (<elmer case>_own) is (re)solved from Elmer's case folder with
the current fem.py first. Writes fields_<label>_3d.png and
fields_<label>_section.png next to this file, and their numbers into
results.json ("fields"). Needs matplotlib and SPARTA (or SciPy).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import colors, tri as mtri  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

from kitherm import fem  # noqa: E402
from kitherm.fem_check import own_case  # noqa: E402
from kitherm.results import Case  # noqa: E402

CMAP, DMAP = "inferno", "RdBu_r"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11})


def surface(ax, C, vals, norm, cmap, zscale, crop=None):
    """Boundary triangles coloured by the mean of their nodes' values;
    crop = (board x, board y, half-width mm) keeps the triangles near a point."""
    X = C.X.copy()
    bx, by = C.to_board(X[:, 0], X[:, 1])
    tri = C.tri
    if crop is not None:
        cx_, cy_, w = crop
        m = (np.abs(bx[tri] - cx_) < w).all(axis=1) & (np.abs(by[tri] - cy_) < w).all(axis=1)
        tri = tri[m]
    P = np.stack([bx, by, X[:, 2] * zscale], axis=1)[tri]
    fc = plt.get_cmap(cmap)(norm(vals[tri].mean(axis=1)))
    ax.add_collection3d(Poly3DCollection(P, facecolors=fc, edgecolors="none", linewidths=0))
    lo, hi = P.reshape(-1, 3).min(0), P.reshape(-1, 3).max(0)
    ax.set_xlim(lo[0], hi[0]); ax.set_ylim(hi[1], lo[1]); ax.set_zlim(lo[2], hi[2])
    ax.set_box_aspect((hi[0] - lo[0], hi[1] - lo[1], max(hi[2] - lo[2], 1e-3)), zoom=1.15)
    ax.view_init(elev=32, azim=-58)
    ax.set_axis_off()


def section(C, by, fields):
    """Vertical plane at board y = by: cut tetrahedra, fanned into triangles.
    Returns points (board x, z), one value array per field, triangles. Values
    are interpolated along the cut edges from the raw nodal fields (results'
    slice_view rounds to 1e-3 K, too coarse for the difference)."""
    val = C.cy - by + 1e-6
    P = C.X[C.T]
    d = P[:, :, 1] - val
    cross = (d.min(axis=1) < 0) & (d.max(axis=1) > 0)
    P, d, T4 = P[cross], d[cross], C.T[cross]
    edges = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]
    pts, vals, tris = [], [[] for _ in fields], []
    for i in range(len(P)):
        pp, vv = [], [[] for _ in fields]
        for a_, b_ in edges:
            da, db = d[i, a_], d[i, b_]
            if (da < 0) != (db < 0):
                t = da / (da - db)
                q = P[i, a_] + t * (P[i, b_] - P[i, a_])
                pp.append((q[0] + C.cx, q[2]))
                for k, F in enumerate(fields):
                    vv[k].append(F[T4[i, a_]] + t * (F[T4[i, b_]] - F[T4[i, a_]]))
        if len(pp) < 3:
            continue
        pp = np.array(pp)
        c = pp.mean(axis=0)
        o = np.argsort(np.arctan2(pp[:, 1] - c[1], pp[:, 0] - c[0]))
        b0 = len(pts)
        pts.extend(pp[o].tolist())
        for k in range(len(fields)):
            vals[k].extend(np.array(vv[k])[o].tolist())
        for j in range(1, len(pp) - 1):
            tris.append((b0, b0 + j, b0 + j + 1))
    return np.array(pts), [np.array(v) for v in vals], np.array(tris)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("case")
    ap.add_argument("--label", default=None)
    ap.add_argument("--title", default="")
    ap.add_argument("--zoom", type=float, default=8.0, help="section half-width around the hottest node, mm")
    ap.add_argument("--zscale", type=float, default=4.0, help="vertical exaggeration of the 3D view")
    ap.add_argument("--crop", type=float, default=None, help="3D zoom half-width around the hottest node, mm (default 1.5 x zoom)")
    a = ap.parse_args()
    out, label = Path(a.out), a.label or a.case
    own_case(out, a.case)
    fem.solve_case(out / f"{a.case}_own", log=lambda m: None)
    E, O = Case(out, a.case), Case(out, f"{a.case}_own")
    assert len(E.X) == len(O.X) and np.abs(E.X - O.X).max() < 1e-6, "not the same mesh"
    d = O.temp - E.temp
    lo, hi = float(min(E.temp.min(), O.temp.min())), float(max(E.temp.max(), O.temp.max()))
    norm = colors.Normalize(lo, hi)
    dm = float(np.abs(d).max()) or 1e-12
    du, dun = (1e3, "mK") if dm < 1 else (1.0, "K")      # difference shown in mK when small
    d = d * du
    dnorm = colors.Normalize(-dm * du, dm * du)

    # ---- 3D: whole board (top row) and the region around the hottest node (bottom row)
    i = int(np.argmax(E.temp))
    bx, by = E.to_board(E.X[i, 0], E.X[i, 1])
    crop = a.crop or 1.5 * a.zoom
    fig = plt.figure(figsize=(15, 8.6), dpi=130)
    panels = [(E.temp, "Elmer 9.0", CMAP, norm), (O.temp, "own + SPARTA", CMAP, norm), (d, "own − Elmer", DMAP, dnorm)]
    for r, (box, zs, tag) in enumerate([(None, a.zscale, f"whole board (z × {a.zscale:g})"),
                                        (crop, 1.0, f"± {crop:g} mm around the hottest node")]):
        for j, (v, nm, cm, nrm) in enumerate(panels):
            ax = fig.add_axes([j * 0.333, 0.53 - r * 0.45, 0.333, 0.45], projection="3d")
            surface(ax, E, v, nrm, cm, zs, None if box is None else (bx, by, box))
            ax.text2D(0.5, 0.97, nm, transform=ax.transAxes, ha="center", fontsize=14, fontweight="bold")
            ax.text2D(0.5, 0.91, tag, transform=ax.transAxes, ha="center", fontsize=11, color="#555")
            if r == 1:
                cax = fig.add_axes([0.06 + j * 0.333, 0.065, 0.22, 0.02])
                cb = fig.colorbar(plt.cm.ScalarMappable(nrm, cm), cax=cax, orientation="horizontal")
                cb.set_label("°C" if j < 2 else dun, labelpad=2)
    fig.savefig(HERE / f"fields_{label}_3d.png", facecolor="white", bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)

    # ---- section through the centre of the heat sources (else the hottest node)
    src = np.char.startswith(E.body.astype(str), "src_")
    if src.any():
        c = E.X[np.unique(E.T[src])].mean(axis=0)
        sx, sy = E.to_board(c[0], c[1])
    else:
        sx, sy = bx, by
    pe, (ve, vo), te = section(E, sy, [E.temp, O.temp])
    keep = np.abs(pe[te].mean(axis=1)[:, 0] - sx) < a.zoom
    fig, axs = plt.subplots(1, 3, figsize=(15, 4.6), dpi=130, constrained_layout=True)
    for ax, v, nm, cm, nrm in [(axs[0], ve, "Elmer 9.0", CMAP, norm), (axs[1], vo, "own + SPARTA", CMAP, norm),
                               (axs[2], (vo - ve) * du, "own − Elmer", DMAP, dnorm)]:
        tr = mtri.Triangulation(pe[:, 0], pe[:, 1], te[keep])
        m = ax.tripcolor(tr, v, shading="gouraud", cmap=cm, norm=nrm)
        ax.set_xlim(sx - a.zoom, sx + a.zoom)
        ax.set_title(nm, fontsize=14, fontweight="bold")
        ax.set_xlabel("board x (mm)")
        ax.set_ylabel("z (mm, stretched)")
        fig.colorbar(m, ax=ax, orientation="horizontal", fraction=0.06, pad=0.02, label="°C" if "−" not in nm else dun)
    fig.savefig(HERE / f"fields_{label}_section.png", facecolor="white")
    plt.close(fig)

    sec_d = np.abs(vo - ve)
    row = dict(case=a.case, title=a.title, T_min=lo, T_max=hi, max_dT_K=dm, max_dT_section_K=float(sec_d.max()),
               hot_xy_mm=[float(bx), float(by)], section_y_mm=float(sy), zoom_mm=a.zoom, crop_mm=crop, zscale=a.zscale,
               Tmax_elmer=float(E.temp.max()), Tmax_own=float(O.temp.max()))
    R = json.loads((HERE / "results.json").read_text())
    R.setdefault("fields", {})[label] = row
    (HERE / "results.json").write_text(json.dumps(R, indent=1))
    print(label, json.dumps(row))


if __name__ == "__main__":
    main()
