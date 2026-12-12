"""Figures for the TO-247 and DPAK case study (README and slides), from the
solved cases:

    python case_studies/power_packages/tools/figures.py

  section_<variant>.png   a cut through the die (materials | temperature)
  theta_ja.png            theta_JA of every setup, with the datasheet ratings
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CS = HERE.parent
sys.path.insert(0, str(CS.parents[1]))


def _to220_figures():
    """The TO-220 study's figures module (its colours and categories)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("to220_figures", CS.parent / "to220_vertical" / "tools" / "figures.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


_T = _to220_figures()
MAT_COL, category = _T.MAT_COL, _T.category


def _cut(name, axis, at):
    """Polygons of the tets cut by the plane (axis "x": x = at, shows y-z;
    axis "y": y = at, shows x-z; board mm) -> (polys in board mm, temps, cats)."""
    from kitherm import results
    proj = json.loads((CS / f"{name}.thermal.json").read_text())
    c = results.Case(CS / proj["output_dir"], proj["case"])
    i_ax = 0 if axis == "x" else 1
    val = (at - c.cx if axis == "x" else c.cy - at) + 1e-6
    P = c.X[c.T]
    d = P[:, :, i_ax] - val
    cut = (d.min(axis=1) < 0) & (d.max(axis=1) > 0)
    P, d, tt, bodies = P[cut], d[cut], c.temp[c.T[cut]], c.body[cut]
    h_ax = 1 if axis == "x" else 0
    polys, temps, cats = [], [], []
    for i in range(len(P)):
        pts, ts = [], []
        for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)):
            if (d[i, a] < 0) != (d[i, b] < 0):
                t = d[i, a] / (d[i, a] - d[i, b])
                p = P[i, a] + t * (P[i, b] - P[i, a])
                h = p[h_ax] + c.cx if axis == "y" else c.cy - p[h_ax]
                pts.append((h, p[2]))
                ts.append(tt[i, a] + t * (tt[i, b] - tt[i, a]))
        if len(pts) < 3:
            continue
        pts = np.array(pts)
        o = np.argsort(np.arctan2(pts[:, 1] - pts[:, 1].mean(), pts[:, 0] - pts[:, 0].mean()))
        polys.append(pts[o])
        temps.append(float(np.mean(ts)))
        cats.append(category(bodies[i], proj))
    return polys, temps, cats


def section(name, axis, at, lim, size, title, out=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    polys, temps, cats = _cut(name, axis, at)
    h0, h1, z0, z1 = lim
    keep = [i for i, p in enumerate(polys) if p[:, 0].max() > h0 and p[:, 0].min() < h1 and p[:, 1].max() > z0]
    vertical = size[1] > size[0]
    fig, axs = plt.subplots(1 if vertical else 2, 2 if vertical else 1, figsize=size, dpi=150)
    pc = PolyCollection([polys[i] for i in keep], facecolors=[MAT_COL[cats[i]] for i in keep],
                        edgecolors=[MAT_COL[cats[i]] for i in keep], linewidths=0.3)
    axs[0].add_collection(pc)
    seen = sorted({cats[i] for i in keep}, key=list(MAT_COL).index)
    fig.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=MAT_COL[k]) for k in seen], labels=seen,
               loc="lower center", ncol=4, fontsize=8, frameon=False)
    pc2 = PolyCollection([polys[i] for i in keep], array=np.array([temps[i] for i in keep]), cmap="inferno",
                         edgecolors="face", linewidths=0.3)
    axs[1].add_collection(pc2)
    cb = fig.colorbar(pc2, ax=axs[1], shrink=0.8)
    cb.set_label("°C")
    for ax, t in zip(axs, ("Materials", "Temperature, 1 W, still air")):
        ax.set_xlim(h0, h1)
        ax.set_ylim(z0, z1)
        ax.set_aspect("equal")
        ax.set_xlabel(("across the part" if axis == "x" else "along the board, x") + " (mm)")
        ax.set_ylabel("height (mm)")
        ax.set_title(t, fontsize=11)
    fig.suptitle(title, fontsize=12)
    if vertical:
        fig.subplots_adjust(left=0.08, right=0.95, top=0.9, bottom=0.17, wspace=0.25)
    else:
        fig.subplots_adjust(left=0.08, right=0.97, top=0.88, bottom=0.17, hspace=0.45)
    out = out or CS / f"section_{name}.png"
    fig.savefig(out)
    plt.close(fig)
    return out


LABELS = {
    "to247_plain_whole": "Pads only: library model as one solid\n(the default suggestion)",
    "to247_plain_split": "Pads only: split by colour,\nbody makes the heat",
    "to247_plain_die": "Pads only: die on the tab",
    "to247_plain_edited_die": "Pads only: die on the tab, tab\njoined to the centre lead, leads cut",
    "to247_pour_die": "Drain pour: die on the tab",
    "to247_pour_edited_die": "Drain pour: die on the tab, tab\njoined to the centre lead, leads cut",
    "dpak_min_whole": "Footprint only: the default\nsuggestion (body makes the heat)",
    "dpak_min_die": "Footprint only: die on the tab",
    "dpak_1in2_die": "1 in² drain pad: die on the tab",
}
GROUPS = [
    ("TO-247, standing", ["to247_plain_whole", "to247_plain_split", "to247_plain_die", "to247_plain_edited_die",
                          "to247_pour_die", "to247_pour_edited_die"],
     [(40, "datasheet θJA, 40 K/W (max, free air)")]),
    ("DPAK (TO-252)", ["dpak_min_whole", "dpak_min_die", "dpak_1in2_die"],
     [(110, "datasheet θJA, 110 K/W (max)"), (50, "on a 1 in² PCB pad, 50 K/W (max)")]),
]


def theta_chart(out=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    r = json.loads((CS / "study_results.json").read_text())
    fig, axs = plt.subplots(2, 1, figsize=(10, 7.4), dpi=150, gridspec_kw=dict(height_ratios=[6, 3.4]))
    for ax, (title, order, refs) in zip(axs, GROUPS):
        order = [k for k in order if k in r]
        ys = np.arange(len(order))[::-1]
        for y, k in zip(ys, order):
            col = "#257de0" if ("plain" in k or "min" in k) else "#00a888"
            ax.barh(y, r[k]["theta_JA"], height=0.62, color=col)
            ax.text(r[k]["theta_JA"] - 1.5, y, f"{r[k]['theta_JA']:.1f}", va="center", ha="right", fontsize=9,
                    color="white", fontweight="bold")
        ax.set_yticks(ys)
        ax.set_yticklabels([LABELS[k] for k in order], fontsize=8)
        for i, (v, txt) in enumerate(refs):
            ax.axvline(v, color="#666666", ls="--", lw=1.2)
            ax.text(v + 0.8, ys[0] + 0.45 - 0.0 * i, txt, fontsize=8, color="#666666")
        ax.set_xlim(0, 140)
        ax.set_title(title, fontsize=11, loc="left")
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.grid(axis="x", color="#e6e6e6", lw=0.8)
        ax.set_axisbelow(True)
    axs[-1].set_xlabel("θJA (K/W), 1 W, still air and radiation, board flat (50 × 50 mm, 1.6 mm, 1 oz)")
    fig.tight_layout()
    out = out or CS / "theta_ja.png"
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    print(section("to247_pour_edited_die", "x", 125.0, (116.0, 134.0, -3.0, 27.0), (7.6, 7.8),
                  "to247_pour_edited_die: cut through the centre lead"))
    print(section("dpak_1in2_die", "y", 125.0, (105.0, 131.0, 0.0, 4.2), (10, 4.6),
                  "dpak_1in2_die: cut through the die, along the board"))
    print(theta_chart())
