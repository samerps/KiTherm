"""Slide deck (PDF) of the 2D axisymmetric via study, told as one story:
the question, why the area formula can be off, the 2D cell and its checks,
ordinary through vias (part A), where the 2D cell pays off (part B), via
arrays as blocks (part C), a scorecard and a decision guide. HTML slides at
16:9 printed with Chromium (Playwright), the same style as slides.py.

    python case_studies/via_validation/axisym_plots.py     # the figures first
    python case_studies/via_validation/axisym_slides.py    # -> axisym_slides.pdf
    python case_studies/via_validation/axisym_slides.py --png <dir>   # also one PNG per slide, to check the layout
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
from slides import CSS  # noqa: E402
import axisym_svg as SVG  # noqa: E402
import cells  # noqa: E402
import studies  # noqa: E402
from kitherm.model import via_block_k  # noqa: E402

FIG = HERE / "axisym_figs"
A = json.loads((HERE / "axisym_results.json").read_text())
C3 = json.loads((HERE / "cells_results.json").read_text())
SR = json.loads((HERE / "studies_results.json").read_text()) if (HERE / "studies_results.json").exists() else []
F = json.loads((HERE / "findings.json").read_text()).get("axisym", {}) if (HERE / "findings.json").exists() else {}
FU = F.get("followup", {})
cs = {k: v for k, v in A["cases"].items() if "R_ref" in v}
base = cs["baseline"]
FOOT = "KiTherm · via conductivity from a 2D axisymmetric cell"


def img(name):
    p = FIG / name
    return f"data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}" if p.exists() else ""


def rng(vals):
    vals = [v for v in vals if v is not None]
    return (min(vals), max(vals)) if vals else (float("nan"), float("nan"))


def r(a, b, unit=" %"):
    return f"{a:+.1f} … {b:+.1f}{unit}"


def g3(n, kind, model, key):
    return cs.get(n, {}).get("cells3d", {}).get(f"{kind}_{model}", {}).get(key)


def sr(study, b, case, key):
    return next((x.get(key) for x in SR if x["study"] == study and x["board"] == b and x["case"] == case and x.get("ok")), None)


# ------------------------------------------------------------------ numbers used in the text
ORD = [n for n, _ in cells.SWEEP + cells.STUDY if not n.startswith("sanity")]
MICRO = ["microvia_60um", "microvia_100um", "microvia_60um_filled", "microvia_stacked_filled"]
NONUNI_OFF = ["solder_wick_30", "solder_wick_60", "solder_wick_100", "knee_thin_15um", "backdrill_0.4mm"]
THIN = ["board_0.4_d0.2", "board_0.4_d0.3", "board_0.6_d0.2", "board_0.6_d0.3", "board_0.8_d0.2", "board_0.8"]
ALL = [n for n in dict.fromkeys(ORD + [n for n, _ in cells.VARIANTS]) if n in cs and n in C3 and "R_cell" in C3[n].get("z_ref_L1", {})]
d3_all = rng([100 * (cs[n]["R_ref"] / C3[n]["z_ref_L1"]["R_cell"] - 1) for n in ALL])
kr = rng([100 * (cs[n]["k_ratio"] - 1) for n in ORD if n in cs])
zf_a, zf_c = rng([g3(n, "z", "ours_fine", "err_area_pct") for n in ORD]), rng([g3(n, "z", "ours_fine", "err_cal_pct") for n in ORD])
zp_a, zp_c = rng([g3(n, "z", "ours_prod", "err_area_pct") for n in ORD]), rng([g3(n, "z", "ours_prod", "err_cal_pct") for n in ORD])
xp_a, xp_c = rng([g3(n, "x", "ours_prod", "err_area_pct") for n in ORD]), rng([g3(n, "x", "ours_prod", "err_cal_pct") for n in ORD])
mi_a, mi_c = rng([g3(n, "z", "ours_fine", "err_area_pct") for n in MICRO]), rng([g3(n, "z", "ours_fine", "err_cal_pct") for n in MICRO])
mip_a, mip_c = rng([g3(n, "z", "ours_prod", "err_area_pct") for n in MICRO]), rng([g3(n, "z", "ours_prod", "err_cal_pct") for n in MICRO])
nu_c = rng([g3(n, "z", "ours_fine", "err_cal_pct") for n in NONUNI_OFF])
conv = [(lv, cs.get(k)) for lv, k in ((1, "baseline"), (2, "baseline@L2"), (3, "baseline@L3")) if cs.get(k)]
san = cs.get("sanity_isothermal_planes")
san_an = C3["sanity_isothermal_planes"]["analytic"]["R_isothermal_planes"]
v10 = dict(e0=sr("thinpak", 10, "nominal", "elements"), e1=sr("thinpak", 10, "blocks", "elements"),
           t0=sr("thinpak", 10, "nominal", "seconds"), t1=sr("thinpak", 10, "blocks", "seconds"),
           r0=sr("thinpak", 10, "nominal", "rth"), r2=sr("thinpak", 10, "blocks_2d", "rth"))
blk = rng([100 * (sr(s_, b, "blocks_2d", k) / sr(s_, b, "nominal", k) - 1)
           for s_, bs, k in (("thinpak", (1, 3, 6, 7, 10), "rth"), ("gn005", (1, 5, 8), "r_pcb"))
           for b in bs if sr(s_, b, "blocks_2d", k) and sr(s_, b, "nominal", k)])
blk_cf = rng([100 * (sr(s_, b, "blocks", k) / sr(s_, b, "nominal", k) - 1)
              for s_, bs, k in (("thinpak", (1, 3, 6, 7, 10), "rth"), ("gn005", (1, 5, 8), "r_pcb"))
              for b in bs if sr(s_, b, "blocks", k) and sr(s_, b, "nominal", k)])

# the thermal-resistance ladder of the baseline cell
_c = dict(cells.BASE)
_an = cells.analytic(_c)
_ro, _ri = _c["drill"] / 2, _c["drill"] / 2 - _c["plating"]
_A = _c["pitch"] ** 2 * 1e-6
_Ab = math.pi * (_ro ** 2 - _ri ** 2) * 1e-6
_Lf = sum(z1 - z0 for z0, z1, m in cells.layers(_c) if m == "fr4") * 1e-3
_Rb = _Lf / (cells.K_CU * _Ab)
_Rf = _Lf / (_c["k_fr4"] * (_A - math.pi * _ro ** 2 * 1e-6))
LADDER = dict(R_lid=_an["R_lid"], R_cu=_c["tcu"] * 1e-3 / (_c["k_plane"] * _A), R_barrel=_Rb, R_fr4=_Rf,
              R_par=1 / (1 / _Rb + 1 / _Rf), R_ladder=_an["R_isothermal_planes"],
              R_ref=C3["baseline"]["z_ref_L1"]["R_cell"], R_area=C3["baseline"]["z_ours_fine_L1"]["R_cell"],
              R_cal=cs["baseline"]["cells3d"]["z_ours_fine"]["value"])

# block conductivities of ThinPAK V7 (0.75 mm pitch) for the concept slide
_b7 = A.get("boards", {}).get("thinpak8x8_V7", {}).get("nominal", {}).get("0.3")
if _b7:
    _p = _b7["params"]["pitch"]
    _phi = math.pi * 0.15 ** 2 / _p ** 2
    _kxy, _, _kzv = via_block_k(0.3, 0.025, 398.0, 0.3, _phi)
    KZ = f"ThinPAK V7 (0.75 mm pitch): {studies.block_kz(_b7):.1f} W/mK (parallel mix: {_kzv:.1f})"
    KXY = f"ThinPAK V7: {_kxy:.2f} W/mK (FR4 alone: 0.30)"
else:
    KZ, KXY = "", ""

slides = []


def slide(title, body, kicker=""):
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}'
                  f'<div class="foot">{FOOT}</div></section>')


def part(kicker, title, lead):
    slides.append(f'<section class="slide title"><div class="kicker">{kicker}</div><h1 class="big">{title}</h1>'
                  f'<p class="lead">{lead}</p></section>')


def kpis(items):
    return '<div class="kpis">' + "".join(f"<div><span>{a}</span><b>{b}</b><i>{c}</i></div>" for a, b, c in items) + "</div>"


# ================================================================== 1. opening
slides.append(f"""<section class="slide title"><div class="kicker">KiTherm · via model study</div>
<h1 class="big">Via conductivity from a 2D axisymmetric cell</h1>
<p class="lead">Each via type solved as a detailed r–z cell, its conductivity calibrated and fed back into the 3D board model.
When does that beat today's area formula, and by how much?</p>
<p class="meta">Elmer FEM (Axi Symmetric) in place of FEMM 5.0 · reference: 3D detailed-barrel cells · boards: GN005 and ThinPAK 8x8</p></section>""")

slide("Summary", kpis([
    ("2D cell vs 3D detailed via", f"≤ {max(abs(d3_all[0]), abs(d3_all[1])):.1f} %", f"{len(ALL)} via types, ~1 s each"),
    ("microvias, prism error", f"{abs(mi_a[1]):.0f}–{abs(mi_a[0]):.0f} % → ≤ {math.ceil(max(abs(mi_c[0]), abs(mi_c[1]))):.0f} %", "area formula → 2D cell (fine mesh)"),
    ("block mode, ThinPAK V10", f"{v10['e0'] / 1e3:.0f} k → {v10['e1'] / 1e3:.0f} k", f"elements · {v10['t0'] / v10['t1']:.0f}× faster · {100 * (v10['r2'] / v10['r0'] - 1):+.1f} %"),
    ("ordinary through vias", f"{zp_a[0]:+.1f} … {zp_a[1]:+.1f} %", "area formula, coarse mesh (~3 k tets/cell): keep it"),
]) + f"""<ul class="big" style="margin-top:4px">
<li><b>Ordinary through vias</b> (0.4–1.6 mm, 2–6 layers): the 2D cell asks for up to {kr[1]:.0f} % more conductivity (9 % on 0.4 mm boards), but coarse meshes already err the other way. <b>No change.</b></li>
<li><b>Laser microvias and non-uniform vias</b> (solder wicking, thin plating, back-drilling): the area formula is 8–93 % off; the 2D cell gets within 2 %. <b>Use it.</b></li>
<li><b>Large boards:</b> a via array as one block, with its k<sub>z</sub> from the 2D cell, stays within {r(*blk)} of per-via prisms with far fewer elements. <b>Use it.</b></li></ul>""", "Executive summary")

slide("How vias are modelled today", f"""<img class="chart" style="max-height:330px" src="{img('prism_3d.png')}">
<div class="cols" style="gap:28px"><div><p class="small">Every via and plated hole is a <b>solid 8-sided prism</b> with the drill's cross-section area
(<code>model.py</code>), fused with each copper layer it crosses. Flat faces mesh cleanly where it crosses thin copper. Conductivity:</p>
<p class="formula" style="font-size:20px">k<sub>area</sub> = (k<sub>Cu</sub>·A<sub>barrel</sub> + k<sub>fill</sub>·A<sub>core</sub>) / A<sub>drill</sub></p></div>
<div><p class="small">It carries exactly the barrel's heat <i>along</i> the via. It cannot know how heat gets <i>into</i> the thin wall, a tapered shape, a partial fill or a missing stub.</p>
<p class="small"><b>The question:</b> calibrate the prism's k per via type on a detailed 2D cell instead. Does that make the board model better?</p></div></div>""", "The question")

slide("Why the area formula can be off", SVG.ladder(LADDER) +
      """<p class="small" style="margin-top:4px">A via cell is a small thermal network. The barrel carries ~97 % of the heat, but the planes have to spread the heat to it
and push it into a 25 µm wall: that adds ~5 % that no simple formula has a term for.</p>""", "Mechanism")

slide("Where the heat squeezes in", f"""<img class="chart" style="max-height:440px" src="{img('mech_constriction.png')}">
<p class="small">Baseline cell (0.3 mm drill, 25 µm, 1.6 mm). Left: the real barrel; right: the tool's solid via with the calibrated k. Streamlines: heat flow, width ∝ √|q|.</p>""", "Mechanism")

# ================================================================== 2. method
slide("Method: one 2D cell per via type", SVG.workflow() + """
<div class="cols" style="margin-top:6px"><div><p class="small"><b>Why Elmer, not FEMM:</b> FEMM 5.0 is Windows-only and femm.info is blocked from the cloud container.
Elmer's axisymmetric heat solver is the same solver the 3D runs use.</p></div>
<div><p class="small"><b>What stands for the prism in 2D:</b> an axisymmetric model holds only round shapes, so the prism becomes a cylinder of the same area,
and the p × p cell a disc of the same area (r<sub>c</sub> = p/√π). k<sub>cal</sub> is then applied to the 8-sided prisms in 3D.</p></div></div>""", "Method")

slide("The r–z cell", f"""<div class="cols" style="grid-template-columns:2.1fr 1fr;gap:20px"><div><img class="chart" style="max-height:500px" src="{img('geometry_baseline.png')}"></div>
<div><img class="chart" style="max-height:330px" src="{img('revolved_baseline.png')}">
<p class="small">The cell revolved: one via of an infinite via field. Outer radius adiabatic, 1 W into the pad, cold plate below.</p></div></div>""", "Method")

slide("The 3D reference (cells.py)", f"""<div class="cols"><div>
<ul style="margin-top:0"><li><b>Geometry (Gmsh OCC):</b> a p × p column; barrel = cylinder minus cylinder; core; planes and FR4 cut at the drill and fused; 50 µm solder pad on top. Tapers, partial fills, caps and stubs are built as axial segments.</li>
<li><b>Mesh:</b> graded to plating/2 at the barrel: 581 k tetrahedra for the baseline cell.</li>
<li><b>Solve:</b> Elmer HeatSolver, 1 W in, cold plate, adiabatic sides. R = mean T on top − T bottom.</li></ul></div><div>
<ul style="margin-top:0"><li><b>The tool's model in the same cell:</b> the 8-sided prism, on a fine mesh (18–107 k tets per cell: the modelling error) and at 0.35 mm elements (the coarse mesh: 2–5 k tets per cell).</li>
<li><b>In-plane cell:</b> three vias in a 3p × p strip, ends at T + 1 K and T.</li>
<li><b>Checks:</b> 0.7× elements moved R by +0.08 %; heat out = heat in; perfectly conducting planes within +0.8 % of the closed form.</li></ul></div></div>""", "Method")

conv_rows = "".join(f"<tr><td>L{lv}</td><td>{x['tri_ref'] / 1000:.0f} k</td><td>{x['R_ref']:.3f}</td><td>{x['k_cal']:.2f}</td></tr>" for lv, x in conv)
slide("Mesh", f"""<div class="cols" style="grid-template-columns:2.1fr 1fr;gap:20px"><div><img class="chart" style="max-height:480px" src="{img('mesh_baseline.png')}"></div>
<div><table class="t tc" style="font-size:14px"><tr><th>level</th><th>triangles</th><th>R<sub>ref</sub> K/W</th><th>k<sub>cal</sub></th></tr>{conv_rows}</table>
<table class="t tc" style="font-size:14px;margin-top:10px"><tr><th>check</th><th>result</th></tr>
<tr><td>heat out</td><td>{base['Q_out_ref'] * 6.283185:.4f} W for 1 W</td></tr>
<tr><td>isothermal planes</td><td>{san['R_ref']:.1f} vs {san_an:.1f} K/W</td></tr></table>
<p class="note">Triangles graded to plating/4 at the barrel and copper/4 through each plane; the 3D reference needs 581 k tetrahedra.</p></div></div>""", "Method")

slide("Is the 2D cell right?", f"""<img class="chart" style="max-height:400px" src="{img('axi_vs_3d.png')}">
<p class="small">2D cell vs 3D detailed reference over all {len(ALL)} via types: <b>{d3_all[0]:+.2f} … {d3_all[1]:+.2f} %</b> (square cell → equal-area disc is the main approximation).</p>""", "Method")

# ================================================================== 3. part A
part("Part A", "Ordinary through vias", "Uniform plating, open or filled, 0.4–1.6 mm boards, 2–6 layers: does the 2D-cell k help?")

slide("The 2D cell asks for a little more conductivity", f"""<img class="chart" style="max-height:350px" src="{img('k_ratio.png')}">
<p>k<sub>cal</sub> is <b>{kr[0]:+.1f} … {kr[1]:+.1f} %</b> above k<sub>area</sub> (more on thin boards, where the entry region is a larger share of the length; none for copper-filled vias, whose solid core takes the heat in directly).</p>""", "Part A · ordinary vias")

slide("Back into the 3D prism cells", f"""<div class="cols" style="grid-template-columns:1.5fr 1fr"><div><img class="chart" style="max-height:470px" src="{img('cells3d_before_after.png')}"></div><div>
<table class="t" style="font-size:15px"><tr><th>error vs 3D ref.</th><th>k<sub>area</sub></th><th>k<sub>cal</sub></th></tr>
<tr><td>through, fine mesh</td><td>{r(*zf_a)}</td><td><b>{r(*zf_c)}</b></td></tr>
<tr><td>through, coarse</td><td><b>{r(*zp_a)}</b></td><td>{r(*zp_c)}</td></tr>
<tr><td>in-plane, coarse</td><td>{r(*xp_a)}</td><td>{r(*xp_c)}</td></tr></table>
<p class="small">Fine mesh: k<sub>cal</sub> halves the error and flips its sign. Coarse mesh: k<sub>cal</sub> makes it larger.</p></div></div>""", "Part A · ordinary vias")

slide("Why there is no net gain: the error budget", f"""<img class="chart" style="max-height:380px" src="{img('error_budget.png')}">
<p class="small">Solid: the modelling error (fine mesh). Hatched: what the coarse mesh (0.35 mm elements, ~3 k tets per cell vs ~60 k on the fine mesh) adds; it always makes the prism conduct too well.
For ordinary vias the area formula's small positive modelling error happens to cancel it, so k<sub>cal</sub> loses. For microvias and solder-wicked vias the modelling error is far larger than the mesh error, so k<sub>cal</sub> wins.</p>""", "Part A · ordinary vias")

slide("2, 4 and 6 layers: models", f"""<img class="chart" style="max-height:460px" src="{img('layers_models.png')}">
<p class="small">Inner planes evenly spaced and fused to the barrel (a connected GND / power via); 1.6 mm FR4, 35 µm planes, 0.3 mm drill, 25 µm plating.</p>""", "Part A · ordinary vias")
slide("2, 4 and 6 layers: results", f"""<img class="chart" style="max-height:330px" src="{img('layers_results.png')}">
<p class="small">{F.get('layers_short', '')}</p>""", "Part A · ordinary vias")

slide("Thin boards", f"""<img class="chart" style="max-height:170px" src="{img('thin_geometry.png')}">
<img class="chart" style="max-height:240px" src="{img('thin_results.png')}">
<p class="small" style="margin:0">{FU.get('thin', '')}</p>""", "Part A · ordinary vias")
slide("A finer mesh near the vias", f"""<img class="chart" style="max-height:380px" src="{img('mesh_sweep.png')}">
<p class="small">{FU.get('mesh', '')}</p>""", "Part A · ordinary vias")

slide("Board level: GN005 and ThinPAK 8x8", f"""<img class="chart" style="max-height:420px" src="{img('studies_axisym.png')}">
<p class="small">{F.get('studies', '')}</p>""", "Part A · ordinary vias")

# ================================================================== 4. part B
part("Part B", "Where the 2D cell pays off", "Vias the area formula cannot describe: laser microvias, partial solder fill, thin plating, back-drilled stubs.")

slide("Microvias: a short, tapered via", f"""<img class="chart" style="max-height:400px" src="{img('mech_micro.png')}">
<p class="small">The prism uses the full 0.10 mm KiCad drill as a straight cylinder; the real via narrows to 0.075 mm and takes its heat through a plated floor and rim.
On a 60–100 µm dielectric that entry region is most of the via.</p>""", "Part B · microvias")

slide("Microvias: models", f"""<img class="chart" style="max-height:215px" src="{img('micro_3d.png')}">
<img class="chart" style="max-height:195px" src="{img('micro_geometry.png')}">
<p class="small">0.10 / 0.075 mm (tapered), 15 µm conformal plating with a plated floor, or copper-filled; 60 / 100 µm dielectric, 18 µm copper, 0.4 mm pitch, under a soldered pad; stacked 2-high (copper-filled).</p>""", "Part B · microvias")

slide("Microvias: results", f"""<img class="chart" style="max-height:300px" src="{img('micro_results.png')}">
{kpis([("prism with k_area, fine mesh", f"{r(*mi_a)}", "too conductive"), ("prism with k_cal, fine mesh", f"{r(*mi_c)}", "2D cell"),
       ("k_area, coarse mesh", f"{r(*mip_a)}", ""), ("k_cal, coarse mesh", f"{r(*mip_c)}", "")])}""", "Part B · microvias")

slide("Non-uniform vias: what changes the heat path", f"""<img class="chart" style="max-height:440px" src="{img('mech_nonuni.png')}">
<p class="small">Each of these changes R by 8–1300 %; k<sub>area</sub> (nominal plating, open hole) has no input for any of them. The 2D cell is built from the actual shape.</p>""", "Part B · non-uniform")

slide("Non-uniform vias: models", f"""<img class="chart" style="max-height:215px" src="{img('nonuni_3d.png')}">
<img class="chart" style="max-height:200px" src="{img('nonuni_geometry.png')}">
<p class="small">0.3 mm drill, 25 µm plating, 1.6 mm board. Solder in the top 30 / 60 / 100 %; resin-filled + 20 µm cap (VIPPO); 15 µm over the middle half; back-drilled 0.4 mm.</p>""", "Part B · non-uniform")

slide("Non-uniform vias: results", f"""<img class="chart" style="max-height:440px" src="{img('nonuni_results.png')}">
<p class="small">With k<sub>cal</sub> the prism is within <b>{r(*nu_c)}</b> on the fine mesh for the wicked, thinned and back-drilled vias. VIPPO behaves like an ordinary via: no gain there.</p>""", "Part B · non-uniform")

slide("Meshes and fields of the new via types", f"""<img class="chart" style="max-height:235px" src="{img('variants_mesh.png')}">
<img class="chart" style="max-height:250px" src="{img('variants_field.png')}">""", "Part B · method")

# ================================================================== 5. part C
part("Part C", "Via arrays as one block", "Large boards spend most of their elements on via prisms. One block per array, calibrated on the 2D cell, keeps the accuracy.")

slide("Block mode: the idea", SVG.block_concept(KZ, KXY) + f"""
<p class="small" style="margin-top:8px">{FU.get('blocks_method', '')}</p>""", "Part C · blocks")
slide("Block mode: the mesh", f"""<img class="chart" style="max-height:470px" src="{img('blocks_mesh.png')}">""", "Part C · blocks")

slide("Block mode: accuracy and speed", f"""<img class="chart" style="max-height:330px" src="{img('blocks_tradeoff.png')}">
<p class="small">With k<sub>z</sub> from the 2D cell, blocks stay within <b>{r(*blk)}</b> of per-via prisms (closed-form k<sub>z</sub>: {r(*blk_cf)}).
ThinPAK V10 (435 vias): {v10['e0'] / 1e3:.0f} k → {v10['e1'] / 1e3:.0f} k elements, {v10['t0']:.0f} → {v10['t1']:.0f} s. The gain grows with the number of vias.</p>""", "Part C · blocks")

# ================================================================== 6. synthesis
slide("Scorecard: every via type", f"""<img class="chart" style="max-height:540px" src="{img('scorecard.png')}">""", "Synthesis")

slide("Which via model to use", SVG.flowchart(dict(
    micro=f"area formula {r(*mi_a)} → 2D cell {r(*mi_c)} (fine mesh)",
    nonuni=f"area formula 8–93 % off → 2D cell {r(*nu_c)}",
    blocks=f"within {r(*blk)} of prisms; V10: {v10['e0'] / 1e3:.0f} k → {v10['e1'] / 1e3:.0f} k elements",
    thin="better on fine meshes; worse at 0.35 mm elements",
    default=f"coarse mesh {zp_a[0]:+.1f} … {zp_a[1]:+.1f} %; get plating and fill right")), "Synthesis")

TC = json.loads((HERE / "tool_check.json").read_text()) if (HERE / "tool_check.json").exists() else {}
slide("Now in the tool", f"""<img class="chart" style="max-height:200px" src="{img('ui_via_panel.png')}">
<div class="cols" style="gap:26px"><div><ul style="margin-top:0">
<li><b>Materials &amp; geometry › 2D via cells:</b> via model <i>Auto</i> (default), <i>Area formula</i> or <i>2D cell for every via type</i>; per-type bottom Ø, solder fill, mid-barrel plating, back-drill; "dense via arrays as one block each".</li>
<li><b>Auto:</b> the area formula for ordinary through vias, the 2D cell for blind / buried / micro vias and any type with options. Through-only boards: results unchanged.</li>
<li>Cells cached per via type (<code>thermal_sim/via_cells/</code>), listed in results.json and the report; <code>python -m kitherm vias</code>.</li></ul></div>
<div><table class="t tc" style="font-size:14px"><tr><th>check</th><th>result</th></tr>
<tr><td>tool cells vs study cells ({len(TC)} via types)</td><td>k within {max([abs(v['dk_pct']) for v in TC.values()] or [0]):.2f} %</td></tr>
<tr><td>study boards, auto</td><td>= nominal (through vias only)</td></tr>
<tr><td>study boards, 2d</td><td>= axisym case (ThinPAK V1 18.24)</td></tr>
<tr><td>ThinPAK V10, blocks</td><td>7.03 K/W (study 7.03)</td></tr>
<tr><td>HDI fixture (128 microvias)</td><td>auto picks the 2D cell; taper: k 298 → 226 W/mK</td></tr></table></div></div>""", "Synthesis")

slide("Conclusions and next steps", f"""<ul class="big" style="margin-top:0">{F.get('conclusions_html', '')}
<li><b>Next:</b> a measured test board with microvias and via arrays would close the loop.</li></ul>""", "Summary")

# ================================================================== 7. appendix
part("Appendix", "Tables and details", "Per-case numbers behind the charts.")

TH = ("<tr><th></th><th>2D vs 3D %</th><th>k<sub>cal</sub>/k<sub>area</sub> − 1 %</th>"
      "<th>prism fine (~60 k tets): k<sub>area</sub> → k<sub>cal</sub> %</th><th>prism coarse (~3 k tets) %</th></tr>")


def rowfmt(n, lab):
    v = cs.get(n)
    if not v or n not in C3:
        return ""
    d3 = 100 * (v["R_ref"] / C3[n]["z_ref_L1"]["R_cell"] - 1)
    out = [f"{d3:+.1f}", f"{100 * (v['k_ratio'] - 1):+.1f}"]
    for model in ("ours_fine", "ours_prod"):
        a_, c_ = g3(n, "z", model, "err_area_pct"), g3(n, "z", model, "err_cal_pct")
        out.append(f"{a_:+.1f} → <b>{c_:+.1f}</b>" if a_ is not None else "–")
    return f"<tr><td>{lab}</td>" + "".join(f"<td>{x}</td>" for x in out) + "</tr>"


rows = "".join(rowfmt(n, l) for n, l in (
    ("baseline", "through via, 1.6 mm"), ("inner_planes_2", "4 layers"), ("inner_planes_4", "6 layers"),
    ("board_0.8", "0.8 mm board"), ("board_0.6_d0.3", "0.6 mm, drill 0.3"), ("board_0.4_d0.3", "0.4 mm, drill 0.3"), ("board_0.4_d0.2", "0.4 mm, drill 0.2"),
    ("microvia_60um", "microvia conformal 60 µm"), ("microvia_100um", "microvia conformal 100 µm"),
    ("microvia_60um_filled", "microvia Cu-filled"), ("microvia_stacked_filled", "microvia stacked"),
    ("solder_wick_30", "solder 30 %"), ("solder_wick_60", "solder 60 %"), ("solder_wick_100", "solder 100 %"),
    ("vippo_epoxy", "VIPPO epoxy 0.25"), ("vippo_epoxy_hi", "VIPPO epoxy 3"), ("knee_thin_15um", "15 µm mid-barrel"), ("backdrill_0.4mm", "back-drilled 0.4 mm")))
slide("Per-case results", f"""<table class="t tc" style="font-size:12.5px">{TH}{rows}</table>""", "Appendix")

trs = ""
for study, boards, key, refk in (("thinpak", (1, 3, 6, 7, 10), "rth", "rth_measured"), ("gn005", (1, 5, 8), "r_pcb", "gn005_r_pcb")):
    var = "copper_filled" if study == "thinpak" else "plating_12p5um"
    varc = "axisym_cu_filled" if study == "thinpak" else "axisym_plating_12p5um"
    for b in boards:
        vals = [sr(study, b, c, key) for c in ("nominal", "axisym", var, varc, "blocks", "blocks_2d")]
        if None in vals:
            continue
        e0, e1 = sr(study, b, "nominal", "elements"), sr(study, b, "blocks", "elements")
        trs += (f"<tr><td>{'ThinPAK V' if study == 'thinpak' else 'GN005 L'}{b}</td>"
                + "".join(f"<td>{x:.2f}</td>" for x in vals) + f"<td>{sr(study, b, 'nominal', refk)}</td><td>{e0 / 1e3:.0f} k → {e1 / 1e3:.0f} k</td></tr>")
slide("Board-level numbers", f"""<table class="t tc" style="font-size:13px"><tr><th>board</th><th>k<sub>area</sub></th><th>k<sub>cal</sub></th>
<th>variant, k<sub>area</sub></th><th>variant, k<sub>cal</sub></th><th>blocks, closed form</th><th>blocks, 2D k<sub>z</sub></th><th>reference</th><th>elements</th></tr>{trs}</table>
<p class="note">ThinPAK: Rth K/W, variant = copper-filled vias, reference measured (Infineon). GN005: R<sub>PCB</sub> K/W, variant = 12.5 µm plating, reference simulated (ElectroFlo).
Nominal cases reproduce the published study values within 0.4 %.</p>""", "Appendix")

slide("Calibration details", """<div class="cols"><div>
<p class="formula" style="font-size:18px">k<sub>area</sub> = (k<sub>Cu</sub>·A<sub>barrel</sub> + k<sub>fill</sub>·A<sub>core</sub>) / A<sub>drill</sub></p>
<ul><li><b>k<sub>cal</sub>:</b> solve the cell with the solid via at k<sub>area</sub> and 1.05 k<sub>area</sub>, then secant on 1/k until R<sub>via</sub>(k) = R<sub>ref</sub> to 2·10⁻⁵ (3–5 solves).</li>
<li><b>Block k<sub>z</sub>:</b> t<sub>FR4</sub> / ((R<sub>ref</sub> − R<sub>planes</sub> − R<sub>pad</sub>) · p²), a homogeneous column with the cell's R.</li>
<li><b>Block k<sub>xy</sub>:</b> coated-cylinder inclusion k<sub>inc</sub> = k<sub>Cu</sub>[(k<sub>c</sub>+k<sub>Cu</sub>) + (k<sub>c</sub>−k<sub>Cu</sub>)λ] / [(k<sub>c</sub>+k<sub>Cu</sub>) − (k<sub>c</sub>−k<sub>Cu</sub>)λ], λ = (r<sub>i</sub>/r<sub>o</sub>)², then 2D Maxwell-Garnett with φ = n·A<sub>drill</sub>/A<sub>block</sub>.</li></ul></div><div>
<ul><li><b>Via types of a board</b> (<code>axisym.py --project</code>): one per drill; the board's stack-up; the project's plating, fill and k; pitch = median nearest-neighbour spacing (capped at 3 mm).</li>
<li><b>In the tool:</b> <code>materials.via_k</code> {drill: k} overrides k<sub>area</sub>; <code>geometry.via_mode = "blocks"</code> with <code>materials.via_block_kz</code>. Neither is in the UI yet; absent, results are unchanged.</li>
<li><b>Scripts:</b> <code>axisym.py</code> (cells, --check3d, --mesh-sweep, --project), <code>cells.py</code> (3D), <code>studies.py</code> (boards), <code>axisym_plots.py</code>, <code>axisym_slides.py</code>.</li></ul></div></div>""", "Appendix")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", help="folder for one PNG per slide")
    a = ap.parse_args()
    extra = """
ol li { font-size: 20px; line-height: 1.45; }
.t.tc { font-size: 13px; } .t.tc td, .t.tc th { padding: 3px 8px; }
ul.big li { font-size: 18.5px; margin: 6px 0; }
.kpis b { font-size: 27px; white-space: nowrap; }
.kpis { margin: 4px 0 14px; }
"""
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}{extra}</style></head><body>{''.join(slides)}</body></html>"
    f = HERE / "_axisym_slides.html"
    f.write_text(html)
    png = Path(a.png).resolve() if a.png else None
    shots = ""
    if png:
        png.mkdir(parents=True, exist_ok=True)
        for old in png.glob("slide_*.png"):
            old.unlink()
        shots = f"""
  const n = await p.$$eval('section.slide', (x) => x.length);
  for (let i = 0; i < n; i++) {{
    await p.evaluate((k) => {{ document.querySelectorAll('section.slide').forEach((s, j) => s.style.display = j === k ? 'block' : 'none'); }}, i);
    await p.screenshot({{ path: '{png}/slide_' + String(i + 1).padStart(2, '0') + '.png' }});
  }}"""
    js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{f}');
  await p.pdf({{ path: '{HERE / "axisym_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});{shots}
  await b.close();
}})();
"""
    jf = HERE / "_axisym_print.js"
    jf.write_text(js)
    try:
        subprocess.run(["node", str(jf)], check=True, cwd="/tmp")
    finally:
        jf.unlink()
        f.unlink()
    print("slides:", len(slides), "->", HERE / "axisym_slides.pdf")


if __name__ == "__main__":
    main()
