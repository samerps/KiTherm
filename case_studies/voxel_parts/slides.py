"""Deck: STEP part models and local refinement on the voxel grid (phases 4-5), against the mesh
method. Every number from the result files in results/ (study_results.json per machine, mesh/*.json,
bias.json) and the package studies' own results.

    python case_studies/voxel_parts/slides.py            # -> voxel_parts_slides.pdf (CHROME: a Chrome / Chromium)
    python case_studies/voxel_parts/slides.py --png DIR  # also one PNG per slide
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
MAC = json.loads((HERE / "results/samers-mac-mini/study_results.json").read_text())
BIAS = json.loads((HERE / "results/bias.json").read_text())
MESH = {n: json.loads((HERE / f"results/mesh/{n}.json").read_text()) for n in ("spokes", "qfn", "buck_parts")}
VOX, MSH, REF = "#c2410c", "#2a78d6", "#667085"
CHROME = os.environ.get("CHROME") or next((p for p in ("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome",
                                                        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
                                           if Path(p).exists()), "chromium")
PACKAGES = [("to247_pour_edited_die", "TO-247 upright, pour"), ("to247_plain_die", "TO-247 upright, plain"),
            ("dpak_1in2_die", "DPAK, 1 in² pad"), ("dpak_min_die", "DPAK, minimum pad"),
            ("to220_pour_edited_die", "TO-220 upright, pour"), ("to220_plain_die", "TO-220 upright, plain")]
slides = []
sg = lambda v, d=1: f"{v:+.{d}f}".replace("-", "−")


def slide(title, body, kicker="", foot="", zoom=1.0):
    body = f'<div style="zoom:{zoom}">{body}</div>'
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}'
                  f'<div class="foot">{foot or "Voxel grid on an Apple M4 (Metal); mesh method: Gmsh + KiTherm FE"}</div></section>')


def fig_png(fig, width="100%"):
    b = io.BytesIO(); fig.savefig(b, format="png", dpi=160, bbox_inches="tight"); plt.close(fig)
    return f'<img style="width:{width}" src="data:image/png;base64,{base64.b64encode(b.getvalue()).decode()}">'


def table(head, rows):
    return ('<table class="t"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


def mac(name, grid):
    return MAC.get(f"{name}/{grid}")


plt.rcParams.update({"font.size": 12, "axes.spines.top": False, "axes.spines.right": False, "font.family": "DejaVu Sans"})

# ---------------------------------------------------------------- numbers
pk = []
for n, lab in PACKAGES:
    u, l = mac(n, "uniform"), mac(n, "local_dz")
    ref = (u or l)["mesh_rise_K"]
    pk.append((lab, ref, u, l))
pk_d = [r["diff_pct"] for _, _, u, l in pk for r in (u, l) if r]
bu, bl = mac("buck_parts", "uniform"), mac("buck_parts", "local_dz")
bm = MESH["buck_parts"]["default"]["sources"]
BREF = ("Q2", "Q1", "L4", "U1")
bd = [100 * (bu["sources"][r]["rise_K"] / bm[r]["rise_K"] - 1) for r in BREF]

# ---- 1 title
slide("Real part models and finer cells where they count", f"""<ul class="big">
<li>Parts set up from their <b>STEP models</b> (Part models step) now go onto the voxel grid with the same roles, materials, die and die attach as with the mesh.</li>
<li>Six power-package cases (TO-247, DPAK, TO-220) read <b>{min(pk_d):.1f} to {max(pk_d):.1f} %</b> above the mesh method; the buck board with Q1, Q2, U1 and L4 as STEP parts <b>{min(bd):.1f} to {max(bd):.1f} %</b>, in {bu['seconds']:.0f} s.</li>
<li><b>Local refinement</b>: finer grid lines under the parts and along their pads, growing outwards; part cells may grow taller. Off by default.</li>
<li>The 2-4 % the voxel grid reads above the mesh is mostly <b>discretisation on both sides</b>: refined, the voxel answer falls and the mesh answer rises, to 1.2-2.1 % apart at the finest grids tried.</li></ul>""",
      "KiTherm · voxel method · phases 4-5", "December 2026")

# ---- 2 how a STEP part goes on the grid
slide("How a STEP part goes onto the grid", """<div class="cols"><div><h3>Each solid</h3><ul class="big">
<li>Tessellated once, then cut at every cell's mid-height.</li>
<li>Each cell sampled on 4 × 4 sub-cells; a cell is filled when half of it is.</li>
<li>Where solids overlap, the <b>later one wins</b>, as the mesh method's fragments do; die attach and die last.</li>
<li>A cell shared by two materials conducts like a copper layer's mixed cell: in series along, in parallel across.</li>
<li>The die's heat goes to the cells it fills, by share.</li></ul></div>
<div><h3>Two bugs found on the way</h3><ul class="big">
<li><b>Overlap:</b> the old rule gave a tied cell to the first solid. KiCad's DPAK draws the moulding over the tab, so the moulding took the tab: 83.9 K/W against 48.5. Now 50.0 on the default grid.</li>
<li><b>Attach over nothing:</b> with no copper under a part, its attach stopped at the copper layer's top and floated over empty cells (1025 K against 203 K). It now fills down to the laminate, as the mesh method's attach volume does.</li></ul></div></div>""",
      "Method")

# ---- 3 package checks
rows = []
for lab, ref, u, l in pk:
    rows.append([lab, f"{ref:.2f}",
                 f"{u['rise_K']:.2f} ({sg(u['diff_pct'])} %)" if u else "–",
                 f"{l['rise_K']:.2f} ({sg(l['diff_pct'])} %)" if l else "–",
                 f"{u['seconds']:.0f} s / {l['seconds']:.0f} s" if u and l else (f"{(u or l)['seconds']:.0f} s")])
slide(f"Power packages: {min(pk_d):.1f} to {max(pk_d):.1f} % above the mesh method", table(
    ["Case (1 W)", "Mesh K/W", "Voxel 0.2 mm", "Voxel local", "Time"], rows)
      + """<ul class="big"><li>The plan's gate was 3 % on TO-247 38.4, DPAK 48.5 and TO-220 60.9 K/W.</li>
<li>Local: 0.1 mm cells under the part graded to 0.8 mm, part cells growing to 0.5 mm. Mesh: the package studies' own results (KiCad copper export).</li></ul>""",
      "Phase 4 check", "case_studies/power_packages and to220_vertical; voxel on an Apple M4.", zoom=0.9)

# ---- 4 buck
rows = [[r, f"{bm[r]['rise_K']:.2f}", f"{bu['sources'][r]['rise_K']:.2f} ({sg(d)} %)",
         f"{bl['sources'][r]['rise_K']:.2f}" if bl else "–"] for r, d in zip(BREF, bd)]
slide("Buck board with four STEP parts", table(["Part", "Mesh rise K", "Voxel 0.2 mm", "Voxel local"], rows)
      + f"""<ul class="big"><li>Q1, Q2 (TDSON-8), U1 (QFN) and L4 (IHLP) from their STEP models, with the suggested roles and a default die in each MOSFET.</li>
<li>Voxel: {bu['seconds']:.0f} s on the M4 ({bu['cells'] / 1e6:.1f} M cells). Mesh method: {MESH['buck_parts']['default'].get('elements', 0) / 1e6:.2f} M elements, {MESH['buck_parts']['default'].get('seconds', 0) / 60:.0f} min in the cloud.</li>
<li>Local refinement buys nothing here and costs {bl['seconds'] / bu['seconds']:.0f}× the time: four parts spread over the board make long thin cells between them.</li></ul>""" if bl else "",
      "Phase 4 check", "examples/buck_dcdc, 3.5 W; parts from make_buck_parts.py.", zoom=0.9)


# ---- 5 local refinement: the grid
def grid_fig():
    sys.path.insert(0, str(ROOT))
    from kitherm import project as P
    from kitherm.voxel import raster as RA, solve as VS
    proj = P.load(HERE / "qfn.thermal.json")
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.6))
    for ax, (lab, st) in zip(axs, (("Uniform 0.2 mm", {"cell_mm": 0.2}),
                                  ("Local: 0.025 mm under the part, ×1.25 to 0.8 mm", {"cell_mm": 0.8, "cell_part_mm": 0.025}))):
        r = RA.build(proj, log=lambda *a: None, **VS.build_args(dict(VS.DEFAULTS, **st)))
        g = r.model.grid
        top = list(r.frac)[-1]
        f = r.frac[top]
        X, Y = np.asarray(g.xf) * 1e3, np.asarray(g.yf) * 1e3
        ax.pcolormesh(X, Y, f, cmap="Oranges", vmin=0, vmax=1.3, edgecolors="#00000030", linewidth=0.3)
        ax.set_xlim(-4.5, 4.5); ax.set_ylim(-4.5, 4.5); ax.set_aspect("equal")
        ax.set_title(f"{lab}\n{g.nx} × {g.ny} cells in the plane", fontsize=12)
        ax.set_xlabel("mm")
    return fig_png(fig)


slide("Local refinement: the cells follow the pads", grid_fig()
      + """<p class="big">QFN-32 (0.5 mm pitch) on a 30 mm board, top copper fraction per cell. Pad edges become grid lines; cells grow by 1.25 a cell away from the part and its 1 mm margin.</p>""",
      "Phase 5", "Settings (Voxel grid step): cells under the parts (cell_part_mm), grading, margin, tallest part cells (dz_part_max_mm).", zoom=0.8)


# ---- 6 convergence
def conv_fig():
    cases = [("nocu_fixed", "No copper, fixed h", BIAS["nocu_fixed"]),
             ("full", "Spokes board", BIAS["full"]), ("qfn", "QFN board", None)]
    fig, axs = plt.subplots(1, 3, figsize=(13, 3.7))
    for ax, (key, lab, b) in zip(axs, cases):
        if key == "qfn":
            v = {g: MAC[f"qfn/{g}"]["rise_K"] for g in ("conv_0p1", "conv_0p05", "conv_0p025") if f"qfn/{g}" in MAC}
            m = {k[5:]: d["sources"]["U1"]["rise_K"] for k, d in MESH["qfn"].items() if k.startswith("fine_")}
            adapt = MESH["qfn"]["adapt"]["sources"]["U1"]["rise_K"]; default = MESH["qfn"]["default"]["sources"]["U1"]["rise_K"]
        else:
            v = {g: b[k]["rise_K"] for g in ("conv_0p1", "conv_0p05", "conv_0p025")
                 for k in (f"voxel_{g}_gpu", f"voxel_{g}_cloud_shim") if k in b}
            m = {k[10:].replace("_", "."): d["rise_K"] for k, d in b.items() if k.startswith("mesh_fine_") and "max" not in k}
            adapt = b["mesh_adapt"]["rise_K"]
            default = (b.get("mesh_conv_default") or {}).get("rise_K") or MESH["spokes"]["default"]["sources"]["U1"]["rise_K"]
        hv = sorted((float(g[5:].replace("p", ".")), t) for g, t in v.items())
        hm = sorted((float(h), t) for h, t in m.items())
        ax.plot([h for h, _ in hv], [t for _, t in hv], "o-", color=VOX, label="voxel, cells under the part")
        ax.plot([h for h, _ in hm], [t for _, t in hm], "s-", color=MSH, label="mesh, size next to the part")
        ax.axhline(adapt, color=MSH, ls=":", lw=1.2, label="mesh, adaptive (3 passes)")
        if default:
            ax.axhline(default, color=REF, ls="--", lw=1, label="mesh, default")
        ax.set_xscale("log"); ax.invert_xaxis(); ax.set_xlabel("size next to the part, mm"); ax.set_title(lab, fontsize=12)
        ax.minorticks_off(); ax.set_xticks([0.1, 0.05, 0.025]); ax.set_xticklabels(["0.1", "0.05", "0.025"])
    axs[0].set_ylabel("rise, K"); axs[0].legend(frameon=False, fontsize=9, loc="upper right")
    return fig_png(fig)


slide("Refined, the gap closes from both sides", conv_fig()
      + """<ul class="big"><li>Voxel (cell-centred finite volumes) reads high on a coarse grid and falls; the mesh (linear tetrahedra) reads low and rises. Finest pair: no copper 213.2 / 210.4 K (1.3 %), spokes 44.68 / 44.15 K (1.2 %).</li>
<li>QFN: neither side has settled (voxel still −0.33 K a step; the adaptive mesh, which refines the tracks and vias too, reads above the runs refined only at the part): 2.1 % apart.</li></ul>""",
      "Phase 5 check", "Spokes: 4 × 4 mm part at 0.5 W, thermal relief with 0.4 mm spokes. QFN: 1 W, 3.3 mm pad, 9 vias. 30 × 30 mm 2-layer boards.", zoom=0.8)

# ---- 7 why the mesh method reads low
slide("Why the mesh method's answer stays low", """<ul class="big">
<li>Its <b>per-part sizes</b> ("U1 near 0.35, inside 0.25 mm") come from the part's size, not from the Mesh step's sizes: halving or quartering those left the no-copper case at 203.3 K.</li>
<li>The <b>adaptive mesh</b> did not refine at the part's edge either: six passes gave 203.0 K and estimated 0.45 K to come, while forcing 0.03 mm there gives 210.4 K and still rising.</li>
<li>Linear tetrahedra are too stiff on a coarse mesh and read cool; the voxel grid reads hot. An independent finite-volume code (SciPy, no KiTherm code) gives the voxel's number on the no-copper case: 218.35 K at 0.2 mm (voxel 218.37).</li>
<li>So the gate "within 1 % of the Gmsh path" measures the mesh as much as the voxel. Against the finest mesh runs, the finest voxel grids are 1.2-1.3 % above on the spokes board and 2.1 % on the QFN, with both sides still moving towards each other.</li></ul>""",
      "Finding", "Worth a look in the mesh method: let the adaptive estimate refine next to the parts, or scale the per-part sizes with the Mesh step.")

# ---- 8 open
slide("What stays open", """<div class="cols"><div><ul class="big">
<li>Uniform 0.2 mm stays the default: 1.6 to 3.6 % above the mesh method on these cases. DPAK on 1 in² reads +3.2 % there (over the 3 % gate), +1.8 % with local refinement.</li>
<li>Local refinement pays for one small part on a large board; with several parts it makes long thin cells that slow the multigrid.</li>
<li>QFN board: 2.1 % apart at the finest grids, neither side settled.</li></ul></div>
<div><ul class="big"><li>The mesh method's per-part sizes and adaptive estimate (previous slide).</li>
<li>No measured board yet: both methods are checked against each other, the packages against datasheet ratings.</li>
<li>CUDA: not started (Metal only).</li></ul></div></div>""", "Caveats", "Logged in case_studies/voxel_parts/LOG.md.")

CSS = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
.cap{font-size:15px;color:#667085;margin:4px 0 12px} h3{font-size:22px;margin:0 0 10px} .foot{right:72px} h1{line-height:1.15}
"""


def main():
    html = f"<!doctype html><meta charset='utf-8'><title>Voxel method: STEP parts and local refinement</title><style>{CSS}</style>" + "".join(slides)
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "s.html"; f.write_text(html)
        base = [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", f"--user-data-dir={t}/profile", "--hide-scrollbars"]
        subprocess.run(base + ["--no-pdf-header-footer", f"--print-to-pdf={HERE / 'voxel_parts_slides.pdf'}", f"file://{f}"], check=True, capture_output=True, timeout=120)
        if "--png" in sys.argv:
            d = Path(sys.argv[sys.argv.index("--png") + 1]); d.mkdir(parents=True, exist_ok=True)
            for i, s in enumerate(slides, 1):
                g = Path(t) / f"{i}.html"; g.write_text(f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{s}")
                subprocess.run(base + ["--window-size=1280,720", f"--screenshot={d}/s{i:02d}.png", f"file://{g}"], check=True, capture_output=True, timeout=120)
    print(len(slides), "slides")


if __name__ == "__main__":
    main()
