"""Figures of the voxel GPU study, from results/*.json (each figure is skipped when its data is missing).

    python case_studies/voxel_gpu/figures.py
"""
import json
from pathlib import Path

import matplotlib
import matplotlib.patches
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
# categorical slots (validated reference palette, light mode): 1 blue, 2 orange, 3 aqua, 4 yellow
C_KT, C_VOX, C_3, C_4 = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK2, GRID = "#191919", "#666666", "#e5e5e5"
SRC = ["Q2", "Q1", "L4", "U1"]

plt.rcParams.update({"font.size": 12, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
                     "legend.frameon": False, "figure.dpi": 150})


def J(name):
    p = RES / name
    return json.loads(p.read_text()) if p.exists() else None


def save(fig, name):
    fig.tight_layout()
    fig.savefig(HERE / name, dpi=150)
    plt.close(fig)
    print("wrote", name)


def fig_stages():
    """KiTherm build + solve stages vs the voxel pipeline, buck conduction, 4-core CPU."""
    kt = J("kitherm_buck_kicad.json")
    vox = J("buck_voxel_T2_h0.2.json")
    if not kt:
        return
    st = kt["stages"]
    solve = st["wall_s"] - st["mesh_total_s"]
    kt_stages = [("copper export", st["copper_export_s"]), ("OCC fragment", st["fragment_done_s"] - st["fragment_start_s"]),
                 ("surface + volume mesh", st["mesh_total_s"] - st["geometry_s"]),
                 ("other build", st["geometry_s"] - st["copper_export_s"] - (st["fragment_done_s"] - st["fragment_start_s"])),
                 ("3 solves + report", solve)]
    rows = [("KiTherm (tets, SPARTA)", kt_stages)]
    if vox:
        t = vox["timing"]
        rows.append(("voxel 0.2 mm (NumPy + pyamg)", [("rasterise", t["raster"] + t["surfaces"]),
                                                       ("assemble", t["assemble"]), ("solve (natural h loop)", t["solve"])]))
    fig, ax = plt.subplots(figsize=(10, 2.6 + 0.4 * len(rows)))
    cols = {"copper export": "#9c9c9c", "OCC fragment": C_VOX, "surface + volume mesh": C_4, "other build": "#cfcfcf",
            "3 solves + report": C_KT, "rasterise": C_3, "assemble": "#cfcfcf", "solve (natural h loop)": C_KT}
    for y, (label, parts) in enumerate(rows[::-1]):
        x = 0
        for name, v in parts:
            ax.barh(y, v, left=x, height=0.55, color=cols.get(name, "#9c9c9c"), edgecolor="white", linewidth=2)
            if v > 25:
                ax.text(x + v / 2, y, f"{name}\n{v:.0f} s", ha="center", va="center", fontsize=9, color=INK)
            x += v
        ax.text(x + 5, y, f"{x:.0f} s", va="center", fontsize=11, color=INK)
    ax.set_yticks(range(len(rows))); ax.set_yticklabels([r[0] for r in rows[::-1]])
    ax.set_xlabel("wall time, s (4-core container)")
    ax.grid(axis="y", visible=False)
    save(fig, "fig_stages.png")


def fig_analytic():
    rows = J("analytic.json")
    if not rows:
        return
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, st in zip(axs, ("A", "B")):
        for r in rows:
            if r["stack"] != st or r["case"] == "full":   # the 1D case is exact (1e-10): off this scale
                continue
            n = [x["cells"] for x in r["runs"]]
            e = [abs(x["err_mean"]) * 100 for x in r["runs"]]
            col = C_KT if r["case"].startswith("sq") else (C_VOX if r["case"].startswith("st") else C_3)
            ax.loglog(n, e, "-o", color=col, lw=1.5, ms=4, alpha=0.85)
        ax.set_title(f"stack {st}: " + ("1.6 mm FR-4" if st == "A" else "FR-4 / 70 µm Cu / FR-4"), fontsize=12)
        ax.set_xlabel("cells")
        ax.set_ylim(0.01, 10)
    axs[0].set_ylabel("|error| of the mean rise, %")
    from matplotlib.lines import Line2D
    axs[1].legend([Line2D([], [], color=c, marker="o") for c in (C_KT, C_VOX, C_3)],
                  ["squares (2-35 mm, centred)", "strips", "off-centre / edge / corner"], loc="lower left", fontsize=10)
    save(fig, "fig_analytic.png")


def fig_buck():
    kt = J("kitherm_buck_kicad.json"); kf = J("kitherm_buck_fine.json")
    xy = [(f"{h} mm", J(f"buck_voxel_T1_h{h}.json")) for h in ("0.4", "0.2", "0.1", "0.05")]
    zz = [(f"{h} mm, z×2", J(f"buck_voxel_T1_h{h}_z2.json")) for h in ("0.2", "0.1")]
    xy = [(h, r) for h, r in xy if r]; zz = [(h, r) for h, r in zz if r]
    runs = [(h, r, plt.cm.Oranges(0.35 + 0.6 * i / max(1, len(xy) - 1))) for i, (h, r) in enumerate(xy)]
    runs += [(h, r, plt.cm.BuGn(0.55 + 0.35 * i / max(1, len(zz) - 1))) for i, (h, r) in enumerate(zz)]
    if not kt or not runs:
        return
    fig, ax = plt.subplots(figsize=(8, 5.6))
    x = np.arange(len(SRC))
    ref = np.array([kt["sources"][s]["T_max_C"] for s in SRC])
    ax.axhline(0, color=INK2, lw=1)
    w = 0.84 / len(runs)
    for i, (h, r, c) in enumerate(runs):
        d = [r["sources"][s]["T_max_C"] - kt["sources"][s]["T_max_C"] for s in SRC]
        ax.bar(x - 0.42 + w * (i + 0.5), d, width=w * 0.9, color=c, label=f"voxel {h}")
    if kf:
        ax.plot(x, [kf["sources"][s]["T_max_C"] - kt["sources"][s]["T_max_C"] for s in SRC], "s", color=C_KT, ms=9,
                label="KiTherm, mesh × 0.75 (4.2 M tets)", zorder=5)
    ax.set_xticks(x); ax.set_xticklabels([f"{s}\n{t:.1f} °C" for s, t in zip(SRC, ref)])
    ax.set_ylabel("Tmax − KiTherm (2.69 M tets), K")
    ax.legend(ncol=2, fontsize=10, loc="upper center", bbox_to_anchor=(0.5, -0.14))
    save(fig, "fig_buck_T1.png")


def fig_vias():
    rows = J("vias.json")
    if not rows:
        return
    cases = list(dict.fromkeys(r["case"] for r in rows))
    fig, ax = plt.subplots(figsize=(11, 4.2))
    y = np.arange(len(cases))
    def pick(model, h):
        return [next((100 * r["err_vs_ref"] for r in rows if r["case"] == c and r["model"] == model and r["h_mm"] == h), np.nan) for c in cases]
    kt = [next((100 * (r["R_kitherm_fine"] - r["R_ref"]) / r["R_ref"] for r in rows if r["case"] == c and r["R_kitherm_fine"]), np.nan) for c in cases]
    ax.axvline(0, color=INK2, lw=1)
    ax.plot(kt, y, "s", color=C_KT, ms=7, label="KiTherm k_eff prism, fine tets")
    hk = sorted({r["h_mm"] for r in rows if r["model"] == "keff"})
    hb = sorted({r["h_mm"] for r in rows if r["model"] == "barrel"})
    ax.plot(pick("keff", min(hk)), y, "o", color=C_VOX, ms=7, label=f"voxel k_eff column, {min(hk)} mm")
    ax.plot(pick("barrel", min(hb)), y, "D", color=C_3, ms=6, label=f"voxel resolved barrel, {min(hb) * 1000:.0f} µm")
    ax.set_yticks(y); ax.set_yticklabels(cases, fontsize=10)
    ax.invert_yaxis()
    ax.set_xlabel("R of the via cell vs the detailed-barrel reference, %")
    ax.legend(fontsize=10, ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.0))
    save(fig, "fig_vias.png")


def fig_air():
    f, s, k = J("kitherm_buck_forced.json"), J("kitherm_buck_still.json"), J("kitherm_buck_kicad.json")
    if not (f and s and k):
        return
    fig, ax = plt.subplots(figsize=(10, 3.8))
    x = np.arange(len(SRC))
    for i, (lab, vals, c) in enumerate((("forced 2 m/s (air simulated)", [f["sources"][q] for q in SRC], C_KT),
                                        ("still air, correlation h (default)", [k["sources"][q]["T_max_C"] for q in SRC], C_3),
                                        ("still air, buoyant air simulated", [s["sources"][q] for q in SRC], C_VOX))):
        ax.bar(x - 0.27 + 0.27 * i, vals, width=0.25, color=c, label=lab)
    ax.set_xticks(x); ax.set_xticklabels(SRC)
    ax.set_ylabel("Tmax, °C")
    ax.set_ylim(25, None)
    ax.legend(fontsize=10, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 1.15))
    save(fig, "fig_kitherm_air.png")


def fig_checkb():
    rows = [J(f"checkB_U2_h{h}.json") for h in ("2.0", "1.0", "0.5")]
    rows = [r for r in rows if r]
    if not rows:
        return
    fig, ax = plt.subplots(figsize=(7, 3.8))
    ax.axhline(46.16, color=C_KT, lw=1.5, label="KiTherm coupled, 410 k tets: 46.16 °C")
    ax.axhline(46.78, color=C_KT, lw=1, ls="--", label="KiTherm, 0.12 mm cells on the block's faces: 46.78 °C")
    ax.plot([r["cells"] for r in rows], [r["Tmax"] for r in rows], "-o", color=C_VOX, lw=2, ms=7,
            label="voxel conjugate, 2 / 1 / 0.5 mm")
    cw = J("checkB_U2_h1.0_dzw0.1.json")
    if cw:
        ax.plot([cw["cells"]], [cw["Tmax"]], "D", color=C_3, ms=8, label="voxel 1 mm, 0.1 mm air cells on z faces")
    ax.set_xscale("log"); ax.set_xlabel("cells"); ax.set_ylabel("block Tmax, °C")
    ax.legend(fontsize=9)
    save(fig, "fig_checkB.png")


def fig_mac_times():
    """Same Apple M4: wall time per buck case, KiTherm against the voxel paths (log scale)."""
    st = J("mac_m4/steady_20261212.json")
    if not st:
        return
    cases = ["Conduction\n(natural conv.)", "2 m/s laminar", "2 m/s LVEL", "2 m/s LVEL wake", "Still air", "0.3 m/s + buoyancy"]
    mesh = 122
    kt = [200, 398 + mesh, 413 + mesh, "no result (flow stalled)", 624 + mesh, 415 + mesh]
    old = ["", 738, 982, 1222, 3300, "not run"]
    new = [15.9, 73, 32, 57, 87, 83]
    fig, ax = plt.subplots(figsize=(10, 4.4))
    y = np.arange(len(cases))[::-1]
    w = 0.26
    handles = []
    for off, vals, col, lab in ((w, kt, C_KT, "KiTherm (Gmsh mesh + solve)"),
                                (0, old, C_3, "voxel, time-marching air (first version)"),
                                (-w, new, C_VOX, "voxel GPU (Metal): conduction, steady air solver")):
        for yi, v in zip(y, vals):
            if isinstance(v, str):
                ax.text(9, yi + off, v, va="center", fontsize=8, color=INK2)
                continue
            ax.barh(yi + off, v, height=w * 0.9, color=col, edgecolor="white", linewidth=1)
            ax.text(v * 1.06, yi + off, (">" if (col == C_3 and v == 3300) else "") + f"{v:.0f} s", va="center", fontsize=8, color=INK)
        handles.append(matplotlib.patches.Patch(color=col, label=lab))
    ax.set_xscale("log"); ax.set_xlim(8, 9000)
    ax.set_yticks(y); ax.set_yticklabels(cases)
    ax.set_xlabel("wall time on the same Apple M4, s (log scale; KiTherm includes its 122 s board mesh)")
    ax.grid(axis="y", visible=False)
    ax.legend(handles=handles, loc="upper right", fontsize=9)
    save(fig, "fig_mac_times.png")


def fig_q2gap():
    """No-copper buck: Q2 against grid size in both codes."""
    g = J("q2gap_nocu.json")
    if not g:
        return
    fig, axs = plt.subplots(1, 2, figsize=(10, 3.9))
    for ax, part in zip(axs, ("Q2", "U1")):
        ad = g["kitherm_adaptive"]
        ax.plot([r["tets"] for r in ad], [r[part] for r in ad], "-o", color=C_KT, ms=6, lw=2, label="KiTherm adaptive mesh (passes 0-4)")
        u = g["kitherm_uniform"]
        ax.plot([u["tets"]], [u[part]], "s", color=C_KT, mfc="white", mew=2, ms=8, label="KiTherm uniform mesh")
        v1, v2 = g["voxel_0p2"], g["voxel_0p2_dz0p05"]
        ax.plot([v1["cells"], v2["cells"]], [v1[part], v2[part]], "-D", color=C_VOX, ms=7, lw=2,
                label="voxel 0.2 mm, board cells 0.2 then 0.05 mm thick")
        ax.set_xscale("log"); ax.set_xlabel("tetrahedra / cells"); ax.set_ylabel(f"{part} Tmax, °C")
        ax.set_title(part, fontsize=12, color=INK, loc="left")
    axs[0].legend(fontsize=8, loc="center left")
    save(fig, "fig_q2gap.png")


if __name__ == "__main__":
    for f in (fig_stages, fig_analytic, fig_buck, fig_vias, fig_air, fig_checkb, fig_mac_times, fig_q2gap):
        try:
            f()
        except Exception as e:
            print(f.__name__, "failed:", e)
