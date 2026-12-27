"""Figures of the study, from study_results.json (and the solved cases, for the
temperature maps).

    python case_studies/current_in_copper/tools/figures.py            # all
    python case_studies/current_in_copper/tools/figures.py ipc buck   # some: mesh map points ipc buck
"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
import make_boards as MB  # noqa: E402
import study as S  # noqa: E402

R = json.loads(S.RESULTS.read_text())
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
plt.rcParams.update({"font.size": 11, "axes.edgecolor": "#c9c9c9", "axes.labelcolor": MUTED, "text.color": INK,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False})
CASES = [(27, 4.75), (27, 6.65), (200, 4.75), (200, 8.55)]


def key(method, k, mil, amps, tag=""):
    return f"via_{method}_{k}_{mil}mil_{str(amps).replace('.', 'p')}A{tag}"


def save(fig, name):
    fig.savefig(HERE / name, dpi=170, facecolor="white")
    plt.close(fig)
    print(name)


def maps():
    """Top of the measured board: the narrow track, then the wide one."""
    from matplotlib.tri import Triangulation

    from kitherm import project as P
    from kitherm import results
    p = P.load(HERE / "via_board_mesh.thermal.json")
    x0, xv, _ = MB.VIA["x"]
    fig, axs = plt.subplots(1, 2, figsize=(12, 2.9), layout="constrained")
    for ax, (mil, amps) in zip(axs, ((27, 6.65), (200, 8.55))):
        v = results.open_case(P.output_dir(p), key("mesh", "paper", mil, amps)).surface_view("top")
        xy, T = np.asarray(v["xy"]).reshape(-1, 2), np.asarray(v["T"])
        xy = xy - xy.min(axis=0)
        im = ax.tripcolor(Triangulation(xy[:, 0], xy[:, 1], np.arange(len(T)).reshape(-1, 3)), T, shading="gouraud", cmap="inferno", rasterized=True)
        y = MB.VIA["y"][mil]
        for x, name in ((x0 + 2 / 3 * (xv - x0), "track"), (xv, "via")):
            ax.plot(x, y, "o", ms=6, mfc="none", mec="white", mew=1.4)
            ax.annotate(name, (x, y), xytext=(0, -20), textcoords="offset points", color="white", ha="center", fontsize=10)
        ax.set(aspect="equal", xticks=[], yticks=[], ylim=(xy[:, 1].max(), 0))        # KiCad's y points down
        ax.set_title(f"{mil}mil track, {amps}A", loc="left", fontsize=12, color=INK)
        ax.spines[:].set_visible(False)
        fig.colorbar(im, ax=ax, label="°C", shrink=0.9).outline.set_visible(False)
    save(fig, "via_maps.png")


def points():
    """Track and via temperatures of the measured board: measured, the authors' simulation, KiTherm."""
    fig, axs = plt.subplots(1, 2, figsize=(11, 3.7), sharey=True, layout="constrained")
    for j, (ax, where) in enumerate(zip(axs, ("On the track", "On the via"))):
        for i, (mil, amps) in enumerate(CASES):
            ref = S.MEASURED[(mil, amps)]
            f = ("track_C", "via_C")[j]
            rows = [(ref[j], INK, "D", "Measured"), (ref[2 + j], YELLOW, "s", "Authors' simulation (TRM)"),
                    (R[key("mesh", "paper", mil, amps)][f], BLUE, "o", "KiTherm, mesh"),
                    (R[key("voxel", "paper", mil, amps, "_c02")][f], ORANGE, "^", "KiTherm, voxel")]
            ax.axhspan(i - 0.4, i + 0.4, color="#f7f7f7", zorder=0)
            for n, (x, c, m, label) in enumerate(rows):
                ax.plot(x, i + (-0.27, -0.09, 0.09, 0.27)[n], m, ms=8.5, color=c, mec="white", mew=1.2, label=label if i == 0 else None, zorder=3)
        ax.set_yticks(range(len(CASES)), [f"{m}mil, {a}A" for m, a in CASES])
        ax.tick_params(axis="y", length=0, labelcolor=INK)
        ax.set_ylim(len(CASES) - 0.5, -0.5)
        ax.grid(axis="x", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.set_xlabel("°C (room at 25°C)")
        ax.set_title(where, loc="left", fontsize=12)
    fig.legend(*axs[0].get_legend_handles_labels(), loc="outside lower center", ncols=4, frameon=False)
    save(fig, "via_points.png")


def ipc():
    """Rise against current: the fit of the charts as lines, KiTherm as marks."""
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.6), sharey=True, layout="constrained")
    blues = {25: "#8fc0f2", 50: "#4a97e6", 75: "#1f66bd", 100: "#113d75"}
    for ax, oz in zip(axs, (2, 3)):
        th = oz * MB.OZ / MB.MIL
        for mil, c in blues.items():
            a = np.geomspace(1.5, 20, 400)
            fit = S.ipc_fit(a, mil, th)
            on = (fit > 7) & (fit < 85)
            ax.plot(a[on], fit[on], color=c, lw=2, zorder=1)
            ax.annotate(f"{mil}mil" if mil == 25 else str(mil), (a[on][-1], fit[on][-1]), xytext=(0, 4), textcoords="offset points", ha="center", fontsize=10, color=INK)
            for method, m, s in (("mesh", "o", 8), ("voxel", "^", 9)):
                pts = [(r["amps"], r["rise_K"]) for k, r in R.items() if k.startswith(f"ipc_{oz}oz_{method}_{mil}mil") and k.endswith("K")]
                if pts:
                    ax.plot(*zip(*pts), m, ms=s, color=c if method == "mesh" else "none", mec="white" if method == "mesh" else ORANGE, mew=1.2 if method == "mesh" else 2, zorder=3)
        ax.set(xscale="log", yscale="log", xlabel="Current (A)", xlim=(1.4, 19), ylim=(6, 110))
        ax.set_xticks([2, 3, 5, 10, 15], ["2", "3", "5", "10", "15"])
        ax.set_yticks([10, 20, 30, 60, 100], ["10", "20", "30", "60", "100"])
        ax.minorticks_off()
        ax.grid(color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.set_title(f"{oz}oz copper, track width in mil", loc="left", fontsize=12)
    axs[0].set_ylabel("Rise above the room (K)")
    marks = [plt.Line2D([], [], color=MUTED, lw=2), plt.Line2D([], [], color=MUTED, marker="o", ls="", ms=8, mec="white"),
             plt.Line2D([], [], color="none", marker="^", ls="", ms=9, mec=ORANGE, mew=2)]
    fig.legend(marks, ["IPC-2152 charts (fit)", "KiTherm, mesh", "KiTherm, voxel"], loc="outside lower center", ncols=3, frameon=False)
    save(fig, "ipc_tracks.png")


def buck():
    """The buck example: what the current adds to the parts, and the copper loss."""
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.3), layout="constrained", width_ratios=[1.35, 1])
    run = {m: [R[f"buck_{m}_{a}A"] for a in (0, 10, 20, 30)] for m in ("mesh", "voxel")}
    amps = [r["amps"] for r in run["mesh"]]
    end = {}
    for ref, c in zip(("L4", "Q2", "Q1", "U1"), (BLUE, ORANGE, AQUA, YELLOW)):
        for m, ls, mk in (("mesh", "-", "o"), ("voxel", "--", "^")):
            y = [r["T_max_C"][ref] - run[m][0]["T_max_C"][ref] for r in run[m]]
            a1.plot(amps, y, ls, color=c, lw=2, marker=mk, ms=7, mec="white", mew=1.1)
            end[ref] = y[-1]
    at = -9.0
    for ref, y in sorted(end.items(), key=lambda kv: kv[1]):
        at = max(y, at + 0.5)
        a1.annotate(ref, (30, at), xytext=(9, 0), textcoords="offset points", va="center", color=INK)
    a1.set(xlabel="Output current (A)", ylabel="Added to the part's Tmax (K)", xticks=amps, ylim=(-0.3, 9.6))
    a1.set_title("What the copper's own heat adds", loc="left", fontsize=12)
    a1.legend([plt.Line2D([], [], color=MUTED, lw=2, ls=s, marker=k, mec="white", ms=7) for s, k in (("-", "o"), ("--", "^"))],
              ["mesh", "voxel"], frameon=False, loc="upper left")
    loss = [r["loss_W"] for r in run["mesh"]]
    a2.bar(amps, loss, width=5.5, color=BLUE)
    for x, y in zip(amps, loss):
        a2.annotate(f"{y:.2f}W" if y > 5e-3 else "0", (x, y), xytext=(0, 4), textcoords="offset points", ha="center", color=INK)
    a2.set(xlabel="Output current (A)", ylabel="Copper loss (W)", xticks=amps, ylim=(0, 0.9))
    a2.set_title("Copper loss (mesh)", loc="left", fontsize=12)
    for ax in (a1, a2):
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
    save(fig, "buck_current.png")


def mesh():
    """Cut through the narrow track: the mesh without and with finer elements along it."""
    from matplotlib.collections import PolyCollection

    from kitherm import project as P
    from kitherm import results
    out = P.output_dir(P.load(HERE / "via_board_mesh.thermal.json"))
    fig, axs = plt.subplots(2, 1, figsize=(10, 4.9), layout="constrained")
    for ax, tag, title in zip(axs, ("_before", ""), ("Before: the usual sizes", "Now: 0.2 × the track's width along its edges")):
        c = results.open_case(out, key("mesh", "paper", 27, 4.75, tag))
        x, y = c.to_model(60.0, MB.VIA["y"][27])
        X, T, body = c.X - [0, 0, c.X[:, 2].min()], c.T, c.body
        polys, copper = [], []
        for tet, b in zip(X[T], body):
            d = tet[:, 0] - x
            if d.min() >= 0 or d.max() <= 0 or abs(tet[:, 1] - y).min() > 6:
                continue
            q = np.array([tet[i, 1:] + (tet[j, 1:] - tet[i, 1:]) * d[i] / (d[i] - d[j]) for i in range(4) for j in range(i) if d[i] * d[j] < 0])
            c = q.mean(axis=0)
            polys.append(q[np.argsort(np.arctan2(*(q - c).T))])
            copper.append(str(b).startswith("cu_"))
        ax.add_collection(PolyCollection(polys, facecolors=[ORANGE if c else "#eef3f8" for c in copper], edgecolors="#7d8aa0", lw=0.5))
        ax.set(aspect="equal", xlim=(y - 4, y + 4), ylim=(-0.05, 1.75), xticks=[], yticks=[])
        ax.spines[:].set_visible(False)
        ax.set_title(title, loc="left", fontsize=12)
    save(fig, "mesh_cut.png")


if __name__ == "__main__":
    todo = dict(mesh=mesh, map=maps, points=points, ipc=ipc, buck=buck)
    for name in sys.argv[1:] or todo:
        todo[name]()
