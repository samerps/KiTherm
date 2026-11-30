"""Figures for the 2D axisymmetric via study (axisym.py): geometry, mesh,
temperature fields and result charts.

    python case_studies/via_validation/axisym_plots.py --work /path/to/axisym/work

The geometry, mesh and field pictures read the run folders in --work (the
baseline and the study boards); the charts read axisym_results.json,
cells_results.json and studies_results.json. PNGs are written to
case_studies/via_validation/axisym_figs/.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402,F401
import numpy as np  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import axisym  # noqa: E402
from cells import BASE, SWEEP, STUDY  # noqa: E402
from kitherm import elmer  # noqa: E402
from kitherm.results import read_vtu, read_msh22, K0  # noqa: E402

FIG = HERE / "axisym_figs"
A = json.loads(axisym.OUT.read_text()) if axisym.OUT.exists() else {}
C3 = json.loads((HERE / "cells_results.json").read_text())
# materials (as in the main deck's drawings)
MCOL = dict(cu="#c97b2b", barrel="#8a4b14", fr4="#4ca34c", lid="#9aa0aa", core="#ffffff", via="#e8a24a",
            solder="#5d6f8f", epoxy="#d8c98e")
MLAB = dict(cu="copper plane", barrel="plated barrel", fr4="FR4", lid="solder pad (50 µm)", core="open core (air)",
            via="equal-area cylinder (prism stand-in)", solder="solder (SAC, k 58)", epoxy="epoxy fill")
# series (validated categorical order of the main deck): reference blue, k_area orange, k_cal purple
COL = dict(ref="#2a78d6", area="#eb6834", cal="#6250d6", ref3d="#1d2330")
plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False,
                     "figure.dpi": 150, "savefig.bbox": "tight"})
INK2 = "#5b6472"


def label(case):
    return case.replace("_", " ").replace("um", " µm").replace("plating ", "plating ")


def rects(c, model):
    """(r0, z0, w, h, material) of the cell, as axisym.build draws it."""
    rc, ro = axisym.r_cell(c), c["drill"] / 2
    ri = ro - min(c["plating"], ro)
    H = c["H"]
    out = []
    for z0, z1, m in axisym._layers(c):
        out.append((0, z0, rc, z1 - z0, m) if (m == "lid" or z0 >= H - 1e-9) else (ro, z0, rc - ro, z1 - z0, m))
    if model == "ref":
        out += [(0, 0, ri, H, "core"), (ri, 0, ro - ri, H, "barrel")]
    else:
        out.append((0, 0, ro, H, "via"))
    return out


def core_col(c, i):
    k = axisym.cells.seg_k(c, i)
    return MCOL["solder"] if abs(k - 58.0) < 1e-6 else (MCOL["core"] if k < 0.1 else MCOL["epoxy"] if k < 10 else MCOL["barrel"])


def draw_cell(ax, c, model, xlim=None, ylim=None, title=""):
    if c.get("segments"):
        # painter's order: layers full width, the drilled hole (air), then barrel and core
        from matplotlib.patches import Polygon
        rc = axisym.r_cell(c)
        for z0, z1, m in axisym._layers(c):
            ax.add_patch(Rectangle((0, z0), rc, z1 - z0, fc=MCOL[m], ec="none", alpha=0.75 if m == "fr4" else 1.0))
        if model == "ref":
            for i, sg in enumerate(c["segments"]):
                z0, z1, r0, r1, t = sg["z0"], sg["z1"], sg["r0"], sg["r1"], sg.get("t", 0.0)
                out = [(0, z0), (r0, z0), (r1, z1), (0, z1)]
                if t >= min(r0, r1) - 1e-9:
                    ax.add_patch(Polygon(out, fc=MCOL["barrel"], ec="none"))
                    continue
                ax.add_patch(Polygon(out, fc=core_col(c, i), ec="#c4c9d2", lw=0.5, ls="--"))
                if t > 1e-9:
                    ax.add_patch(Polygon([(r0 - t, z0), (r0, z0), (r1, z1), (r1 - t, z1)], fc=MCOL["barrel"], ec="none"))
        else:
            zs0, zs1 = axisym.cells.prism_span(c)
            ax.add_patch(Rectangle((0, zs0), c["drill"] / 2, zs1 - zs0, fc=MCOL["via"], ec="none"))
    else:
        for r0, z0, w, h, m in rects(c, model):
            ax.add_patch(Rectangle((r0, z0), w, h, fc=MCOL[m], ec="none", alpha=0.75 if m == "fr4" else 1.0))
        if model == "ref":     # outline the open core so white reads as a region
            ri = c["drill"] / 2 - c["plating"]
            ax.add_patch(Rectangle((0, 0), ri, c["H"], fc=MCOL["epoxy"] if c.get("fill", "air") not in ("air", "copper") else "none",
                                   ec="#c4c9d2", lw=0.6, ls="--"))
    rc = axisym.r_cell(c)
    zt = max(z1 for _, z1, _ in axisym._layers(c))
    ax.set_xlim(*(xlim or (0, rc)))
    ax.set_ylim(*(ylim or (0, zt)))
    ax.set_aspect("equal")
    ax.set_xlabel("r (mm)")
    ax.set_ylabel("z (mm)")
    ax.grid(False)
    ax.set_title(title, fontsize=11, loc="left")


def legend_patches(ax, mats, loc="upper center", ncol=3, anchor=(0.5, -0.12)):
    hs = [Rectangle((0, 0), 1, 1, fc=MCOL[m], ec="#c4c9d2" if m == "core" else "none") for m in mats]
    ax.legend(hs, [MLAB[m] for m in mats], loc=loc, ncol=ncol, bbox_to_anchor=anchor, frameon=False, fontsize=10)


# ------------------------------------------------------------------ geometry
def fig_geometry():
    c = dict(BASE)
    fig = plt.figure(figsize=(12, 5.6))
    gs = fig.add_gridspec(1, 3, width_ratios=[1, 1, 1.7], wspace=0.35)
    a0, a1, a2 = (fig.add_subplot(gs[i]) for i in range(3))
    draw_cell(a0, c, "ref", title="detailed via (reference)")
    draw_cell(a1, c, "rod", title="our via: equal-area cylinder")
    ro, ri = c["drill"] / 2, c["drill"] / 2 - c["plating"]
    draw_cell(a2, c, "ref", xlim=(0.08, 0.26), ylim=(1.50, 1.66), title="zoom: barrel meets top plane and pad (axis further left)")
    a2.annotate(f"barrel {c['plating'] * 1000:.0f} µm", (ri + c["plating"] / 2, 1.53), (0.20, 1.515), fontsize=10,
                arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8), color="#1d2330")
    a2.annotate(f"plane {c['tcu'] * 1000:.0f} µm", (0.23, 1.6 - c["tcu"] / 2), (0.205, 1.548), fontsize=10,
                arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8))
    a2.annotate("solder pad 50 µm, 1 W in", (0.17, 1.625), (0.09, 1.645), fontsize=10, color="#1d2330")
    rc = axisym.r_cell(c)
    for ax in (a0, a1):
        ax.text(0.0, -0.17, f"cell radius r_c = p/√π = {rc:.3f} mm", transform=ax.transAxes, fontsize=9, color=INK2)
    fig.text(0.5, -0.06, f"Baseline: drill {c['drill']} mm, plating {c['plating'] * 1000:.0f} µm, pitch {c['pitch']} mm, "
             f"{c['H']} mm FR4, {c['tcu'] * 1000:.0f} µm planes. Axis of symmetry at r = 0, outer radius adiabatic.",
             ha="center", fontsize=10, color=INK2)
    fig.text(0.5, -0.1, "1 W enters the top of the solder pad; the bottom face is held at a fixed temperature.",
             ha="center", fontsize=10, color=INK2)
    legend_patches(a2, ["barrel", "cu", "core", "fr4", "lid", "via"], ncol=3, anchor=(0.5, -0.22))
    fig.savefig(FIG / "geometry_baseline.png")
    plt.close(fig)


def fig_revolved():
    """The r-z cell revolved by 270 deg: what the 2D model stands for in 3D."""
    c = dict(BASE)
    rc, ro = axisym.r_cell(c), c["drill"] / 2
    ri = ro - c["plating"]
    fig = plt.figure(figsize=(7, 6))
    ax = fig.add_subplot(projection="3d")
    th = np.linspace(0, 1.5 * np.pi, 60)

    def cyl(r, z0, z1, col, alpha):
        T, Z = np.meshgrid(th, [z0, z1])
        ax.plot_surface(r * np.cos(T), r * np.sin(T), Z, color=col, alpha=alpha, linewidth=0, shade=True)

    def disk(r0, r1, z, col, alpha):
        T, R = np.meshgrid(th, [r0, r1])
        ax.plot_surface(R * np.cos(T), R * np.sin(T), np.full_like(T, z), color=col, alpha=alpha, linewidth=0, shade=True)

    def cut(r0, r1, z0, z1, col, alpha):        # the two flat faces of the 270 deg cut
        for t in (0, 1.5 * np.pi):
            R, Z = np.meshgrid([r0, r1], [z0, z1])
            ax.plot_surface(R * np.cos(t), R * np.sin(t), Z, color=col, alpha=alpha, linewidth=0, shade=False)
    for z0, z1, m in axisym._layers(c):
        if m == "cu":
            disk(ro, rc, z1, MCOL["cu"], 1)
            cut(ro, rc, z0, z1, MCOL["cu"], 1)
            cyl(rc, z0, z1, MCOL["cu"], 1)
        elif m == "fr4":
            cut(ro, rc, z0, z1, MCOL["fr4"], 0.55)
            cyl(rc, z0, z1, MCOL["fr4"], 0.25)
        else:
            disk(0, rc, z1, MCOL["lid"], 0.9)
            cut(0, rc, z0, z1, MCOL["lid"], 1)
    cyl(ro, 0, c["H"], MCOL["barrel"], 1)
    cyl(ri, 0, c["H"], MCOL["barrel"], 1)
    cut(ri, ro, 0, c["H"], MCOL["barrel"], 1)
    ax.set_box_aspect((1, 1, 1.4))
    ax.view_init(elev=22, azim=-35)
    ax.set_axis_off()
    ax.set_title("the r–z cell revolved (270° shown): one via of a via field", fontsize=11)
    fig.savefig(FIG / "revolved_baseline.png")
    plt.close(fig)


def fig_prism3d():
    """kitherm's via (8-sided prism, drill area) and the 3D reference (plated
    barrel, open core), each in a p x p cell, plus the top view of the prism."""
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    c = dict(BASE)
    p, H, t = c["pitch"], c["H"], c["tcu"]
    ro = c["drill"] / 2
    ri = ro - c["plating"]
    R8 = ro * math.sqrt(math.pi / (2 * math.sqrt(2)))            # equal area, as model.py / cells.py
    ang = np.radians(22.5 + 45 * np.arange(8))
    oc = np.c_[p / 2 + R8 * np.cos(ang), p / 2 + R8 * np.sin(ang)]
    fig = plt.figure(figsize=(13.5, 5.6))
    gs = fig.add_gridspec(1, 3, width_ratios=[1.15, 1.15, 0.85], wspace=0.05)

    def box(ax, z0, z1, col, alpha, x0=0, x1=p, y0=0, y1=p, ec="none"):
        P = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
        faces = [[(*P[i], z0), (*P[(i + 1) % 4], z0), (*P[(i + 1) % 4], z1), (*P[i], z1)] for i in range(4)]
        faces += [[(*q, z0) for q in P], [(*q, z1) for q in P]]
        ax.add_collection3d(Poly3DCollection(faces, fc=col, alpha=alpha, ec=ec, lw=0.3))

    def prism(ax, z0, z1, col):
        faces = [[(*oc[i], z0), (*oc[(i + 1) % 8], z0), (*oc[(i + 1) % 8], z1), (*oc[i], z1)] for i in range(8)]
        faces += [[(*q, z1) for q in oc]]
        ax.add_collection3d(Poly3DCollection(faces, fc=col, ec="#7a4a12", lw=0.6, alpha=1))

    def tube(ax, r0, r1, z0, z1, col):
        """The barrel with a 90 deg cut-away, so the open core shows."""
        th = np.linspace(np.radians(-13), np.radians(257), 60)   # open towards the viewer (azim -58)
        for r in (r1, r0):
            T, Z = np.meshgrid(th, [z0, z1])
            ax.plot_surface(p / 2 + r * np.cos(T), p / 2 + r * np.sin(T), Z, color=col, lw=0, shade=True)
        T, R = np.meshgrid(th, [r0, r1])
        ax.plot_surface(p / 2 + R * np.cos(T), p / 2 + R * np.sin(T), np.full_like(T, z1), color=col, lw=0)
        for a in (np.radians(-13), np.radians(257)):     # the two cut faces
            R, Z = np.meshgrid([r0, r1], [z0, z1])
            ax.plot_surface(p / 2 + R * np.cos(a), p / 2 + R * np.sin(a), Z, color="#c97b2b", lw=0, shade=False)

    for k, (title, model) in enumerate((("kitherm: 8-sided prism, drill area, k_eff", "prism"),
                                        ("3D reference: plated barrel (cut open), open core", "ref"))):
        ax = fig.add_subplot(gs[k], projection="3d")
        box(ax, 0, t, MCOL["cu"], 0.35)
        box(ax, H - t, H, MCOL["cu"], 0.35)
        box(ax, t, H - t, MCOL["fr4"], 0.10, ec="#4ca34c")
        if model == "prism":
            prism(ax, 0, H, MCOL["via"])
        else:
            tube(ax, ri, ro, 0, H, MCOL["barrel"])
        ax.set_xlim(0, p)
        ax.set_ylim(0, p)
        ax.set_zlim(0, H)
        ax.set_box_aspect((p, p, H))
        ax.view_init(elev=18, azim=-58)
        ax.set_axis_off()
        ax.set_title(title, fontsize=11)
    ax = fig.add_subplot(gs[2])
    ax.add_patch(matplotlib.patches.Polygon(oc - p / 2, fc=MCOL["via"], ec="#7a4a12", lw=1))
    th = np.linspace(0, 2 * np.pi, 200)
    ax.plot(ro * np.cos(th), ro * np.sin(th), "--", color="#1d2330", lw=1)
    ax.plot(ri * np.cos(th), ri * np.sin(th), ":", color="#1d2330", lw=0.8)
    ax.set_aspect("equal")
    ax.set_xlim(-0.2, 0.2)
    ax.set_ylim(-0.2, 0.2)
    ax.set_xlabel("x (mm)")
    ax.set_ylabel("y (mm)")
    ax.grid(alpha=0.3)
    ax.set_title("top view", fontsize=11, loc="left")
    ax.set_xlabel(f"x (mm)\n\noctagon: circumradius {R8 * 1000:.0f} µm, area = drill area\n"
                  f"dashed: drill Ø {c['drill'] * 1000:.0f} µm; dotted: barrel inner wall", fontsize=9.5)
    fig.text(0.5, -0.04, f"One p × p cell (p = {p} mm, {H} mm FR4, {t * 1000:.0f} µm planes; the solder pad on top is left out for clarity). "
             "The prism's flat faces mesh cleanly where it crosses thin copper; its k_eff = (k_Cu·A_barrel + k_fill·A_core) / A_drill.",
             ha="center", fontsize=9.5, color=INK2)
    fig.savefig(FIG / "prism_3d.png")
    plt.close(fig)


LAYER_CASES = [("baseline", "2 layers"), ("inner_planes_2", "4 layers"), ("inner_planes_4", "6 layers")]


def fig_layers_models():
    """2-, 4- and 6-layer vias: the 3D cell with the prism (top) and the 2D r-z
    reference cell (bottom). Inner planes are evenly spaced and fused to the barrel."""
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    from cells import layers as cell_layers
    fig = plt.figure(figsize=(13, 8.4))
    gs = fig.add_gridspec(2, 3, height_ratios=[1.25, 1], hspace=0.12, wspace=0.25)
    for k, (case, lab) in enumerate(LAYER_CASES):
        over = dict(SWEEP + STUDY).get(case, {})
        c = dict(BASE, **over)
        p, H = c["pitch"], c["H"]
        ro = c["drill"] / 2
        R8 = ro * math.sqrt(math.pi / (2 * math.sqrt(2)))
        ang = np.radians(22.5 + 45 * np.arange(8))
        oc = np.c_[p / 2 + R8 * np.cos(ang), p / 2 + R8 * np.sin(ang)]
        ax = fig.add_subplot(gs[0, k], projection="3d")
        for z0, z1, m in cell_layers(c):
            P = np.array([[0, 0], [p, 0], [p, p], [0, p]])
            faces = [[(*P[i], z0), (*P[(i + 1) % 4], z0), (*P[(i + 1) % 4], z1), (*P[i], z1)] for i in range(4)]
            faces += [[(*q, z0) for q in P], [(*q, z1) for q in P]]
            if m == "cu":
                ax.add_collection3d(Poly3DCollection(faces, fc=MCOL["cu"], alpha=0.45, ec="none"))
            elif m == "fr4":
                ax.add_collection3d(Poly3DCollection(faces, fc=MCOL["fr4"], alpha=0.07, ec="#4ca34c", lw=0.2))
        faces = [[(*oc[i], 0), (*oc[(i + 1) % 8], 0), (*oc[(i + 1) % 8], H), (*oc[i], H)] for i in range(8)]
        faces += [[(*q, H) for q in oc]]
        ax.add_collection3d(Poly3DCollection(faces, fc=MCOL["via"], ec="#7a4a12", lw=0.5))
        ax.set_xlim(0, p); ax.set_ylim(0, p); ax.set_zlim(0, H)
        ax.set_box_aspect((p, p, H))
        ax.view_init(elev=16, azim=-58)
        ax.set_axis_off()
        n_in = c["inner"]
        ax.set_title(f"{lab}: {n_in} inner plane{'s' if n_in != 1 else ''}" if n_in else f"{lab}: outer planes only", fontsize=11)
        a2 = fig.add_subplot(gs[1, k])
        draw_cell(a2, c, "ref", title="2D reference cell (r–z)")
        a2.set_xlim(0, axisym.r_cell(c))
    legend_patches(fig.axes[-1], ["barrel", "cu", "core", "fr4", "lid"], ncol=5, anchor=(-0.9, -0.28))
    fig.savefig(FIG / "layers_models.png")
    plt.close(fig)


def fig_layers_results():
    cs = A.get("cases", {})
    rows = [(case, lab) for case, lab in LAYER_CASES if case in cs and "cells3d" in cs[case]]
    if len(rows) < 2:
        return
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.3), gridspec_kw=dict(width_ratios=[0.8, 1, 1], wspace=0.35))
    x = np.arange(len(rows))
    v = [100 * (cs[c]["k_ratio"] - 1) for c, _ in rows]
    axs[0].bar(x, v, color=COL["cal"], width=0.55)
    for xi, y in zip(x, v):
        axs[0].text(xi, y + 0.05, f"{y:+.2f}", ha="center", va="bottom", fontsize=9, color=INK2)
    axs[0].set_xticks(x, [l for _, l in rows])
    axs[0].set_ylabel("k_cal / k_area − 1 (%)")
    axs[0].set_title("k from the 2D cell", fontsize=11, loc="left")
    axs[0].grid(axis="y", alpha=0.3)
    for ax, kind, title in ((axs[1], "z", "3D prism cell, through the board"), (axs[2], "x", "3D prism cell, in-plane")):
        w = 0.2
        series = [("ours_fine", "err_area_pct", "k_area, fine", COL["area"], 1.0), ("ours_fine", "err_cal_pct", "k_cal, fine", COL["cal"], 1.0),
                  ("ours_prod", "err_area_pct", "k_area, coarse", COL["area"], 0.45), ("ours_prod", "err_cal_pct", "k_cal, coarse", COL["cal"], 0.45)]
        for j, (m, key, lab, col, al) in enumerate(series):
            vals = [cs[c]["cells3d"].get(f"{kind}_{m}", {}).get(key, np.nan) for c, _ in rows]
            ax.bar(x + (j - 1.5) * w, vals, w * 0.92, color=col, alpha=al, label=lab)
        ax.axhline(0, color="#1d2330", lw=0.8)
        ax.set_xticks(x, [l for _, l in rows])
        ax.set_ylabel("error vs 3D detailed reference (%)")
        ax.set_title(title, fontsize=11, loc="left")
        ax.grid(axis="y", alpha=0.3)
    axs[2].legend(fontsize=8.5, frameon=False, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    fig.savefig(FIG / "layers_results.png")
    plt.close(fig)


# ------------------------------------------------------------------ follow-up tests
VARS = dict(axisym.VARIANTS)
THIN_N = ["board_0.4_d0.2", "board_0.4_d0.3", "board_0.6_d0.2", "board_0.6_d0.3", "board_0.8_d0.2", "board_0.8"]
MICRO_N = ["microvia_60um", "microvia_100um", "microvia_60um_filled", "microvia_stacked_filled"]
NONUNI_N = ["solder_wick_30", "solder_wick_60", "solder_wick_100", "vippo_epoxy", "vippo_epoxy_hi", "knee_thin_15um", "backdrill_0.4mm"]


def case_params(name):
    return dict(BASE, **(dict(SWEEP + STUDY).get(name) or VARS.get(name) or {}))


def fig_mesh_sweep():
    cs = A.get("cases", {})
    names = [n for n in ("baseline", "drill_0.2", "drill_0.6", "board_0.8", "inner_planes_2", "inner_planes_4") if "mesh_sweep" in cs.get(n, {})]
    if not names:
        return
    fig, axs = plt.subplots(1, 2, figsize=(13, 4.8), sharex=True)
    sizes = [0.35, 0.2, 0.1, 0.05]
    pal = ["#2a78d6", "#eb6834", "#1baf7a", "#6250d6", "#e87ba4", "#8a6d1f"]
    for ax, kind, title in ((axs[0], "z", "through the board"), (axs[1], "x", "in-plane")):
        for j, n in enumerate(names):
            ms = cs[n]["mesh_sweep"]
            for lab, ls in (("area", "-"), ("cal", "--")):
                ys = [ms.get(f"{kind}_{h:g}_{lab}", {}).get("err_pct", np.nan) for h in sizes]
                ax.plot(sizes, ys, ls, marker="o", ms=5, lw=1.8, color=pal[j], label=f"{label(n)}" if lab == "area" else None)
        ax.axhline(0, color="#1d2330", lw=0.8)
        ax.set_xscale("log")
        ax.invert_xaxis()
        ax.set_xticks(sizes, [f"{h:g}" for h in sizes])
        ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        ax.set_xlabel("element size in the cell (mm), finer →")
        ax.set_ylabel("prism error vs 3D detailed reference (%)")
        ax.set_title(title, fontsize=11, loc="left")
        ax.grid(alpha=0.3)
    axs[1].legend(fontsize=8.5, frameon=False, loc="upper left", bbox_to_anchor=(1.02, 1.0), title="solid: k_area\ndashed: k_cal", title_fontsize=8.5)
    fig.savefig(FIG / "mesh_sweep.png")
    plt.close(fig)


def fig_variant_geometry(names, fname, titles=None, zoom=None, ncols=None):
    names = [n for n in names if n in VARS or n in dict(SWEEP)]
    nc = ncols or len(names)
    nr = int(math.ceil(len(names) / nc))
    fig, axs = plt.subplots(nr, nc, figsize=(3.0 * nc, 4.3 * nr), squeeze=False)
    for ax, n in zip(axs.flat, names):
        c = case_params(n)
        z = (zoom or {}).get(n)
        draw_cell(ax, c, "ref", xlim=z[0] if z else None, ylim=z[1] if z else None, title=(titles or {}).get(n, label(n)))
        ax.title.set_fontsize(9.5)
        ax.tick_params(labelsize=8)
        ax.xaxis.label.set_size(9)
        ax.yaxis.label.set_size(9)
    for ax in list(axs.flat)[len(names):]:
        ax.set_axis_off()
    fig.tight_layout()
    fig.savefig(FIG / fname)
    plt.close(fig)


def draw3d_segments(ax, c, cut=True):
    """3D cut-away of a segmented via cell (revolved r-z drawing, 270 deg)."""
    rc = axisym.r_cell(c)
    th = np.linspace(np.radians(-13), np.radians(257), 48) if cut else np.linspace(0, 2 * np.pi, 60)

    def surf(r0, r1, z0, z1, col, alpha=1.0):
        T, Z = np.meshgrid(th, [z0, z1])
        R = np.where(Z == z0, r0, r1)
        ax.plot_surface(R * np.cos(T), R * np.sin(T), Z, color=col, alpha=alpha, lw=0, shade=True)

    def disk(ra, rb, z, col, alpha=1.0):
        T, R = np.meshgrid(th, [ra, rb])
        ax.plot_surface(R * np.cos(T), R * np.sin(T), np.full_like(T, z), color=col, alpha=alpha, lw=0, shade=True)

    def cutface(pts, col, alpha=1.0):
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection
        for a in (th[0], th[-1]):
            ax.add_collection3d(Poly3DCollection([[(r * np.cos(a), r * np.sin(a), z) for r, z in pts]], fc=col, ec="none", alpha=alpha))
    if not c.get("segments"):           # a plain via, drawn as one segment
        ro = c["drill"] / 2
        c = dict(c, segments=[dict(z0=0.0, z1=c["H"], r0=ro, r1=ro, t=c["plating"], core=c.get("fill", "air"))])

    def r_hole(z0, z1):
        rs = [max(sg["r0"], sg["r1"]) for sg in c["segments"] if sg["z0"] < z1 - 1e-9 and sg["z1"] > z0 + 1e-9]
        return max(rs) if rs else 0.0
    for z0, z1, m in axisym._layers(c):
        rh = 0.0 if m == "lid" else r_hole(z0, z1)
        if m == "fr4":
            surf(rc, rc, z0, z1, MCOL["fr4"], 0.15)
            cutface([(rh, z0), (rc, z0), (rc, z1), (rh, z1)], MCOL["fr4"], 0.45)
        elif m == "lid":                # the pad: outline only, so the via shows
            T = th
            for z in (z0, z1):
                ax.plot(rc * np.cos(T), rc * np.sin(T), z, color="#5b6472", lw=0.8)
            cutface([(0, z0), (rc, z0), (rc, z1), (0, z1)], MCOL["lid"], 0.35)
        else:
            col = MCOL[m]
            disk(rh, rc, z1, col, 0.55)
            surf(rc, rc, z0, z1, col)
            cutface([(rh, z0), (rc, z0), (rc, z1), (rh, z1)], col)
    for i, sg in enumerate(c["segments"]):
        z0, z1, r0, r1, t = sg["z0"], sg["z1"], sg["r0"], sg["r1"], sg.get("t", 0.0)
        if t >= min(r0, r1) - 1e-9:
            cutface([(0, z0), (r0, z0), (r1, z1), (0, z1)], MCOL["barrel"])
            surf(r0, r1, z0, z1, MCOL["barrel"])
            continue
        cc = core_col(c, i)
        if cc != MCOL["core"]:
            cutface([(0, z0), (r0 - t, z0), (r1 - t, z1), (0, z1)], cc)
            surf(r0 - t, r1 - t, z0, z1, cc)
        if t > 1e-9:
            cutface([(r0 - t, z0), (r0, z0), (r1, z1), (r1 - t, z1)], MCOL["barrel"])
            surf(r0 - t, r1 - t, z0, z1, MCOL["barrel"])
    zt = max(z1 for _, z1, _ in axisym._layers(c))
    ax.set_xlim(-rc, rc); ax.set_ylim(-rc, rc); ax.set_zlim(0, zt)
    ax.set_box_aspect((2 * rc, 2 * rc, zt))
    ax.view_init(elev=20, azim=-58)
    ax.set_axis_off()


def fig_variant_3d(names, fname, titles=None):
    names = [n for n in names if n in VARS]
    fig = plt.figure(figsize=(3.4 * len(names), 4.6))
    for k, n in enumerate(names):
        ax = fig.add_subplot(1, len(names), k + 1, projection="3d")
        draw3d_segments(ax, case_params(n))
        ax.set_title((titles or {}).get(n, label(n)), fontsize=10)
    fig.subplots_adjust(wspace=0.02, left=0, right=1)
    fig.savefig(FIG / fname)
    plt.close(fig)


def fig_variant_mesh(work: Path, items, fname):
    """items: [(case, title, (xlim, ylim))] -> 2D reference mesh zooms."""
    items = [it for it in items if (work / it[0] / "ref_L1" / "cell.msh").exists()]
    if not items:
        return
    fig, axs = plt.subplots(1, len(items), figsize=(4.4 * len(items), 4.6), squeeze=False)
    for ax, (n, title, (xl, yl)) in zip(axs.flat, items):
        X, tri, g = load_run(work / n / "ref_L1")
        for m in np.unique(g):
            sel = g == m
            col = MCOL.get(m) or (core_col(case_params(n), int(m[5:])) if m.startswith("core_") else "#ddd")
            ax.tripcolor(X[:, 0], X[:, 1], tri[sel], facecolors=np.zeros(sel.sum()),
                         cmap=matplotlib.colors.ListedColormap([col]), alpha=0.4, edgecolors="none")
        ax.triplot(X[:, 0], X[:, 1], tri, lw=0.3, color="#1d2330")
        ax.set_xlim(*xl); ax.set_ylim(*yl)
        ax.set_aspect("equal"); ax.grid(False)
        ax.set_xlabel("r (mm)"); ax.set_ylabel("z (mm)")
        ax.set_title(f"{title}: {len(tri) / 1000:.1f} k triangles", fontsize=10, loc="left")
    fig.tight_layout()
    fig.savefig(FIG / fname)
    plt.close(fig)


def fig_variant_field(work: Path, items, fname):
    items = [it for it in items if (work / it[0] / "ref_L1" / "mesh").exists()]
    if not items:
        return
    fig, axs = plt.subplots(1, len(items), figsize=(4.4 * len(items), 5.0), squeeze=False, layout="constrained")
    for ax, (n, title, (xl, yl)) in zip(axs.flat, items):
        c = case_params(n)
        X, tri, T, cen, q = field(work / n / "ref_L1", c)
        tp = ax.tripcolor(X[:, 0], X[:, 1], tri, T, shading="gouraud", cmap="inferno")
        ax.tricontour(X[:, 0], X[:, 1], tri, T, levels=14, colors="white", linewidths=0.4, alpha=0.6)
        gx, gy = np.linspace(*xl, 100), np.linspace(*yl, 160)
        GX, GY = np.meshgrid(gx, gy)
        it = matplotlib.tri.Triangulation(X[:, 0], X[:, 1], tri).get_trifinder()(GX, GY)
        U = np.where(it >= 0, q[it, 0], 0.0); V = np.where(it >= 0, q[it, 1], 0.0)
        mag = np.hypot(U, V)
        ax.streamplot(gx, gy, U, V, color="#7fd4ff", linewidth=0.3 + 1.6 * np.sqrt(mag / mag.max()), density=1.0, arrowsize=0.6)
        ax.set_xlim(*xl); ax.set_ylim(*yl); ax.set_aspect("equal"); ax.grid(False)
        ax.set_xlabel("r (mm)"); ax.set_ylabel("z (mm)")
        ax.set_title(title, fontsize=10, loc="left")
        fig.colorbar(tp, ax=ax, shrink=0.8, label="T rise (K) for 1 W")
    fig.savefig(FIG / fname)
    plt.close(fig)


def fig_variant_results(names, fname, title):
    cs = A.get("cases", {})
    names = [n for n in names if n in cs and "R_ref" in cs[n]]
    if not names:
        return
    fig, axs = plt.subplots(1, 2, figsize=(13, 0.5 * len(names) + 1.8), sharey=True, gridspec_kw=dict(width_ratios=[1, 1.4]))
    y = np.arange(len(names))[::-1]
    e2 = [cs[n]["err_rod_area_pct"] for n in names]
    kr = [100 * (cs[n]["k_ratio"] - 1) for n in names]
    axs[0].barh(y + 0.18, e2, 0.34, color=COL["area"], label="R with k_area vs R_ref (2D)")
    axs[0].barh(y - 0.18, kr, 0.34, color=COL["cal"], label="k_cal / k_area − 1")
    axs[0].axvline(0, color="#1d2330", lw=0.8)
    axs[0].set_yticks(y, [label(n) for n in names], fontsize=9)
    axs[0].set_xlabel("%")
    axs[0].set_title("2D cell: how far off is k_area?", fontsize=10.5, loc="left")
    axs[0].legend(fontsize=8.5, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.04))
    axs[0].grid(axis="x", alpha=0.3)
    for kind, model, off, lab, col, al in (("z", "ours_fine", 0.27, "k_area, fine", COL["area"], 1), ("z", "ours_fine", 0.09, "k_cal, fine", COL["cal"], 1),
                                           ("z", "ours_prod", -0.09, "k_area, coarse", COL["area"], 0.45), ("z", "ours_prod", -0.27, "k_cal, coarse", COL["cal"], 0.45)):
        key = "err_area_pct" if "area" in lab else "err_cal_pct"
        v = [cs[n].get("cells3d", {}).get(f"{kind}_{model}", {}).get(key, np.nan) for n in names]
        axs[1].barh(y + off, v, 0.17, color=col, alpha=al, label=lab)
    d3 = [100 * (cs[n]["R_ref"] / C3[n]["z_ref_L1"]["R_cell"] - 1) if n in C3 and "R_cell" in C3[n].get("z_ref_L1", {}) else np.nan for n in names]
    axs[1].scatter(d3, y, marker="D", s=26, color=COL["ref3d"], zorder=3, label="2D ref vs 3D ref")
    axs[1].axvline(0, color="#1d2330", lw=0.8)
    axs[1].set_xlabel("error vs 3D detailed reference (%)")
    axs[1].set_title("3D prism cells, through the board", fontsize=10.5, loc="left")
    axs[1].legend(fontsize=8.5, frameon=False, ncol=3, loc="lower left", bbox_to_anchor=(0, 1.04))
    axs[1].grid(axis="x", alpha=0.3)
    fig.suptitle(title, x=0.01, ha="left", fontsize=11, y=1.12)
    fig.savefig(FIG / fname)
    plt.close(fig)


def fig_blocks_mesh(studies_work: Path):
    """The tool's own mesh slice through a dielectric layer of ThinPAK V10:
    one prism per via vs one block for the array."""
    from kitherm.preview import MeshPreview
    dirs = (("one prism per via (435 vias)", studies_work / "thinpak" / "10"),
            ("via_mode = \"blocks\": one block", studies_work / "thinpak" / "10_via_mode-blocks"))
    if not all((d / "model.msh").exists() for _, d in dirs):
        return
    fig, axs = plt.subplots(1, 2, figsize=(12, 5.4))
    for ax, (title, d) in zip(axs, dirs):
        mp = MeshPreview(d)
        lv = [l for l in mp.info["levels"] if l.get("type") == "dielectric"]
        f, _ = mp.layer(lv[0]["name"])
        im = plt.imread(f)
        h, w = im.shape[:2]
        ax.imshow(im[int(0.27 * h):int(0.66 * h), int(0.18 * w):int(0.82 * w)])
        ax.set_axis_off()
        info = json.loads((d / "model.json").read_text())
        ax.set_title(f"{title}: {info.get('elements', 0) / 1000:.0f} k elements", fontsize=11, loc="left")
    fig.text(0.5, 0.02, "ThinPAK 8x8 V10, slice through the top dielectric layer (the tool's mesh preview). Green: FR4; brown: the block; rings: vias.",
             ha="center", fontsize=9.5, color=INK2)
    fig.savefig(FIG / "blocks_mesh.png")
    plt.close(fig)


def fig_board_cells():
    b = A.get("boards", {})
    picks = [("gn005_L1", "nominal", "GN005 L1\n2 layers, 70 µm, p 0.64 mm"),
             ("thinpak8x8_V1", "nominal", "ThinPAK V1\n4 layers, 35 µm, p 1.5 mm"),
             ("thinpak8x8_V7", "nominal", "ThinPAK V7\n4 layers, 35 µm, p 0.75 mm")]
    picks = [p for p in picks if p[0] in b]
    if not picks:
        return
    wr = [axisym.r_cell(next(iter(b[st][cs].values()))["params"]) for st, cs, _ in picks]
    fig, axs = plt.subplots(1, len(picks), figsize=(11, 5.6), gridspec_kw=dict(width_ratios=wr, wspace=0.6))
    for ax, (stem, case, title) in zip(np.atleast_1d(axs), picks):
        d, r = next(iter(b[stem][case].items()))
        c = r["params"]
        c["layers"] = [tuple(x) for x in c["layers"]]
        draw_cell(ax, c, "ref", title=title)
        ax.text(0.0, -0.2, f"drill {d} mm, {r['count']} holes\nk_area {r['k_area']:.1f} → k_cal {r['k_cal']:.1f} W/mK",
                transform=ax.transAxes, ha="left", va="top", fontsize=9.5)
    legend_patches(np.atleast_1d(axs)[len(picks) // 2], ["barrel", "cu", "core", "fr4", "lid"], ncol=5, anchor=(0.5, -0.36))
    fig.savefig(FIG / "geometry_boards.png")
    plt.close(fig)


# ------------------------------------------------------------------ mesh and fields
def load_run(d: Path):
    names, (ids, xyz), tris, tags = read_msh22(d / "cell.msh")
    pos = {int(i): j for j, i in enumerate(ids)}
    tri = np.vectorize(pos.get)(tris)
    gname = np.array([names.get(t, (2, "?"))[1] for t in tags])
    return xyz, tri, gname


def fig_mesh(work: Path):
    dref, drod = work / "baseline" / "ref_L1", work / "baseline" / "rod_L1"
    if not (dref / "cell.msh").exists():
        return
    c = dict(BASE)
    fig, axs = plt.subplots(1, 3, figsize=(12, 5.6), gridspec_kw=dict(width_ratios=[1, 1, 1.7], wspace=0.35))
    for ax, d, model, title in ((axs[0], dref, "ref", "reference"), (axs[1], drod, "rod", "our via (cylinder)"),
                                (axs[2], dref, "ref", "reference, zoom at the barrel / top plane")):
        X, tri, g = load_run(d)
        for m in np.unique(g):
            s = g == m
            ax.tripcolor(X[:, 0], X[:, 1], tri[s], facecolors=np.zeros(s.sum()), cmap=matplotlib.colors.ListedColormap([MCOL.get(m, "#ddd")]),
                         alpha=0.35, edgecolors="none")
        ax.triplot(X[:, 0], X[:, 1], tri, lw=0.15 if ax is not axs[2] else 0.35, color="#1d2330")
        ax.set_aspect("equal")
        ax.grid(False)
        ax.set_xlabel("r (mm)")
        ax.set_ylabel("z (mm)")
        n = len(tri)
        ax.set_title(f"{title}: {n / 1000:.1f} k triangles", fontsize=11, loc="left")
        if ax is axs[2]:
            ax.set_xlim(0.10, 0.20)
            ax.set_ylim(1.52, 1.66)
        else:
            ax.set_xlim(0, axisym.r_cell(c))
            ax.set_ylim(0, 1.65)
    fig.text(0.5, -0.02, "Graded to plating/4 (6 µm) at the barrel walls, plane copper / 4 through each plane; "
             "2D, so the reference takes seconds (the 3D reference cell: 581 k tetrahedra).", ha="center", fontsize=10, color=INK2)
    fig.savefig(FIG / "mesh_baseline.png")
    plt.close(fig)


def field(d: Path, c, k_rod=None):
    vtu = sorted(d.rglob("case*.vtu"))[-1]
    X, _, _, temp, _, tri, tg = read_vtu(vtu)
    temp = temp - K0
    bodies, _ = elmer.read_names(d / "mesh")
    id2 = {v: k for k, v in bodies.items()}
    k = np.array([axisym.conductivity(c, id2.get(int(t), "fr4"), k_rod) for t in tg])
    P = X[tri][:, :, :2]
    D = np.stack([P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]], axis=1)
    tt = temp[tri]
    dT = np.stack([tt[:, 1] - tt[:, 0], tt[:, 2] - tt[:, 0]], axis=1)
    g = np.linalg.solve(D, dT[..., None])[..., 0]        # K/mm
    q = -k[:, None] * g * 1e3                            # W/m2
    return X, tri, temp, P.mean(axis=1), q


def fig_field(work: Path):
    dref, drod = work / "baseline" / "ref_L1", work / "baseline" / "rod_L1"
    rec = A.get("cases", {}).get("baseline")
    if not rec or not (dref / "mesh").exists():
        return
    c = dict(BASE)
    fr = field(dref, c)
    fo = field(drod, c, rec["k_cal"])
    vmax = max(fr[2].max(), fo[2].max())
    fig, axs = plt.subplots(1, 3, figsize=(13, 6.2), gridspec_kw=dict(width_ratios=[1, 1, 1.7]), layout="constrained")
    for ax, (X, tri, T, cen, q), title, zoom in ((axs[0], fr, "reference", False), (axs[1], fo, f"our via, k_cal {rec['k_cal']:.1f}", False),
                                                  (axs[2], fr, "reference, zoom: heat entering the barrel", True)):
        tp = ax.tripcolor(X[:, 0], X[:, 1], tri, T, shading="gouraud", cmap="inferno", vmin=0, vmax=vmax)
        if not zoom:
            tp_full = tp
            ax.tricontour(X[:, 0], X[:, 1], tri, T, levels=np.linspace(0, vmax, 12), colors="white", linewidths=0.4, alpha=0.6)
        if zoom:
            ax.set_xlim(0.10, 0.30)
            ax.set_ylim(1.45, 1.66)
            sel = (cen[:, 0] > 0.10) & (cen[:, 0] < 0.30) & (cen[:, 1] > 1.45)
        else:
            ax.set_xlim(0, axisym.r_cell(c))
            ax.set_ylim(0, 1.65)
            sel = np.ones(len(cen), bool)
        # heat-flow streamlines: per-triangle flux k grad T sampled on a grid
        xs, ys = ax.get_xlim(), ax.get_ylim()
        gx, gy = np.linspace(*xs, 120), np.linspace(*ys, 240 if not zoom else 160)
        GX, GY = np.meshgrid(gx, gy)
        tf = matplotlib.tri.Triangulation(X[:, 0], X[:, 1], tri).get_trifinder()
        it = tf(GX, GY)
        U = np.where(it >= 0, q[it, 0], 0.0)
        V = np.where(it >= 0, q[it, 1], 0.0)
        mag = np.hypot(U, V)
        lw = 0.3 + 1.6 * np.sqrt(mag / mag.max())
        ax.streamplot(gx, gy, U, V, color="#7fd4ff", linewidth=lw, density=(0.7, 1.4) if not zoom else 1.2,
                      arrowsize=0.7, broken_streamlines=True)
        if zoom:
            tp_z = tp
            tp.set_clim(T[(X[:, 0] < 0.3) & (X[:, 1] > 1.45)].min(), T.max())
        ax.set_aspect("equal")
        ax.set_title(title, fontsize=11, loc="left")
        ax.set_xlabel("r (mm)")
        ax.set_ylabel("z (mm)")
        ax.grid(False)
    cb = fig.colorbar(tp_full, ax=axs[:2], shrink=0.85, location="right")
    cb.set_label("temperature rise (K) for 1 W")
    cz = fig.colorbar(tp_z, ax=axs[2], shrink=0.85)
    cz.set_label("temperature rise (K), zoom range")
    fig.text(0.5, -0.03, f"Baseline cell. R: reference {rec['R_ref']:.2f} K/W; our via at k_area {rec['k_area']:.1f}: "
             f"{rec['R_rod_area']:.2f} ({rec['err_rod_area_pct']:+.2f} %); our via at k_cal: {rec['R_rod_cal']:.2f}. "
             "Streamlines: heat flow, width ∝ √|q|.", ha="center", fontsize=10, color=INK2)
    fig.savefig(FIG / "field_baseline.png")
    plt.close(fig)


# ------------------------------------------------------------------ charts
ORDER = [n for n, _ in SWEEP] + [n for n, _ in STUDY]


def cases():
    cs = A.get("cases", {})
    return [n for n in ORDER if n in cs and "R_ref" in cs[n]]


def fig_axi_vs_3d():
    cs = A["cases"]
    names = [n for n in ORDER + [n for n, _ in axisym.VARIANTS] if n in cs and "R_ref" in cs[n] and n in C3
             and "R_cell" in C3[n].get("z_ref_L1", {})]
    names = list(dict.fromkeys(names))
    d = [100 * (cs[n]["R_ref"] / C3[n]["z_ref_L1"]["R_cell"] - 1) for n in names]
    fig, ax = plt.subplots(figsize=(13, 4.4))
    x = np.arange(len(names))
    ax.bar(x, d, color=COL["ref"], width=0.6)
    ax.axhline(0, color="#1d2330", lw=0.8)
    ax.set_xticks(x, [label(n) for n in names], rotation=40, ha="right")
    ax.set_ylabel("2D axisym R − 3D reference R (%)")
    ax.grid(axis="y", alpha=0.3)
    ax.set_title("2D axisymmetric reference vs 3D detailed reference (square cell → equal-area disc)", fontsize=11, loc="left")
    for xi, v in zip(x, d):
        ax.text(xi, v + 0.02, f"{v:+.1f}", ha="center", va="bottom", fontsize=7, color=INK2)
    ax.set_ylim(min(0, min(d)) - 0.15, max(d) + 0.25)
    ax.tick_params(axis="x", labelsize=8)
    fig.savefig(FIG / "axi_vs_3d.png")
    plt.close(fig)


def fig_kratio():
    cs = A["cases"]
    names = cases()
    v = [100 * (cs[n]["k_ratio"] - 1) for n in names]
    fig, ax = plt.subplots(figsize=(11, 4.2))
    x = np.arange(len(names))
    ax.bar(x, v, color=COL["cal"], width=0.6)
    ax.axhline(0, color="#1d2330", lw=0.8)
    ax.set_xticks(x, [label(n) for n in names], rotation=40, ha="right")
    ax.set_ylabel("k_cal / k_area − 1 (%)")
    ax.grid(axis="y", alpha=0.3)
    ax.set_title("How much the 2D cell raises the via conductivity over the area formula", fontsize=11, loc="left")
    for xi, y in zip(x, v):
        ax.text(xi, y + (0.05 if y >= 0 else -0.05), f"{y:+.1f}", ha="center", va="bottom" if y >= 0 else "top", fontsize=8, color=INK2)
    fig.savefig(FIG / "k_ratio.png")
    plt.close(fig)


def fig_cells3d():
    cs = A["cases"]
    names = [n for n in cases() if "cells3d" in cs[n]]
    fig, axs = plt.subplots(1, 4, figsize=(13, 6.2), sharey=True)
    y = np.arange(len(names))[::-1]
    for ax, (kind, model, title) in zip(axs, (("z", "ours_fine", "through board, fine mesh"),
                                             ("z", "ours_prod", "through board, coarse mesh"),
                                             ("x", "ours_fine", "in-plane, fine mesh"),
                                             ("x", "ours_prod", "in-plane, coarse mesh"))):
        ea = [cs[n]["cells3d"].get(f"{kind}_{model}", {}).get("err_area_pct", np.nan) for n in names]
        ec = [cs[n]["cells3d"].get(f"{kind}_{model}", {}).get("err_cal_pct", np.nan) for n in names]
        for yi, a_, c_ in zip(y, ea, ec):
            ax.plot([a_, c_], [yi, yi], color="#c4c9d2", lw=1.5, zorder=1)
        ax.scatter(ea, y, s=46, color=COL["area"], label="k_area (today)", zorder=2, edgecolor="white", linewidth=1.5)
        ax.scatter(ec, y, s=46, color=COL["cal"], label="k_cal (2D cell)", zorder=3, edgecolor="white", linewidth=1.5)
        ax.axvline(0, color="#1d2330", lw=0.8)
        ax.set_title(title, fontsize=10.5, loc="left")
        ax.set_xlabel("error vs 3D reference (%)")
        ax.grid(axis="x", alpha=0.3)
    axs[0].set_yticks(y, [label(n) for n in names])
    axs[0].legend(loc="upper center", bbox_to_anchor=(2.2, 1.13), ncol=2, frameon=False)
    fig.savefig(FIG / "cells3d_before_after.png")
    plt.close(fig)


def fig_studies():
    f = HERE / "studies_results.json"
    if not f.exists():
        return
    rows = [r for r in json.loads(f.read_text()) if r.get("ok")]
    get = {(r["study"], r["board"], r["case"]): r for r in rows}
    fig, axs = plt.subplots(1, 2, figsize=(13, 4.8), gridspec_kw=dict(width_ratios=[5, 3]))
    for ax, study, boards, pairs, key, refkey, ylab in (
            (axs[0], "thinpak", (1, 3, 6, 7, 10), [("nominal", "axisym", "open"), ("copper_filled", "axisym_cu_filled", "Cu-filled")],
             "rth", "rth_measured", "Rth (K/W)"),
            (axs[1], "gn005", (1, 5, 8), [("nominal", "axisym", "25 µm"), ("plating_12p5um", "axisym_plating_12p5um", "12.5 µm")],
             "r_pcb", "gn005_r_pcb", "R_PCB (K/W)")):
        x = np.arange(len(boards))
        w = 0.8 / (2 * len(pairs))
        i = 0
        alphas = [1.0, 0.55]
        for pi, (a_, c_, lab) in enumerate(pairs):
            for case, col, nm in ((a_, COL["area"], "k_area"), (c_, COL["cal"], "k_cal")):
                v = [get.get((study, b, case), {}).get(key, np.nan) for b in boards]
                ax.bar(x - 0.4 + w / 2 + i * w, v, width=w * 0.92, color=col, alpha=alphas[pi], label=f"{nm}, {lab}")
                i += 1
        refs = [next((r[refkey] for r in rows if r["study"] == study and r["board"] == b), np.nan) for b in boards]
        ax.plot(x, refs, "D", color=COL["ref3d"], ms=7, label="measured" if study == "thinpak" else "GN005 (ElectroFlo)")
        ax.set_xticks(x, [f"V{b}" if study == "thinpak" else f"L{b}" for b in boards])
        ax.set_ylabel(ylab)
        ax.grid(axis="y", alpha=0.3)
        ax.set_title("ThinPAK 8x8" if study == "thinpak" else "GN005", fontsize=11, loc="left")
        ax.legend(fontsize=8.5, frameon=False, ncol=1 if study == "gn005" else 2)
    fig.savefig(FIG / "studies_axisym.png")
    plt.close(fig)


# ------------------------------------------------------------------ explanatory figures (story deck)
def _field_panel(ax, d: Path, c, xl, yl, k_rod=None, title="", clim=None, density=1.2, contours=True):
    """Temperature (gouraud) + heat-flow streamlines of a solved 2D cell in d."""
    X, tri, T, cen, q = field(d, c, k_rod)
    tp = ax.tripcolor(X[:, 0], X[:, 1], tri, T, shading="gouraud", cmap="inferno")
    sel = (X[:, 0] >= xl[0]) & (X[:, 0] <= xl[1]) & (X[:, 1] >= yl[0]) & (X[:, 1] <= yl[1])
    lo, hi = clim or (float(T[sel].min()), float(T[sel].max()))
    tp.set_clim(lo, hi)
    if contours:
        ax.tricontour(X[:, 0], X[:, 1], tri, T, levels=np.linspace(lo, hi, 12), colors="white", linewidths=0.35, alpha=0.55)
    gx, gy = np.linspace(*xl, 140), np.linspace(*yl, 160)
    GX, GY = np.meshgrid(gx, gy)
    it = matplotlib.tri.Triangulation(X[:, 0], X[:, 1], tri).get_trifinder()(GX, GY)
    U = np.where(it >= 0, q[it, 0], 0.0)
    V = np.where(it >= 0, q[it, 1], 0.0)
    mag = np.hypot(U, V)
    ax.streamplot(gx, gy, U, V, color="#7fd4ff", linewidth=0.3 + 1.8 * np.sqrt(mag / max(mag.max(), 1e-30)),
                  density=density, arrowsize=0.7)
    ax.set_xlim(*xl)
    ax.set_ylim(*yl)
    ax.set_aspect("equal")
    ax.grid(False)
    ax.set_xlabel("r (mm)")
    ax.set_ylabel("z (mm)")
    ax.set_title(title, fontsize=10.5, loc="left")
    return tp


def _note(ax, xy, xytext, text, color="white"):
    ax.annotate(text, xy, xytext, fontsize=9.5, color=color, fontweight="bold",
                arrowprops=dict(arrowstyle="-|>", color=color, lw=1.2), ha="left", va="center",
                bbox=dict(boxstyle="round,pad=0.25", fc="#1d2330", ec="none", alpha=0.75))


def fig_mech_constriction(work: Path):
    dref, drod = work / "baseline" / "ref_L1", work / "baseline" / "rod_L1"
    rec = A.get("cases", {}).get("baseline")
    if not rec or not (dref / "mesh").exists():
        return
    c = dict(BASE)
    xl, yl = (0.0, 0.42), (1.30, 1.65)
    fig, axs = plt.subplots(1, 2, figsize=(13, 5.0), layout="constrained")
    tp = _field_panel(axs[0], dref, c, xl, yl, title="real via: heat squeezes into the 25 µm wall")
    clim = tp.get_clim()
    _field_panel(axs[1], drod, c, xl, yl, k_rod=rec["k_cal"], clim=clim, title="tool's via (solid, k_cal): heat enters over the whole top")
    _note(axs[0], (0.137, 1.585), (0.22, 1.43), "the bottleneck:\nplane + pad → thin wall")
    _note(axs[0], (0.30, 1.585), (0.25, 1.36), "the plane carries heat\nsideways to the barrel")
    _note(axs[0], (0.06, 1.52), (0.015, 1.36), "open core:\nno heat")
    _note(axs[1], (0.08, 1.60), (0.20, 1.40), "the solid via takes heat\nin over its whole face")
    for z in (1.565, 1.60):
        for ax in axs:
            ax.axhline(z, color="#ffffff", lw=0.5, ls=":", alpha=0.6)
    fig.colorbar(tp, ax=axs, shrink=0.85, label="temperature rise (K) for 1 W")
    fig.savefig(FIG / "mech_constriction.png")
    plt.close(fig)


def fig_mech_micro(work: Path):
    items = [("microvia_60um", "conformal microvia (real, tapered)"), ("microvia_60um_filled", "copper-filled microvia (real, tapered)")]
    items = [it for it in items if (work / it[0] / "ref_L1" / "mesh").exists()]
    if not items:
        return
    fig, axs = plt.subplots(1, len(items), figsize=(13, 4.9), layout="constrained", squeeze=False)
    for ax, (n, title) in zip(axs.flat, items):
        c = case_params(n)
        tp = _field_panel(ax, work / n / "ref_L1", c, (0, 0.226), (0, 0.146), title=title, density=1.0)
        zs0, zs1 = axisym.cells.prism_span(c)
        ax.add_patch(Rectangle((0, zs0), c["drill"] / 2, zs1 - zs0, fc="none", ec="#7fffd4", lw=2.0, ls="--"))
        rec = A.get("cases", {}).get(n, {})
        e = rec.get("cells3d", {}).get("z_ours_fine", {}).get("err_area_pct")
        _note(ax, (0.05, 0.06), (0.10, 0.04), "tool's prism (dashed):\nfull 0.10 mm drill, straight", color="#7fffd4")
        _note(ax, (0.03, 0.025), (0.10, 0.012), "heat enters through\nthe floor and the rim")
        if e is not None:
            ax.text(0.98, 0.97, f"prism with k_area: {e:+.0f} % in R\n(too conductive)", transform=ax.transAxes, ha="right", va="top",
                    fontsize=10, color="white", bbox=dict(boxstyle="round,pad=0.3", fc="#c2410c", ec="none"))
        fig.colorbar(tp, ax=ax, shrink=0.85, label="T rise (K) for 1 W")
    fig.savefig(FIG / "mech_micro.png")
    plt.close(fig)


def fig_mech_nonuni(work: Path):
    items = [("solder_wick_60", "solder wicked into 60 % of the hole", (0, 0.564), (0, 1.65)),
             ("knee_thin_15um", "plating 15 µm over the middle half", (0, 0.564), (0, 1.65)),
             ("backdrill_0.4mm", "back-drilled 0.4 mm from the bottom", (0, 0.564), (0, 1.65))]
    items = [it for it in items if (work / it[0] / "ref_L1" / "mesh").exists()]
    if not items:
        return
    fig, axs = plt.subplots(1, len(items), figsize=(13, 5.6), layout="constrained", squeeze=False)
    notes = {"solder_wick_60": [((0.07, 1.2), (0.20, 1.35), "solder (k 58) carries\nheat beside the barrel"),
                                ((0.07, 0.4), (0.20, 0.25), "open below:\nbarrel only")],
             "knee_thin_15um": [((0.143, 0.8), (0.22, 0.95), "thinner wall:\n0.6× the copper")],
             "backdrill_0.4mm": [((0.15, 0.42), (0.25, 0.80), "barrel ends here"),
                                 ((0.30, 0.2), (0.32, 0.08), "heat must cross\n0.4 mm of FR4")]}
    for ax, (n, title, xl, yl) in zip(axs.flat, items):
        c = case_params(n)
        tp = _field_panel(ax, work / n / "ref_L1", c, xl, yl, title=title, density=1.0)
        for xy, xt, t in notes.get(n, []):
            _note(ax, xy, xt, t)
        e = A.get("cases", {}).get(n, {}).get("cells3d", {}).get("z_ours_fine", {}).get("err_area_pct")
        if e is not None:
            ax.text(0.97, 0.985, f"k_area: {e:+.0f} % in R", transform=ax.transAxes, ha="right", va="top", fontsize=10, color="white",
                    bbox=dict(boxstyle="round,pad=0.3", fc="#c2410c", ec="none"))
        fig.colorbar(tp, ax=ax, shrink=0.8, label="T rise (K) for 1 W")
    fig.savefig(FIG / "mech_nonuni.png")
    plt.close(fig)


BUDGET = [("baseline", "through via, 1.6 mm"), ("inner_planes_4", "6 layers"), ("board_0.4_d0.3", "0.4 mm board"),
          ("microvia_60um_filled", "Cu-filled microvia"), ("solder_wick_60", "solder 60 %")]


def fig_error_budget():
    cs = A.get("cases", {})
    rows = [(n, l) for n, l in BUDGET if "cells3d" in cs.get(n, {})]
    if not rows:
        return
    fig, ax = plt.subplots(figsize=(12.5, 0.95 * len(rows) + 1.4))
    y0 = 0
    yt, yl = [], []
    for n, lab in rows[::-1]:
        e = cs[n]["cells3d"]["z_ours_fine"], cs[n]["cells3d"]["z_ours_prod"]
        for k, (key, col, nm) in enumerate((("err_cal_pct", COL["cal"], "k_cal"), ("err_area_pct", COL["area"], "k_area"))):
            y = y0 + k * 0.38
            mod, tot = e[0][key], e[1][key]
            ax.barh(y, mod, 0.32, color=col)
            ax.barh(y, tot - mod, 0.32, left=mod, color=col, alpha=0.35, hatch="///", edgecolor=col, lw=0)
            ax.plot([tot], [y], "D", color="#1d2330", ms=6, zorder=3)
            ax.text(max(mod, tot, 0) + 0.6 if max(mod, tot) > -40 else 1, y, f"{nm}: {tot:+.1f} %", va="center", fontsize=8.5, color=INK2)
        yt.append(y0 + 0.19)
        yl.append(lab)
        y0 += 1.1
    ax.axvline(0, color="#1d2330", lw=0.8)
    ax.set_yticks(yt, yl)
    ax.set_xlabel("error in R vs 3D detailed reference (%)  (negative: the model conducts too well)")
    ax.grid(axis="x", alpha=0.3)
    ax.set_xlim(-32, 22)
    from matplotlib.patches import Patch
    ax.legend([Patch(fc="#888"), Patch(fc="#888", alpha=0.35, hatch="///"), plt.Line2D([], [], marker="D", ls="", color="#1d2330")],
              ["modelling error (fine mesh, ~60 k tets)", "added by the coarse mesh (0.35 mm, ~3 k tets)", "total on the coarse mesh"],
              loc="lower left", fontsize=9, frameon=False, ncol=3, bbox_to_anchor=(0, 1.0))
    fig.savefig(FIG / "error_budget.png")
    plt.close(fig)


SCORE_GROUPS = [
    ("through vias", ["baseline", "drill_0.2", "drill_0.45", "drill_0.6", "plating_15um", "plating_35um", "pitch_0.8", "pitch_1.5",
                      "pitch_2.5", "copper_70um", "fill_epoxy", "fill_epoxy_hi", "fill_copper", "gn005", "gn005_plating_12.5um",
                      "thinpak_1.5", "thinpak_0.75"]),
    ("layers", ["inner_planes_2", "inner_planes_4"]),
    ("thin boards", ["board_0.8", "board_0.8_d0.2", "board_0.6_d0.3", "board_0.6_d0.2", "board_0.4_d0.3", "board_0.4_d0.2"]),
    ("microvias", MICRO_N),
    ("non-uniform", ["solder_wick_30", "solder_wick_60", "solder_wick_100", "vippo_epoxy", "vippo_epoxy_hi", "knee_thin_15um", "backdrill_0.4mm"]),
]


def fig_scorecard():
    cs = A.get("cases", {})
    rows = []
    for g, names in SCORE_GROUPS:
        for n in names:
            if "cells3d" in cs.get(n, {}):
                rows.append((g, n))
    if not rows:
        return
    fig, axs = plt.subplots(1, 2, figsize=(13, 0.19 * len(rows) + 1.6), sharey=True)
    y = np.arange(len(rows))[::-1]
    LIM = (-32, 35)
    for ax, model, title in ((axs[0], "ours_fine", "fine mesh: 18–107 k tets per cell (modelling error)"), (axs[1], "ours_prod", "coarse mesh: 0.35 mm, 2–5 k tets per cell")):
        for yi, (g, n) in zip(y, rows):
            e = cs[n]["cells3d"][f"z_{model}"]
            a_, c_ = e["err_area_pct"], e["err_cal_pct"]
            ca, cc = np.clip(a_, *LIM), np.clip(c_, *LIM)
            ax.plot([ca, cc], [yi, yi], color="#c4c9d2", lw=1.6, zorder=1)
            ax.scatter([ca], [yi], s=26, color=COL["area"], zorder=2, edgecolor="white", linewidth=0.8)
            ax.scatter([cc], [yi], s=26, color=COL["cal"], zorder=3, edgecolor="white", linewidth=0.8)
            if a_ < LIM[0]:
                ax.text(LIM[0] + 0.8, yi - 0.2, f"◂ {a_:.0f} % (off scale)", fontsize=7, color=COL["area"], va="top")
        ax.axvline(0, color="#1d2330", lw=0.8)
        ax.axvspan(-3, 3, color="#1baf7a", alpha=0.08)
        ax.set_xlim(*LIM)
        ax.set_xlabel("error in R vs 3D detailed reference (%)")
        ax.set_title(title, fontsize=10.5, loc="left")
        ax.grid(axis="x", alpha=0.3)
    # group bands and labels
    start = 0
    for g, names in SCORE_GROUPS:
        k = sum(1 for gg, _ in rows if gg == g)
        if not k:
            continue
        top, bot = y[start], y[start + k - 1]
        for ax in axs:
            if start:
                ax.axhline(top + 0.5, color="#98a2b3", lw=0.6)
        axs[1].text(1.01, (top + bot) / 2, g, transform=axs[1].get_yaxis_transform(), fontsize=9, va="center", color=INK2, fontweight="bold")
        start += k
    axs[0].set_yticks(y, [label(n) for _, n in rows], fontsize=7.5)
    axs[0].scatter([], [], s=26, color=COL["area"], label="k_area (today)")
    axs[0].scatter([], [], s=26, color=COL["cal"], label="k_cal (2D cell)")
    axs[0].fill_between([], [], color="#1baf7a", alpha=0.15, label="±3 %")
    axs[0].legend(loc="lower left", bbox_to_anchor=(0, 1.04), ncol=3, fontsize=9, frameon=False)
    fig.savefig(FIG / "scorecard.png")
    plt.close(fig)


def fig_blocks_tradeoff():
    f = HERE / "studies_results.json"
    if not f.exists():
        return
    S = {(r["study"], r["board"], r["case"]): r for r in json.loads(f.read_text()) if r.get("ok")}
    pts = []
    for study, boards, key in (("thinpak", (1, 3, 6, 7, 10), "rth"), ("gn005", (1, 5, 8), "r_pcb")):
        for b in boards:
            n0, n1, n2 = S.get((study, b, "nominal")), S.get((study, b, "blocks")), S.get((study, b, "blocks_2d"))
            if n0 and n1 and n2:
                lab = f"{'V' if study == 'thinpak' else 'L'}{b}"
                pts.append((lab, n1["elements"] / n0["elements"], 100 * (n1[key] / n0[key] - 1), 100 * (n2[key] / n0[key] - 1),
                            n0["seconds"] / max(n1["seconds"], 1e-9)))
    if not pts:
        return
    fig, axs = plt.subplots(1, 2, figsize=(13, 4.6), gridspec_kw=dict(width_ratios=[1.4, 1]))
    ax = axs[0]
    for lab, er, e1, e2, sp in pts:
        ax.plot([er, er], [e1, e2], color="#c4c9d2", lw=1.4, zorder=1)
        ax.scatter([er], [e1], s=40, color=COL["area"], zorder=2, edgecolor="white")
        ax.scatter([er], [e2], s=40, color=COL["cal"], zorder=3, edgecolor="white")
        ax.annotate(lab, (er, e2), textcoords="offset points", xytext=(6, 4), fontsize=8.5, color=INK2)
    ax.axhline(0, color="#1d2330", lw=0.8)
    ax.axhspan(-1, 1, color="#1baf7a", alpha=0.08)
    ax.set_xlabel("elements with blocks / elements with prisms")
    ax.set_ylabel("result vs per-via prisms (%)")
    ax.scatter([], [], color=COL["area"], label="block, closed-form k_z")
    ax.scatter([], [], color=COL["cal"], label="block, k_z from the 2D cell")
    ax.legend(fontsize=9, frameon=False, loc="lower left")
    ax.set_title("accuracy against mesh size (ThinPAK V*, GN005 L*)", fontsize=10.5, loc="left")
    ax.grid(alpha=0.3)
    ax = axs[1]
    labs = [p[0] for p in pts]
    ax.barh(np.arange(len(pts))[::-1], [p[4] for p in pts], color=COL["ref"], height=0.6)
    for yi, p in zip(np.arange(len(pts))[::-1], pts):
        ax.text(p[4] + 0.1, yi, f"{p[4]:.1f}×", va="center", fontsize=8.5, color=INK2)
    ax.set_yticks(np.arange(len(pts))[::-1], labs)
    ax.set_xlabel("run time, prisms / blocks (mesh + solve)")
    ax.set_title("speed-up", fontsize=10.5, loc="left")
    ax.grid(axis="x", alpha=0.3)
    fig.savefig(FIG / "blocks_tradeoff.png")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=str(HERE.parents[1] / "thermal_sim" / "axi"))
    a = ap.parse_args()
    work = Path(a.work)
    FIG.mkdir(exist_ok=True)
    fig_geometry()
    fig_revolved()
    fig_prism3d()
    fig_layers_models()
    fig_board_cells()
    fig_mesh(work)
    fig_field(work)
    if A.get("cases"):
        fig_axi_vs_3d()
        fig_kratio()
        fig_cells3d()
        fig_layers_results()
    fig_studies()
    fig_mesh_sweep()
    T = {"microvia_60um": "conformal, 60 µm", "microvia_100um": "conformal, 100 µm", "microvia_60um_filled": "Cu-filled, 60 µm",
         "microvia_stacked_filled": "stacked, Cu-filled", "solder_wick_60": "solder 60 %", "solder_wick_100": "solder 100 %",
         "vippo_epoxy": "VIPPO (epoxy + cap)", "knee_thin_15um": "15 µm mid-barrel", "backdrill_0.4mm": "back-drilled 0.4 mm"}
    fig_variant_geometry(["board_0.4_d0.3", "board_0.6_d0.3", "board_0.8", "board_0.4_d0.2"], "thin_geometry.png",
                         titles={"board_0.4_d0.3": "0.4 mm, drill 0.3", "board_0.6_d0.3": "0.6 mm, drill 0.3", "board_0.8": "0.8 mm, drill 0.3", "board_0.4_d0.2": "0.4 mm, drill 0.2"})
    fig_variant_geometry(MICRO_N, "micro_geometry.png", titles=T)
    fig_variant_3d(MICRO_N, "micro_3d.png", titles=T)
    fig_variant_geometry(["solder_wick_30", "solder_wick_60", "solder_wick_100", "vippo_epoxy", "knee_thin_15um", "backdrill_0.4mm"],
                         "nonuni_geometry.png", titles=dict(T, solder_wick_30="solder 30 %"))
    fig_variant_3d(["solder_wick_60", "vippo_epoxy", "knee_thin_15um", "backdrill_0.4mm"], "nonuni_3d.png", titles=T)
    fig_variant_mesh(work, [("microvia_60um", "conformal microvia", ((0, 0.12), (0, 0.15))),
                            ("microvia_stacked_filled", "stacked microvia", ((0, 0.12), (0, 0.22))),
                            ("backdrill_0.4mm", "back-drill step", ((0.05, 0.3), (0.25, 0.55)))], "variants_mesh.png")
    fig_variant_field(work, [("microvia_60um", "conformal microvia", ((0, 0.226), (0, 0.146))),
                             ("solder_wick_60", "solder-wicked 60 %", ((0, 0.564), (0, 1.65))),
                             ("backdrill_0.4mm", "back-drilled", ((0, 0.564), (0, 1.65)))], "variants_field.png")
    fig_blocks_mesh(HERE.parents[1] / "thermal_sim" / "studies")
    fig_variant_results(THIN_N, "thin_results.png", "Thin boards")
    fig_variant_results(MICRO_N, "micro_results.png", "Microvias")
    fig_variant_results(NONUNI_N, "nonuni_results.png", "Non-uniform vias")
    fig_mech_constriction(work)
    fig_mech_micro(work)
    fig_mech_nonuni(work)
    fig_error_budget()
    fig_scorecard()
    fig_blocks_tradeoff()
    print("figures in", FIG)


if __name__ == "__main__":
    main()
