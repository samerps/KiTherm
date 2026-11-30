"""Cooling a board with a fan: the board <-> air loop. A 16:9 PDF deck (HTML
printed by Chromium through Playwright, as docs/natural_convection/make_deck.py).

    python docs/airflow/make_deck.py   -> airflow_loop_slides.pdf

Numbers and charts come from case_studies/airflow_verification (results.json and
figs/, made by its run.py and plots.py).
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
STUDY = REPO / "case_studies" / "airflow_verification"
FIG = STUDY / "figs"
sys.path.insert(0, str(REPO))
from kitherm import airflow as A  # noqa: E402

R = json.loads((STUDY / "results.json").read_text())
DATE = "2026-11-29"
OUT = HERE / "airflow_loop_slides.pdf"


def img(name, style=""):
    p = FIG / name
    if not p.exists():
        return f'<div class="missing">{name} (run plots.py)</div>'
    return f'<img class="shot" style="{style}" src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}">'


def f1(x, d=1):
    return "–" if x is None else f"{x:.{d}f}"


def pm(x, d=1):
    return "–" if x is None else f"{x:+.{d}f}"


# ------------------------------------------------------------------ numbers from the study
B = {b["U"]: b for b in R.get("B", [])}
Cc = sorted(R.get("C", []), key=lambda r: r["h_scale"])
D = sorted(R.get("D", []), key=lambda r: r["tile_mm"])
E = sorted([e for e in R.get("E", []) if "Ri" in e], key=lambda e: -e["U"])
F = sorted(R.get("F", []), key=lambda r: -r["near_mm"])
A_ = R.get("A", [])
b2 = B.get(2.0)

# ------------------------------------------------------------------ diagrams (inline SVG)
SVG_LOOP = """<svg viewBox="0 0 620 400" width="100%" font-family="Inter,system-ui" font-size="15">
<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto">
<path d="M0,0 L10,5 L0,10 z" fill="#475467"/></marker></defs>
<rect x="20" y="40" width="240" height="120" rx="14" fill="#eff6ff" stroke="#2563eb" stroke-width="2"/>
<text x="140" y="72" text-anchor="middle" font-weight="700" fill="#1d4ed8">1 · board solve</text>
<text x="140" y="96" text-anchor="middle" fill="#344054">the detailed model, unchanged</text>
<text x="140" y="118" text-anchor="middle" fill="#344054">each tile: q = h_f (T − T_ext)</text>
<text x="140" y="140" text-anchor="middle" fill="#667085" font-size="13">Elmer or own solver (SPARTA)</text>
<rect x="360" y="40" width="240" height="120" rx="14" fill="#f0fdfa" stroke="#0d9488" stroke-width="2"/>
<text x="480" y="72" text-anchor="middle" font-weight="700" fill="#0f766e">2 · air heat solve</text>
<text x="480" y="96" text-anchor="middle" fill="#344054">each tile held at its mean T</text>
<text x="480" y="118" text-anchor="middle" fill="#344054">velocity from one flow solve</text>
<text x="480" y="140" text-anchor="middle" fill="#667085" font-size="13">Elmer or own solver (SPARTA LU)</text>
<rect x="360" y="250" width="240" height="110" rx="14" fill="#fff7ed" stroke="#ea580c" stroke-width="2"/>
<text x="480" y="282" text-anchor="middle" font-weight="700" fill="#c2410c">3 · heat per tile</text>
<text x="480" y="306" text-anchor="middle" fill="#344054">q = reaction heat of its nodes</text>
<text x="480" y="328" text-anchor="middle" fill="#344054">what the air really takes</text>
<rect x="20" y="250" width="240" height="110" rx="14" fill="#f5f3ff" stroke="#7c3aed" stroke-width="2"/>
<text x="140" y="282" text-anchor="middle" font-weight="700" fill="#6d28d9">4 · new tile condition</text>
<text x="140" y="306" text-anchor="middle" fill="#344054">h_f = q / (A (T − T_in))</text>
<text x="140" y="328" text-anchor="middle" fill="#344054">T_ext = T − q / (A h_f)</text>
<path d="M262,100 L356,100" stroke="#475467" stroke-width="2.5" marker-end="url(#ar)"/>
<text x="309" y="90" text-anchor="middle" fill="#475467" font-size="13">T per tile</text>
<path d="M480,162 L480,246" stroke="#475467" stroke-width="2.5" marker-end="url(#ar)"/>
<path d="M358,305 L264,305" stroke="#475467" stroke-width="2.5" marker-end="url(#ar)"/>
<text x="311" y="295" text-anchor="middle" fill="#475467" font-size="13">q per tile</text>
<path d="M140,248 L140,164" stroke="#475467" stroke-width="2.5" marker-end="url(#ar)"/>
<text x="150" y="210" fill="#475467" font-size="13">repeat until the board</text>
<text x="150" y="228" fill="#475467" font-size="13">and the air agree</text>
</svg>"""

SVG_MODELS = """<svg viewBox="0 0 620 330" width="100%" font-family="Inter,system-ui" font-size="15">
<text x="150" y="24" text-anchor="middle" font-weight="700" fill="#1d4ed8">board model (detailed)</text>
<rect x="20" y="150" width="260" height="22" fill="#86efac" stroke="#15803d"/>
<rect x="20" y="146" width="260" height="4" fill="#f59e0b"/>
<rect x="110" y="104" width="60" height="42" fill="#475467"/>
<rect x="128" y="96" width="24" height="8" fill="#94a3b8"/>
<text x="140" y="130" text-anchor="middle" fill="#fff" font-size="12">STEP part</text>
<text x="150" y="200" text-anchor="middle" fill="#344054" font-size="13">copper, vias, pins, die: as today</text>
<text x="470" y="24" text-anchor="middle" font-weight="700" fill="#0f766e">air model (simplified)</text>
<rect x="340" y="40" width="260" height="190" fill="#ecfeff" stroke="#0d9488" stroke-dasharray="6 4"/>
<rect x="370" y="150" width="200" height="22" fill="#fff" stroke="#0d9488"/>
<rect x="440" y="110" width="60" height="40" fill="#fff" stroke="#0d9488"/>
<text x="470" y="134" text-anchor="middle" fill="#0f766e" font-size="12">part box</text>
<path d="M344,70 L392,70 M344,90 L392,90 M344,200 L392,200" stroke="#0d9488" stroke-width="2"/>
<text x="352" y="62" fill="#0f766e" font-size="12">fan air →</text>
<text x="470" y="250" text-anchor="middle" fill="#344054" font-size="13">box minus board slab and part boxes</text>
<g>
<rect x="20" y="276" width="580" height="40" rx="8" fill="#f8fafc" stroke="#d0d5dd"/>
<text x="310" y="301" text-anchor="middle" fill="#344054">shared: the <tspan font-weight="700">tiles</tspan>, the same patches of surface in both meshes</text>
</g>
</svg>"""

CSS = (REPO / "case_studies/via_validation/slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
.slide.title { background: linear-gradient(135deg, #fff 55%, #ccfbf1); }
.kicker { color: #0f766e; }
.formula { border-left-color: #0d9488; }
.shot { width: 100%; border: 0; display: block; }
.t.small td, .t.small th { font-size: 16px; padding: 6px 9px; }
.t.small.cmp td, .t.small.cmp th { font-size: 13.5px; padding: 3.5px 8px; line-height: 1.25; }
.verdict { font-size: 21px; background: #f0fdf4; border-left: 4px solid #15803d; padding: 10px 16px; margin: 4px 0 16px; }
.missing { border: 2px dashed #f59e0b; padding: 40px; color: #b45309; text-align: center; }
.cap { color: #667085; font-size: 15px; margin-top: 4px; }
"""
S = []
FOOT = f'<div class="foot">KiTherm · cooling a board with a fan: the board ↔ air loop · {DATE}</div>'


def slide(body, cls=""):
    S.append(f'<section class="slide {cls}">{body}{FOOT}</section>')


# ------------------------------------------------------------------ slides
slide(f"""<div class="kicker">KiTherm · boundary conditions · airflow</div>
<h1 class="big">Cooling a board with a fan: the board ↔ air loop</h1>
<p class="lead">Phases 1–5: the method, how it was checked (textbook, one coupled run, TI's measurements),
the tool, the issues found on the way, and what is left.</p>
<p class="meta">On main: PRs #26 → #27 → #29 → #30 → #31 → #33 · case_studies/airflow_verification · {DATE}</p>""", "title")

hx = [(x, float(A.flat_plate_h(x * 1e-3, 2.0))) for x in range(1, 51)]
slide(f"""<div class="kicker">The question</div><h1>With a fan, one h for the whole board is a guess</h1>
<div class="cols" style="grid-template-columns: 0.85fr 1.15fr"><div>
<ul>
<li>A fan's air cools the <b>front edge</b> of the board and of each part hardest: the boundary layer is thinnest there.
On a flat plate h falls as 1 / √x: at 2 m/s from ≈ {hx[1][1]:.0f} W/m²K 2 mm in to ≈ {hx[-1][1]:.0f} at 50 mm.</li>
<li>Behind a part the air is <b>slow (a wake)</b> and <b>already warm</b>: parts downstream are cooled less.</li>
<li>Faces under the board, edges, part tops and sides each see different air.</li>
<li>Today the tool needs one h per boundary, from a textbook formula or a guess. The airflow loop works it out tile by tile.</li>
</ul></div>
<div>{img("tile_map.png")}<p class="cap">What the loop found on the study's test board at 2 m/s: h per 3 mm tile, top and bottom.
The same board with one h would be one colour.</p></div></div>""")

slide(f"""<div class="kicker">The idea</div><h1>Two models that meet at the surface</h1>
<div class="cols"><div>{SVG_MODELS}</div><div>
<ul>
<li><b>The board model stays as it is:</b> STEP parts, copper, vias, the die inside a part.</li>
<li><b>The air gets its own, simple model:</b> a box around the board minus the board slab and a box per part.
Air is meshed coarsely away from the board; no pins or fillets.</li>
<li><b>Tiles</b> join them: patches of the surface (3 mm squares on the board, one per face of each part),
found in both meshes by position after meshing, so neither mesh has to change.</li>
<li>Each model is solved by the solver that suits it; they exchange one temperature and one heat per tile.</li>
</ul></div></div>""")

slide(f"""<div class="kicker">The method</div><h1>The loop: pass temperatures one way, heat the other</h1>
<div class="cols" style="grid-template-columns: 1.1fr 1fr"><div>{SVG_LOOP}</div><div>
<ul>
<li>Start from any h (the flat-plate formula). Solve the board.</li>
<li>Hold each tile of the air model at the board's temperature there; the air solve says how much heat each tile really loses.</li>
<li>Turn that into the board's tile condition and solve again.</li>
<li><b>Stops</b> when the board and the air agree on every tile's heat (mismatch &lt; 0.5 % of the total) and Tmax has settled.</li>
</ul>
<p class="formula" style="font-size:19px">At the end both sides agree on T and q per tile, so the start does not matter. T_ext keeps it exact
where h is ill-defined (a tile as cool as the air, or warmed by air from upstream).</p>
</div></div>""")

if b2:
    le, lo = b2["loop_elmer"], b2["loop_own"]
    te, to = le["times"], lo["times"]
    cost_rows = (f"<tr><td>flow (once)</td><td>{te['flow']:.0f} s</td><td>{to['flow']:.0f} s (Elmer)</td></tr>"
                 f"<tr><td>air heat, per round</td><td>{sum(te['air']) / len(te['air']):.1f} s</td>"
                 f"<td>{to['air'][0]:.1f} s, then {sum(to['air'][1:]) / max(len(to['air']) - 1, 1):.1f} s</td></tr>"
                 f"<tr><td>board, per round</td><td>{sum(te['solid']) / len(te['solid']):.1f} s</td>"
                 f"<td>{sum(to['solid']) / len(to['solid']):.1f} s</td></tr>"
                 f"<tr><td>rounds</td><td>{le['rounds']}</td><td>{lo['rounds']}</td></tr>")
else:
    cost_rows = ""
slide(f"""<div class="kicker">The method</div><h1>The airflow is solved once; each round is cheap</h1>
<div class="cols"><div>
<ul>
<li>With a fan the air's motion does not depend on temperature: air properties barely change over a few tens of kelvin,
and the fan beats buoyancy (next slides say when it does not).</li>
<li>So the <b>flow (Navier–Stokes) is solved once</b>, the costly part. Each round re-solves only the air temperature
with that velocity, a linear solve, plus one board solve.</li>
<li>With the own solver the air's matrix is the same every round: SPARTA (or SciPy) factors it once and each later round is a back-substitution.</li>
</ul></div><div>
<table class="t small"><tr><th>Study block case, 2 m/s</th><th>Elmer</th><th>own solver</th></tr>{cost_rows}</table>
<p class="cap">Air ≈ {b2['loop_elmer']['air_tets'] if b2 else 0:,} tets, board ≈ {b2['loop_elmer']['solid_tets'] if b2 else 0:,} tets
(half model). The own solver uses SPARTA: LDLᵀ for the board, its unsymmetric LU for the air (SciPy when SPARTA is not installed).</p>
</div></div>""")

slide(f"""<div class="kicker">What the air sees</div><h1>Boundary layer, the block's wake, the warm plume</h1>
{img("section.png", "max-height:470px; object-fit:contain")}
<p class="cap">Section through the middle of the block (the symmetry plane), one coupled run at 2 m/s. Top: air speed;
slow air hugs every surface and trails behind the block. Bottom: temperature; the heat leaves in a thin warm layer carried downstream.</p>""")

# check A
rowsA = ""
for U in sorted({r["U"] for r in A_}):
    rs = sorted([r for r in A_ if r["U"] == U], key=lambda r: -r["near_mm"])
    rowsA += f"<tr><td>{U:g} m/s</td>" + "".join(
        f"<td>{pm(r['flux_err_pct']['mean'])} / {pm(r['iso']['hbar_err_pct'])}</td>" for r in rs) + "</tr>"
nearsA = sorted({r["near_mm"] for r in A_}, reverse=True)
slide(f"""<div class="kicker">Check A · against a known answer</div><h1>A heated flat plate: h matches the textbook</h1>
<div class="cols"><div>{img("plate_h.png")}</div><div>
<p>Laminar flow along a 60 mm plate; the exact boundary-layer results are
<b>Nu<sub>x</sub> = 0.453 Re<sub>x</sub><sup>½</sup> Pr<sup>⅓</sup></b> (uniform heat flux) and a mean of
<b>0.664 Re<sub>L</sub><sup>½</sup> Pr<sup>⅓</sup></b> (isothermal plate).</p>
<table class="t small"><tr><th>error (%): local / mean</th>{''.join(f'<th>{n:g} mm</th>' for n in nearsA)}</tr>{rowsA}</table>
<p class="cap">Element size at the plate in the columns; local h averaged beyond 10 mm from the leading edge. The own solver's
air solve (× in the chart) agrees with Elmer's within about a percent.</p>
</div></div>""")

if Cc:
    tm = [r["loop"]["metrics"]["Tmax"] for r in Cc]
    spread = (max(tm) - min(tm)) / (sum(tm) / len(tm) - 25) * 100
    rowsC = "".join(f"<tr><td>{r['h_scale']:g} ×</td><td>{r['loop']['rounds']}</td><td>{r['loop']['metrics']['Tmax']:.2f} °C</td></tr>" for r in Cc)
else:
    spread, rowsC = None, ""
slide(f"""<div class="kicker">Check C</div><h1>Does the starting h matter? No.</h1>
<div class="cols"><div>{img("starting_h.png")}</div><div>
<p>The loop started from a tenth, once and ten times the flat-plate h (block case, 2 m/s):</p>
<table class="t small"><tr><th>start</th><th>rounds</th><th>block Tmax</th></tr>{rowsC}</table>
<p class="verdict">Same answer within {f1(spread, 2)} % of the rise: the tolerance the loop stops at.
A bad start costs rounds, not accuracy.</p>
</div></div>""")

rowsB = "".join(
    f"<tr><td>{U:g} m/s</td><td>{b['coupled']['metrics']['Tmax']:.2f}</td><td>{b['loop_elmer']['metrics']['Tmax']:.2f} ({pm(b['err_elmer_pct_of_rise'])} %)</td>"
    f"<td>{b['loop_own']['metrics']['Tmax']:.2f} ({pm(b['err_own_pct_of_rise'])} %)</td></tr>" for U, b in sorted(B.items(), reverse=True))
rowsD = "".join(f"<tr><td>{d['tile_mm']:g} mm</td><td>{pm(d['err_pct_of_rise'])} %</td><td>{pm(d['board_err_pct_of_rise'])} %</td></tr>" for d in D)
slide(f"""<div class="kicker">Checks B and D</div><h1>The loop against one coupled run of air and board together</h1>
<div class="cols"><div>
<table class="t small"><tr><th>air</th><th>coupled (°C)</th><th>loop, Elmer</th><th>loop, own</th></tr>{rowsB}</table>
<p class="cap">Block Tmax; in brackets the difference as % of the rise above the inlet air. Same mesh: the loop's air and board meshes
are the two halves of the coupled run's mesh, so only the coupling differs.</p>
<table class="t small" style="margin-top:14px"><tr><th>tile size (2 m/s)</th><th>block Tmax</th><th>board top</th></tr>{rowsD}</table>
</div><div>{img("loop_vs_coupled.png")}
<p class="cap">What is left is the tiles: within a tile one h and one temperature stand for a patch. Smaller tiles get closer.</p>
</div></div>""")

rowsE = "".join(
    f"<tr><td>{e['U']:g} m/s</td><td>{e['Ri']:.2g}</td><td>{(('%+.2f %%' % e['effect_pct_of_rise']) if abs(e['effect_pct_of_rise']) >= 0.005 else '0.00 %') if 'effect_pct_of_rise' in e else ('did not settle' if not e['buoyant'].get('ok') or not e['buoyant'].get('steady_converged') else '–')}</td></tr>"
    for e in E)
slide(f"""<div class="kicker">Check E</div><h1>When does leaving out buoyancy matter?</h1>
<div class="cols"><div>{img("buoyancy.png")}</div><div>
<p>The loop solves the flow once, without buoyancy. Warm air also rises; the <b>Richardson number</b> compares the two:</p>
<p class="formula">Ri = Gr / Re² = g β ΔT L / U²</p>
<table class="t small"><tr><th>fan air</th><th>Ri</th><th>buoyancy changes Tmax by</th></tr>{rowsE}</table>
<p class="cap">One coupled Elmer run with and without buoyancy (Boussinesq), same mesh; L = board length, ΔT = block rise.
Ri ≪ 1: the fan wins; Ri ≈ 1: both; Ri ≫ 1: still air, use natural convection (or the later buoyancy mode).</p>
</div></div>""")

rowsF = "".join(
    f"<tr><td>{r['near_mm']:g} / {r['near_block_mm']:g} mm</td><td>{r['tets'] / 1e3:.0f}k</td><td>{r['coupled']['metrics']['Tmax']:.2f}</td>"
    f"<td>{pm(r['err_elmer_pct_of_rise'])} / {pm(r['err_own_pct_of_rise'])} %</td><td>{pm(r['coupled_air_err_pct'])} %</td></tr>" for r in F)
slide(f"""<div class="kicker">Check F</div><h1>Mesh: the loop holds; the air mesh sets the accuracy</h1>
<div class="cols"><div>{img("mesh.png")}</div><div>
<table class="t small"><tr><th>size board / block</th><th>tets</th><th>coupled Tmax</th><th>loop − coupled (Elmer / own)</th><th>air energy</th></tr>{rowsF}</table>
<ul style="margin-top:10px">
<li style="font-size:17px">The loop stays within about 1 % of the rise of the coupled run on every mesh: the coupling is not the limit.</li>
<li style="font-size:17px">The answer still moves with the mesh (about first order): the heated air layer on the block is ≈ 1 mm thick.
Refining only near the surfaces is the next check.</li>
<li style="font-size:17px">Air energy (heat out of the box against heat in) is set by the coarse air downstream, not the surfaces.</li>
</ul>
</div></div>""")

H = R.get("H", [])
I_ = R.get("I", [])
lab = {"block": "block faces", "near": "block + board around it", "all": "every face"}
rowsH = "".join(f"<tr><td>{r['wall']['h']:g} mm on {lab[r['wall']['where']]}</td><td>{r['tets'] / 1e3:.0f}k</td>"
                f"<td>{r['coupled']['metrics']['Tmax']:.2f}</td></tr>" for r in sorted(H, key=lambda r: r['tets']))
blr = next((r for r in I_ if r.get("bl")), None)
slide(f"""<div class="kicker">Checks H and I</div><h1>Refining only at the surfaces</h1>
<div class="cols"><div>{img("surface_cells.png")}</div><div>
<table class="t small"><tr><th>surface cells (nominal 0.5 / 0.4 mm)</th><th>tets</th><th>block Tmax (°C)</th></tr>
<tr><td>none</td><td>410k</td><td>{F[1]['coupled']['metrics']['Tmax']:.2f}</td></tr>{rowsH}</table>
<ul style="margin-top:8px">
<li style="font-size:17px"><b>0.2 mm cells on the parts' faces:</b> +22 % tets, +0.6 K, the most per tet. Now the default for real boards.</li>
<li style="font-size:17px">Cells on the board around a part pull the other way (more heat leaves through the board): the converged value is not pinned down;
the meshes tested span ≈ 3 % of the rise.</li>
<li style="font-size:17px"><b>Boundary-layer prisms</b> (thin layers extruded from the faces){f" gave {blr['metrics']['Tmax']:.1f} °C" if blr else ""} but break the flow's mass balance (2 % lost) when split into tets: not usable yet.</li>
</ul></div></div>""")

BRD = json.loads((STUDY / "boards.json").read_text()) if (STUDY / "boards.json").exists() else {}
b49 = BRD.get("board4l", {})
slide(f"""<div class="kicker">Phase 2 · a real board</div><h1>The 4-layer buck DC-DC board in a box of air at 2 m/s</h1>
{img("board4l_section.png", "max-height:205px; object-fit:contain")}
<div class="cols" style="grid-template-columns: 1.15fr 0.85fr; margin-top:4px"><div>{img("board4l_hmap.png")}</div><div>
<ul>
<li style="font-size:16px"><b>The air box:</b> the board outline (holes cut), U1, L4, Q1, Q2 as their boxes; {b49.get('air_tets', 0) / 1e3:.0f}k tets,
meshed in {b49.get('mesh_s', 0):.0f} s; the flow (Elmer, once) {b49.get('flow_s', 0) / 60:.0f} min, {b49.get('flow_gb', 0):.1f} GB, mass in = out.</li>
<li style="font-size:16px"><b>One-way check</b> at the board's still-air temperatures (up to {b49.get('board_Tmax', 0):.0f} °C): the fan would take
{b49.get('q_air_W', 0):.1f} W, more than the 3.5 W dissipated, so with the loop closed the board runs cooler.</li>
<li style="font-size:16px">h: high on the leading edge and on L4's face to the fan, low in the wakes behind L4, Q1, Q2 and U1.</li>
</ul></div></div>""")

JB = (R.get("J") or {}).get("board", {})
JP = (R.get("J") or {}).get("plate", [])
rowsJ = "".join(f"<tr><td>{p['near_mm']:g} mm, {p['U']:g} m/s</td><td>{pm(p['conv']['hbar_err'])} %</td>"
                f"<td>{pm(p['cons']['hbar_err'])} %</td></tr>" for p in JP)
slide(f"""<div class="kicker">Phase 3 · check J</div><h1>Air that conserves energy</h1>
<div class="cols"><div>{img("planes.png")}
<p class="cap">The heat the air carries past the board, plane by plane. Before: up to {pm(100 * (max(JB.get('conv', {}).get('planes_W', {'0': 0}).values()) / JB['conv']['q_in_W'] - 1) if JB else None, 0)} % more than the board gave it.
Now: equal within 0.4 %.</p></div><div>
<ul>
<li style="font-size:17px">The flow from Elmer is not exactly divergence-free cell by cell. In the usual form, u·∇T, that acts as a small heat
source wherever the air is warm: the air downstream of hot parts read too warm.</li>
<li style="font-size:17px">The own solver now writes the air's equation in divergence form, div(ρc<sub>p</sub>uT), with the heat leaving at the outlet:
what the tiles put in is what leaves, exactly.</li>
<li style="font-size:17px">Parts lose a little more heat (h +2.5 … +5.5 % on the 4-layer buck DC-DC board; most for U1, deepest in the wakes).</li>
</ul>
<table class="t small"><tr><th>plate, mean h vs textbook</th><th>before</th><th>now</th></tr>{rowsJ}</table>
</div></div>""")

LB = json.loads((STUDY / "loop_board4l.json").read_text()) if (STUDY / "loop_board4l.json").exists() else {}
still = {"U1": 71.47, "L4": 76.54, "Q1": 75.89, "Q2": 83.9}
rowsL = "".join(f"<tr><td>{k}</td><td>{still[k]:.1f}</td><td>{v['T_max_C']:.1f}</td><td>{100 * ((v['T_max_C'] - 25) / (still[k] - 25) - 1):+.0f} %</td></tr>"
                for k, v in (LB.get("sources") or {}).items() if k in still)
slide(f"""<div class="kicker">Phase 3 · the loop on a real board</div><h1>The 4-layer buck DC-DC board cooled by a 2 m/s fan</h1>
<div class="cols" style="grid-template-columns: 1.2fr 0.8fr"><div>{img("board4l_loop_hmap.png")}
<p class="cap">h per tile once board and air agree. The dark band: L4's wake, where Q1, Q2 and U1 sit.</p></div><div>
<table class="t small"><tr><th>part</th><th>still air (°C)</th><th>2 m/s (°C)</th><th>rise</th></tr>{rowsL}</table>
<ul style="margin-top:10px">
<li style="font-size:16px">{LB.get('rounds', '–')} rounds; board energy balance {abs(LB.get('board_energy_error_pct', 0)):.3f} %; the air takes what the board gives it, exactly.</li>
<li style="font-size:16px">A round ≈ {(sum(LB.get('times', {}).get('board', [0])) / max(len(LB.get('times', {}).get('board', [1])), 1)):.0f} s for the board (SPARTA, 909k elements) + ≈ 1 s for the air;
the flow once (8.5 min, cached).</li>
<li style="font-size:16px">Q2 gains least from the fan: it is in L4's wake. One h for the whole board cannot show that.</li>
</ul></div></div>""")

K = R.get("K", [])
FAN_ = [100 * (k["theta_ja"] / k["measured"] - 1) for k in K if k["condition"].endswith("-y")]
def kv(b, c):
    r = next((k for k in K if k["board"] == b and k["condition"] == c), None)
    return r
TBK = R.get("K_textbook", [])
def tbv(b, c, v):
    return next((t for t in TBK if t["board"] == b and t["condition"] == c and t["variant"] == v), None)
def cell(th, m):
    return f"{th:.2f} <span style='color:#667085; font-size:12px'>{pm(100 * (th / m - 1))} %</span>"
rowsK = ""
for b, nm in (("ideal", "Ideal"), ("jedec_mod", "mod. JEDEC")):
    for c, lab in (("still", "still air"), ("200 LFPM -y", "200 LFPM"), ("400 LFPM -y", "400 LFPM"), ("400 LFPM -x", "400, short side")):
        r = kv(b, c)
        if not r:
            continue
        m = r["measured"]
        first = f"<td style='white-space:nowrap'>{nm} · {lab}</td><td>{m:.1f}</td>"
        if c == "still":
            rowsK += (f"<tr>{first}<td colspan='3' style='text-align:center'>{cell(r['theta_ja'], m)} "
                      f"<span style='color:#667085'>(natural-convection h)</span></td></tr>")
            continue
        t1, ts = tbv(b, c, "one"), tbv(b, c, "surface")
        rowsK += (f"<tr>{first}<td style='white-space:nowrap'>{cell(t1['theta_ja'], m) if t1 else '–'}</td>"
                  f"<td style='white-space:nowrap'>{cell(ts['theta_ja'], m) if ts else '–'}</td>"
                  f"<td style='white-space:nowrap'><b>{cell(r['theta_ja'], m)}</b></td></tr>")
hK = {t["condition"]: t for t in TBK if t["variant"] == "surface" and t["board"] == "ideal"}
hcap = ", ".join(f"{c.split(' ')[0]} LFPM{' short side' if c.endswith('-x') else ''} {t['h_board']:.0f} (package {t['h_package']:.0f})"
                 for c, t in hK.items())
slide(f"""<div class="kicker">Phase 3 · check K · against measurement</div><h1>TI AN-1520: textbook h, the airflow loop, measured</h1>
<div class="cols" style="grid-template-columns: 0.85fr 1.15fr"><div>{img("an1520.png")}
<p class="cap" style="font-size:13px">LM2652 (HTSSOP-28) at 1 W, AN-1520 Table 2. The same board model throughout; only the convection changes.
<b>Textbook h</b> (what one would use without the loop): the laminar flat plate, h = 0.664 Re<sub>L</sub><sup>½</sup>Pr<sup>⅓</sup>k/L over the
board's length along the flow; h in W/m²K: {hcap}; either on every face, or the package with h over its own length.</p></div><div>
<table class="t small" style="font-size:13.5px"><tr><th>board · air</th><th>meas.</th><th>textbook h, one h</th><th>textbook h, package's own</th><th>airflow loop</th></tr>{rowsK}</table>
<p class="cap" style="font-size:13px">θJA in °C/W, % from measured. <b>Here one textbook h does as well as the loop:</b> a flat board, one low package,
clean flow, the case the correlation was made for. Giving the package its own h reads 2–8 % low. The loop needs no such choice; it is meant for
boards where h varies from part to part (wakes behind tall parts).</p>
</div></div>""")

slide(f"""<div class="kicker">Limits</div><h1>What it does not do (yet)</h1>
<div class="cols"><div>
<p><b>Limits</b></p>
<ul>
<li><b>Laminar flow.</b> Matched TI's wind-tunnel θJA within {max(abs(x) for x in FAN_) if FAN_ else 0:.1f} % (AN-1520, 200 / 400 LFPM, air along the board);
air made turbulent upstream (a fan close by, other boards) would cool more than this predicts.</li>
<li><b>Part boxes in the air.</b> Fins and pins are not seen by the air; conduction still uses the full parts.</li>
<li><b>No buoyancy</b> in the loop: 0.00 / 0.05 % at 2 / 0.5 m/s, 4 % at 0.1 m/s (horizontal board, check E).
Below about 0.3 m/s use natural convection (or the buoyancy mode, phase 6).</li>
</ul></div><div><p>&nbsp;</p><ul>
<li><b>Uniform inlet</b>, no fan curve; the speed or flow rate is imposed.</li>
<li><b>The flow is Elmer's</b> (FlowSolve, once per case and cached); the board and the air temperature can use SPARTA.</li>
<li><b>Mesh uncertainty</b> about 3–7 % of the rise (checks F, H): the air mesh at the surfaces, not the loop.</li>
<li><b>Fixed boundaries:</b> a cold plate on a face the air covers is not combined with the fan yet.</li>
</ul></div></div>""")


# ------------------------------------------------------------------ review slides (phases 1-3)
REG = json.loads((STUDY / "regression.json").read_text()) if (STUDY / "regression.json").exists() else {}
G = R.get("G", [])
Kd = {(k["board"], k["condition"]): k for k in R.get("K", [])}
fan = [100 * (k["theta_ja"] / k["measured"] - 1) for (b, c), k in Kd.items() if c.endswith("-y")]
short = [100 * (k["theta_ja"] / k["measured"] - 1) for (b, c), k in Kd.items() if c.endswith("-x")]
lc = ([abs(b["err_own_pct_of_rise"]) for b in R.get("B", [])] + [abs(b["err_elmer_pct_of_rise"]) for b in R.get("B", [])]
      + [abs(b["cons"]["err_pct_of_rise"]) for b in (R.get("J") or {}).get("block", [])])
rises = []
for k_, v_ in (LB.get("sources") or {}).items():
    if k_ in still:
        rises.append(100 * ((v_["T_max_C"] - 25) / (still[k_] - 25) - 1))
def make(body, cls=""):
    return f'<section class="slide {cls}">{body}{FOOT}</section>'


SUM = make(f"""<div class="kicker">Summary</div><h1>The method works, and it matches measurement</h1>
<div class="kpis">
<div><span>TI AN-1520, with a fan</span><b>{min(abs(x) for x in fan):.1f}–{max(abs(x) for x in fan):.1f} %</b><i>from measured θJA, 200 / 400 LFPM</i></div>
<div><span>Loop against one coupled run</span><b>&lt; {max(lc) if lc else 1:.1f} %</b><i>of the rise, 0.1 – 2 m/s</i></div>
<div><span>Energy balances</span><b>{abs(LB.get('board_energy_error_pct', 0)):.4f} %</b><i>board; the air's exact (in = out)</i></div>
<div><span>The 4-layer buck DC-DC board at 2 m/s</span><b>{abs(max(rises)):.0f}–{abs(min(rises)):.0f} %</b><i>less part rise than in still air</i></div>
</div>
<ul class="big">
<li><b>What it is:</b> the detailed board and a simple air model, joined through 3 mm tiles; the airflow solved once (Elmer), then a few rounds
in which board and air agree on every tile's temperature and heat (SPARTA: about 25 s a round on a 0.9 M-element board).</li>
<li><b>How it was checked:</b> the textbook plate, one coupled air + board run, three starting h, tile size, buoyancy, mesh, energy, a regression
check against main, and TI's measured θJA with airflow.</li>
<li><b>Where it stands:</b> phases 1–5 done and on main: in the browser (Boundary conditions › <i>Forced air (fan)</i>, then Run) and on the command line
(<code>python -m kitherm airflow &lt;project&gt; --loop</code>).</li>
</ul>""")

phases = [("1", "The method and its verification", "the loop, the tiles, checks A–F on a plate and a block", "done · #26"),
          ("2", "The air box around a real board", "The 4-layer buck DC-DC board, surface cells, the one-way check, watchdog", "done · #27"),
          ("3", "The loop on a real board", "energy-conserving air, the 4-layer buck DC-DC board with a fan, TI AN-1520, regression check", "done · #29"),
          ("4", "The user interface", "the Forced-air card (quick h, simulation, saved h), the box in 3D, the loop's h map and air results", "done · #30, #31"),
          ("5", "Animation", "air and heat-flow particles (#33, 5b): removed, confusing in use; the air sections and h map stay", "removed"),
          ("6", "Buoyancy mode", "still air and slow fans: the flow and the air's temperature solved every round (pseudo-time below 0.3 m/s)", "done · #35"),
          ("6b", "The flow without Elmer", "our own flow solver with SPARTA, faster than Elmer; unsettled flows stop the run; LVEL turbulence as an opt-in", "done · this PR"),
          ("7", "Transient", "warm-up and pulses: heat capacity, time steps; checked against datasheet Zth(t)", "next")]
col = {"done": "#15803d", "next": "#2563eb", "later": "#98a2b3", "removed": "#98a2b3"}
cells = "".join(
    f'<div style="border:1px solid #d9dee7; border-top: 6px solid {col[st.split(" ")[0]]}; border-radius:10px; padding:12px 14px">'
    f'<div style="font-size:15px; color:{col[st.split(" ")[0]]}; font-weight:700">PHASE {n} · {st.upper()}</div>'
    f'<div style="font-size:19px; font-weight:700; margin:6px 0">{t}</div><div style="font-size:15px; color:#475467">{d}</div></div>'
    for n, t, d, st in phases)
ROAD = make(f"""<div class="kicker">Roadmap</div><h1>Phases 1–6b: done, one removed; transient next</h1>
<div style="display:grid; grid-template-columns: repeat(4, 1fr); gap:14px">{cells}</div>
<p class="cap" style="margin-top:14px">All merged into main: #26 (phase 1) → #27 (phase 2) → #29 (phase 3) → #30 (phase 4, the UI) → #31 (4b–4d: three methods, the air views, slow fans, obstacles) → #33 (phase 5, the animation; removed since, with 5b, as confusing in use).</p>""")

g = {r["mesh"]: r for r in G if r.get("rep") == 2 and "factor_s" in r} or {r["mesh"]: r for r in G if "factor_s" in r}
gn = g.get("nominal", {})
regrows = REG.get("rows", [])
n_same = sum(1 for r in regrows if r.get("max_dT") == 0)
times = LB.get("times", {})
SPEED = make(f"""<div class="kicker">Phase 2–3 · solvers and speed</div><h1>Who solves what, and how long it takes</h1>
<div class="cols"><div>
<table class="t small"><tr><th>step (the 4-layer buck DC-DC board, 2 m/s)</th><th>solver</th><th>how often</th><th>time</th></tr>
<tr><td>the airflow</td><td>Elmer FlowSolve</td><td>once, cached</td><td>{(LB.get('flow') or {}).get('seconds', 0) / 60:.1f} min</td></tr>
<tr><td>the board's temperature</td><td>SPARTA (or Elmer)</td><td>each round</td><td>{sum(times.get('board', [0])) / max(len(times.get('board', [1])), 1):.0f} s</td></tr>
<tr><td>the air's temperature</td><td>SPARTA (unsymmetric LU)</td><td>each round</td><td>{(times.get('air') or [0, 0])[-1]:.0f} s ({(times.get('air') or [0])[0]:.0f} s first)</td></tr>
<tr><td>the whole loop</td><td></td><td>{LB.get('rounds', '–')} rounds</td><td>{times.get('total', 0) / 60:.1f} min</td></tr></table>
<p class="cap">With Elmer for the board a round takes about 12 s on the small study block alone; SPARTA keeps a real board's rounds under half a minute.</p>
</div><div>
<p><b>Could SPARTA solve the airflow too?</b> Tested (one step of the flow, the study's 0.5 mm air mesh):</p>
<ul>
<li style="font-size:17px">about 2× faster than Elmer ({gn.get('own_flow_estimate_s', 0):.0f} s against {gn.get('elmer_flow_s', 0):.0f} s), the same answer;</li>
<li style="font-size:17px">but {gn.get('peak_rss_mb', 0) / 1024:.1f} GB, growing to ≈ 15–30 GB for a real board's air box (Elmer: 0.75–1.6 GB).
<b>Elmer stays for the flow.</b></li>
</ul>
<p><b>Regression check:</b> {n_same} of {len(regrows)} identical. Reference boards solved by main and by this work,
same mesh, both solvers: every temperature to 0.0 K. Ordinary solves are unchanged.</p>
</div></div>""")

Aw = R.get("A", [])
fine = [r for r in Aw if r["near_mm"] == min(x["near_mm"] for x in Aw)] if Aw else []
JP = (R.get("J") or {}).get("plate", [])
H_ = R.get("H", [])
D_ = R.get("D", [])
E_ = {e["U"]: e for e in R.get("E", []) if "effect_pct_of_rise" in e}
C_ = sorted(R.get("C", []), key=lambda r: r["h_scale"])
ct = [r["loop"]["metrics"]["Tmax"] for r in C_]
reg_ok = n_same == len(regrows) and regrows
rows_cmp = [
    ("A · plate, local h", "textbook (Nu = 0.453 Re<sup>½</sup> Pr<sup>⅓</sup>)",
     f"{f1(min(r['flux_err_pct']['mean'] for r in Aw), 1)} … {pm(max(r['flux_err_pct']['mean'] for r in Aw), 1)} % (3 meshes, 1–5 m/s)" if Aw else "–", "pass"),
    ("J · plate, mean h", "textbook, energy-conserving air",
     f"{f1(min(p['cons']['hbar_err'] for p in JP), 1)} … {pm(max(p['cons']['hbar_err'] for p in JP), 1)} %" if JP else "–", "pass"),
    ("B · loop vs one coupled run", "Elmer, air + block together", f"within {max(lc):.1f} % of the rise (0.1–2 m/s, both solvers, both air forms)" if lc else "–", "pass"),
    ("C · starting h", "0.1×, 1×, 10× the textbook", f"same Tmax within {100 * (max(ct) - min(ct)) / (sum(ct) / len(ct) - 25):.2f} % of the rise" if ct else "–", "pass"),
    ("D · tile size", "coupled run", f"{', '.join(pm(d['err_pct_of_rise'], 2) for d in sorted(D_, key=lambda d: d['tile_mm']))} % (1.5 / 3 / 6 mm)" if D_ else "–", "pass"),
    ("E · leaving out buoyancy", "coupled run with buoyancy", " / ".join(f"{abs(E_[u]['effect_pct_of_rise']):.2f} % at {u:g} m/s" for u in sorted(E_, reverse=True)), "note: < 0.3 m/s"),
    ("F, H · mesh", "refinement, surface cells", "answer moves ≈ 3–7 % of the rise; loop stays < 1 %", "note"),
    ("I · boundary-layer prisms", "plain air mesh", "flow loses 2 % of its mass when split into tets", "not used"),
    ("J · air energy balance", "heat the board gives", "within 0.4 % at every plane (was +12 … +32 %)", "pass"),
    ("K · TI AN-1520, fan", "measured θJA (Table 2)",
     f"{pm(min(fan), 1)} … {pm(max(fan), 1)} % (long side); short side " + " / ".join(pm(x, 1) for x in short) + " %" if fan else "–", "pass"),
    ("K · textbook h, no loop", "measured θJA",
     (lambda o, s_: f"one h {pm(min(o), 1)} … {pm(max(o), 1)} %; package's own h {pm(min(s_), 1)} … {pm(max(s_), 1)} %")(
         [100 * (t["theta_ja"] / t["measured"] - 1) for t in R.get("K_textbook", []) if t["variant"] == "one"] or [0],
         [100 * (t["theta_ja"] / t["measured"] - 1) for t in R.get("K_textbook", []) if t["variant"] == "surface"] or [0]),
     "note"),
    ("4-layer buck DC-DC board · one textbook h", "the loop (no measurement)", "parts 3–4 K cooler (8–13 % of the rise); parts' own h 9–15 K", "note"),
    ("K · TI AN-1520, still air", "measured θJA", "−5.9 / −6.2 % at 1 W (2 W study: within 2 %)", "note"),
    ("6 · buoyant loop (block)", "one coupled buoyant run", "within 1.09 / 0.44 / 0.50 % of the rise at 0.5 / 0.1 / 0 m/s", "pass"),
    ("6 · still air vs correlations", "natural.py (block, the 4-layer buck DC-DC board)", "h 0.24–0.59× on top faces, box-independent; the 4-layer buck DC-DC board Q2 99.7 against 83.9 °C", "note"),
    ("Regression", "main, same mesh", f"{n_same} / {len(regrows)} identical", "pass" if reg_ok else "check"),
]
vc = {"pass": "#15803d", "note": "#b45309", "not used": "#667085", "check": "#dc2626"}
tb = "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td style='color:{vc[d.split(':')[0]]}; font-weight:700; white-space:nowrap'>{d}</td></tr>"
             for a, b, c, d in rows_cmp)
CMP = make(f"""<div class="kicker">How we compare</div><h1>Every check in one table</h1>
<table class="t small cmp" style="font-size:12.5px"><tr><th>check</th><th>against</th><th>result</th><th></th></tr>{tb}</table>""")

issues = [
    ("Still air from rest (6)", "steady flow solve diverged (3 m/s) or stalled; UMFPACK out of memory", "pseudo-time steps (BDF1, 0.25 s)", "fixed"),
    ("An initial updraft kept (6)", "0.05 m/s stayed as a draft through the open box; block 5 K cool", "removed; found by face flows", "fixed"),
    ("Air below the inlet (4c)", "≤ 2.5 K in thin layers; 0.6 % of the air > 0.5 K",
     "colours from the inlet + a note; heat balance exact", "open"),
    ("Board faces > air tiles (4)", "board gave the air ≈ 8 % too much heat; parts 2 K low",
     "h scaled by A_air / A_board; re-run", "fixed"),
    ("No-slip missing in the loop's flow", "air flowed through the board (34 °C, not 44)", "fixed (the air energy check caught it)", "fixed"),
    ("Air over-heated (convective form)", "air behind hot parts 12–32 % too warm", "energy-conserving form, the default", "fixed"),
    ("Newton stalled in the flow", "18 min with no output", "Picard only + a stall watchdog", "fixed"),
    ("The flow never settles < 0.1 %", "unsteady wake behind tall parts", "stop at 0.2 %, iterations recorded per run", "handled"),
    ("Boundary-layer prisms", "split into tets: 2 % of the air's mass lost", "not used; native prisms are a follow-up", "open"),
    ("Tile temperatures lost", "first AN-1520 points used flat-plate h", "surface ids rewritten; guard; re-run", "fixed"),
    ("AN-1520: absolute STEP path", "builds only in the original checkout", "worked around in the script", "open"),
    ("Still air on AN-1520: natural −9…−11 %", "the correlations read cool (fixed h at the right rise −6 %)", "the buoyant simulation +7.0 / −0.5 %", "noted"),
]
ic = {"fixed": "#15803d", "handled": "#15803d", "noted": "#667085", "open": "#b45309"}
ti = "".join(f"<tr><td><b>{a}</b></td><td>{b}</td><td>{c}</td><td style='color:{ic[d]}; font-weight:700'>{d}</td></tr>" for a, b, c, d in issues)
ISS = make(f"""<div class="kicker">Issues found</div><h1>What went wrong on the way, and what was done</h1>
<table class="t small cmp" style="font-size:13px"><tr><th>issue</th><th>effect</th><th>what was done</th><th></th></tr>{ti}</table>""")

LEFT = make(f"""<div class="kicker">What is left</div><h1>Next phases and follow-ups</h1>
<div class="cols"><div>
<p><b>Planned phases</b></p>
<ul>
<li><b>7 · Transient (next):</b> warm-up and pulsed loads (heat capacity, time steps, the own solver's matrix factored once); a part's Zth(t) against its datasheet curve.</li>
</ul></div><div>
<p><b>Follow-ups</b></p>
<ul>
<li style="font-size:18px">Share the air mesh and flow cache between projects (boards with the same outline re-solve today).</li>
<li style="font-size:18px">Make the AN-1520 projects' 3D-model path relative, so they build in any checkout.</li>
<li style="font-size:18px">A cold plate together with a fan.</li>
<li style="font-size:18px">The flow without Elmer: buoyancy with the SPARTA flow (stage B), then the default solver; the 0.3 K discretisation gap to Elmer (τ per integration point); a turbulence model that leaves laminar boundary layers alone (shedding wakes behind tall parts).</li>
<li style="font-size:18px">Native boundary-layer prisms, if the 3–7 % mesh uncertainty needs to come down.</li>
<li style="font-size:18px">The natural-convection correlations on small boards: still air with buoyancy reads 15 K above them on the 4-layer buck DC-DC board (block: h 0.24–0.59× theirs). On AN-1520, measured: buoyant simulation +7.0 / −0.5 %, natural −11 / −9 %; over 22 measured boards natural averages +3 % (mean error 11 %). A measured small, crowded board would decide the 4-layer buck DC-DC board.</li>
</ul></div></div>""")

DEC = make(f"""<div class="kicker">Decisions</div><h1>For you to decide</h1>
<ul class="big">
<li><b>Merged:</b> phases 1–5 are on main (#26 → #27 → #29 → #30 → #31 → #33); <code>local_check.py</code> and TESTING.md test them on your machine.</li>
<li><b>Next:</b> phase 7 (transient), or a follow-up first: the natural-convection correlations on small boards (still air reads 15 K above them on the 4-layer buck DC-DC board), shared cache, cold plate + fan.</li>
<li><b>The SPARTA airflow solver:</b> make it the default once buoyancy runs on it? It is faster than Elmer and refuses unsettled flows; Elmer stays for users without SPARTA.</li>
<li><b>Still air:</b> natural convection against 22 measured boards: +3 % on average, mean error 11 %, as good as hand-set h; the board's h on small faces was worse (15 %), so it stays as is. AN-1520's −11 % is that set's. The buoyant simulation (+7.0 / −0.5 % on AN-1520) on more measured boards?</li>
</ul>""")
BTX = R.get("buck_textbook") or {}
if BTX:
    T0b = BTX["T_in_C"]
    rowsB = ""
    for r_ in BTX["loop"]["sources"]:
        s0, t1, ts, tl = (BTX["still"]["sources"][r_], BTX["textbook"]["one"]["sources"][r_],
                          BTX["textbook"]["surface"]["sources"][r_], BTX["loop"]["sources"][r_])
        rowsB += (f"<tr><td>{r_}</td><td>{s0:.1f}</td><td>{t1:.1f}</td><td>{ts:.1f}</td><td><b>{tl:.1f}</b></td>"
                  f"<td style='white-space:nowrap'>{t1 - tl:+.1f} K <span style='color:#667085'>({pm(100 * ((t1 - T0b) / (tl - T0b) - 1), 0)} %)</span></td></tr>")
    BT_ = make(f"""<div class="kicker">Phase 3 · textbook h or the loop · a board with tall parts</div><h1>The 4-layer buck DC-DC board at 2 m/s: one textbook h runs cool</h1>
{img("board4l_textbook.png", "width:100%; max-height:300px; object-fit:contain")}
<div class="cols" style="grid-template-columns: 1fr 1fr; margin-top:6px"><div>
<table class="t small" style="font-size:14px"><tr><th>part</th><th>still air</th><th>one textbook h</th><th>parts' own h</th><th>loop</th><th>one h − loop</th></tr>{rowsB}</table>
<p class="cap" style="font-size:12.5px">Hottest point, °C; the % is of the rise above the air. No measurement for this board.</p></div><div>
<ul style="margin:0">
<li style="font-size:15px"><b>One textbook h ({BTX['h_board']:.1f} W/m²K) makes every part 3–4 K cooler than the loop</b> (8–13 % of the rise); the parts' own h, 9–15 K.</li>
<li style="font-size:15px">The loop finds less: the board top 20, the parts 7–24 W/m²K (textbook 53–93). The parts sit low in the board's slow near-wall air,
and Q1, Q2 and U1 are in L4's wake.</li>
<li style="font-size:15px">On AN-1520 (a flat board, one low package) one h was as good as the loop; here it is optimistic. The loop needs no guess.</li>
</ul></div></div>""")
FZ = (R.get("frozen_check") or {}).get("rows", [])
fzmax = max([abs(v) for r_ in FZ for v in r_["diff_K"].values()] or [0])
fzpct = max([abs(v) for r_ in FZ for v in r_["diff_pct_rise"].values()] or [0])
M3_ = make(f"""<div class="kicker">Phase 4b · in the tool</div><h1>Three ways to model a fan, and how to choose</h1>
<table class="t small" style="font-size:15px"><tr><th>method</th><th>what it does</th><th>cost (the 4-layer buck DC-DC board)</th><th>when it holds</th><th>evidence</th></tr>
<tr><td><b>Quick: forced + natural</b></td><td>per face the flat-plate h (0.664 Re<sup>½</sup>Pr<sup>⅓</sup>k/L over the board's length) blended with its natural convection, (h<sub>N</sub>³ + h<sub>F</sub>³)<sup>⅓</sup>; a normal solve, every study works</td>
<td>2–4 solves, ≈ 30 s</td><td>flat boards, parts within the slow air near the board; slow fans down to 0 m/s</td><td>AN-1520 −0.4 … −3.3 % of measured; equals natural convection at 0 m/s; the 4-layer buck DC-DC board parts 4–6 K cool at 2 m/s</td></tr>
<tr><td><b>Airflow simulation</b></td><td>the flow around the part boxes, then board and air in turn per 3 mm tile</td>
<td>flow once 8.5 min (cached), then 4 rounds ≈ 2.5 min</td><td>any board, wakes behind tall parts included (laminar, no buoyancy)</td><td>AN-1520 within 1.1 %; matches one coupled run within 1 %</td></tr>
<tr><td><b>Saved h</b></td><td>each tile keeps the h a simulation found, air at the inlet temperature</td>
<td>two solves, ≈ 1 min, no flow or air solve</td><td>same box and speed; powers and materials changed</td><td>within {fzmax:.1f} K ({fzpct:.1f} % of the rise) of full loops: 0.5× / 2× power, Q2 ×2, L4 off</td></tr></table>
<div class="cols" style="margin-top:14px"><div>
<p style="font-size:18px"><b>The tall-part check</b> (shown on the card): a heat source is tall when it rises above the board's slow near-wall air,
δ = 5 x / √Re<sub>x</sub> at its upstream face; the parts behind it are in its wake.</p></div><div>
<ul style="margin:0">
<li style="font-size:16px">The 4-layer buck DC-DC board, 2 m/s: <b>L4</b> 4.05 mm &gt; δ 1.56 mm; U1, Q1, Q2 in its wake → the quick method warns, and reads 4–6 K cool there.</li>
<li style="font-size:16px">AN-1520: package 1.25 mm &lt; δ 2.5–3.9 mm → no warning, and one h matched the measurement.</li>
<li style="font-size:16px">Parts in the air's way count too: J1 and J2 (9 mm) at the 4-layer buck DC-DC board's leading edge are flagged with their wakes.</li>
</ul></div></div>""")
AIR_ = make(f"""<div class="kicker">Phase 4c · in the tool</div><h1>The air mesh, and the air around the board</h1>
<div class="cols" style="grid-template-columns: 1fr 1fr 1fr; gap:14px">
<div>{img("ui_air_mesh.png", "width:100%")}<p class="cap"><b>Mesh › 3D, air mesh:</b> the board and the air box are meshed together in the
Mesh step. Grey: the box walls; teal: the board's faces; orange: the parts' (0.2 mm cells); blue: a cut through the volume.</p></div>
<div>{img("ui_air_section.png", "width:100%")}<p class="cap"><b>Results › 3D, air section along the flow through Q2:</b> the warm plume trails
downstream; arrows: the air's direction. The air at the inlet temperature is nearly see-through.</p></div>
<div>{img("ui_air_level.png", "width:100%")}<p class="cap"><b>A level 1 mm above the board:</b> the warm layer over the board and the wake
behind it. Hover gives the air's temperature or speed.</p></div></div>
<p class="cap">The case keeps the air's temperature from the loop's last round. The stabilised air solve dips up to 2.5 K below the inlet in thin
layers (0.6 % of the air by more than 0.5 K); the heat balance is exact, and the colours start at the inlet.</p>""")
LSD = R.get("low_speed") or {}
LS_ = None
if LSD.get("rows"):
    _rows = sorted(LSD["rows"], key=lambda r: -r["U"])
    _nat = LSD["natural"]["sources"]
    _hot = max(_nat, key=lambda k: _nat[k])
    _cells = "".join(
        f"<tr><td>{r['U']:g}</td><td>{'–' if r.get('Ri') is None else format(r['Ri'], '.2f')}</td>"
        f"<td>{r['simulation']['sources'][_hot]:.1f}</td><td>{r['quick']['sources'][_hot]:.1f}</td>"
        f"<td>{r['mixed']['sources'][_hot]:.1f}</td><td>{_nat[_hot]:.1f}</td></tr>" for r in _rows)
    LS_ = make(f"""<div class="kicker">Slowing the fan · 2 → 0 m/s</div><h1>Below about 0.5 m/s the air rises on its own</h1>
<div class="cols" style="grid-template-columns: 1.35fr 0.65fr"><div>{img("low_speed.png", "width:100%")}
<p class="cap">The 4-layer buck DC-DC board, air from −x. Shaded: Ri = Gr/Re² ≥ 1, buoyancy stronger than the fan. Natural convection (dashed) is the calculations
with no fan; the mixed blend is (h<sub>F</sub>³ + h<sub>N</sub>³)<sup>⅓</sup> per surface (Churchill–Usagi).</p></div><div>
<table class="t small" style="font-size:13.5px"><tr><th>m/s</th><th>Ri</th><th>simulation</th><th>one h</th><th>mixed</th><th>natural</th></tr>{_cells}</table>
<p class="cap" style="font-size:13px">{_hot}, hottest point °C. The airflow simulation leaves out buoyancy: as the fan stops it keeps the
air still and reads too hot; one textbook h goes to zero (radiation only); the mixed blend tends to natural convection.</p>
<p class="cap" style="font-size:13px"><b>Decided then:</b> the quick method is the mixed blend; the simulation warns above Ri ≈ 0.2.
<b>Phase 6 since</b> (purple): with buoyancy the simulation is unchanged down to 0.25 m/s and comes down to about 100 °C in still air, still
about 15 K above natural convection: the correlations read cool on small boards. On AN-1520's measured boards the buoyant simulation is within 7 %, natural convection 9–11 % low.</p></div></div>""")
OBC = R.get("obstacles_check") or {}
OB_ = None
if OBC:
    _w, _n = OBC["with_"], OBC["without"]
    _refs = list(_n["sources"])
    _trow = "".join(f"<tr><td>{r}</td><td>{_n['sources'][r]:.2f}</td><td>{_w['sources'][r]:.2f}</td>"
                    f"<td>{(_n['faces'].get(r) or {}).get('h', 0):.1f} → {(_w['faces'].get(r) or {}).get('h', 0):.1f}</td></tr>" for r in _refs)
    _olist = ", ".join(f"{o['ref']} {o['height_mm']:.1f} mm" + (" (bottom)" if o["side"] == "bottom" else "") for o in OBC["obstacles"])
    OB_ = make(f"""<div class="kicker">Phase 4d · parts in the air's way</div><h1>Tall parts that make no heat still steer the air</h1>
<div class="cols" style="grid-template-columns: 1.1fr 0.9fr"><div>{img("ui_obstacles_level_speed.png", "width:100%; max-height:430px; object-fit:contain")}
<p class="cap">The 4-layer buck DC-DC board at 2 m/s, the air's speed 2 mm above the board; grey: the obstacles ({_olist}).</p></div><div>
<table class="t small" style="font-size:14px"><tr><th>part</th><th>Tmax without</th><th>Tmax with</th><th>h W/m²K</th></tr>{_trow}</table>
<ul style="margin-top:10px">
<li style="font-size:15px">Footprints with a 3D model, not heat sources, taller than 2 mm: solid, no-slip boxes in the air, no heat; the board under them gets no air.</li>
<li style="font-size:15px">J1 and J2 speed the air up between them and onto U1 and Q2 (h ×2 and ×1.5), yet the parts' Tmax moves ≤ 0.22 K: they cool mostly through the board.</li>
<li style="font-size:15px">Cost: 1.10 M air tets against 0.86 M (near-size cells on obstacles; the 0.2 mm cells gave 2.3 M).</li>
</ul></div></div>""")
LCK = R.get("L") or {}
BZR = R.get("buoyancy_buck") or {}
BZ_ = None
if LCK.get("still") and BZR.get("rows"):
    _lr = ""
    for k, lab in (("fan_0.5", "0.5 m/s"), ("fan_0.1", "0.1 m/s"), ("still", "still air")):
        c = LCK.get(k)
        if not c or not c.get("coupled"):
            continue
        _lr += (f"<tr><td>{lab}</td><td>{c['coupled']['metrics']['Tmax']:.2f}</td><td>{c['loop']['metrics']['Tmax']:.2f}</td>"
                f"<td>{c['err_pct_of_rise']:+.2f} %</td><td>{c['loop']['rounds']}</td></tr>")
    _bz = {r["U"]: r for r in BZR["rows"]}
    _br = "".join(f"<tr><td>{u:g}</td><td>{_bz[u]['sources']['Q2']:.1f}</td><td>{(_bz[u].get('without_buoyancy') or {}).get('Q2', float('nan')):.1f}</td></tr>"
                  for u in sorted(_bz, reverse=True))
    _nat = (BZR.get("natural") or {}).get("sources", {}).get("Q2")
    _bv = R.get("buoyancy_buck_vertical") or {}
    _bvn = R.get("buoyancy_buck_vertical_off_same_box") or {}
    _vq = {(r["U"], r.get("inlet")): r["sources"]["Q2"] for r in _bv.get("rows", [])}
    _vqn = {(r["U"], r.get("inlet")): r["sources"]["Q2"] for r in _bvn.get("rows", [])}
    _vnat = (_bv.get("natural") or {}).get("sources", {}).get("Q2")
    _vert = ""
    _kb = {k["board"]: 100 * (k["theta_ja"] / k["measured"] - 1) for k in R.get("K", []) if k["condition"] == "still, buoyant simulation"}
    _k_i, _k_j = _kb.get("ideal", float("nan")), _kb.get("jedec_mod", float("nan"))
    if (0.0, "-y") in _vq and (0.25, "-y") in _vq and (0.25, "-y") in _vqn and _vnat:
        _vert = (f'<li style="font-size:14.5px"><b>Standing:</b> blowing up at 0.25 m/s, buoyancy takes '
                 f'{_vqn[(0.25, "-y")] - _vq[(0.25, "-y")]:.1f} K off Q2 (0.1 K flat); still air Q2 {_vq[(0.0, "-y")]:.1f} °C, '
                 f'{_vq[(0.0, "-y")] - _vnat:.1f} K above the vertical correlations.'
                 + (f' Blowing down it adds {_vq[(0.25, "+y")] - _vqn[(0.25, "+y")]:.1f} K, hotter than still air.'
                    if (0.25, "+y") in _vq and (0.25, "+y") in _vqn else '') + '</li>')
    BZ_ = make(f"""<div class="kicker">Phase 6 · buoyancy</div><h1>Still air and slow fans: the warm air rises</h1>
<div class="cols" style="grid-template-columns: 1fr 1fr"><div>
<ul>
<li style="font-size:15px"><b>Each round:</b> Elmer solves the air's flow and temperature together (Boussinesq), the tiles at the board's temperatures, restarting from the last round; the tile heats from the energy-conserving air solve, as before.</li>
<li style="font-size:15px"><b>Still air:</b> every face of the box open; pseudo-time steps (the steady solve from rest diverged or stalled, and at 0.1 m/s on the 4-layer buck DC-DC board); no initial updraft (it stayed as a draft).</li>
</ul>
<table class="t small" style="font-size:13.5px"><tr><th>block</th><th>coupled °C</th><th>loop °C</th><th>of the rise</th><th>rounds</th></tr>{_lr}</table>
<p class="cap">The study's block against one coupled buoyant run of air, board and block; a 2.5× larger still-air box changes nothing.</p>
</div><div>
<table class="t small" style="font-size:13.5px"><tr><th>4-layer buck DC-DC board, m/s</th><th>Q2 with buoyancy</th><th>without</th></tr>{_br}</table>
<ul style="margin-top:8px">
<li style="font-size:14.5px">Down to 0.25 m/s buoyancy changes almost nothing on a flat board (+0.3 K at 2 m/s, same box); in still air it takes 27 K off.</li>
<li style="font-size:14.5px"><b>Still air reads about 15 K above the natural-convection correlations</b> (Q2 {_nat if _nat is not None else 83.9:.1f} °C): the simulated h on the block's top faces is 0.24–0.59× theirs. On AN-1520, measured: θJA {_k_i:+.1f} / {_k_j:+.1f} % with buoyancy, natural convection −11 / −9 %.</li>
{_vert}
<li style="font-size:14.5px">Cost: 30–110 min a case on the 4-layer buck DC-DC board (0.9 M air tets), several times the forced run.</li>
</ul></div></div>""")
UI_ = make(f"""<div class="kicker">Phase 4 · in the tool</div><h1>Forced air in the browser</h1>
<div class="cols" style="grid-template-columns: 1fr 1fr 1fr; gap:14px">
<div>{img("ui_card.png", "width:100%")}<p class="cap"><b>Boundary conditions › Forced air (fan):</b> the side the air comes in from, the speed
(m/s, or a fan's CFM), open air or a duct; the box's size and flow from the board.</p></div>
<div>{img("ui_box.png", "width:100%")}<p class="cap"><b>Mesh › 3D:</b> the air box (dashed), the inlet face and the flow's direction around
the board.</p></div>
<div>{img("ui_results.png", "width:100%")}<p class="cap"><b>Results › Forced air:</b> rounds, the heat into the air and by radiation, the outlet air's
rise, per round and per face; the h map shows each tile.</p></div></div>
<p class="cap">Run: mesh if needed, the flow once (cached), then board and air in turn; Stop and the memory guard work. General study only.</p>""")
# ------------------------------------------------------------------ still air: every method side by side
SAM = R.get("still_air_methods") or {}
SA_ = None
if SAM.get("an1520_ideal") and SAM.get("an1520_jedec_mod") and SAM.get("board4l"):
    _ai, _aj, _bs = SAM["an1520_ideal"], SAM["an1520_jedec_mod"], SAM["board4l"]
    _labels = [("fixed", "Fixed h"), ("natural", "Natural from the solved temperature"), ("quick", "Quick at 0 m/s (forced + natural)"),
               ("buoyant", "Airflow simulation with buoyancy"), ("saved", "Saved h from it"),
               ("simulation_no_buoyancy", "Airflow simulation, no buoyancy (refused at 0 m/s)")]

    def _th(rec, m):
        v = (rec["methods"].get(m) or {}).get("theta_ja")
        return "–" if v is None else f"{v:.2f} <span style='color:#667085'>({100 * (v / rec['measured'] - 1):+.1f} %)</span>"

    def _q2(m):
        v = ((_bs["methods"].get(m) or {}).get("T_max_C") or {}).get("Q2")
        return "–" if v is None else f"{v:.1f}"
    _fx = (_bs["methods"].get("fixed") or {}).get("h")
    _rows = "".join(f"<tr><td>{lab}{' (AN-1520: 7.18 / 3.59; the 4-layer buck DC-DC board: ' + format(_fx, 'g') + ' W/m²K)' if m == 'fixed' and _fx else ''}</td>"
                    f"<td>{_th(_ai, m)}</td><td>{_th(_aj, m)}</td><td>{_q2(m)}</td></tr>" for m, lab in _labels)
    SA_ = make(f"""<div class="kicker">Phase 6 · still air</div><h1>Still air: every method side by side</h1>
<table class="t small" style="font-size:14px"><tr><th>method</th><th>AN-1520 Ideal θJA °C/W</th><th>AN-1520 mod. JEDEC θJA</th><th>4-layer buck DC-DC board, Q2 °C</th></tr>
<tr><td><b>Measured</b></td><td><b>{_ai['measured']}</b></td><td><b>{_aj['measured']}</b></td><td>–</td></tr>{_rows}</table>
<ul style="margin-top:10px">
<li style="font-size:15px"><b>On these two measured boards the buoyant simulation is the closest</b>; natural convection reads 9–11 % low here, though +3 % on average over 22 measured boards (case_studies/natural_check). Quick at 0 m/s is natural convection.</li>
<li style="font-size:15px">The correlations get the copper's worth right (Ideal − JEDEC 5.3–5.8 °C/W against 5.7); the simulation, 3.7.</li>
<li style="font-size:15px"><b>Saved h</b> reproduces the buoyant run in one solve (20–50 s instead of 3 h): natural for a first look, the buoyant simulation when it matters, then saved h for small changes.</li>
</ul>""")
# ---- 6b: the flow without Elmer
FS = R.get("flow_sparta") or {}
FU = R.get("flow_unsteady") or {}
FS1 = FS2 = None
if FS.get("block") and FS.get("board"):
    _bk = {(b["mesh"], b["U"]): b for b in FS["block"]}
    _rows = "".join(f"<tr><td>block, {m}, {u:g} m/s</td><td>{_bk[(m, u)]['own_s']:.0f} s</td><td>{_bk[(m, u)]['elmer_s']:.0f} s</td>"
                    f"<td>{100 * _bk[(m, u)]['vel_rms_over_U']:.2f} %</td><td>{_bk[(m, u)]['own_peak_mb'] / 1024:.2f} GB</td></tr>"
                    for (m, u) in _bk)
    _b = FS["board"]
    _rows += (f"<tr><td><b>The 4-layer buck DC-DC board, 2 m/s, obstacles off</b> (0.86 M tets)</td><td><b>{_b['own']['flow_s']:.0f} s</b></td>"
              f"<td>{_b['elmer']['flow_s']:.0f} s</td><td>–</td><td>{_b['own']['peak_gb']:.1f} GB (Elmer {_b['elmer']['peak_gb']:.1f})</td></tr>")
    _src = "".join(f"<tr><td>{k}</td><td>{_b['own']['sources'][k]:.2f}</td><td>{_b['elmer']['sources'][k]:.2f}</td>"
                   f"<td>{_b['own']['sources'][k] - _b['elmer']['sources'][k]:+.2f}</td></tr>" for k in _b["own"]["sources"])
    FS1 = make(f"""<div class="kicker">Phase 6b · the flow without Elmer</div><h1>Our own flow solver: faster than Elmer, same temperatures</h1>
<div class="cols" style="grid-template-columns: 1.25fr 0.75fr"><div>
<table class="t small" style="font-size:14px"><tr><th>case</th><th>ours (SPARTA)</th><th>Elmer</th><th>velocity vs Elmer</th><th>peak memory</th></tr>{_rows}</table>
<ul style="margin-top:10px">
<li style="font-size:15px"><b>Elmer's equations</b> (SUPG/PSPG, Franca–Frey τ, div-div, stress form), our assembly; FGMRES with a block preconditioner:
one SPARTA LU of the momentum operator shared by u, v, w, and a SIMPLEC Schur complement (LDLᵀ). The coupled system is never factored (that needed 15–30 GB).</li>
<li style="font-size:15px"><b>The stop:</b> a 1 % change of the velocity field puts the 4-layer buck DC-DC board's parts within 0.09 K of a converged flow. Elmer's usual stop (its solution's <i>norm</i>) leaves 0.17 K.</li>
<li style="font-size:15px">Settings › Experimental › <i>Airflow solver</i>. On Apple's GPU when SPARTA has one.</li>
</ul></div><div>
<table class="t small" style="font-size:15px"><tr><th>The 4-layer buck DC-DC board loop</th><th>our flow</th><th>Elmer's</th><th>Δ K</th></tr>{_src}</table>
<p class="cap">The board ↔ air loop on each flow; energy balanced exactly. About 0.3 K between the two <i>converged</i> flows is discretisation (τ per element here, per integration point in Elmer).</p>
</div></div>""")
_on = FS.get("obstacles_on") or {}
FL_ = R.get("flow_lvel") or {}
FS3 = None
if _on:
    _it = _on["loop_Tmax_on_iterates"]
    _lab = {"elmer_flow": "Elmer's flow (its loose stop)", "relax07_step12": "relaxation 0.7, step 12", "relax07_step24": "relaxation 0.7, step 24",
            "cfl10_step15": "pseudo-time CFL 10, step 15", "cfl10_step25": "pseudo-time CFL 10, step 25"}
    _r2 = "".join(f"<tr><td>{_lab[k]}</td>" + "".join(f"<td>{_it[k][p]:.1f}</td>" for p in ("U1", "L4", "Q1", "Q2")) + "</tr>"
                  for k in _lab if k in _it)
    _ta = (FU.get("board4l_obstacles_on") or {})
    FS2 = make(f"""<div class="kicker">Phase 6b · unsteady wakes</div><h1>Tall parts shed eddies: there is no steady laminar flow</h1>
<div class="cols" style="grid-template-columns: 1fr 1fr"><div>
<table class="t small" style="font-size:14px"><tr><th>The 4-layer buck DC-DC board, obstacles on, 2 m/s</th><th>U1</th><th>L4</th><th>Q1</th><th>Q2 °C</th></tr>{_r2}</table>
<p class="cap">The loop on each flow. With C1 (10.5 mm), J1 and J2 (9 mm) in the air's way no steady iteration settled in 20–30 steps
(Picard ± Anderson, relaxation, pseudo-time, averaging): the iterates wander and the parts read 2–3 K cool on them. Elmer's flow "finishes" only on its loose norm stop.</p>
</div><div><ul>
<li style="font-size:15px"><b>A flow that does not settle is an error now</b>, not a result: no results, nothing cached; the Run step says why and what to try (both solvers, buoyant rounds too).</li>
<li style="font-size:15px"><b>Solving it in time and averaging</b> (one implicit Oseen solve a step, 0.56 ms steps): exact where a steady flow exists (block: the mean = steady within 0.07 % of U),
but on the 4-layer buck DC-DC board the mean still wandered after {_ta.get('air_ms', 371)} ms of air ({_ta.get('seconds', 4435) / 60:.0f} min): the halves {100 * _ta.get('halves_diff', 0.087):.1f} % apart, the board-top heat 4–5 %. About 1 s of air (≈ 3 h) would be needed: set aside, in the code, off.</li>
<li style="font-size:15px"><b>Elmer's snapshot</b> differs from that mean by up to 11 % in a surface's heat (L4).</li>
</ul></div></div>""")
    _K = {k["condition"]: k for k in R.get("K", []) if k["board"] == "ideal"}
    def _kc(c):
        k = _K.get(c)
        return "–" if not k else f"{k['theta_ja']:.2f} <span style='color:#667085;font-size:12px'>{pm(100 * (k['theta_ja'] / k['measured'] - 1))} %</span>"
    _off = FL_.get("obstacles_off") or {}
    _onl = FL_.get("obstacles_on") or {}
    def _offq(k):
        v = (_off.get(k) or {}).get("Q2")
        return "–" if v is None else f"{v:.1f}" + ("" if k == "laminar" else f" ({v - _off['laminar']['Q2']:+.1f} K)")
    _rows3 = [("laminar (SPARTA)", "laminar", "laminar", "no steady flow"),
              ("wake-only LVEL, c = 1", "lvel-wake, c 1", "wake_c1", "stalls at 3.5 %"),
              ("wake-only LVEL, c = 0.5", "lvel-wake, c 0.5", None, "stalls at 2.0 %"),
              ("wake-only LVEL, c = 0.25", "lvel-wake, c 0.25", "wake_c025", "levels off at 1.2 %"),
              ("plain LVEL", "lvel", "lvel", "settles: Q2 {:.1f}".format(((_onl.get('lvel') or {}).get('Q2') or 0)))]
    _t3 = "".join(f"<tr><td>{lab}</td><td>{_kc(f'200 LFPM -y (sparta, {c})')}</td><td>{_kc(f'400 LFPM -y (sparta, {c})')}</td>"
                  f"<td>{_offq(o) if o else '–'}</td><td>{on}</td></tr>" for lab, c, o, on in _rows3)
    FS3 = make(f"""<div class="kicker">Phase 6b · turbulence</div><h1>LVEL settles the shedding wakes, but reads cool</h1>
<table class="t small" style="font-size:14px"><tr><th>model</th><th>TI AN-1520 Ideal, 200 LFPM<br>θJA °C/W (measured 18.3)</th><th>400 LFPM<br>(measured 16.8)</th>
<th>The 4-layer buck DC-DC board obstacles off<br>Q2 °C</th><th>The 4-layer buck DC-DC board obstacles on</th></tr>{_t3}</table>
<ul style="margin-top:10px">
<li style="font-size:15px"><b>LVEL</b> (the algebraic model of electronics-cooling codes): an eddy viscosity from each point's distance to the nearest wall and its speed (Spalding's law of the wall); the air's conductivity rises with it.
It needed ν<sub>t</sub> under-relaxed and a fresh start. It also mixes the boundary layers on the board, which are laminar at these speeds (Re ≈ 10⁴): too cool.</li>
<li style="font-size:15px"><b>Wake-only</b> keeps it out of the laminar layers (cut-off c·δ). Large c stays right on the flat measured board but the obstacles-on flow stalls; small c settles it only by cooling the board itself by several K.</li>
<li style="font-size:15px"><b>Decision:</b> the tool stays laminar and stops with a clear message when the flow won't settle (leave the tallest obstacles out, the quick method, or opt into LVEL: Forced air › Turbulence, labelled as reading cool).</li>
</ul>""")
# ---- 6b: LVEL, the cut-off c, and the verdict (illustrations)
def _scene(lvel: bool) -> str:
    """The board with a tall part in the fan's air: eddies shed behind it
    (laminar), or the eddy viscosity's wash and a smooth wake (LVEL)."""
    gid = "nutw" if lvel else "nutn"
    out = [f'<svg viewBox="0 0 600 300" style="width:100%;height:auto;display:block" font-family="Inter, sans-serif">',
           f'<defs><linearGradient id="{gid}" x1="0" y1="1" x2="0" y2="0">'
           '<stop offset="0" stop-color="#7c3aed" stop-opacity="0"/><stop offset="0.35" stop-color="#7c3aed" stop-opacity="0.18"/>'
           '<stop offset="1" stop-color="#7c3aed" stop-opacity="0.42"/></linearGradient>'
           '<marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
           '<path d="M0 0L10 5L0 10z" fill="#0f766e"/></marker>'
           '<marker id="ahk" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4.5" markerHeight="4.5" orient="auto">'
           '<path d="M0 0L10 5L0 10z" fill="#344054"/></marker></defs>',
           '<rect x="0" y="0" width="600" height="300" rx="10" fill="#f8fafc" stroke="#e4e7ec"/>']
    if lvel:
        out.append(f'<rect x="20" y="20" width="560" height="200" fill="url(#{gid})"/>')
        # the eddy viscosity is low near the part too: a pale halo around it
        out.append('<rect x="186" y="106" width="78" height="114" rx="14" fill="#f8fafc" opacity="0.75"/>')
    # fan air
    for y in (70, 125, 180):
        out.append(f'<line x1="22" y1="{y}" x2="80" y2="{y}" stroke="#0f766e" stroke-width="3" marker-end="url(#ah)"/>')
    out.append('<text x="24" y="52" fill="#0f766e" font-size="15">fan air</text>')
    # boundary layer along the board
    out.append('<rect x="20" y="214" width="560" height="10" fill="#bfdbfe" opacity="0.9"/>')
    # board and the tall part
    out.append('<rect x="20" y="224" width="560" height="16" fill="#d1e7d1" stroke="#64748b"/>')
    out.append('<text x="300" y="262" text-anchor="middle" fill="#344054" font-size="14">board</text>')
    out.append('<rect x="200" y="120" width="50" height="104" fill="#98a2b3" stroke="#475467"/>')
    out.append('<text x="225" y="112" text-anchor="middle" fill="#344054" font-size="14">tall part</text>')
    if not lvel:
        # alternating eddies shed behind the part
        for i, (cx, cy, r) in enumerate(((300, 150, 20), (360, 188, 18), (420, 145, 17), (480, 186, 15), (535, 148, 13))):
            sw = 1 if i % 2 == 0 else 0
            out.append(f'<path d="M{cx - r} {cy} a{r} {r} 0 1 {sw} {2 * r} 0 a{r * 0.65} {r * 0.65} 0 1 {sw} {-1.3 * r} 0" '
                       f'fill="none" stroke="#c2410c" stroke-width="2.5" marker-end="url(#ahk)"/>')
        out.append('<path d="M250 130 C 290 110, 320 175, 360 160 S 430 120, 470 165 S 540 175, 580 150" fill="none" '
                   'stroke="#c2410c" stroke-width="1.5" stroke-dasharray="5 4"/>')
        out.append('<text x="430" y="60" text-anchor="middle" fill="#c2410c" font-size="15">eddies shed, keep moving</text>')
    else:
        for dy in (0, 26):
            out.append(f'<path d="M250 {128 + dy} C 320 {124 + dy}, 420 {132 + dy}, 580 {136 + dy}" fill="none" stroke="#0f766e" '
                       'stroke-width="2"/>')
        out.append('<text x="430" y="104" text-anchor="middle" fill="#0f766e" font-size="15">wake damped: steady</text>')
        out.append('<line x1="545" y1="62" x2="545" y2="212" stroke="#344054" stroke-width="2" marker-end="url(#ahk)"/>')
        out.append('<text x="553" y="100" fill="#344054" font-size="16" font-style="italic">L</text>')
        out.append('<text x="572" y="44" text-anchor="end" fill="#5b21b6" font-size="13">ν<tspan baseline-shift="sub" font-size="10">t</tspan> high far away</text>')
        # the catch: the laminar layer on the board gets mixed too
        out.append('<rect x="290" y="208" width="140" height="21" rx="4" fill="none" stroke="#dc2626" stroke-width="2.5"/>')
        out.append('<text x="300" y="284" fill="#dc2626" font-size="13">…and inside the laminar layer: too much mixing</text>')
    out.append('<text x="26" y="209" fill="#1d4ed8" font-size="12">laminar boundary layer</text>')
    out.append("</svg>")
    return "".join(out)


FS4 = make(f"""<div class="kicker">Phase 6b · turbulence, explained</div><h1>Why there is no steady flow, and what LVEL does</h1>
<div class="cols" style="grid-template-columns: 1fr 1fr; gap: 26px"><div>
<p style="font-size:17px;margin:0 0 6px"><b>Laminar:</b> the air sheds eddies behind a tall part</p>
{_scene(False)}
<p class="cap">A steady solver looks for one flow that does not change. Behind C1, J1, J2 there is none: each iteration lands on another
snapshot of the moving eddies, and the parts read 2–3 K cool on them.</p>
</div><div>
<p style="font-size:17px;margin:0 0 6px"><b>LVEL:</b> an eddy viscosity ν<sub>t</sub> stands in for the eddies' mixing</p>
{_scene(True)}
<p class="cap">ν<sub>t</sub> from two numbers at each point: <i>L</i>, its distance to the nearest wall, and its speed (Spalding's law of the wall).
Low near walls, up to ~260× the air's viscosity far away. It damps the eddies, so a steady flow exists; the air conducts heat better with it.</p>
</div></div>
<p style="font-size:15px;margin-top:4px"><b>LVEL</b> (Agonafer, Gan-Li &amp; Spalding 1996) is the algebraic turbulence model of electronics-cooling codes such as FloTHERM.
<b>The catch:</b> it assumes turbulence everywhere, also in the thin boundary layer on the board, which is laminar at these speeds (Re ≈ 10⁴):
the board loses heat too easily, <b>−5 % on TI AN-1520's measured θJA</b>, <b>4 K cool on the 4-layer buck DC-DC board</b> without obstacles.</p>""")


def _profile() -> str:
    """nu_t against the distance from a wall, for plain LVEL and the cut-offs."""
    X0, Y0, W, H = 70, 250, 470, 200                     # axes: distance 0..3 delta, nu_t 0..1
    px = lambda d: X0 + W * d / 3.0                       # noqa: E731
    py = lambda v: Y0 - H * v                             # noqa: E731
    out = ['<svg viewBox="0 0 600 300" style="width:100%;height:auto;display:block" font-family="Inter, sans-serif">',
           '<rect x="0" y="0" width="600" height="300" rx="10" fill="#f8fafc" stroke="#e4e7ec"/>',
           f'<rect x="{px(0)}" y="{py(1.0)}" width="{px(1) - px(0)}" height="{H}" fill="#bfdbfe" opacity="0.55"/>',
           f'<text x="{(px(0) + px(1)) / 2}" y="{py(1.0) + 18}" text-anchor="middle" fill="#1d4ed8" font-size="13">laminar layer</text>',
           f'<text x="{(px(0) + px(1)) / 2}" y="{py(1.0) + 34}" text-anchor="middle" fill="#1d4ed8" font-size="13">(0 to δ)</text>']
    for i in range(12):                                   # the wall, hatched
        out.append(f'<line x1="{X0 - 14}" y1="{Y0 - 16 * i}" x2="{X0}" y2="{Y0 - 16 * i - 12}" stroke="#64748b"/>')
    out.append(f'<line x1="{X0}" y1="{Y0}" x2="{X0}" y2="{py(1.0) - 6}" stroke="#344054" stroke-width="2"/>')
    out.append(f'<line x1="{X0}" y1="{Y0}" x2="{X0 + W + 10}" y2="{Y0}" stroke="#344054" stroke-width="1.5"/>')
    for d, lab in ((0, "wall"), (1, "δ"), (2, "2δ"), (3, "3δ")):
        out.append(f'<text x="{px(d)}" y="{Y0 + 20}" text-anchor="middle" fill="#344054" font-size="14">{lab}</text>')
    out.append(f'<text x="{X0 + W / 2}" y="{Y0 + 42}" text-anchor="middle" fill="#667085" font-size="13">distance from the wall</text>')
    out.append(f'<text x="22" y="{py(0.5)}" fill="#667085" font-size="14" transform="rotate(-90 22 {py(0.5)})" text-anchor="middle">eddy viscosity ν<tspan baseline-shift="sub" font-size="10">t</tspan></text>')
    curves = (("plain LVEL (c = 0)", 0.0, "#dc2626"), ("c = 0.25", 0.25, "#c2410c"), ("c = 0.5", 0.5, "#0f766e"), ("c = 1", 1.0, "#2563eb"))
    for k, (lab, c, col) in enumerate(curves):
        pts = []
        for i in range(0, 121):
            d = 3.0 * i / 120
            f = 0.30 * d if c == 0 else 0.30 * d * min(max(d / c - 1.0, 0.0), 1.0)
            pts.append(f"{px(d):.1f},{py(min(f, 1.0)):.1f}")
        out.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" stroke-width="3"/>')
        out.append(f'<line x1="{px(1.12)}" y1="{py(1.0) + 12 + 20 * k}" x2="{px(1.12) + 26}" y2="{py(1.0) + 12 + 20 * k}" stroke="{col}" stroke-width="3"/>')
        out.append(f'<text x="{px(1.12) + 32}" y="{py(1.0) + 17 + 20 * k}" fill="#344054" font-size="13">{lab}</text>')
    out.append(f'<text x="{px(1.5)}" y="{py(0.20)}" fill="#344054" font-size="12">zero up to c·δ, full from 2c·δ</text>')
    out.append("</svg>")
    return "".join(out)


def _tradeoff() -> str:
    """Against the cut-off c: TI AN-1520's error, and whether obstacles-on the 4-layer buck DC-DC board settles."""
    Kc = {k["condition"]: k for k in R.get("K", []) if k["board"] == "ideal"}

    def err(tag, fallback):
        v = [100 * (Kc[f"{l} LFPM -y (sparta, {tag})"]["theta_ja"] / Kc[f"{l} LFPM -y (sparta, {tag})"]["measured"] - 1)
             for l in (200, 400) if f"{l} LFPM -y (sparta, {tag})" in Kc]
        return sum(v) / len(v) if v else fallback
    pts = [("plain", err("lvel", -5.0), "settles", "−4.2 K"), ("0.25", err("lvel-wake, c 0.25", -2.4), "1.2 %", "−3.0 K"),
           ("0.5", err("lvel-wake, c 0.5", 0.2), "2.0 %", "–"), ("1", err("lvel-wake, c 1", 0.7), "3.5 %", "−0.6 K")]
    X0, W, Ytop, Yb = 120, 440, 30, 170               # error axis +2 .. -6 %
    py = lambda e: Ytop + (2.0 - e) / 8.0 * (Yb - Ytop)   # noqa: E731
    px = lambda i: X0 + 40 + i * (W - 80) / 3             # noqa: E731
    out = ['<svg viewBox="0 0 600 300" style="width:100%;height:auto;display:block" font-family="Inter, sans-serif">',
           '<rect x="0" y="0" width="600" height="300" rx="10" fill="#f8fafc" stroke="#e4e7ec"/>',
           f'<rect x="{X0}" y="{py(2)}" width="{W}" height="{py(-2) - py(2)}" fill="#dcfce7"/>',
           f'<text x="{X0 + W - 4}" y="{py(-2) - 5}" text-anchor="end" fill="#15803d" font-size="12">within ±2 % of measured</text>']
    for e in (2, 0, -2, -4, -6):
        out.append(f'<line x1="{X0}" y1="{py(e)}" x2="{X0 + W}" y2="{py(e)}" stroke="#e4e7ec"/>')
        out.append(f'<text x="{X0 - 6}" y="{py(e) + 4}" text-anchor="end" fill="#667085" font-size="12">{e:+d} %</text>')
    out.append(f'<text x="14" y="{py(-2)}" fill="#344054" font-size="12" transform="rotate(-90 14 {py(-2)})" text-anchor="middle">TI AN-1520 θJA</text>')
    out.append(f'<polyline points="{" ".join(f"{px(i):.0f},{py(e):.0f}" for i, (_, e, _, _) in enumerate(pts))}" fill="none" stroke="#475467" stroke-width="2"/>')
    for i, (lab, e, st, dq) in enumerate(pts):
        out.append(f'<circle cx="{px(i)}" cy="{py(e)}" r="7" fill="#7c3aed"/>')
        out.append(f'<text x="{px(i)}" y="{py(e) - 12}" text-anchor="middle" fill="#5b21b6" font-size="13">{e:+.1f} %</text>')
        out.append(f'<text x="{px(i)}" y="{Yb + 22}" text-anchor="middle" fill="#344054" font-size="14" font-weight="700">{"c = " + lab if lab != "plain" else "plain"}</text>')
        ok = st == "settles"
        out.append(f'<text x="{px(i)}" y="{Yb + 48}" text-anchor="middle" fill="{"#15803d" if ok else "#dc2626"}" font-size="13">'
                   f'{"✓ settles" if ok else "✗ stalls " + st}</text>')
        out.append(f'<text x="{px(i)}" y="{Yb + 72}" text-anchor="middle" fill="#344054" font-size="13">{dq}</text>')
    out.append(f'<text x="{X0 - 6}" y="{Yb + 48}" text-anchor="end" fill="#344054" font-size="11">The 4-layer buck DC-DC board,</text>')
    out.append(f'<text x="{X0 - 6}" y="{Yb + 60}" text-anchor="end" fill="#344054" font-size="11">obstacles on</text>')
    out.append(f'<text x="{X0 - 6}" y="{Yb + 72}" text-anchor="end" fill="#344054" font-size="11">obstacles off, ΔQ2</text>')
    out.append("</svg>")
    return "".join(out)


FS5 = make(f"""<div class="kicker">Phase 6b · turbulence, explained</div><h1>Wake-only LVEL: the cut-off c</h1>
<div class="cols" style="grid-template-columns: 1fr 1fr; gap: 26px"><div>
{_profile()}
<p class="cap">δ = 5·√(νL/U), the laminar boundary layer's thickness at the board's trailing edge (the 4-layer buck DC-DC board 3.2 mm, AN-1520 5.8 mm).
c = 1 protects the whole layer; c = 0 is plain LVEL.</p>
</div><div>
{_tradeoff()}
<p class="cap">Large c is right on the flat measured board, but the air just behind the tall parts stays laminar and keeps shedding: the flow stalls.
Small c settles it only by also cooling the board (the 4-layer buck DC-DC board's layers are thin: c·δ = 0.8 mm at c = 0.25).</p>
</div></div>
<div class="verdict" style="font-size:17px"><b>No c does both on the 4-layer buck DC-DC board.</b> So the tool stays laminar: a flow that won't settle stops with a clear message
(leave the tallest obstacles out, the quick method, or opt into LVEL: Forced air › Turbulence, labelled as reading cool).</div>""")

_tag = {"same": ("#475467", "#f2f4f7"), "better": ("#15803d", "#dcfce7"), "worse": ("#b45309", "#fef3c7"), "–": ("#667085", "#f8fafc")}
_vrows = [("Equations", "stabilised laminar Navier–Stokes, Elmer's (Franca–Frey τ, div-div, stress form)", "FlowSolve", "same"),
          ("Accuracy", "Test board: parts within 0.16 K of the loop on Elmer's flow; TI AN-1520 +0.6 / +1.0 % of measured", "+0.8 / +1.0 %", "same"),
          ("Speed", "Test board 327–392 s; the block 2–3× faster; Apple GPU about 6 s a step", "504 s (one core)", "better"),
          ("Convergence", "a 1 % change of the velocity field (0.09 K from converged)", "0.2 % change of the solution's norm (0.17 K left)", "better"),
          ("Mass balance", "exact (a final accurate solve)", "exact", "same"),
          ("When it won't settle", "stops with a message, no results", "returns a snapshot that looks finished", "better"),
          ("Memory", "3.3 GB", "2.2 GB", "worse"),
          ("Maturity", "the block (fan, buoyancy, still air), the test board (2 m/s; still air with buoyancy), AN-1520", "the whole airflow study", "worse"),
          ("Needs", "SPARTA (SciPy works, slowly)", "Elmer installed", "–")]
_vt = "".join(f"<tr><td><b>{a}</b></td><td>{b}</td><td>{c}</td><td><span style='color:{_tag[t][0]};background:{_tag[t][1]};"
              f"padding:2px 8px;border-radius:6px;font-weight:700'>{t}</span></td></tr>" for a, b, c, t in _vrows)
FS6 = make(f"""<div class="kicker">Phase 6b · the verdict</div><h1>Our airflow solver against Elmer</h1>
<table class="t small" style="font-size:14px"><tr><th></th><th>ours (SPARTA)</th><th>Elmer FlowSolve</th><th></th></tr>{_vt}</table>
<div class="verdict" style="font-size:17px;margin-top:12px"><b>Same physics, faster, more honest.</b> Buoyancy passes too (the test board, still air: within 0.12 K, 2.4× faster): ready to be the default airflow solver;
Elmer stays the reference and the fallback. Neither solves boards whose tall parts shed eddies: that needs a turbulence model that knows a
boundary layer is laminar (a transition-aware model, e.g. k-ω SST with a transition correction), a project of its own.</div>""")

# ---- 6b: which turbulence setting, when (decision flow, bias bars)
def _flow_svg() -> str:
    def box(x, y, w, h, txt, fill, stroke, sub=None, col="#1d2330"):
        t = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'
        t += f'<text x="{x + w / 2}" y="{y + (h / 2 - 3 if sub else h / 2 + 5)}" text-anchor="middle" fill="{col}" font-size="15" font-weight="700">{txt}</text>'
        if sub:
            t += f'<text x="{x + w / 2}" y="{y + h / 2 + 15}" text-anchor="middle" fill="#475467" font-size="12.5">{sub}</text>'
        return t

    def arrow(x1, y1, x2, y2, lab=None, lx=0, ly=0):
        t = f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#344054" stroke-width="2" marker-end="url(#ahf)"/>'
        if lab:
            t += f'<text x="{(x1 + x2) / 2 + lx}" y="{(y1 + y2) / 2 + ly}" fill="#344054" font-size="13" font-weight="700">{lab}</text>'
        return t
    o = ['<svg viewBox="0 0 640 330" style="width:100%;max-height:290px;display:block" font-family="Inter, sans-serif">',
         '<defs><marker id="ahf" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
         '<path d="M0 0L10 5L0 10z" fill="#344054"/></marker></defs>',
         '<rect x="0" y="0" width="640" height="330" rx="10" fill="#f8fafc" stroke="#e4e7ec"/>',
         box(20, 20, 170, 54, "Laminar", "#ecfdf3", "#15803d", "the default"),
         '<polygon points="320,22 390,47 320,72 250,47" fill="#fff" stroke="#344054" stroke-width="2"/>',
         '<text x="320" y="52" text-anchor="middle" fill="#1d2330" font-size="15" font-weight="700">settles?</text>',
         arrow(190, 47, 248, 47),
         arrow(390, 47, 448, 47, "yes", -14, -8),
         box(450, 20, 170, 54, "Use it", "#dcfce7", "#15803d", "validated ✓"),
         arrow(320, 72, 320, 112, "no", 8, 4),
         '<text x="320" y="132" text-anchor="middle" fill="#b45309" font-size="13">"did not settle": tall parts shed eddies</text>',
         arrow(320, 140, 115, 180), arrow(320, 140, 320, 180), arrow(320, 140, 525, 180),
         box(20, 182, 190, 62, "Untick tallest", "#ecfdf3", "#15803d", "laminar: validated, no wakes"),
         box(225, 182, 190, 62, "LVEL", "#fef2f2", "#dc2626", "wakes, but reads cool", col="#b91c1c"),
         box(430, 182, 190, 62, "Quick method", "#f2f4f7", "#667085", "textbook h + natural"),
         arrow(115, 244, 300, 284), arrow(320, 244, 320, 282), arrow(525, 244, 340, 284),
         box(150, 284, 340, 38, "Bracket: design to the warmest, with margin", "#fffbeb", "#b45309", col="#92400e"),
         "</svg>"]
    return "".join(o)


def _bias_svg() -> str:
    rows = [("Laminar", +0.8, "≈ 0 K", "#15803d"), ("Wake-only LVEL", -2.4, "−3.0 K", "#c2410c"), ("LVEL", -5.0, "−4.2 K", "#dc2626")]
    X0, W = 150, 300                                       # bar axis: -6 .. +2 %
    px = lambda e: X0 + (e + 6.0) / 8.0 * W               # noqa: E731
    o = ['<svg viewBox="0 0 600 190" style="width:100%;height:auto;display:block" font-family="Inter, sans-serif">',
         '<rect x="0" y="0" width="600" height="190" rx="10" fill="#f8fafc" stroke="#e4e7ec"/>',
         f'<text x="{px(-2)}" y="22" text-anchor="middle" fill="#344054" font-size="13" font-weight="700">TI AN-1520 θJA vs measured</text>',
         f'<text x="530" y="22" text-anchor="middle" fill="#344054" font-size="13" font-weight="700">The 4-layer buck DC-DC board, Q2</text>',
         f'<rect x="{px(-2)}" y="32" width="{px(2) - px(-2)}" height="118" fill="#dcfce7"/>',
         f'<line x1="{px(0)}" y1="32" x2="{px(0)}" y2="150" stroke="#344054"/>']
    for e in (-6, -4, -2, 0, 2):
        o.append(f'<text x="{px(e)}" y="168" text-anchor="middle" fill="#667085" font-size="12">{e:+d} %</text>')
    for i, (lab, e, dq, col) in enumerate(rows):
        y = 44 + 36 * i
        x1, x2 = sorted((px(0), px(e)))
        o.append(f'<text x="{X0 - 8}" y="{y + 15}" text-anchor="end" fill="#1d2330" font-size="14">{lab}</text>')
        o.append(f'<rect x="{x1}" y="{y}" width="{x2 - x1}" height="22" rx="4" fill="{col}"/>')
        if e > 0:
            o.append(f'<text x="{px(e) + 8}" y="{y + 16}" fill="{col}" font-size="13" font-weight="700">{e:+.1f} %</text>')
        else:                                              # inside the bar, by its outer end
            o.append(f'<text x="{px(e) + 6}" y="{y + 16}" fill="#fff" font-size="13" font-weight="700">{e:+.1f} %</text>')
        o.append(f'<text x="530" y="{y + 16}" text-anchor="middle" fill="{col}" font-size="14" font-weight="700">{dq}</text>')
    o.append('<text x="530" y="168" text-anchor="middle" fill="#667085" font-size="11">vs laminar, no obstacles</text>')
    o.append("</svg>")
    return "".join(o)


_card = lambda col, title, body: (f'<div style="border:1px solid #d9dee7;border-left:5px solid {col};border-radius:8px;padding:6px 10px">'  # noqa: E731
                                  f'<div style="font-size:14px;font-weight:700;color:{col}">{title}</div><div style="font-size:11.5px;line-height:1.32;color:#344054">{body}</div></div>')
FS7 = make(f"""<div class="kicker">Phase 6b · guidance</div><h1>Which turbulence setting, when?</h1>
<div class="cols" style="grid-template-columns: 1.15fr 0.85fr; gap: 20px; align-items: start"><div>
{_flow_svg()}
</div><div>
{_bias_svg()}
<p class="cap" style="margin-top:6px">Each option's bias: against TI AN-1520's measured θJA with a fan, and the 4-layer buck DC-DC board's Q2 against laminar (no obstacles, where laminar is right).</p>
</div></div>
<div style="display:grid;grid-template-columns:1fr 1.25fr 1fr 1.2fr;gap:8px;margin-top:8px">
{_card("#15803d", "Laminar (default)", "Use it whenever it settles. TI AN-1520 within +0.6 / +1.0 % of measured θJA; matches Elmer and the block's coupled checks. At ordinary fan speeds over a board (Re ≈ 10⁴) the boundary layers really are laminar.")}
{_card("#dc2626", "LVEL", "Only when laminar stops with “did not settle” and the tall parts can't go: the only option that settles a shedding wake (obstacles-on the 4-layer buck DC-DC board, 24 steps). Biased cool (−5 % AN-1520; −4 K, ≈ 10 % of the rise, on the 4-layer buck DC-DC board at 2 m/s; ≤ 1.2 K at ≤ 0.25 m/s): a lower bound. Good for comparing layouts; in principle better for genuinely turbulent flow (fast fans, long boards, ducts; not checked against measurement here).")}
{_card("#c2410c", "Wake-only LVEL", "Experimental, not for decisions: −2 to −3 % on AN-1520 but 3 K cool on the 4-layer buck DC-DC board, and on obstacles-on the 4-layer buck DC-DC board it still levelled off at a 1.2 % change. Sensitivity studies only.")}
{_card("#b45309", "Tall parts that won't settle", "Laminar settles at slow fans (the 4-layer buck DC-DC board: ≤ 0.25 m/s, 0.5 with buoyancy). Faster, bracket it: laminar with the tallest obstacles unticked (validated, no wakes), LVEL with them (wakes, but cool), and the quick method. Design to the warmest, with margin. A real fix needs a transition-aware model (e.g. k-ω SST with a transition correction): a project of its own.")}
</div>""")

FB_ = R.get("flow_buoyant") or {}
FS8 = None
if FB_:
    _bk = FB_["block"]
    _br = FB_["board4l_still"]
    _rb = "".join(f"<tr><td>study block, {lab}</td><td>{_bk[k]['own']:.2f}</td><td>{_bk[k]['elmer_loop']:.2f}</td><td>{_bk[k]['coupled']:.2f}</td>"
                  f"<td>{_bk[k]['own_s']:.0f} s</td><td>{_bk[k]['elmer_s']:.0f} s</td></tr>"
                  for k, lab in (("fan_0p5", "fan 0.5 m/s"), ("fan_0p1", "fan 0.1 m/s"), ("still", "still air")))
    _rs = "".join(f"<tr><td>{p}</td><td>{_br['own'][p]:.2f}</td><td>{_br['elmer'][p]:.2f}</td><td>{_br['own'][p] - _br['elmer'][p]:+.2f}</td></tr>"
                  for p in ("U1", "L4", "Q1", "Q2"))
    FS8 = make(f"""<div class="kicker">Phase 6b · buoyancy</div><h1>Buoyancy with our flow: the same answers, 1.4–4× faster</h1>
<div class="cols" style="grid-template-columns: 1.3fr 0.7fr; gap: 24px"><div>
<table class="t small" style="font-size:14px"><tr><th>block Tmax °C</th><th>ours</th><th>Elmer loop</th><th>coupled run</th><th>ours</th><th>Elmer</th></tr>{_rb}</table>
<ul style="margin-top:10px">
<li style="font-size:15px"><b>Each round</b> solves the flow with the Boussinesq force from the air's temperature, re-solved every iteration (the energy-conserving air solve);
pseudo-time steps below 0.3 m/s; a restart from the last round. A round that does not settle stops the run, as for the fan.</li>
<li style="font-size:15px"><b>The 4-layer buck DC-DC board, flat, still air</b> (0.89 M air tets): 3 rounds, the flow {_br['own']['flow_s'] / 60:.0f} min against Elmer's {_br['elmer']['flow_s'] / 60:.0f} min
({_br['elmer']['flow_s'] / _br['own']['flow_s']:.1f}×), {_br['own']['peak_gb']:.1f} GB.</li>
</ul></div><div>
<table class="t small" style="font-size:15px"><tr><th>The 4-layer buck DC-DC board still air</th><th>ours</th><th>Elmer</th><th>Δ K</th></tr>{_rs}</table>
<p class="cap">Every part within 0.12 K of the buoyant loop on Elmer's flow.</p>
</div></div>""")

sys.path.insert(0, str(STUDY))
import buck_obstacles_sweep as BOS  # noqa: E402


def _obs_slide(setup: str, fig: str, kicker: str, title: str, bullets: list[str], cap: str):
    """The obstacles sweep of one setup (buck_obstacles_sweep.gather): the
    plot, a Q2 table per speed (laminar / LVEL / quick / no obstacles, the
    obstacles' effect and LVEL's offset from forced pairs) and bullets."""
    on, off, _ = BOS.gather(setup, R)
    if not on:
        return None
    lsr = {r_["U"]: r_["simulation"]["sources"]["Q2"] for r_ in (R.get("low_speed") or {}).get("rows", [])} \
        if setup == "study" else {}

    def q(c):
        if not c:
            return "–"
        if c.get("settled") is False:
            return '<span style="color:#dc2626;white-space:nowrap">no steady flow</span>'
        return f"{c['sources']['Q2']:.1f}"

    def dq(a_, b_):
        return f"{a_['sources']['Q2'] - b_['sources']['Q2']:+.1f}" if (a_ or {}).get("sources") and (b_ or {}).get("sources") else "–"
    sp = sorted({c["U"] for c in on.values() if c.get("method") in ("laminar", "lvel", "quick")}, reverse=True)
    rows = ""
    for U in sp:
        g = lambda m: on.get(f"{m}@{U:g}")      # noqa: E731
        lf = g("laminar") if U > 0.5 else g("laminar-forced")
        vf = g("lvel") if U > 0.5 else g("lvel-forced")
        lo, vo = off.get(f"laminar-forced@{U:g}"), off.get(f"lvel-forced@{U:g}")
        eff = dq(lf, lo) if (lf or {}).get("sources") else (dq(vf, vo) + "*" if dq(vf, vo) != "–" else "–")
        rows += (f"<tr><td>{'still' if U == 0 else f'{U:g}'}</td><td>{q(g('laminar'))}</td><td>{q(g('lvel'))}</td>"
                 f"<td>{q(g('quick'))}</td><td>{q(lo) if lo else (f'{lsr[U]:.1f}†' if U in lsr and U > 0 else '–')}</td>"
                 f"<td>{eff}</td><td>{dq(vo, lo)}</td></tr>")
    li = "".join(f'<li style="font-size:14px;margin-bottom:5px">{t}</li>' for t in bullets)
    return make(f"""<div class="kicker">{kicker}</div><h1>{title}</h1>
<div class="cols" style="grid-template-columns: 1.25fr 0.75fr; gap: 18px"><div>{img(fig, "width:100%")}
<style>.tt td, .tt th {{ padding: 1px 7px !important; line-height: 1.2 }}</style>
<table class="t small tt" style="font-size:12px;margin-top:4px"><tr><th>m/s</th><th>laminar</th><th>LVEL</th><th>quick</th><th>no obstacles</th><th>obstacles K</th><th>LVEL − lam. K</th></tr>{rows}</table>
<p class="cap" style="font-size:11px;margin-top:2px">{cap}</p></div><div>
<ul style="margin-top:0">
{li}
</ul></div></div>""")


FS9 = _obs_slide(
    "study", "buck_obstacles_sweep.png", "Phase 6b · the 4-layer buck DC-DC board with its obstacles · study board, 3.5 W",
    "Still air to 2 m/s, with the parts in the air's way (Q2 at 2 W)",
    ["<b>Laminar settles with the obstacles only at slow fans:</b> forced at ≤ 0.25 m/s, and at 0.5 m/s with buoyancy "
     "(the rising air steadies the wake). At 1–2 m/s it stops with “did not settle”. The eddies start at Re ≈ 140–280 on J1/J2's 9 mm.",
     "<b>The obstacles cost most in slow air:</b> Q2 +3 K at 0.1–0.25 m/s, +1.6 K at 1, +0.6 K at 2 m/s (Elmer: ≤ 0.2 K at 2 m/s), "
     "about +0.9 K in still air. At 2 m/s the jet between J1 and J2 offsets their blockage; slow air is just sheltered.",
     "<b>LVEL's cool bias grows with the fan:</b> −0.3 K at 0.1 m/s, −1.2 K at 0.25, −2.1 K at 0.5, −3.4 K at 1, −4.2 K at 2 m/s. "
     "At slow fans it is nearly laminar.",
     "<b>Without obstacles our solver = Elmer within 0.3 K</b> at every speed 0.1–2 m/s.",
     "<b>Cost:</b> forced cells 2–12 min; buoyant 24–66 min at 5.9 GB."],
    "Q2 °C, ours (SPARTA): the study board, Q2 at 2 W and U1, L4, Q1 at 0.5 W (3.5 W), no solder mask; obstacles on, buoyancy at ≤ 0.5 m/s; "
    "“no obstacles”: laminar, forced. Offsets: forced pairs on the same settings; * the LVEL pair; † Elmer.")
USER_BULLETS = [   # the user's setup (results.json buck_obstacles_user_*)
    "<b>Laminar settles with the obstacles only at slow fans</b>, as on the study board: forced at ≤ 0.25 m/s, and at 0.5 m/s "
    "with buoyancy. At 0.5 m/s forced, 1 and 2 m/s it stops with “did not settle”.",
    "<b>The obstacles cost:</b> Q2 +2.2 K at 0.1–0.25 m/s, +1.7 K at 0.5, +1.0 K at 1, +0.5 K at 2 m/s: about two-thirds of the "
    "3.5 W board's, with less power.",
    "<b>LVEL's cool bias grows with the fan:</b> −0.4 K at 0.1 m/s, −0.8 K at 0.25, −1.4 K at 0.5, −2.1 K at 1, −2.5 K at 2 m/s "
    "(no obstacles, forced); with buoyancy −1.9 K at 0.5 m/s, −0.9 K at 0.25, −0.15 K at 0.1, −0.04 K in still air.",
    "<b>Still air:</b> U1 67.4 / Q2 67.3 °C; round 1 levelled off at 52 steps (laminar), and both models agree within 0.05 K.",
]
FS10 = _obs_slide(
    "user", "buck_obstacles_sweep_user.png", "Phase 6b · the 4-layer buck DC-DC board with its obstacles · the user's setup, 2 W",
    "The same sweep on the user's board: four parts at 0.5 W",
    USER_BULLETS,
    "Q2 °C, ours (SPARTA): U1, L4, Q1, Q2 at 0.5 W each (2 W), Q1 and Q2 from their STEP models, the board's solder mask; "
    "obstacles C1, J1, J2, L2, L1, L3 (≥ 2 mm); buoyancy at ≤ 0.5 m/s. Offsets: forced pairs on the same settings; * the LVEL pair.")

def _mhz_slide():
    """The MHz inverter's sweep (results.json mhz_obstacles_*): the plot, the
    parts' Tmax per speed against the quick method, and bullets."""
    on, _, _ = BOS.gather("mhz", R)
    if not on:
        return None
    sp = sorted({c["U"] for c in on.values() if c.get("method") in ("lvel", "quick")}, reverse=True)
    parts = ["Q2", "U1", "L1", "L3"]

    def t(c, r_):
        return f"{c['sources'][r_]:.1f}" if (c or {}).get("sources") else "–"
    rows = ""
    for U in sp:
        v, q = on.get(f"lvel@{U:g}"), on.get(f"quick@{U:g}")
        rows += (f"<tr><td>{'still' if U == 0 else f'{U:g}'}</td>" + "".join(f"<td>{t(v, r_)}</td>" for r_ in parts)
                 + f"<td>{t(q, 'Q2')}</td><td>{t(q, 'L3')}</td></tr>")
    li = "".join(f'<li style="font-size:12.5px;margin-bottom:3px">{x}</li>' for x in [
        "<b>A fan at 2 m/s takes Q2 from 72.8 to 48.1 °C.</b> The first 0.1 m/s buys 1.8 K: the fan is no stronger "
        "than the air the parts lift (0.15 m/s).",
        "<b>L5 (13.5 mm) shelters L3 and L4:</b> at 0.1 m/s they cool 0.7 K, L1/L2 2.2 K; from 0.5 m/s on they run "
        "1–2 K hotter than L1/L2, in L5's wake. The quick method has them 2.3 K cooler: the opposite.",
        "<b>Quick reads 13.9 K cool in still air</b>, 8 K at 0.5, 2.6 K at 1 m/s, and 0.2 K warm at 2 m/s.",
        "<b>Laminar = LVEL in still air</b> (0.08 K). <b>At 0.1 m/s laminar has no steady flow</b> (the change "
        "1.2–5.4 % per step for 6 rounds; Q2 71.1–71.3 °C).",
        "<b>Forced LVEL at 2 m/s stalled on the user's Mac</b> at a 3.3–3.6 % change. Local pseudo-time steps "
        "(CFL 5, now the default) settle it in 30 steps on the same air mesh.",
        "<b>Cost (CPU):</b> buoyant 58–161 min at 12 GB, forced 38–51 min at 9.4 GB; the Mac's GPU: still air in 17 min."])
    return make(f"""<div class="kicker">Phase 6b · MHz inverter with its obstacles · the user's setup, 3 W</div>
<h1>Still air to 2 m/s on a second board: L5 shelters the parts behind it</h1>
<div class="cols" style="grid-template-columns: 1.05fr 0.95fr; gap: 16px"><div>{img("mhz_obstacles_sweep.png", "width:100%;max-height:520px;object-fit:contain")}
<p class="cap" style="font-size:11px;margin-top:2px">°C, ours (SPARTA), LVEL: buoyant to 0.5 m/s, forced at 1 and 2 m/s. L1–L4, Q2, U1 at 0.5 W; the board's mask; 11 obstacles (L5 13.5 mm, J1/J6/J9 4.6, J8 3, six 1210 capacitors 2.5 mm); the air from −x: L1, L2, U1, Q2 upstream of L5, L3 and L4 behind it.</p></div><div>
<style>.tt td, .tt th {{ padding: 1px 6px !important; line-height: 1.15 }}</style>
<table class="t small tt" style="font-size:11.5px;margin:0 0 6px 0"><tr><th>m/s</th><th>Q2</th><th>U1</th><th>L1</th><th>L3</th><th>quick Q2</th><th>quick L3</th></tr>{rows}</table>
<ul style="margin-top:0">
{li}
</ul></div></div>""")


FS11 = _mhz_slide()

order = [0, SUM, ROAD, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, SPEED, 13, 14, 15] + ([BT_] if BTX else []) + [M3_, UI_, AIR_] + ([LS_] if LS_ else []) + ([OB_] if OB_ else [])  + ([BZ_] if BZ_ else []) + ([SA_] if SA_ else []) + [x for x in (FS1, FS8, FS2, FS3, FS4, FS5, FS6, FS7, FS10, FS9, FS11) if x] + [CMP, ISS, LEFT, 16, DEC]
pref = {i: "Phase 1 · " for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)}
pref[11] = "Phase 2 · "
out_ = []
for o_ in order:
    if isinstance(o_, int):
        sl = S[o_]
        if o_ in pref and pref[o_] not in sl:
            sl = sl.replace('<div class="kicker">', '<div class="kicker">' + pref[o_], 1)
        out_.append(sl)
    else:
        out_.append(o_)
S[:] = out_

html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(S)}</body></html>"
TMP = Path(tempfile.mkdtemp())
(TMP / "deck.html").write_text(html)
shots = "--shots" in sys.argv
js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch(); const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{TMP / "deck.html"}'); await p.waitForTimeout(500);
  await p.pdf({{ path: '{OUT}', width: '1280px', height: '720px', printBackground: true }});
  if ({'true' if shots else 'false'}) {{
    const n = await p.$$eval('section.slide', (x) => x.length);
    for (let i = 0; i < n; i++) {{
      await p.evaluate((k) => {{ document.querySelectorAll('section.slide').forEach((s, j) => s.style.display = j === k ? 'block' : 'none'); }}, i);
      await p.screenshot({{ path: '{TMP}/slide_' + String(i + 1).padStart(2, '0') + '.png' }});
    }}
  }}
  await b.close();
}})();"""
(TMP / "print.js").write_text(js)
subprocess.run(["node", str(TMP / "print.js")], check=True, cwd=TMP)
print("deck:", OUT, len(S), "slides", f"(screenshots in {TMP})" if shots else "")
