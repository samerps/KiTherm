"""Deck: the voxel method in KiTherm, from the idea to the checks. It condenses
the seven voxel decks (voxel_gpu, voxel_gpu_results, voxel_air, voxel_bc,
voxel_parts, voxel_studies, voxel_autosize) into one, with an introduction and
diagrams of how the method works. The grid pictures are drawn from the real
grid of examples/buck_dcdc (kitherm.voxel.gridview); the numbers come from the
decks' own results (see each folder's README).

    python case_studies/voxel_method/slides.py            # -> voxel_method_slides.pdf (CHROME: a Chrome / Chromium)
    python case_studies/voxel_method/slides.py --png DIR  # the pages as images too
"""
import base64
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import ListedColormap
from matplotlib.patches import FancyBboxPatch, Rectangle

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CS = ROOT / "case_studies"
sys.path.insert(0, str(ROOT))
CHROME = os.environ.get("CHROME") or next((p for p in ("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome",
                                                        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
                                           if Path(p).exists()), "chromium")
ORANGE, BLUE, GREY, INK = "#c2410c", "#2a78d6", "#667085", "#1d2330"
GV_COL = ["#ffffff", "#5f8f6b", "#c8834a", "#ec008c", "#a3a3a3", "#ea580c"]     # the app's Voxel grid colours
GV_NAMES = ["nothing", "laminate", "copper", "via", "solder / attach", "part"]
FOOT = "KiTherm · the voxel method · December 2026"
slides = []

plt.rcParams.update({"font.size": 12, "axes.spines.top": False, "axes.spines.right": False, "font.family": "DejaVu Sans"})


def slide(title, body, kicker="", foot="", zoom=1.0, cls=""):
    body = f'<div style="zoom:{zoom}">{body}</div>'
    slides.append(f'<section class="slide {cls}"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}'
                  f'<div class="foot">{foot or FOOT}</div></section>')


def fig_png(fig, width="100%", save=None):
    b = io.BytesIO(); fig.savefig(b, format="png", dpi=160, bbox_inches="tight"); plt.close(fig)
    if save:
        (HERE / "img").mkdir(exist_ok=True); (HERE / "img" / save).write_bytes(b.getvalue())
    return f'<img style="width:{width}" src="data:image/png;base64,{base64.b64encode(b.getvalue()).decode()}">'


def img(path, width="100%", style=""):
    return f'<img style="width:{width};{style}" src="data:image/png;base64,{base64.b64encode(Path(path).read_bytes()).decode()}">'


def table(head, rows, cls="t"):
    return (f'<table class="{cls}"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


def flow(boxes, cls=""):
    """A row of boxes with arrows between them (HTML)."""
    out = []
    for i, (head, sub) in enumerate(boxes):
        if i:
            out.append('<div class="arr">→</div>')
        out.append(f'<div class="box {cls}"><b>{head}</b><span>{sub}</span></div>')
    return f'<div class="flow">{"".join(out)}</div>'


# ------------------------------------------------------------------ the real grid of the buck board
_G = {}


def buck_grid():
    if not _G:
        from kitherm import project as P
        from kitherm.voxel import gridview
        proj = P.load(ROOT / "examples" / "buck_dcdc" / "buck_dcdc.thermal.json")
        _G.update(gridview.build(proj))
    return _G


def grid_fig():
    G = buck_grid()
    xf, yf, zf, c = (np.asarray(G[k]) for k in ("xf", "yf", "zf", "cls"))
    lv = {l["name"]: l for l in G["levels"]}
    q2 = next(p for p in G["parts"] if p["ref"] == "Q2")
    cmap = ListedColormap(GV_COL)
    fig = plt.figure(figsize=(13, 5.6))
    gs = fig.add_gridspec(1, 2, width_ratios=[1, 1.25], wspace=0.18)
    # top view: F.Cu around Q2, Q1 and U1
    ax = fig.add_subplot(gs[0])
    k = lv["F.Cu"]["k0"]
    x0, x1, y0, y1 = -1.0, 16.0, -18.0, -1.0
    i0, i1 = np.searchsorted(xf, x0), np.searchsorted(xf, x1)
    j0, j1 = np.searchsorted(yf, y0), np.searchsorted(yf, y1)
    ax.pcolormesh(xf[i0:i1 + 1], yf[j0:j1 + 1], c[k, j0:j1, i0:i1], cmap=cmap, vmin=-0.5, vmax=5.5, edgecolors="#ffffff", linewidth=0.15)
    for p in G["parts"]:
        a, b = p["i"], p["j"]
        if xf[a[0]] < x1 and xf[a[1]] > x0 and yf[b[0]] < y1 and yf[b[1]] > y0:
            ax.add_patch(Rectangle((xf[a[0]], yf[b[0]]), xf[a[1]] - xf[a[0]], yf[b[1]] - yf[b[0]], fill=False, ec=INK, lw=1.4, ls="--"))
            ax.text(xf[a[0]] + 0.15, yf[b[1]] - 0.25, p["ref"], va="top", fontsize=12, weight="bold")
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal")
    ax.set_title("Top copper (F.Cu) from above, 0.2 mm cells", fontsize=12); ax.set_xlabel("mm")
    # section through Q2
    ax = fig.add_subplot(gs[1])
    j = (q2["j"][0] + q2["j"][1]) // 2
    xs0, xs1 = xf[q2["i"][0]] - 3.0, xf[q2["i"][1]] + 3.0
    i0, i1 = np.searchsorted(xf, xs0), np.searchsorted(xf, xs1)
    kt = q2["k"][1] + 1
    ax.pcolormesh(xf[i0:i1 + 1], zf[:kt + 1], c[:kt, j, i0:i1], cmap=cmap, vmin=-0.5, vmax=5.5, edgecolors="#ffffff", linewidth=0.3)
    ax.set_xlim(xs0, xs1); ax.set_ylim(0, zf[kt])
    for name in ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu"):
        L = lv[name]
        ax.text(xs1 + 0.1, (L["z0"] + L["z1"]) / 2, name, va="center", fontsize=9, color=GREY)
    ax.text(xf[q2["i"][0]] + 0.2, zf[q2["k"][1]] - 0.15, "Q2", va="top", fontsize=12, weight="bold", color="#ffffff")
    ax.set_title("Section through Q2 (height stretched about 3×)", fontsize=12); ax.set_xlabel("mm"); ax.set_ylabel("mm")
    from matplotlib.patches import Patch
    fig.legend([Patch(fc=GV_COL[i], ec="#999") for i in range(1, 6)], GV_NAMES[1:], loc="lower center", ncol=5, frameon=False,
               bbox_to_anchor=(0.5, -0.04), fontsize=11)
    return fig_png(fig, save="grid_buck.png")


# ------------------------------------------------------------------ copper in a cell
def copper_fig():
    from kitherm.voxel import raster as R
    h, s = 0.2, 4
    n = 5
    xf = np.arange(n + 1) * h; yf = xf.copy()
    w = 0.22                                   # a 0.22 mm track at 30°
    a = np.deg2rad(30)
    d = np.array([np.cos(a), np.sin(a)]); nrm = np.array([-d[1], d[0]])
    p0 = np.array([-0.2, 0.15]); L = 1.6
    poly = np.array([p0 + nrm * w / 2, p0 + nrm * w / 2 + d * L, p0 - nrm * w / 2 + d * L, p0 - nrm * w / 2])
    Lx, _ = R.coverage([[poly]], xf, yf, s)
    f = np.clip(Lx / h, 0, 1).reshape(n, s, n).mean(axis=1)
    fig, axs = plt.subplots(1, 2, figsize=(10.5, 5.0))
    for ax, sub in zip(axs, (False, True)):
        ax.pcolormesh(xf, yf, f if not sub else np.zeros_like(f), cmap="Oranges", vmin=0, vmax=1.4, edgecolors="#98a2b3", linewidth=0.8)
        ax.fill(*np.vstack([poly, poly[:1]]).T, color="#c8834a", alpha=0.55 if not sub else 0.35, lw=0)
        if not sub:
            for j in range(n):
                for i in range(n):
                    if f[j, i] > 0.005:
                        ax.text((i + 0.5) * h, (j + 0.5) * h, f"{f[j, i]:.2f}", ha="center", va="center", fontsize=10)
            ax.set_title("Each cell keeps its copper share f\n(through the layer: f·k_cu in parallel)", fontsize=11)
        else:
            ys = (np.arange(n * s) + 0.5) / s * h
            r, aa, bb = R.row_intervals([[poly]], ys)
            for row, xa, xb in zip(r, aa, bb):
                y = ys[row]
                ax.plot([0, n * h], [y, y], color="#d0d5dd", lw=0.6, zorder=1)
                ax.plot([max(xa, 0), min(xb, n * h)], [y, y], color=ORANGE, lw=2.2, zorder=2)
            ax.set_title("Along the layer: each sub-row of copper in series,\nthe sub-rows in parallel (4 a cell)", fontsize=11)
        ax.set_xlim(0, n * h); ax.set_ylim(0, n * h); ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout()
    return fig_png(fig, save="copper_cells.png")


# ------------------------------------------------------------------ a via on the grid
def via_fig():
    from kitherm import kicad
    from kitherm.voxel import raster as R
    d, h, off = 0.3, 0.4, 0.13
    n = 3
    xf = (np.arange(n + 1) * h - 0.6) * 1e-3; yf = xf.copy()
    poly = [[R._poly_m(kicad.circle_points(off, -off, d / 2, 64), 0, 0)]]
    Lx, _ = R.coverage(poly, xf, yf, 16)
    phi = np.clip(Lx / np.diff(xf)[None, :], 0, 1).reshape(n, 16, n).mean(axis=1)
    fig, ax = plt.subplots(figsize=(4.2, 4.2))
    ax.imshow(phi, origin="lower", extent=(-0.6, 0.6, -0.6, 0.6), cmap="Oranges", vmin=0, vmax=1)
    for v in np.arange(n + 1) * h - 0.6:
        ax.axvline(v, color="#98a2b3", lw=0.6); ax.axhline(v, color="#98a2b3", lw=0.6)
    t = np.linspace(0, 2 * np.pi, 100)
    ax.plot(off + d / 2 * np.cos(t), off + d / 2 * np.sin(t), color=INK, lw=1.4)
    for j in range(n):
        for i in range(n):
            if phi[j, i] > 0.005:
                ax.text(-0.6 + (i + 0.5) * h, -0.6 + (j + 0.5) * h, f"φ {phi[j, i]:.2f}", ha="center", va="center", fontsize=10)
    ax.set_xlim(-0.6, 0.6); ax.set_ylim(-0.6, 0.6); ax.set_xticks([]); ax.set_yticks([])
    ax.set_title("0.3 mm via on 0.4 mm cells", fontsize=12)
    return fig_png(fig, save="via_cells.png")


# ------------------------------------------------------------------ boundaries as series resistances
def bc_fig():
    fig, ax = plt.subplots(figsize=(12, 3.6))
    ax.axis("off"); ax.set_xlim(0, 12); ax.set_ylim(0.1, 4.4)

    def res(x, y, label, col="#fde7da"):
        ax.add_patch(FancyBboxPatch((x - 0.8, y - 0.26), 1.6, 0.52, boxstyle="round,pad=0.02,rounding_size=0.08", fc=col, ec=ORANGE, lw=1.2))
        ax.text(x, y, label, ha="center", va="center", fontsize=10.5)

    def node(x, y, label, col=INK):
        ax.plot(x, y, "o", color=col, ms=9)
        ax.text(x, y - 0.42, label, ha="center", va="top", fontsize=10.5, color=col)

    rows = [(3.5, "Convection and radiation", [("half cell", "#eef2f6"), ("mask t/k", None), ("1/(h + h_rad)", None)], "air, T_amb"),
            (2.0, "Cold plate through a TIM", [("half cell", "#eef2f6"), ("mask t/k", None), ("Σ t/k + 1/h_c", None)], "plate, T_fixed"),
            (0.6, "Heat flux", [], "q·A into the face")]
    for y, name, parts, end in rows:
        ax.text(0.0, y + 0.5, name, fontsize=12, weight="bold", va="bottom")
        node(0.6, y, "cell centre" if y > 3 else "")
        x = 0.6
        for lab, col in parts:
            ax.plot([x, x + 0.8], [y, y], color=INK, lw=1.3)
            res(x + 1.42, y, lab, col or "#fde7da")
            x += 2.04
        if parts:
            ax.plot([x, x + 0.6], [y, y], color=INK, lw=1.3)
            node(x + 0.6, y, end, ORANGE if "plate" in end else BLUE)
        else:
            ax.annotate("", xy=(0.75, y), xytext=(2.4, y), arrowprops=dict(arrowstyle="->", color=ORANGE, lw=2))
            ax.text(2.55, y, end, va="center", fontsize=10.5)
    ax.text(8.2, 3.9, "No mask or TIM cells: both are\nresistances in series with the\nboundary, in both methods\n(elmer.bc_parts, shared code).",
            fontsize=11.5, va="top", color=INK)
    ax.text(8.2, 1.95, "Natural h from each surface\ngroup's mean temperature;\nradiation by emissivity\n(mask, or the copper's finish).",
            fontsize=11.5, va="top", color=INK)
    return fig_png(fig, save="boundaries.png")


# ------------------------------------------------------------------ multigrid V-cycle
def vcycle_fig():
    fig, ax = plt.subplots(figsize=(5.6, 3.3))
    ax.axis("off")
    lv = [0, 1, 2, 3, 2, 1, 0]
    xs = np.arange(len(lv))
    ax.plot(xs, [-v for v in lv], color=GREY, lw=1.5, zorder=1)
    for x, v in zip(xs, lv):
        last = v == 3
        ax.plot(x, -v, "s" if last else "o", ms=13, color=ORANGE if last else BLUE, zorder=2)
    for v, lab in enumerate(["the grid", "2 × 2 merged", "4 × 4", "coarsest: solved exactly"]):
        ax.text(-0.5, -v, lab, ha="right", va="center", fontsize=10.5)
    ax.text(1.4, 0.55, "smooth (z-line Gauss-Seidel)", fontsize=10, color=BLUE)
    ax.set_xlim(-3.2, 6.4); ax.set_ylim(-3.5, 1.0)
    ax.set_title("One multigrid V-cycle (the CG's preconditioner)", fontsize=11.5)
    return fig_png(fig, save="vcycle.png")


# ------------------------------------------------------------------ speed
def speed_fig():
    cases = ["Conduction only", "2 m/s, laminar", "2 m/s, LVEL", "0.3 m/s + buoyancy", "Still air"]
    vox = [16, 66, 31, 80, 75]
    mesh = [198, 520, 535, 537, 746]
    fig, ax = plt.subplots(figsize=(11, 3.7))
    y = np.arange(len(cases))[::-1]
    ax.barh(y + 0.2, mesh, 0.38, color="#98a2b3", label="mesh method: geometry, Gmsh mesh, SPARTA")
    ax.barh(y - 0.2, vox, 0.38, color=ORANGE, label="voxel method: everything, on the GPU")
    for yy, m, v in zip(y, mesh, vox):
        ax.text(m + 8, yy + 0.2, f"{m} s", va="center", fontsize=10.5, color=GREY)
        ax.text(v + 8, yy - 0.2, f"{v} s   {m / v:.0f}× faster", va="center", fontsize=10.5, color=ORANGE, weight="bold")
    ax.set_yticks(y); ax.set_yticklabels(cases); ax.set_xlabel("seconds from project file to part temperatures")
    ax.legend(frameon=False, loc="upper right", fontsize=10.5, bbox_to_anchor=(1.0, 1.12))
    ax.set_xlim(0, 820)
    fig.tight_layout()
    return fig_png(fig, save="speed.png")


# ------------------------------------------------------------------ both sides move towards each other
def gap_fig():
    fig, axs = plt.subplots(1, 2, figsize=(11, 3.3))
    data = [("Part on a pad, no copper (K)", [("mesh, its own sizes", 203.3), ("mesh, 0.03 mm at the part", 210.4)],
             [("voxel 0.2 mm", 218.37), ("voxel 0.025 mm", 213.21)]),
            ("Buck Q2, cold plate + 0.5 mm gap pad (°C)", [("uniform mesh", 45.50), ("adaptive mesh", 46.11)],
             [("voxel 0.2 mm", 46.73), ("voxel 0.1 mm", 46.84)])]
    for ax, (title, m, v) in zip(axs, data):
        for k, (pts, col) in enumerate(((m, BLUE), (v, ORANGE))):
            ys = [p[1] for p in pts]
            ax.plot([k, k], ys, color=col, lw=2.5)
            ax.annotate("", xy=(k, ys[1]), xytext=(k, ys[0]), arrowprops=dict(arrowstyle="->", color=col, lw=2.5))
            close = abs(ys[1] - ys[0]) < 0.12 * (max(p[1] for p in m + v) - min(p[1] for p in m + v))
            for n_, ((lab, val), mk) in enumerate(zip(pts, ("o", "s"))):
                ax.plot(k, val, mk, color=col, ms=9)
                va = ("top" if val < ys[1 - n_] else "bottom") if close else "center"
                ax.text(k + 0.08, val, f"{lab}: {val:g}", va=va, fontsize=10.5, color=col)
        ax.set_xlim(-0.3, 2.2); ax.set_xticks([]); ax.spines["bottom"].set_visible(False)
        ax.set_title(title, fontsize=11.5)
    fig.tight_layout()
    return fig_png(fig, save="gap.png")


# ================================================================== the deck
# 1 title
slides.append(f"""<section class="slide title"><div class="kicker">KiTherm · the voxel method</div>
<h1 class="big">Solving a board on a grid of cells, on the GPU</h1>
<p class="lead">A second way to solve a KiTherm project, alongside the Gmsh mesh: the board, its parts and the air become one
grid of boxes, solved on the Mac's GPU. No mesh to build, seconds per design change, and the same Results step.</p>
<div class="kpis"><div><span>faster, file to temperatures</span><b>7–17×</b><i>buck board, same Mac</i></div>
<div><span>to make the grid</span><b>≈1 s</b><i>no geometry, no mesher</i></div>
<div><span>part rises against the mesh</span><b>1–3 %</b><i>convection; cold plate up to 6.6 %</i></div>
<div><span>cell size, automatic</span><b>±1.7 %</b><i>of the finest grids, 12 boards</i></div></div>
<p class="meta">KiTherm · December 2026 · Apple M4 (Metal) · experimental: Settings › Experimental › Voxel method (GPU)</p></section>""")

# 2 two methods
slide("Two ways to solve the same project", f"""
<h3>Mesh method (the default)</h3>
{flow([("KiCad board", "the project file"), ("Copper and parts as solids", "OpenCASCADE fragment, 2 min"), ("Gmsh tetrahedra", "2.7 M elements, 3 min"),
       ("SPARTA / Elmer", "finite elements, CPU"), ("Results", "")], "grey")}
<h3 style="margin-top:22px">Voxel method</h3>
{flow([("KiCad board", "the same project file"), ("Fill a grid", "each cell's material and k, about 1 s"), ("GPU solve", "finite volumes, multigrid, Metal"),
       ("Results", "the same Results step and studies")], "orange")}
<ul style="margin-top:22px">
<li>The project chooses: <b>Board › Method</b>. Switching keeps every setting; only the run is new. Existing projects stay on the mesh.</li>
<li>Both read the same board, materials, vias, parts and boundaries, through shared KiTherm code, so the two cannot drift apart.</li>
<li>The voxel method's price: curved and slanted edges become steps, and fine features need fine cells (the cell size is chosen for that).</li></ul>""",
      "Introduction")

# 3 why
slide("Why: the mesh is where a KiTherm run spends its time", f"""
{img(CS / 'voxel_gpu' / 'fig_stages.png', '78%')}
<p class="cap">Buck DC-DC board, 2.69 M tetrahedra, 4-core container: the solid fragment and the mesh take 300 of 471 s. (The voxel bar is the study's first NumPy version; on the GPU it is 16 s.)</p>
<div><ul>
<li>The OpenCASCADE fragment and the Delaunay mesher run on <b>one core</b>; no GPU mesher handles the merged solids.</li>
<li>Every design change (a part moved, a pour changed) means a new mesh.</li>
<li>Air flow adds an air mesh and a board ↔ air loop: 17.6 min forced air, 34 min still air.</li>
<li>A rectilinear grid needs no geometry kernel: the board file is rasterised straight onto it. A GPU solves the regular 7-point system fast.</li></ul></div>""",
      "Introduction", "case_studies/voxel_gpu (feasibility study)", zoom=0.88)

# 4 grid
slide("How it works 1: the grid follows the board", f"""{grid_fig()}
<p class="small">Grid lines in the plane follow the board's edges and each heat source's body; between them the cells are the chosen size.
In z the planes follow the stack-up: each copper layer is one cell thick (35-70 µm exactly), dielectric cells at most 0.2 mm, part cells 0.1 mm.
The parts sit on solder or die attach on their pads; the air (when simulated) is more cells around the board.</p>""",
      "How it works", "Real grid of examples/buck_dcdc (kitherm.voxel.gridview), the cell colours of the app's Voxel grid step", zoom=0.92)

# 5 copper
slide("How it works 2: copper fills its share of each cell", f"""<div class="cols" style="grid-template-columns:1.35fr 1fr"><div>{copper_fig()}</div>
<div><ul>
<li>KiTherm's own board reader gives the copper of each layer as polygons (zones, tracks, pads).</li>
<li>A cell holding a share <i>f</i> of copper conducts through the layer as <i>f</i>·k<sub>cu</sub> + (1−<i>f</i>)·k<sub>fill</sub>.</li>
<li>Along the layer each cell is cut into 4 sub-rows: along a sub-row copper and gaps in series, the sub-rows in parallel.</li>
<li>On the outer layers the face between two cells is worked out sub-row by sub-row from centre to centre: a sub-row conducts only where copper runs the whole way, so a thin track at an angle needs about 2.5 cells across it.</li></ul></div></div>""",
      "How it works", "kitherm/voxel/raster.py (coverage, mix, face_G_inplane)")

# 6 vias
slide("How it works 3: vias keep the mesh method's conductivity", f"""<div class="cols" style="grid-template-columns:1.7fr 1fr"><div><ul>
<li><b>Same k per via type</b>, same rules: <code>materials.via_k</code> first; a plated hole in a footprint: area formula with the lead's solder; then the <b>2D via cell</b> (r-z solve) where <code>via_model</code> asks for it (auto: blind, micro, buried, types with options); else the <b>area formula</b>. The Voxel grid step lists each type's k and model.</li>
<li><b>Different geometry</b>: the mesh meshes each via as a prism; the grid spreads the drill disk over the cells it covers by share φ.
In the dielectric k<sub>z</sub> = φ·k<sub>via</sub> + (1−φ)·k<sub>d</sub>, in-plane Maxwell-Garnett. The shares add up to the drill area on any grid, so a via smaller than a cell keeps its whole conductance.</li>
<li>Checked on 16 via cells against detailed barrels: within ±0.75 % in 12 of 16 at 0.05 mm; inner planes are the weak case (−3.8 %).</li></ul></div>
<div>{via_fig()}<p class="cap">Each cell's share of the drill.</p></div></div>""",
      "How it works", "kitherm/voxel/raster.py (via_conductivities), kitherm/via_cell.py; checks in case_studies/voxel_gpu")

# 7 parts
slide("How it works 4: parts as boxes or from their STEP models", f"""<div class="cols"><div><ul>
<li><b>Box parts</b> (the default): the body, its die and the solder on its pads, as in the mesh method.</li>
<li><b>STEP models</b> (Part models step): each solid tessellated once, cut at every cell's mid-height, each cell sampled on 4 × 4 sub-cells. Same roles, materials, die and die attach as the mesh.</li>
<li>Where solids overlap, the later one wins, as the mesh method's fragments do; attach and die last. A cell shared by two materials conducts like a mixed copper cell.</li>
<li>The die's heat goes to the cells it fills, by share. With no copper under a part, its attach fills down to the laminate.</li>
<li><b>Local refinement</b> (off by default): finer lines under each part, along its pad edges, growing outwards; part cells may grow taller.</li></ul></div>
<div>{img(CS / 'voxel_air' / 'app_grid3d.png', '88%')}<p class="cap">The Voxel grid step's 3D view: the buck board's heat sources and the parts in the air's way.</p></div></div>""",
      "How it works", "kitherm/voxel/partgrid.py; case_studies/voxel_parts")

# 8 boundaries
slide("How it works 5: boundaries are the mesh method's own", f"""{bc_fig()}
{table(["Project setting", "On the grid"], [
    ["Convection, natural or fixed h, radiation", "per surface group (top copper, bare laminate, edges, part tops …), on the cell faces"],
    ["Solder mask read from the board", "faces in its openings split off; mask t/k in series; exposed copper radiates as its finish"],
    ["Cold plate, heatsink, interface layers", "R″ = Σ t/k + 1/h<sub>c</sub>, solved as h = 1/R″ to the temperature; masked faces through the mask or not at all"],
    ["Heat flux, region crop", "q·A into each face; only the rectangle, cut sides as edges"]], "t small")}""",
      "How it works", "kitherm/voxel/surfaces.py calls elmer.bc_parts; case_studies/voxel_bc", zoom=0.85)

# 9 solve
slide("How it works 6: the solve on the GPU", f"""
{flow([("Assemble", "7-point finite volumes, float64, host"), ("Multigrid + CG", "float32 on the GPU: 2×2 merging, z-line smoother"),
       ("Defect correction", "float64 residual on the host, back to the GPU"), ("Outer loop", "natural h and radiation updated until settled")], "orange")}
<div class="cols" style="margin-top:20px;grid-template-columns:1fr 1.1fr"><div>{vcycle_fig()}</div><div><ul>
<li>One unknown a cell; each face a conductance (the two half cells in series). Fixed faces and boundaries go in as conductances to their temperature.</li>
<li>Kernels in Metal Shading Language, driven from plain Python through ctypes: <b>nothing to install</b> on an Apple Silicon Mac.</li>
<li>The same kernel source compiles as C++ for a CPU shim, so every kernel is tested in the cloud without a GPU.</li>
<li>GPU and CPU agree to three decimals; heat in and heat out balance (3.500 W against 3.500 W on the buck).</li></ul></div></div>""",
      "How it works", "kitherm/voxel/native.py, msl.py, metal.py, mg.py")

# 10 air
slide("How it works 7: air in the same grid", f"""<div class="cols" style="grid-template-columns:1.1fr 1fr"><div>
{img(CS / 'voxel_gpu' / 'fig_steady_flow.png')}<p class="cap">2 m/s from the left: the air is slow behind the 10.5 mm C1.</p>
{img(CS / 'voxel_gpu' / 'fig_steady_still.png', '80%')}<p class="cap">Still air: the board draws air in at its edges and sends it up in a plume.</p></div>
<div><ul>
<li>Still air and fans (Airflow card): board, parts and a box of air are one grid. No air mesh and no board ↔ air loop.</li>
<li>Steady flow by SIMPLEC with a local pseudo-time step; buoyancy (Boussinesq); laminar, LVEL or LVEL in the wake only.</li>
<li>Every 20 iterations the board and air temperatures are solved together on that flow; the run stops when the parts settle, or reports mean ± range when the wake keeps swaying.</li>
<li>The air box, obstacles, inlet, emissivity and mask follow the mesh method's rules. 23 to 68 s a case on the M4.</li></ul></div></div>""",
      "How it works", "kitherm/voxel/air.py, flowsolve.py, energy.py; case_studies/voxel_air")

# 11 cell size
slide("How it works 8: the cell size picks itself", f"""<div class="cols" style="grid-template-columns:1fr 1.1fr"><div><ol class="big">
<li><b>Thin copper next to each heat source</b> (a track, thermal spokes, a neck), found on a 20 µm raster: about 2.5 cells across it.</li>
<li><b>Each source</b>: 16 cells across its smaller side.</li>
<li>The smaller, rounded to a common size within 0.05-0.5 mm, then grown until the grid fits 60 % of the GPU's memory (19 M cells on a 16 GB M4).</li></ol>
<p class="small">A number in the Voxel grid step overrides it. <b>Check this cell size</b> solves the case again at × 1.5 and × 0.75 and shows how far the finer grid moves each part.</p></div>
<div>{table(["Board", "Auto", "Error", "Fixed 0.2 mm"], [
    ["0.25 mm track, 45°", "0.1 mm", "+1.4 %", "+4.8 %"], ["0.4 mm spokes, 45°", "0.15 mm", "+1.2 %", "+2.4 %"],
    ["Buck DC-DC", "0.2 mm", "−0.4 %", "same"], ["HTSSOP (AN-1520)", "0.4 mm", "−0.4 %", "+0.7 %, 4× cells"],
    ["DPAK, minimum pad", "0.4 mm", "+1.1 %", "+1.7 %, 4× cells"], ["TO-247 upright", "0.3 mm", "+0.3 %", "+0.1 %, 2.2× cells"]], "t small nw")}
<p class="cap">Worst part's rise against the mean of the three finest grids; 12 boards, all within 1.7 %.</p></div></div>""",
      "How it works", "kitherm/voxel/autosize.py; case_studies/voxel_autosize")

# 12 in the app
slide("In the app", f"""<div class="cols" style="grid-template-columns:1fr 1.35fr"><div><ul>
<li><b>Board › Method</b>: mesh or voxel, with the GPU named ("Runs on Apple M4").</li>
<li>Step 7 becomes <b>Voxel grid</b>: the cell sizes (automatic or set), the cell count against the GPU's budget, each via type's k, and the grid itself plane by plane beside a 3D view.</li>
<li>Mesh-only settings are hidden; what voxel cannot do yet is greyed with a note.</li>
<li><b>Every study</b> runs on a voxel case: coupling matrix and what-if, thermal network, heat paths, sweep, compare, components, profile, report, Blender export, and the grid check.</li>
<li>Command line: <code>kitherm run … --method voxel</code>, <code>kitherm grid … --check</code>.</li></ul></div>
<div>{img(CS / 'voxel_autosize' / 'img' / 'app_grid_check.png')}<p class="cap">Voxel grid step: the automatic size and why, the GPU budget and a check of the size.</p></div></div>""",
      "In the app", zoom=0.95)

# 13 speed
slide("Results 1: 7 to 17 times faster on the same Mac", f"""{speed_fig()}
<ul><li>Conduction: 0.2 mm cells, 1.25 M cells; a design change costs about a second of setup, not a new mesh. Air: 0.8 mm air cells.</li>
<li>Studies on the buck board (M4): solve 34 s, coupling matrix 30 s, thermal network 30 s, heat paths 0.4 s. Four STEP parts: 42 s (the mesh method: 45 min in the cloud).</li></ul>""",
      "Results", "Buck DC-DC example, 3.5 W, Apple M4 (10-core GPU, 16 GB); mesh times include the 122 s board mesh. case_studies/voxel_gpu, voxel_studies, voxel_parts", zoom=0.92)

# 14 checks against known answers
slide("Results 2: checked against known answers", table(["Check", "Result"], [
    ["Analytic flux-channel series, 12 cases on FR-4", "within 0.1 % (extrapolated to fine cells)"],
    ["The same with a buried 70 µm plane", "within 0.45 % at the finest grid (one case +1.3 %, still converging)"],
    ["16 via cells against detailed barrels", "±0.75 % in 12 of 16 at 0.05 mm; inner planes −3.8 %"],
    ["Air between two plates (channel flow)", "0.25 % from the textbook profile"],
    ["Independent finite-volume code (SciPy, no KiTherm code), part on a pad", "218.35 against 218.37 K"],
    ["Superposed unit fields rebuild the case (coupling matrix)", "within 2e-7 K"],
    ["Heat in against heat out, every buck run", "3.500 W against 3.500 W"],
    ["Flow and energy kernels against the PyTorch reference", "float32 round-off; LVEL 4e-7"]]),
      "Results", "case_studies/voxel_gpu, voxel_parts, voxel_studies, voxel_air")

# 15 against the mesh method
slide("Results 3: against the mesh method, part by part", table(["What", "Voxel against mesh", "Where"], [
    ["Heat into the main boundary, 15 set-ups", "within 0.3 % (heatsink 1.2 %)", "voxel_bc"],
    ["Part rises, convection (natural, fixed h, standing up, flux, region)", "+1.0 to +2.8 %", "voxel_bc"],
    ["Part rises, cold plate with mask or TIM", "+3 to +6.6 % (0.5 to 1.2 K)", "voxel_bc"],
    ["Power packages (TO-247, DPAK, TO-220), K/W", "+1.2 to +3.2 %", "voxel_parts"],
    ["Buck with four STEP parts", "+1.8 to +2.8 %", "voxel_parts"],
    ["Coupling between parts", "within 0.3 K/W", "voxel_studies"],
    ["Thermal network R<sub>ja</sub>", "+2.3 to +3.2 %, U1 +5 %", "voxel_studies"],
    ["Air: Q2 and U1 / Q1 and L4", "−0.8 to +1.4 K / 1.0 to 2.9 K cooler", "voxel_air"]]) +
      '<p class="note">The voxel grid reads a few % hotter in conduction. Neither method has been checked against a measured board yet, so the gap alone does not say which is right (next slide).</p>',
      "Results", "Buck DC-DC example and the package studies; voxel on an Apple M4 at 0.2 mm cells, mesh 1.7-2.7 M elements")

# 16 gap
slide("Results 4: refined, the two methods close in from both sides", f"""{gap_fig()}
<ul><li>Cell-centred finite volumes read high on a coarse grid and fall; linear tetrahedra read low and rise. So the few % between them is discretisation on both sides.</li>
<li>Finest pairs tried: 1.2 to 2.1 % apart and still closing. The mesh method's per-part sizes and its adaptive mesh did not refine at the part edges (a fix to look at).</li>
<li>The pad contact matters most: solder only on the pads squeezes the heat; under the whole part the Q2 gap drops from 1.9 to 0.8 K.</li></ul>""",
      "Results", "case_studies/voxel_parts (part on a pad, 30 × 30 mm), voxel_bc (gap pad), voxel_gpu (Q2 gap)", zoom=0.9)

# 17 limits
slide("What it does not do yet", """<div class="cols"><div><ul>
<li><b>Apple Silicon only</b> (Metal). The kernels are written to port to CUDA; not started.</li>
<li><b>No measured board yet</b>: checked against the mesh method, analytic cases and datasheets. AN-1520 and the natural-convection boards are next.</li>
<li><b>Air</b>: Q1 and L4 read 1 to 3 K cooler than the mesh method (not explained); laminar flow past tall parts sways, reported as mean ± range.</li>
<li><b>Heat paths</b>: 8.6 % more heat through the top dielectric than the mesh method, independent of the cell size (resin next to the vias): open.</li></ul></div>
<div><ul>
<li>Studies other than the general study refuse when the air is simulated (not linear in the powers).</li>
<li>The automatic size is in the plane only; it looks at the part's own copper layer.</li>
<li>Local refinement is off by default: with several parts it makes long thin cells that slow the multigrid.</li>
<li>Copper from KiCad's STEP export is a mesh-method option; the voxel method reads the board file itself.</li>
<li>Still behind <b>Settings › Experimental</b>.</li></ul></div></div>""",
      "Limits", "Tracked in kitherm/voxel/README.md")

# 18 read more
slide("Read more", table(["Deck (Case studies)", "What it covers"], [
    ["A voxel grid on the GPU (feasibility)", "the idea, backends, analytic and via checks, first air solver"],
    ["A voxel grid on the GPU against Gmsh and SPARTA", "speed and agreement on the buck board, the Q2 gap"],
    ["Still air and fans on the GPU grid", "the steady air solver in the app, checks, air grid size"],
    ["Cold plates, interface layers and solder mask", "15 boundary set-ups, mask and TIM, two bugs fixed"],
    ["Real part models and finer cells", "STEP parts, local refinement, packages, why the mesh reads low"],
    ["Coupling, thermal network and heat paths", "every study on a voxel case, buck results, grid check"],
    ["The voxel grid picks its own cell size", "the rule, 12-board sweep, the check, vias"]]) +
      '<p class="note">Reference: kitherm/README.md (the voxel method) and kitherm/voxel/README.md (modules, phases, open caveats). Docs: samerps.github.io/KiTherm</p>',
      "More")

CSS = (CS / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
.cap{font-size:15px;color:#667085;margin:4px 0 12px} h3{font-size:20px;margin:0 0 10px;color:#344054} .foot{right:72px} h1{line-height:1.15}
ol.big li{margin-bottom:10px;font-size:21px}
.flow{display:flex;align-items:stretch;gap:10px}
.flow .box{flex:1;border-radius:10px;padding:12px 14px;border:1.5px solid #d0d5dd;background:#f6f7f9}
.flow .box b{display:block;font-size:18px} .flow .box span{display:block;font-size:15px;color:#475467;margin-top:4px}
.flow .box.orange{background:#fff4ed;border-color:#f3b48c} .flow .arr{align-self:center;font-size:26px;color:#98a2b3}
.t.small td,.t.small th{font-size:16px;padding:6px 10px}
.kpis b{font-size:40px}
.nw td{white-space:nowrap}
"""


def main():
    html = f"<!doctype html><meta charset='utf-8'><title>The voxel method in KiTherm</title><style>{CSS}</style>" + "".join(slides)
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "s.html"; f.write_text(html)
        base = [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", f"--user-data-dir={t}/profile", "--hide-scrollbars"]
        subprocess.run(base + ["--no-pdf-header-footer", f"--print-to-pdf={HERE / 'voxel_method_slides.pdf'}", f"file://{f}"], check=True, capture_output=True, timeout=180)
        if "--png" in sys.argv:
            d = Path(sys.argv[sys.argv.index("--png") + 1]); d.mkdir(parents=True, exist_ok=True)
            for i, s in enumerate(slides, 1):
                g = Path(t) / f"{i}.html"; g.write_text(f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{s}")
                subprocess.run(base + ["--window-size=1280,720", f"--screenshot={d}/s{i:02d}.png", f"file://{g}"], check=True, capture_output=True, timeout=120)
    print(len(slides), "slides")


if __name__ == "__main__":
    main()
