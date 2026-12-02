"""Figures of the mesh speed study (PNG, for the README and the slide deck).

    python case_studies/mesh_speed/stages.py     # results/stages.json first
    python case_studies/mesh_speed/plots.py      # -> fig_*.png
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
ST = json.loads((RES / "stages.json").read_text()) if (RES / "stages.json").exists() else {}

# reference palette (dataviz skill), categorical slots in fixed order
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
TEXT, TEXT2, GRID, SURF = "#191919", "#666666", "#e4e4e4", "#ffffff"
GROUPS7 = {      # chart groups (<= 8 slots) from stages.py's stage names
    "geometry (copper, parts, solids)": ["parse", "copper", "parts", "construct"],
    "OCC fragment": ["fragment"],
    "ownership, cache, classify": ["ownership", "drop_floating", "check_box", "save_geometry", "load_geometry",
                                   "classify"],
    "1D + 2D mesh": ["field_setup", "mesh_1d", "mesh_2d"],
    "3D mesh (Delaunay, recovery, refine)": ["tetrahedrize", "recover", "refine_3d"],
    "optimise": ["optimize_in_3d", "optimize"],
    "repair, volumes, write": ["repair", "volumes", "write", "finalize"],
}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11, "axes.edgecolor": GRID,
                     "axes.labelcolor": TEXT2, "xtick.color": TEXT2, "ytick.color": TEXT2,
                     "text.color": TEXT, "axes.titleweight": "bold", "axes.titlesize": 13})


def _style(ax):
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def stage_breakdown(runs: list[tuple[str, str]], name: str, title: str):
    runs = [(k, lab) for k, lab in runs if k in ST and "stages" in ST[k]]
    if not runs:
        return
    fig, ax = plt.subplots(figsize=(11, 0.75 * len(runs) + 2.2), dpi=150)
    for i, (k, lab) in enumerate(runs):
        S = ST[k]["stages"]
        left = 0.0
        for j, (g, ks) in enumerate(GROUPS7.items()):
            v = sum(S.get(s, 0) for s in ks)
            if v <= 0:
                continue
            ax.barh(i, v, left=left, height=0.62, color=SERIES[j], edgecolor=SURF, linewidth=2,
                    label=g if i == 0 else None)
            if v > 0.07 * ST[k]["total_s"]:
                ax.text(left + v / 2, i, f"{v:.0f}", ha="center", va="center", fontsize=9, color="#ffffff",
                        fontweight="bold")
            left += v
        ax.text(left + 2, i, f"{ST[k]['total_s']:.0f} s · {ST[k]['elements'] / 1e6:.2f} M tets", va="center",
                fontsize=10, color=TEXT2)
    ax.set_yticks(range(len(runs)), [lab for _, lab in runs])
    ax.invert_yaxis()
    ax.set_xlabel("wall-clock time (s), 4 vCPU cloud container")
    ax.set_xlim(0, max(ST[k]["total_s"] for k, _ in runs) * 1.25)
    ax.set_title(title, loc="left")
    _style(ax)
    h, l_ = ax.get_legend_handles_labels()
    # every group in the legend, even if absent from the first run
    if len(h) < len(GROUPS7):
        import matplotlib.patches as mp
        h = [mp.Patch(color=SERIES[j]) for j in range(len(GROUPS7))]
        l_ = list(GROUPS7)
    ax.legend(h, l_, ncol=3, fontsize=9, frameon=False, loc="upper center", bbox_to_anchor=(0.45, -0.9 / len(runs) - 0.05))
    fig.tight_layout()
    fig.savefig(HERE / name, facecolor=SURF)
    plt.close(fig)


def amdahl(name: str):
    """Pipeline (build + solve) Amdahl bounds from results/amdahl.json."""
    f = RES / "amdahl.json"
    if not f.exists():
        return
    A = json.loads(f.read_text())
    scen = [(k, lab) for k, lab in (("first", "first build + solve"), ("rebuild", "cached rebuild + solve"),
                                    ("pass", "one adaptive pass (build + solve)"),
                                    ("adaptive", "whole adaptive run")) if k in A]
    groups = [g for g in A[scen[0][0]]["groups"] if g != "size field set-up"]
    fig, ax = plt.subplots(figsize=(12, 5.4), dpi=150)
    w = 0.8 / len(scen)
    for i, (k, lab) in enumerate(scen):
        G = A[k]["groups"]
        xs = [j + (i - (len(scen) - 1) / 2) * w for j in range(len(groups))]
        ys = [G[g]["max_speedup"] for g in groups]
        ax.bar(xs, ys, width=w * 0.92, color=SERIES[i], edgecolor=SURF, linewidth=1.5,
               label=f"{lab} ({A[k]['total_s']:.0f} s)")
        for x, y in zip(xs, ys):
            if y >= 1.15:
                ax.text(x, y - 0.03, f"×{y:.2f}", ha="center", va="top", fontsize=8, color="#ffffff",
                        rotation=90, fontweight="bold")
    ax.axhline(1, color=TEXT2, lw=0.8)
    ax.set_xticks(range(len(groups)), [g.replace(" + ", " +\n").replace("3D ", "3D\n") for g in groups], fontsize=9)
    ax.set_ylabel("speed-up of the whole job if this stage cost nothing")
    ax.set_title("Amdahl bound per stage, buck_dcdc, Gmsh 4.15.2 (solve: SPARTA)", loc="left")
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    fig.tight_layout()
    fig.savefig(HERE / name, facecolor=SURF)
    plt.close(fig)


def three_d_split(key: str, name: str):
    """The 3D mesher's own split: what a GPU Delaunay (gDel3D) would replace."""
    if key not in ST:
        return
    S = ST[key]["stages"]
    parts = [("Delaunay of the surface nodes\n(what gDel3D replaces)", S["tetrahedrize"]),
             ("boundary recovery", S["recover"]), ("refinement (point insertion)", S["refine_3d"]),
             ("optimisation (2 passes)", S["optimize_in_3d"] + S["optimize"])]
    fig, ax = plt.subplots(figsize=(10, 3.4), dpi=150)
    left = 0
    for j, (lab, v) in enumerate(parts):
        ax.barh(0, v, left=left, height=0.6, color=SERIES[[0, 6, 4, 5][j]], edgecolor=SURF, linewidth=2,
                label=f"{lab.replace(chr(10), ' ')}: {v:.1f} s")
        if v > 3:
            ax.text(left + v / 2, 0, f"{v:.0f} s", ha="center", va="center", fontsize=9, color="#ffffff",
                    fontweight="bold")
        left += v
    ax.set_ylim(-0.5, 0.5)
    ax.set_yticks([])
    ax.legend(ncol=2, fontsize=9, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.32))
    ax.set_xlabel("seconds (single-threaded in Gmsh 4.15.2)")
    ax.set_title(f"Inside Gmsh's 3D step ({ST[key]['elements'] / 1e6:.2f} M tets)", loc="left")
    _style(ax)
    fig.tight_layout()
    fig.savefig(HERE / name, facecolor=SURF)
    plt.close(fig)


def options_chart(rows: list[dict], name: str):
    """Option comparison: measured or bounded saving per option."""
    if not rows:
        return
    fig, ax = plt.subplots(figsize=(12, 0.55 * len(rows) + 1.9), dpi=150)
    for i, r in enumerate(rows):
        c = SERIES[0] if r.get("measured") else "#9dc8f7"
        ax.barh(i, r["saving_s"], color=c, height=0.6, edgecolor=SURF, linewidth=2)
        ax.text(r["saving_s"] + 1, i, r.get("note", ""), va="center", fontsize=9, color=TEXT2)
    ax.set_yticks(range(len(rows)), [r["label"] for r in rows], fontsize=9)
    ax.invert_yaxis()
    ax.set_xlim(0, max(r["saving_s"] for r in rows) * 2.3)
    ax.set_xlabel("seconds saved per build (dark: measured here; light: upper bound or estimate)")
    ax.set_title("What each option saves (buck_dcdc; ΔTmax: largest change of a part's Tmax)", loc="left")
    _style(ax)
    fig.tight_layout()
    fig.savefig(HERE / name, facecolor=SURF)
    plt.close(fig)


def gmsh5(name: str):
    """Gmsh 4.15.2 vs the 5.0 nightly on the same runs (the production code path)."""
    pairs = [("buck fresh build", "buck_fresh", "g5_fresh"), ("buck cached rebuild", "buck_cached", "g5_cached"),
             ("buck adaptive pass 2", "buck_pass2_plain", "g5_pass2"), ("inverter cached rebuild", "inv_cached", "inv_g5_cached")]
    pairs = [p for p in pairs if p[1] in ST and p[2] in ST]
    if not pairs:
        return
    fig, ax = plt.subplots(figsize=(11, 4.6), dpi=150)
    for i, (lab, a, b) in enumerate(pairs):
        for j, (k, c, name_) in enumerate(((a, SERIES[0], "Gmsh 4.15.2"), (b, SERIES[1], "Gmsh 5.0-git (nightly)"))):
            v = ST[k]["total_s"]
            ax.barh(i + (j - 0.5) * 0.38, v, height=0.36, color=c, edgecolor=SURF, linewidth=2,
                    label=name_ if i == 0 else None)
            ax.text(v + 2, i + (j - 0.5) * 0.38, f"{v:.0f} s", va="center", fontsize=9, color=TEXT2)
    ax.set_yticks(range(len(pairs)), [p[0] for p in pairs])
    ax.invert_yaxis()
    ax.set_xlabel("build time (s), same mesh settings, same tet count (±0.1 %)")
    ax.set_title("Gmsh 5.0 nightly vs 4.15.2: same KiTherm code, same meshes", loc="left")
    _style(ax)
    ax.legend(frameon=False, fontsize=9, loc="lower right")
    fig.tight_layout()
    fig.savefig(HERE / name, facecolor=SURF)
    plt.close(fig)


if __name__ == "__main__":
    runs = [("buck_fresh", "buck_dcdc, fresh build"), ("buck_cached", "buck_dcdc, cached rebuild"),
            ("buck_adapt_pass0", "adaptive pass 0 (coarse)"), ("buck_adapt_pass1", "adaptive pass 1"),
            ("buck_pass2_plain", "adaptive pass 2"), ("buck_adapt_pass3", "adaptive pass 3"),
            ("inv_fresh", "mhz_inverter, fresh build"), ("inv_cached", "mhz_inverter, cached rebuild")]
    stage_breakdown(runs, "fig_stages.png", "Where a KiTherm build spends its time (Gmsh 4.15.2, current code)")
    amdahl("fig_amdahl.png")
    gmsh5("fig_gmsh5.png")
    three_d_split("buck_cached", "fig_3d_split.png")
    opt = RES / "options.json"
    if opt.exists():
        options_chart(json.loads(opt.read_text()), "fig_options.png")
    print("figures written")
