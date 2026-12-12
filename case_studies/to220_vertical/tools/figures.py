"""Figures for the TO-220 vertical case study (README and slides), from the
solved cases:

    python case_studies/to220_vertical/tools/figures.py

  section_<variant>.png   a cut through the centre lead (materials | temperature)
  theta_ja.png            theta_JA of every setup, with the datasheet rating
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CS = HERE.parent
sys.path.insert(0, str(CS.parents[1]))

MAT_COL = {           # what the section shows -> colour
    "die (silicon)": "#257de0",
    "die attach": "#f2a600",
    "lead frame (tab, leads)": "#c27c4a",
    "moulding": "#3a3a3a",
    "solder (pads, fillets)": "#9c9c9c",
    "plated hole (fill)": "#ee7fac",
    "copper": "#e0a050",
    "FR4": "#3f7f4f",
}


def category(body, proj):
    src = proj["sources"][0]
    mats = {f"src_{src['ref']}_{s['id']}": s["material"] for s in src["body_model"]["solids"]}
    if body.endswith("_die"):
        return "die (silicon)"
    if body.endswith("_die_attach"):
        return "die attach"
    if body in mats:
        return "moulding" if "Mold" in mats[body] or "effective" in mats[body] else "lead frame (tab, leads)"
    if body.startswith("att_"):
        return "solder (pads, fillets)"
    if body.startswith("via_pth"):
        return "plated hole (fill)"
    if body.startswith("cu_") or body.startswith("via_"):
        return "copper"
    return "FR4"


def section(name, x_board=125.0, out=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    from kitherm import results
    proj = json.loads((CS / f"{name}.thermal.json").read_text())
    c = results.Case(CS / proj["output_dir"], proj["case"])
    val = x_board - c.cx + 1e-6
    P = c.X[c.T]
    d = P[:, :, 0] - val
    cut = (d.min(axis=1) < 0) & (d.max(axis=1) > 0)
    P, d, tt, bodies = P[cut], d[cut], c.temp[c.T[cut]], c.body[cut]
    polys, temps, cats = [], [], []
    for i in range(len(P)):
        pts, ts = [], []
        for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)):
            if (d[i, a] < 0) != (d[i, b] < 0):
                t = d[i, a] / (d[i, a] - d[i, b])
                p = P[i, a] + t * (P[i, b] - P[i, a])
                pts.append((p[1], p[2]))
                ts.append(tt[i, a] + t * (tt[i, b] - tt[i, a]))
        if len(pts) < 3:
            continue
        pts = np.array(pts)
        o = np.argsort(np.arctan2(pts[:, 1] - pts[:, 1].mean(), pts[:, 0] - pts[:, 0].mean()))
        polys.append(pts[o])
        temps.append(float(np.mean(ts)))
        cats.append(category(bodies[i], proj))
    fig, axs = plt.subplots(1, 2, figsize=(7.6, 7.4), dpi=150, gridspec_kw=dict(wspace=0.25))
    y0, y1, z0, z1 = -6.0, 6.0, -4.5, 21.5
    keep = [i for i, p in enumerate(polys) if p[:, 0].max() > y0 and p[:, 0].min() < y1 and p[:, 1].max() > z0]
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
        ax.set_xlim(y0, y1)
        ax.set_ylim(z0, z1)
        ax.set_aspect("equal")
        ax.set_xlabel("across the part (mm)")
        ax.set_ylabel("height (mm)")
        ax.set_title(t, fontsize=11)
    fig.suptitle(f"{name}: cut through the centre lead", fontsize=12)
    fig.subplots_adjust(left=0.08, right=0.95, top=0.9, bottom=0.17)
    out = out or CS / f"section_{name}.png"
    fig.savefig(out)
    plt.close(fig)
    return out


LABELS = {
    "plain_whole": "Library model as one solid\n(the default suggestion)",
    "plain_split": "Split by colour:\nbody makes the heat",
    "plain_die": "Die on the tab",
    "plain_die_nofill": "Die on the tab, holes empty,\nno fillet (before this change)",
    "plain_edited_die": "Die on the tab, tab joined\nto the centre lead, leads cut",
    "pour_die": "Die on the tab",
    "pour_edited_die": "Die on the tab, tab joined\nto the centre lead, leads cut",
    "pour_edited_die_nofill": "As above, holes empty,\nno fillet",
    "pour_edited_die_nofillet": "As above, no fillet",
}


def theta_chart(out=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    r = json.loads((CS / "study_results.json").read_text())
    order = ["plain_whole", "plain_split", "plain_die", "plain_die_nofill", "plain_edited_die",
             "pour_die", "pour_edited_die", "pour_edited_die_nofill", "pour_edited_die_nofillet"]
    order = [k for k in order if k in r]
    fig, ax = plt.subplots(figsize=(10, 5.6), dpi=150)
    ys = np.arange(len(order))[::-1]
    for y, k in zip(ys, order):
        col = "#257de0" if k.startswith("plain") else "#00a888"
        ax.barh(y, r[k]["theta_JA"], height=0.62, color=col)
        ax.text(r[k]["theta_JA"] - 1, y, f"{r[k]['theta_JA']:.1f}", va="center", ha="right", fontsize=9,
                color="white", fontweight="bold")
    ax.set_yticks(ys)
    ax.set_yticklabels([("Pads only: " if k.startswith("plain") else "Drain pour: ") + LABELS[k] for k in order],
                       fontsize=8)
    ax.axvline(62, color="#666666", ls="--", lw=1.2)
    ax.text(62.5, ys[0] + 0.45, "datasheet θJA rating, 62 K/W (max, free air)", fontsize=8, color="#666666")
    ax.set_xlabel("θJA (K/W), 1 W, still air and radiation, board flat")
    ax.set_xlim(0, 105)
    ax.set_title("θJA of a TO-220 standing on a 50 × 50 mm board, by how the part is set up", fontsize=11)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="x", color="#e6e6e6", lw=0.8)
    ax.set_axisbelow(True)
    fig.tight_layout()
    out = out or CS / "theta_ja.png"
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    for n in ("plain_die", "pour_edited_die"):
        print(section(n))
    print(theta_chart())
