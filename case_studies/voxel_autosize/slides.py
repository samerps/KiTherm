"""Deck: the automatic voxel cell size. Every number from results/summary.json
(analyse.py, from the M4 sweep) and today's rule (kitherm/voxel/autosize.py).

    python case_studies/voxel_autosize/analyse.py        # -> results/summary.json
    python case_studies/voxel_autosize/slides.py         # -> voxel_autosize_slides.pdf (CHROME: a Chrome / Chromium)
    python case_studies/voxel_autosize/slides.py --png DIR
"""
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
SUM = json.loads((HERE / "results" / "summary.json").read_text())
MAC = json.loads((HERE / "results" / "apple_m4" / "sweep.json").read_text())
AUTO, FIX, REF = "#c2410c", "#2a78d6", "#667085"
CHROME = os.environ.get("CHROME") or next((p for p in ("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome",
                                                        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
                                           if Path(p).exists()), "chromium")
ORDER = ["trace0", "trace45", "spokes", "spokes45", "qfn", "an1520", "buck", "buck_parts", "dpak_1in2", "dpak_min",
         "to220_pour", "to247_pour"]
slides = []
sg = lambda v, d=1: f"{v:+.{d}f}".replace("-", "−")


def slide(title, body, kicker="", foot="", zoom=1.0):
    body = f'<div style="zoom:{zoom}">{body}</div>'
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}'
                  f'<div class="foot">{foot or "Voxel grid on an Apple M4 (Metal), 108 runs on 12 boards, 66 min"}</div></section>')


def fig_png(fig, width="100%"):
    b = io.BytesIO(); fig.savefig(b, format="png", dpi=160, bbox_inches="tight"); plt.close(fig)
    return f'<img style="width:{width}" src="data:image/png;base64,{base64.b64encode(b.getvalue()).decode()}">'


def img(path, width="100%"):
    return f'<img style="width:{width}" src="data:image/png;base64,{base64.b64encode(Path(path).read_bytes()).decode()}">'


def table(head, rows):
    return ('<table class="t"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


plt.rcParams.update({"font.size": 12, "axes.spines.top": False, "axes.spines.right": False, "font.family": "DejaVu Sans"})
boards = [n for n in ORDER if n in SUM]
a_err = [abs(SUM[n]["auto"]["worst_pct"]) for n in boards]
f_err = [abs(SUM[n]["fixed"]["worst_pct"]) for n in boards if SUM[n].get("fixed")]
from kitherm.voxel import autosize as A          # noqa: E402

# ---- 1 title
pk = [n for n in ("an1520", "dpak_1in2", "dpak_min", "to220_pour", "to247_pour") if n in SUM]
fewer = [SUM[n]["fixed"]["cells"] / SUM[n]["auto"]["cells"] for n in pk]
slide("The voxel grid picks its own cell size", f"""<ul class="big">
<li>A voxel project's in-plane cell size is now <b>automatic</b> by default (<code>"cell_mm": "auto"</code>); a number in the Voxel grid step overrides it.</li>
<li>It comes from the board: the <b>narrowest copper the heat must pass through</b> next to each heat source (2.5 cells across it) and the <b>size of each source</b> (16 cells across), kept within what the GPU can hold.</li>
<li>On 12 boards it lands within <b>{max(a_err):.1f} %</b> of the finest grids run; the old fixed 0.2 mm was off by up to <b>{max(f_err):.1f} %</b>. On the package boards it uses {min(fewer):.1f}-{max(fewer):.1f}× fewer cells than 0.2 mm; the buck board stays at 0.2 mm.</li>
<li><b>Check this cell size</b> (Voxel grid step) solves the case on cells × 1.5 and × 0.75 too and shows how much the finer grid moves each Tmax.</li></ul>""",
      "KiTherm · voxel method · automatic cell size", "December 2026")


# ---- 2 the rule + the bottleneck picture
def bottleneck_fig():
    from kitherm import project as P
    from kitherm.voxel.raster import copper_polygons
    from scipy import ndimage as ndi
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.6))
    for ax, (rel, lab) in zip(axs, (("case_studies/voxel_autosize/spokes45.thermal.json", "0.4 mm spokes at 45°"),
                                    ("case_studies/voxel_autosize/trace45.thermal.json", "one 0.25 mm track at 45°"))):
        p = json.loads((ROOT / rel).read_text()); p["_path"] = str(ROOT / rel)
        b = P.load_board(p); fp = b.footprint("U1")
        r = A.RES_MM
        x0, y0 = fp.x - 5, fp.y - 5
        n = int(10 / r)
        cu = A._raster(copper_polygons(b, p)["F.Cu"], x0, y0, n, n, r)
        f = [x for x in A.features(p, b) if x["kind"] == "copper"][0]
        k = int(round(f["width_mm"] / r + 0.25)) + 1
        D = ndi.distance_transform_edt(cu)
        thin = cu & ~A._opening(cu, D, k / 2)
        rgb = np.ones(cu.shape + (3,))
        rgb[cu] = (0.93, 0.66, 0.42)
        rgb[thin] = (0.76, 0.25, 0.05)
        ax.imshow(rgb, origin="upper", extent=(-5, 5, 5, -5))
        bx = fp.box_board((-p["sources"][0]["body"]["w"] / 2, -p["sources"][0]["body"]["h"] / 2,
                           p["sources"][0]["body"]["w"] / 2, p["sources"][0]["body"]["h"] / 2))
        xs = [q[0] - fp.x for q in bx] + [bx[0][0] - fp.x]; ys = [q[1] - fp.y for q in bx] + [bx[0][1] - fp.y]
        ax.plot(xs, ys, "--", color="#1d2330", lw=1)
        ax.set_title(f"{lab}\nmeasured {f['width_mm']:.2f} mm → cells ≤ {f['cell_mm']:.3f} mm", fontsize=12)
        ax.set_xticks([]); ax.set_yticks([])
    return fig_png(fig)


slide("The rule", f"""<div class="cols"><div><ol class="big">
<li><b>Copper bottleneck</b> next to each heat source, on its own copper layer within {A.MARGIN_MM:g} mm: take away every part of the copper narrower than <i>w</i> (an opening by a disc, on a {A.RES_MM * 1000:.0f} µm raster); the smallest <i>w</i> that cuts the pad off from the copper it reached is the bottleneck. A thin track beside a pour is not one. Cells ≤ <i>w</i> / {A.CELLS_ACROSS:g}.</li>
<li><b>The source</b>: cells ≤ its smaller side / {A.CELLS_PER_SOURCE:g}.</li>
<li>The smallest, within {A.MIN_MM:g}-{A.MAX_MM:g} mm, rounded down to a common size; then grown until the grid fits {A.MEMORY_SHARE:.0%} of the GPU's working set at {A.BYTES_PER_CELL} bytes a cell (19.1 M cells on a 16 GB M4).</li></ol>
<p class="cap">Heat pads: pads with at least {A.HEAT_PAD_SHARE:.0%} of the largest pad's area (a QFN's exposed pad, not its pins).</p></div>
<div>{bottleneck_fig()}<p class="cap">Dark: the copper narrower than the bottleneck, which the rule finds. Dashed: the part.</p></div></div>""",
      "Method", "kitherm/voxel/autosize.py; the cell counts come from raster.grid_counter, without rasterising.", zoom=0.85)


# ---- 3 why thin copper needs cells
def trace_fig():
    fig, ax = plt.subplots(figsize=(7.5, 5.6))
    for n, c, m in (("trace0", "#2a78d6", "o"), ("trace45", "#c2410c", "s"), ("spokes", "#2a78d6", "^"), ("spokes45", "#c2410c", "D")):
        s = SUM[n]; u = next(iter(s["ref"]))
        hs = sorted(s["sizes"])
        ax.plot(hs, [100 * (s["rise"][u][f"{h:g}"] / s["ref"][u] - 1) for h in hs], marker=m, color=c,
                ls="-" if "trace" in n else "--", label=s["label"])
    ax.axhspan(-1, 1, color="#00000010")
    ax.set_xscale("log"); ax.invert_xaxis(); ax.set_ylim(-12, 25)
    ax.set_xticks([0.5, 0.4, 0.3, 0.2, 0.15, 0.1, 0.05]); ax.set_xticklabels(["0.5", "0.4", "0.3", "0.2", "0.15", "0.1", "0.05"])
    ax.minorticks_off(); ax.set_xlabel("in-plane cell size, mm"); ax.set_ylabel("rise vs the finest grids, %")
    ax.legend(frameon=False, fontsize=10, ncol=2)
    return fig_png(fig)


s45 = SUM["spokes45"]; u45 = next(iter(s45["ref"]))
slide("Thin copper at an angle needs cells across it", f"""<div class="cols"><div>{trace_fig()}</div><div><ul class="big">
<li>On an outer layer a cell conducts in the plane only where copper fills both half cells along a sub-row. A track narrower than about 1.5 cells that runs at 45° loses its conduction: the 45° spokes at 0.5 mm read {sg(100 * (s45['rise'][u45]['0.5'] / s45['ref'][u45] - 1), 0)} %.</li>
<li>2 cells across left 3.5 % on the 45° track; 2.5 cells keeps all four boards within 1.7 %.</li></ul></div></div>""",
      "Calibration", "30 × 30 mm two-layer boards in still air: a part on a pad joined to a pour only by the track or the spokes (make_boards.py).", zoom=0.85)


# ---- 4 every board
def grid_fig():
    fig, axs = plt.subplots(3, 4, figsize=(16, 7.4))
    for ax, n in zip(axs.flat, boards):
        s = SUM[n]
        u = s["auto"].get("worst") or next(iter(s["ref"]))
        hs = sorted(s["sizes"])
        y = [s["rise"][u][f"{h:g}"] for h in hs]
        ref, band = s["ref"][u], s["band_pct"][u] * s["ref"][u] / 100
        ax.axhspan(ref - max(band, 0.005 * ref), ref + max(band, 0.005 * ref), color="#00000012")
        ax.axhline(ref, color=REF, lw=0.8)
        ax.plot(hs, y, "o-", color="#1d2330", ms=3.5, lw=1)
        a = s["auto"]["cell_mm"]
        if f"{a:g}" in s["rise"][u]:
            ax.plot([a], [s["rise"][u][f"{a:g}"]], "o", ms=10, mfc="none", mec=AUTO, mew=2.2)
        if "0.2" in s["rise"][u]:
            ax.plot([0.2], [s["rise"][u]["0.2"]], "s", ms=9, mfc="none", mec=FIX, mew=1.8)
        ax.set_xscale("log"); ax.invert_xaxis(); ax.minorticks_off()
        ax.set_xticks([0.5, 0.2, 0.1, 0.05]); ax.set_xticklabels(["0.5", "0.2", "0.1", "0.05"])
        lo, hi = min(y), max(y)
        pad = max(0.03 * ref, 0.15 * (hi - lo))
        ax.set_ylim(max(lo - pad, ref * 0.85), min(hi + pad, ref * 1.2))
        ax.set_title(f"{s['label']}{' (' + u + ')' if len(s['ref']) > 1 else ''}", fontsize=10.5)
        ax.tick_params(labelsize=9)
    for ax in axs.flat[len(boards):]:
        ax.axis("off")
    axs[2][0].set_xlabel("cell size, mm"); axs[1][0].set_ylabel("rise, K")
    from matplotlib.lines import Line2D
    fig.legend([Line2D([], [], marker="o", ls="", mfc="none", mec=AUTO, mew=2.2, ms=10),
                Line2D([], [], marker="s", ls="", mfc="none", mec=FIX, mew=1.8, ms=9),
                Line2D([], [], color=REF)], ["automatic size", "fixed 0.2 mm (old default)", "mean of the three finest grids"],
               loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    return fig_png(fig)


slide("Twelve boards, coarse to fine", grid_fig(), "Sweep",
      "Each source's rise on uniform in-plane cells (z cells as the defaults); the worst source shown where there are several. "
      "TO-220 and TO-247 ran down to 0.2 mm only (finer grids pass 20 M cells).", zoom=0.85)

# ---- 5 table
rows = []
for n in boards:
    s = SUM[n]; a, x = s["auto"], s.get("fixed") or {}
    rows.append([s["label"], f"{a['cell_mm']:g} mm", f"{sg(a['worst_pct'])} %", f"{a['cells'] / 1e6:.2f} M · {a['seconds']:.0f} s",
                 f"{sg(x['worst_pct'])} %" if x else "–", f"{x['cells'] / 1e6:.2f} M · {x['seconds']:.0f} s" if x else "–",
                 ("copper " if "copper" in a["why"] else "body ") + (a["why"].split(",")[0].split("'s")[0] if "copper" not in a["why"] else ""),
                 ])
slide(f"Automatic: within {max(a_err):.1f} %, at the cost the board needs", table(
    ["Board", "Auto", "Error", "Cells · time", "0.2 mm error", "Cells · time", "Set by"], rows) + f"""<ul class="big">
<li>Error: the worst source's rise against the mean of the three finest grids run (their spread: ±{min(s['band_pct'][next(iter(s['ref']))] for s in SUM.values()):.1f} to ±{max(max(s['band_pct'].values()) for s in SUM.values()):.1f} %).</li>
<li>Finer where the copper needs it (tracks, 45° spokes), coarser where the parts are large (DPAK, HTSSOP, TO-220, TO-247).</li></ul>""",
      "Result", "Times on the M4, solve only; the buck boards: 0.2 mm either way.", zoom=0.78)

# ---- 6 the answers jump; the check
dm = SUM["dpak_min"]; ud = next(iter(dm["ref"]))
seq = ", ".join(f"{dm['rise'][ud][f'{h:g}']:.1f}" for h in sorted(dm["sizes"], reverse=True))
slide("The answer jumps with the cell size: check it on the board", f"""<ul>
<li>The answer does not settle smoothly as the cells shrink: copper edges fall on one side of a cell face or the other (DPAK, minimum pad, 0.5 → {min(dm['sizes']):g} mm: {seq} K), so Richardson extrapolation over- or under-shoots.</li>
<li><b>Check this cell size</b> solves the case at × 1.5, × 1 and × 0.75 and reports how far the finer grid moves each Tmax, about the error left: fine within 1 % of the rise. CLI: <code>kitherm grid project [--check]</code>.</li></ul>
{img(HERE / 'img' / 'app_grid_check.png')}<p class="cap">The Voxel grid step: the automatic size and why, the GPU's budget, and the check (45° spokes board, cloud CPU shim).</p>""",
      "In the app", zoom=0.85)

# ---- vias
def via_fig():
    from kitherm.voxel import raster as R
    from kitherm import kicad
    d = 0.3
    fig, ax0 = plt.subplots(figsize=(4.4, 4.6))
    sums = {}
    for h, off in [(0.4, 0.13), (0.2, 0.07), (0.1, 0.0)]:
        n = int(round(1.2 / h))
        xf = (np.arange(n + 1) * h - 0.6) * 1e-3; yf = xf.copy()
        poly = [[R._poly_m(kicad.circle_points(off, -off, d / 2, 64), 0, 0)]]
        Lx, _ = R.coverage(poly, xf, yf, 16)
        phi = np.clip(Lx / np.diff(xf)[None, :], 0, 1).reshape(n, 16, n).mean(axis=1)
        sums[h] = (phi * h * h).sum() / (np.pi * d * d / 4)
        if h != 0.4:
            continue
        ax = ax0
        ax.imshow(phi, origin="lower", extent=(-0.6, 0.6, -0.6, 0.6), cmap="Oranges", vmin=0, vmax=1)
        for v in np.arange(n + 1) * h - 0.6:
            ax.axvline(v, color="#98a2b3", lw=0.6); ax.axhline(v, color="#98a2b3", lw=0.6)
        t = np.linspace(0, 2 * np.pi, 100)
        ax.plot(off + d / 2 * np.cos(t), off + d / 2 * np.sin(t), color="#1d2330", lw=1.4)
        for j in range(n):
            for i in range(n):
                if phi[j, i] > 0.005 and h >= 0.2:
                    ax.text(-0.6 + (i + 0.5) * h, -0.6 + (j + 0.5) * h, f"{phi[j, i]:.2f}", ha="center", va="center", fontsize=9)
        ax.set_xlim(-0.6, 0.6); ax.set_ylim(-0.6, 0.6); ax.set_xticks([]); ax.set_yticks([])
        ax.set_title(f"0.3 mm via on 0.4 mm cells", fontsize=12)
    fig.tight_layout()
    return fig_png(fig), sums


VF, VS = via_fig()
slide("Vias on the voxel grid", f"""<div class="cols" style="grid-template-columns:1.9fr 1fr"><div><ul>
<li><b>The same k per via type as the mesh method</b>, by the same rules (<code>raster.via_conductivities</code>): <code>materials.via_k</code> first; a plated hole in a footprint: the area formula with the lead's solder (<code>pth_fill_k</code>); then the <b>2D via cell</b> (r-z, KiTherm's own solver) where <code>materials.via_model</code> asks for it (auto: blind, micro, buried and types with options; <code>2d</code>: all); else the <b>area formula</b>. Both via models are still there; the Voxel grid step lists each via type's k and its model.</li>
<li><b>What differs is the geometry.</b> The mesh meshes every via as its own prism. The voxel grid spreads each drill disk over the cells it covers by area share φ: in the dielectric <i>k<sub>z</sub></i> = φ·k<sub>via</sub> + (1 − φ)·k<sub>d</sub> (parallel: the column keeps the via's conductance at any cell size), in-plane Maxwell-Garnett. Lands are the copper layers' own polygons; a barrel through an inner clearance keeps at least its k<sub>z</sub>.</li>
<li>So a via smaller than a cell still carries its whole conductance, and the <b>automatic size does not look at vias</b>. A coarse cell blurs only the spreading from the land into the barrel.</li></ul></div>
<div>{VF}<p class="cap">Each cell's share φ of the drill (numbers). The shares times the cell areas add up to the drill area: {VS[0.4]:.3f}, {VS[0.2]:.3f} and {VS[0.1]:.3f} of it on 0.4, 0.2 and 0.1 mm cells.</p></div></div>""",
      "Vias", "kitherm/voxel/raster.py (vias), kitherm/via_cell.py (the 2D cell), case_studies/via_validation (the 2D cell against 3D barrels)", zoom=0.9)

# ---- 7 limits
slide("What it does not do yet", """<div class="cols"><div><ul class="big">
<li>Only the in-plane cell size is automatic; the z cells keep their defaults (0.2 mm in the dielectric, 0.1 mm in the parts).</li>
<li>Looks at the part's own copper layer: a bottleneck on an inner or bottom layer under the part is not seen.</li>
<li>Signal pins (under a quarter of the largest pad) do not set the size: on a QFN only the exposed pad does.</li>
<li>Runs with the air simulated use the air cells (Airflow card), not this size.</li></ul></div>
<div><ul class="big"><li>Local refinement stays off by default: one fine size everywhere. When the budget forces larger cells, cells under the parts are the way to keep fine cells where they count.</li>
<li>The TO-220 and TO-247 references only go down to 0.2 mm.</li>
<li>Checked against the voxel method's own finest grids, not against measurements.</li></ul></div></div>""",
      "Caveats", "Logged in case_studies/voxel_autosize/LOG.md.")

CSS = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
.cap{font-size:15px;color:#667085;margin:4px 0 12px} h3{font-size:22px;margin:0 0 10px} .foot{right:72px} h1{line-height:1.15}
ol.big li{margin-bottom:10px}
"""


def main():
    html = f"<!doctype html><meta charset='utf-8'><title>Voxel method: automatic cell size</title><style>{CSS}</style>" + "".join(slides)
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "s.html"; f.write_text(html)
        base = [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", f"--user-data-dir={t}/profile", "--hide-scrollbars"]
        subprocess.run(base + ["--no-pdf-header-footer", f"--print-to-pdf={HERE / 'voxel_autosize_slides.pdf'}", f"file://{f}"], check=True, capture_output=True, timeout=120)
        if "--png" in sys.argv:
            d = Path(sys.argv[sys.argv.index("--png") + 1]); d.mkdir(parents=True, exist_ok=True)
            for i, s in enumerate(slides, 1):
                g = Path(t) / f"{i}.html"; g.write_text(f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{s}")
                subprocess.run(base + ["--window-size=1280,720", f"--screenshot={d}/s{i:02d}.png", f"file://{g}"], check=True, capture_output=True, timeout=120)
    print(len(slides), "slides")


if __name__ == "__main__":
    main()
