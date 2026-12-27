"""PNG plots and a multi-page PDF of a solved case and of whichever analyses
were run for it (Results step > Analysis > Report). Needs matplotlib, which
is optional:

    python -m pip install matplotlib

Output: thermal_sim/<case>/report/*.png and report.pdf
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from . import analysis as A
from . import project as P


def available() -> bool:
    import importlib.util
    return importlib.util.find_spec("matplotlib") is not None


def _plt():
    try:
        import matplotlib
    except ImportError as e:
        raise ImportError("the report needs matplotlib: python -m pip install matplotlib") from e
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def _copper(plt, copper: dict, case_dir: Path, case: str, keep):
    """Two pages for the currents in the copper: density per layer, and the tables."""
    from .current import heat, view
    if (case_dir / view.FILE).exists():
        f = view.load(case_dir / view.FILE)
        hd = f["head"]
        n, cols = len(hd["layers"]), 2
        rows = (n + cols - 1) // cols
        wide, tall = hd["w"] * hd["px"], hd["h"] * hd["px"]
        fig, axs = plt.subplots(rows, cols, figsize=(11, 1.2 + rows * 5 * min(tall / wide, 1.6)), squeeze=False, layout="constrained")
        for ax in axs.ravel()[n:]:
            ax.axis("off")
        for k, ax in enumerate(axs.ravel()[:n]):
            ax.set_facecolor("#e8ede6")
            im = ax.imshow(np.where(f["net"][k] > 0, f["J"][k] * hd["J_step"], np.nan), cmap="viridis", vmin=0, vmax=hd["J_show"],
                           extent=(hd["x0"], hd["x0"] + wide, hd["y0"] + tall, hd["y0"]), interpolation="nearest")
            ax.set_title(f"{hd['layers'][k]}: 0.1% of the copper above {hd['peak'][k]:.3g} A/mm²" if hd["peak"][k] else
                         f"{hd['layers'][k]}: no current", fontsize=10)
            ax.set_xlabel("x mm")
            ax.set_ylabel("y mm")
        fig.colorbar(im, ax=axs, label="A/mm² (DC and ripple, RMS)", shrink=0.7, extend="max")
        fig.suptitle(f"Current density, case '{case}' (every layer seen from above; plain: no current set)")
        keep(fig, "02_current_density")
    s = heat.summary(copper)
    nets = [[t["net"], f"{t['loss_mW']:.3g}", f"{t['drop_mV']:.3g}", f"{t['R_uohm']:.3g}",
             f"{t['density_A_per_mm2']:.3g}", "-" if t["T_max_C"] is None else f"{t['T_max_C']:.1f}"] for t in s["nets"]]
    vias = [[f"{v['x_mm']:.2f}, {v['y_mm']:.2f}", v["net"], f"{v['drill_mm']:g}", f"{v['current_A']:.3g}", f"{v['loss_mW']:.3g}"]
            for v in s["vias"][:15]]
    tables = [(nets, ["Net", "Loss mW", "Drop mV", "R µΩ", "Density A/mm²", "Tmax C"],
               f"Current in copper: {copper['loss_W']:.3f} W")]
    if vias:
        tables.append((vias, ["Via at mm", "Net", "Drill mm", "Current A", "Loss mW"],
                       f"The {len(vias)} busiest of {len(s['vias'])} vias" if len(vias) < len(s["vias"]) else "Vias"))
    fig, axs = plt.subplots(len(tables), 1, figsize=(8.27, 1.2 + 0.3 * sum(len(t[0]) + 3 for t in tables)), squeeze=False,
                            gridspec_kw=dict(height_ratios=[len(t[0]) + 1 for t in tables], hspace=0.35))
    for ax, (rows, heads, title) in zip(axs.ravel(), tables):
        ax.axis("off")
        ax.set_title(title, loc="left", fontsize=11)
        t = ax.table(cellText=rows, colLabels=heads, bbox=[0, 0, 1, 1])
        t.auto_set_font_size(False)
        t.set_fontsize(9)
    keep(fig, "03_copper")


def export(proj: dict, case: str, log=print) -> list[Path]:
    plt = _plt()
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.tri import Triangulation
    out = P.output_dir(proj) / case / "report"
    out.mkdir(parents=True, exist_ok=True)
    c = A._case(proj, case)
    res = c.analyse()
    an = A.load(proj, case)
    files: list[Path] = []
    figs = []

    def keep(fig, name):
        f = out / f"{name}.png"
        fig.savefig(f, dpi=160, bbox_inches="tight")
        files.append(f)
        figs.append(fig)
        log(f"  {f.name}")

    # ---- summary page
    fig, ax = plt.subplots(figsize=(8.27, 11.69))
    ax.axis("off")
    title = f"{Path(proj.get('board', '')).stem or 'board'} - case '{case}'"
    lines = [title, "", time.strftime("%Y-%m-%d %H:%M"),
             f"power in {res['power_in_W']:.3f} W, heat out {res['heat_out_W']:.3f} W, "
             f"reference {res['T_ref_C']:.1f} C, " + (f"voxel grid {res.get('grid', '')}, {res.get('active_cells', 0):,} board and part cells"
                                            if res.get("method") == "voxel" else f"mesh {res['elements']:,} tetrahedra"), ""]
    ax.text(0.02, 0.98, "\n".join(lines), va="top", fontsize=11, family="sans-serif", transform=ax.transAxes)
    rows = [[s["ref"], f"{s['power_W']:.3f}", f"{s['T_max_C']:.2f}", f"{s['rise_K']:.2f}",
             "-" if s["rth_K_per_W"] is None else f"{s['rth_K_per_W']:.2f}"] for s in res["sources"]]
    if res.get("copper"):
        cu = res["copper"]
        rows.append(["Copper (current)", f"{cu['loss_W']:.3f}", f"{cu['T_max_C']:.2f}", f"{cu['T_max_C'] - res['T_ref_C']:.2f}", "-"])
    if rows:
        t = ax.table(cellText=rows, colLabels=["Source", "Power W", "Tmax C", "Rise K", "Rth K/W"],
                     bbox=[0.02, 0.62, 0.96, 0.04 * (len(rows) + 1)])
        t.auto_set_font_size(False)
        t.set_fontsize(10)
    brow = [[b["name"], b["type"] + (" (natural h)" if b.get("h_mode") == "natural" else ""), f"{b['heat_out_W']:.3f}",
             "–" if b.get("conv_W") is None else f"{b['conv_W']:.3f}",
             "–" if b.get("rad_W") is None else f"{b['rad_W']:.3f}"] for b in res["boundaries"]]
    if brow:
        t = ax.table(cellText=brow, colLabels=["Boundary", "Type", "Heat out W", "Convection W", "Radiation W"],
                     bbox=[0.02, 0.35, 0.96, 0.04 * (len(brow) + 1)])
        t.auto_set_font_size(False)
        t.set_fontsize(10)
    vrow = [[f"{v['drill']:g} mm", v["kind"], str(v["count"]), v["model"], f"{v['k_area']:.1f}",
             f"{v.get('k', v['k_area']):.1f}"] for v in (c.meta.get("vias") or [])[:8]]
    if vrow:
        t = ax.table(cellText=vrow, colLabels=["Via drill", "Type", "Vias", "Model", "k area W/mK", "k used W/mK"],
                     bbox=[0.02, 0.05, 0.96, 0.035 * (len(vrow) + 1)])
        t.auto_set_font_size(False)
        t.set_fontsize(9)
    keep(fig, "00_summary")

    # ---- top / bottom maps
    for side in ("top", "bottom"):
        v = c.surface_view(side)
        xy = np.asarray(v["xy"]).reshape(-1, 2)
        T = np.asarray(v["T"])
        tri = np.arange(len(T)).reshape(-1, 3)
        fig, ax = plt.subplots(figsize=(8, 7))
        tc = ax.tripcolor(Triangulation(xy[:, 0], xy[:, 1], tri), T, shading="gouraud", cmap="inferno")
        ax.set_aspect("equal")
        ax.invert_yaxis()                                  # KiCad y points down
        ax.set_title(f"{side} surface, case '{case}'" + (" (seen from below, board coordinates)" if side == "bottom" else ""))
        ax.set_xlabel("x mm")
        ax.set_ylabel("y mm")
        fig.colorbar(tc, ax=ax, label="°C", shrink=0.8)
        keep(fig, f"01_map_{side}")

    if res.get("copper"):
        _copper(plt, res["copper"], P.output_dir(proj) / case, case, keep)

    # ---- coupling
    cp = an.get("coupling")
    if cp:
        refs = cp["refs"]
        M = np.array([[cp["theta"][i][j] for j in refs] for i in refs])
        fig, ax = plt.subplots(figsize=(1.2 * len(refs) + 3, 1.0 * len(refs) + 2.5))
        im = ax.imshow(M, cmap="viridis")
        ax.set_xticks(range(len(refs)), refs)
        ax.set_yticks(range(len(refs)), refs)
        ax.set_xlabel("heat source with 1 W")
        ax.set_ylabel("temperature rise of")
        for a in range(len(refs)):
            for b in range(len(refs)):
                ax.text(b, a, f"{M[a, b]:.2f}", ha="center", va="center",
                        color="white" if M[a, b] < M.max() * 0.6 else "black", fontsize=10)
        ax.set_title("Thermal coupling, K/W" + (" (radiation linearised at the case)" if cp.get("rad_linearised") else
                     " (approximate: radiation)" if cp.get("radiation") else ""))
        fig.colorbar(im, ax=ax, label="K/W", shrink=0.8)
        keep(fig, "10_coupling")

    # ---- thermal network
    nw = an.get("network")
    if nw and nw.get("refs"):
        refs = nw["refs"]
        keys = [("jc", "junction → case"), ("solder", "solder"), ("pcb", "PCB"), ("exit", "board → ambient")]
        R = lambda r, k: (lambda v: 0.0 if abs(v) < 5e-4 else v)(
            next((e["R"] for e in nw["sources"][r]["elements"]["series"] if e["key"] == k), 0.0))
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8.27, 4 + 0.5 * len(refs)), gridspec_kw=dict(height_ratios=[1, 1.2], hspace=0.45))
        left = np.zeros(len(refs))
        for k, lab in keys:
            v = np.array([max(0.0, R(r, k)) for r in refs])
            if v.max() > 1e-3:
                ax1.barh(refs, v, left=left, label=lab)
                left += v
        ax1.invert_yaxis()
        ax1.set_xlabel("K/W along the path into the board (each source alone)")
        ax1.legend(fontsize=8, ncol=4)
        ax1.grid(axis="x", alpha=0.3)
        ax1.set_title("Thermal network" + (" (radiation on: near this case's temperatures)" if nw.get("radiation") else ""))
        ax2.axis("off")
        rows = []
        for r in refs:
            e = nw["sources"][r]["elements"]
            oth = sum((nw["sources"][r].get("from_others_K") or {}).values())
            rows.append([r, f"{e['R_ja']:.2f}"] + [f"{R(r, k):.2f}" for k, _ in keys] +
                        [f"{e['parallel']['R']:.1f}" if e.get("parallel") else "-", f"{100 * (e.get('Q_down_share') or 0):.0f} %",
                         f"+{oth:.2f}" if nw["sources"][r].get("from_others_K") else "-"])
        t = ax2.table(cellText=rows, colLabels=["Source", "Rth ja", "j→case", "solder", "PCB", "board→amb", "parallel", "into board", "others K"],
                      bbox=[0, 0, 1, 1])
        t.auto_set_font_size(False)
        t.set_fontsize(8)
        keep(fig, "15_network")

    # ---- sweep
    sw = an.get("sweep")
    if sw and sw.get("rows"):
        par = sw["param"]
        xs = [r["value"] for r in sw["rows"]]
        fig, ax = plt.subplots(figsize=(8, 5))
        for ref in sw["rows"][0]["T_max_C"]:
            ax.plot(xs, [r["T_max_C"].get(ref) for r in sw["rows"]], marker="o", label=ref)
        ax.axvline(par["value"], color="grey", ls="--", lw=1, label="case value")
        ax.set_xlabel(f"{par['label']} ({par['unit']})")
        ax.set_ylabel("Tmax °C")
        ax.grid(alpha=0.3)
        ax.legend()
        ax.set_title(f"Sweep: {par['label']}")
        keep(fig, "20_sweep")

    # ---- heat paths
    hp = an.get("heatpaths")
    if hp and hp.get("layers"):
        names = [l["name"] for l in hp["layers"]]
        cats = sorted({k for l in hp["layers"] for k in l["by"]})
        fig, ax = plt.subplots(figsize=(8, 4 + 0.3 * len(names)))
        left = np.zeros(len(names))
        for cat in cats:
            vals = np.array([l["by"].get(cat, 0.0) for l in hp["layers"]])
            ax.barh(names, vals, left=left, label=cat)
            left += vals
        ax.set_xlabel("heat flowing down through the layer, W")
        ax.legend()
        ax.grid(axis="x", alpha=0.3)
        ax.set_title("Heat paths through the board")
        keep(fig, "30_heat_paths")

    # ---- components
    cm = an.get("components")
    if cm and cm.get("parts"):
        parts = sorted([p for p in cm["parts"] if p.get("T_max_C") is not None], key=lambda p: -p["T_max_C"])[:25]
        fig, ax = plt.subplots(figsize=(8, 0.28 * len(parts) + 1.5))
        ax.barh([p["ref"] for p in parts][::-1], [p["T_max_C"] for p in parts][::-1],
                color=["#c2410c" if p.get("source") else "#64748b" for p in parts][::-1])
        ax.set_xlim(min(p["T_max_C"] for p in parts) - 1, max(p["T_max_C"] for p in parts) + 0.5)
        ax.set_xlabel("Tmax °C (heat sources: their body; other parts: the board under them)")
        ax.set_title("Hottest components")
        ax.grid(axis="x", alpha=0.3)
        keep(fig, "40_components")
        for side, h in (cm.get("hist") or {}).items():
            e = np.asarray(h["edges"])
            fig, ax = plt.subplots(figsize=(8, 4))
            ax.bar(0.5 * (e[1:] + e[:-1]), h["area_mm2"], width=np.diff(e), color="#c2410c", alpha=0.8)
            ax.set_xlabel("°C")
            ax.set_ylabel("board area, mm²")
            ax.set_title(f"Board {side} surface: area by temperature")
            ax.grid(alpha=0.3)
            keep(fig, f"41_area_{side}")

    # ---- profiles (the last ones drawn)
    pr = an.get("profile")
    if pr and pr.get("lines"):
        fig, ax = plt.subplots(figsize=(8, 5))
        for n, ln in enumerate(pr["lines"], 1):
            T = [np.nan if v is None else v for v in ln["T"]]
            ax.plot(ln["dist"], T, label=f"line {n} ({ln['kind']})")
        ax.set_xlabel("distance along the line, mm")
        ax.set_ylabel("°C")
        ax.grid(alpha=0.3)
        ax.legend()
        ax.set_title("Temperature profiles")
        keep(fig, "50_profiles")

    # ---- comparison (the last one made)
    co = an.get("compare")
    if co and co.get("sources"):
        rows = [r for r in co["sources"] if r["A_T_max_C"] is not None and r["B_T_max_C"] is not None]
        x = np.arange(len(rows))
        fig, ax = plt.subplots(figsize=(8, 5))
        ax.bar(x - 0.2, [r["A_T_max_C"] for r in rows], 0.4, label=co["case"])
        ax.bar(x + 0.2, [r["B_T_max_C"] for r in rows], 0.4, label=co["other"])
        ax.set_xticks(x, [r["ref"] for r in rows])
        ax.set_ylabel("Tmax °C")
        lo = min(min(r["A_T_max_C"], r["B_T_max_C"]) for r in rows) if rows else 0
        ax.set_ylim(lo - 2, None)
        ax.legend()
        ax.grid(axis="y", alpha=0.3)
        ax.set_title(f"Case comparison: {co['case']} vs {co['other']}")
        keep(fig, "60_compare")

    pdf = out / "report.pdf"
    with PdfPages(pdf) as pp:
        for f in figs:
            pp.savefig(f, bbox_inches="tight")
    for f in figs:
        plt.close(f)
    files.append(pdf)
    log(f"  {pdf.name} ({len(figs)} pages)")
    (out / "report.json").write_text(json.dumps(dict(files=[f.name for f in files], created=time.time())))
    return files
