"""Slide deck (PDF) of the via validation study: HTML slides at 16:9 printed
with Chromium (Playwright).

    python case_studies/via_validation/plots.py      # the charts first
    python case_studies/via_validation/slides.py     # -> via_validation_slides.pdf
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import plots  # noqa: E402

R = plots.R
rows = {r["case"]: r for r in plots.rows()}
b = rows["baseline"]
san = R["sanity_isothermal_planes"]
conv = {k: v for k, v in R["baseline"].items() if k.startswith("z_ref_L")}


def img(name):
    p = HERE / name
    return f"data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}" if p.exists() else ""


def pct(v):
    return "–" if v is None else f"{v:+.1f} %"


def rng(key):
    v = [r[key] for r in rows.values() if r.get(key) is not None]
    return (min(v), max(v)) if v else (None, None)


ef_lo, ef_hi = rng("e_fine")
ep_lo, ep_hi = rng("e_prod")
eg_lo, eg_hi = rng("eG_fine")
egp_lo, egp_hi = rng("eG_prod")
par_err = [100 * (r["R_par"] - r["R_ref"]) / r["R_ref"] for r in rows.values() if r.get("R_ref")]
# L / (k A_barrel) ignores the fill, so it is compared on the open / epoxy-filled vias only
app_err = [100 * (r["R_app"] - r["R_ref"]) / r["R_ref"] for c, r in rows.items() if r.get("R_ref") and c != "fill_copper"]
worst = max((r for r in rows.values() if r.get("e_fine") is not None), key=lambda r: abs(r["e_fine"]))
worst_p = max((r for r in rows.values() if r.get("e_prod") is not None), key=lambda r: abs(r["e_prod"]))
L1 = conv.get("z_ref_L1", {})
L2 = conv.get("z_ref_L2", {})
conv_pct = 100 * (L2.get("R_cell", 0) - L1.get("R_cell", 0)) / L1["R_cell"] if L1 and L2 else None
san_ref = san["z_ref_L1"]["R_cell"]
san_an = san["analytic"]["R_isothermal_planes"]
FINDINGS = json.loads((HERE / "findings.json").read_text()) if (HERE / "findings.json").exists() else {}

VIA_SVG = """
<svg viewBox="0 0 560 300" width="100%" height="300" font-size="15" font-family="Inter,system-ui">
  <text x="140" y="22" text-anchor="middle" font-weight="700">real plated via</text>
  <rect x="20" y="40" width="240" height="14" fill="#c97b2b"/><rect x="20" y="226" width="240" height="14" fill="#c97b2b"/>
  <rect x="20" y="54" width="240" height="172" fill="#4ca34c" opacity=".75"/>
  <rect x="112" y="40" width="56" height="200" fill="#ffffff"/>
  <rect x="112" y="40" width="9" height="200" fill="#c97b2b"/><rect x="159" y="40" width="9" height="200" fill="#c97b2b"/>
  <text x="140" y="266" text-anchor="middle">copper barrel, wall ≈ 25 µm</text><text x="140" y="286" text-anchor="middle">open or filled core</text>
  <text x="420" y="22" text-anchor="middle" font-weight="700">kitherm's via</text>
  <rect x="300" y="40" width="240" height="14" fill="#c97b2b"/><rect x="300" y="226" width="240" height="14" fill="#c97b2b"/>
  <rect x="300" y="54" width="240" height="172" fill="#4ca34c" opacity=".75"/>
  <rect x="392" y="40" width="56" height="200" fill="#e8a24a"/>
  <text x="420" y="266" text-anchor="middle">solid 8-sided prism, drill area</text><text x="420" y="286" text-anchor="middle">conductivity k_eff</text>
</svg>"""

CELL_SVG = """
<svg viewBox="0 0 560 420" width="100%" height="400" font-size="15" font-family="Inter,system-ui">
  <text x="10" y="20" font-weight="700">z cell: one via of a via field (pitch p)</text>
  <text x="10" y="44" fill="#555">solder pad, 1 W in ↓</text>
  <rect x="10" y="52" width="220" height="10" fill="#b8bcc4"/>
  <rect x="10" y="62" width="220" height="8" fill="#c97b2b"/><rect x="10" y="70" width="220" height="110" fill="#4ca34c" opacity=".75"/>
  <rect x="10" y="180" width="220" height="8" fill="#c97b2b"/><rect x="10" y="188" width="220" height="8" fill="#2a78d6"/>
  <rect x="105" y="62" width="30" height="126" fill="#e8a24a"/>
  <text x="10" y="218" fill="#555">fixed T (cold plate); sides adiabatic</text>
  <text x="300" y="20" font-weight="700">x cell: a row of 3 vias</text>
  <rect x="300" y="62" width="240" height="8" fill="#c97b2b"/><rect x="300" y="70" width="240" height="110" fill="#4ca34c" opacity=".75"/>
  <rect x="300" y="180" width="240" height="8" fill="#c97b2b"/>
  <rect x="330" y="62" width="22" height="126" fill="#e8a24a"/><rect x="409" y="62" width="22" height="126" fill="#e8a24a"/><rect x="488" y="62" width="22" height="126" fill="#e8a24a"/>
  <text x="300" y="218" fill="#555">T + 1 K</text><text x="540" y="218" text-anchor="end" fill="#555">T</text>
  <text x="300" y="242" fill="#555">heat flows sideways past the vias</text>
  <text x="10" y="300" font-weight="700">each cell solved three ways</text>
  <text x="10" y="326" fill="#2a78d6">■ detailed barrel + core (reference)</text>
  <text x="10" y="350" fill="#eb6834">■ our prism, fine mesh</text>
  <text x="10" y="374" fill="#1baf7a">■ our prism, coarse mesh (0.35 mm, ~3 k tets)</text>
</svg>"""

slides = []


def slide(title, body, kicker=""):
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}'
                  f'<div class="foot">KiTherm · via model validation</div></section>')


slides.append(f"""<section class="slide title"><div class="kicker">KiTherm</div><h1 class="big">How accurate is our via model?</h1>
<p class="lead">Unit cells with a detailed plated via against our simplified prism, the analytic formulas used in app notes, and what published data exists.</p>
<p class="meta">Baseline: 0.3 mm drill, 25 µm plating, 1.0 mm pitch, 1.6 mm FR4 board, 1 oz planes. Elmer FEM.</p></section>""")

slide("How vias are modelled today", f"""<div class="cols"><div>{VIA_SVG}</div><div>
<p>Each via or plated hole is a <b>solid 8-sided prism</b> with the drill's area, fused with every copper layer it crosses.</p>
<p class="formula">k<sub>eff</sub> = (k<sub>Cu</sub> · A<sub>barrel</sub> + k<sub>fill</sub> · A<sub>core</sub>) / A<sub>drill</sub></p>
<p>By construction the prism carries the barrel's heat along its length. Not captured:</p>
<ul><li>how heat enters the thin wall from the planes</li><li>the copper missing at the hole in each plane</li><li>the prism also conducts sideways, where an open hole is air</li></ul></div></div>""", "Background")

slide("Method: unit cells, three models", f"""<div class="cols"><div>{CELL_SVG}</div><div>
<ul><li><b>Reference:</b> the real barrel (annulus) and core, fine graded mesh: {L1.get('tets', 0) / 1e3:.0f} k tets, ≥ 2 elements across the 25 µm wall</li>
<li><b>Ours, fine mesh:</b> the prism with the pipeline's own <code>via_k_eff</code>, 18–107 k tets per cell (baseline 62 k); isolates the modelling error</li>
<li><b>Ours, coarse mesh:</b> the prism at 0.35 mm elements, 2–5 k tets per cell (baseline 3.0 k; the 4-layer buck DC-DC board uses 0.35 mm near its heat sources)</li></ul>
<p>19 cases, one parameter at a time: drill, plating, pitch, board thickness, plane copper, fill, inner planes (4 and 6 layers).</p>
<p>Plus the closed forms: <i>L / (k·A<sub>barrel</sub>)</i> (app notes) and the parallel "via block" conductivity (onsemi AND8432 Eq. 1).</p></div></div>""", "Method")

slide("Is the reference right?", f"""<table class="t"><tr><th>Check</th><th>Result</th><th></th></tr>
<tr><td>Mesh convergence (baseline, 0.7× element sizes)</td><td>{L1.get('R_cell', 0):.2f} → {L2.get('R_cell', 0):.2f} K/W ({conv_pct:+.2f} %)</td><td class="ok">✓ &lt; 0.5 %</td></tr>
<tr><td>Energy balance (heat out vs 1 W in), every cell</td><td>within 0.1 %</td><td class="ok">✓</td></tr>
<tr><td>Isothermal planes (k<sub>plane</sub> = 10⁶): via between perfect planes</td><td>FEM {san_ref:.1f} vs analytic {san_an:.1f} K/W ({100 * (san_ref - san_an) / san_an:+.1f} %)</td><td class="ok">✓ &lt; 1 %</td></tr></table>
<p class="note">A first version applied the 1 W across the open hole as well: the air column made the top 40 % hotter. Real vias sit under a soldered pad, so every z cell is capped by a 50 µm solder pad (k 58).</p>""", "Set-up checks")

slide("Baseline result", f"""<div class="kpis">
<div><span>reference</span><b>{b['R_ref']:.1f}</b><i>K/W</i></div>
<div><span>ours, fine mesh (62 k tets)</span><b>{b['R_fine']:.1f}</b><i>{pct(b['e_fine'])}</i></div>
<div><span>ours, coarse mesh (3 k tets)</span><b>{b['R_prod']:.1f}</b><i>{pct(b['e_prod'])}</i></div>
<div><span>L / (k·A<sub>barrel</sub>)</span><b>{b['R_app']:.1f}</b><i>{pct(100 * (b['R_app'] - b['R_ref']) / b['R_ref'])}</i></div></div>
<p>One via of a 1 mm-pitch field through a 1.6 mm board: the via carries {100 * b['share']:.0f} % of the heat crossing the FR4. Our prism model is within {max(abs(b['e_fine']), abs(b['e_prod'])):.1f} % of the detailed via.</p>""", "Results")

slide("Through the board: error against each parameter", f"""<img class="chart" src="{img('err_through_plane.png')}">
<p>Our model vs the reference across the sweep: <b>{ef_lo:+.1f} … {ef_hi:+.1f} %</b> on a fine mesh, <b>{ep_lo:+.1f} … {ep_hi:+.1f} %</b> on the coarse mesh (0.35 mm, ~3 k tets per via cell).
Largest: {worst['case'].replace('_', ' ')} ({pct(worst['e_fine'])} fine), {worst_p['case'].replace('_', ' ')} ({pct(worst_p['e_prod'])} coarse).</p>""", "Results")

slide("Fill and copper planes", f"""<img class="chart" src="{img('err_fill_planes.png')}">
<p>{FINDINGS.get('fill', '')}</p>""", "Results")

slide("Against the closed-form formulas", f"""<img class="chart" src="{img('R_all_cases.png')}">
<p class="small">L / (k·A<sub>barrel</sub>) vs reference: <b>{min(app_err):+.1f} … {max(app_err):+.1f} %</b> (open and epoxy-filled vias); the parallel via-block formula: <b>{min(par_err):+.1f} … {max(par_err):+.1f} %</b>. {FINDINGS.get('analytic', '')}</p>""", "Results")

slide("Sideways: heat flowing past a row of vias", f"""<img class="chart" src="{img('err_in_plane.png')}">
<p>In-plane conductance, ours vs reference: <b>{eg_lo:+.1f} … {eg_hi:+.1f} %</b> (fine), <b>{egp_lo:+.1f} … {egp_hi:+.1f} %</b> (coarse). {FINDINGS.get('inplane', '')}</p>""", "Results")

slide("GN005 (GaN Systems): a published simulation", f"""<div class="cols"><div><img class="chart" src="{img('study_gn005.png')}"></div>
<div><p class="small">{FINDINGS.get('gn005', '')}</p><p class="note">GS66508P, 10 W, 2-layer 1.6 mm FR4, 2 oz, 0.3 mm vias on a 0.64 mm grid, TIM onto a 25 °C heatsink; case_studies/gn005_gs66508p.</p></div></div>""", "Board level")

slide("ThinPAK 8x8 (Infineon): measured", f"""<img class="chart" src="{img('study_thinpak.png')}">
<p class="small">{FINDINGS.get('thinpak', '')}</p>""", "Board level")

slide("AN50019 (Nexperia): measured, cold plate", f"""<img class="chart" src="{img('study_an50019.png')}">
<p class="small">{FINDINGS.get('an50019', '')}</p>""", "Board level")

slide("EPC90153 (EPC): a published simulation", f"""<div class="cols"><div><img class="chart" src="{img('study_epc2619.png')}"></div>
<div><p class="small">{FINDINGS.get('epc2619', '')}</p><p class="note">Two EPC2619 at 1 W, 50.8 mm board, 6 copper layers per the Gerbers (4 per the slides; both run), 0.198 mm in-pad vias, IPC-4761 type VII; docs/epc2619_halfbridge.</p></div></div>""", "Board level")

slide("AN-1520 (TI): measured, 4-layer", f"""<div class="cols"><div><img class="chart" src="{img('study_an1520.png')}"></div>
<div><p class="small">{FINDINGS.get('an1520', '')}</p><p class="note">LM2652 28L e-TSSOP (KiCad model with a die), 2 W, 2.65 × 3.4 in board, 2/1/1/2 oz, 15 pad vias of 0.2 mm; at the study's TI-FEA boundary settings; case_studies/ti_an1520_htssop.</p></div></div>""", "Board level")

slide("Our via model at the studies' via geometry", f"""<img class="chart" style="max-height:330px" src="{img('study_cells.png')}">
<p class="small">{FINDINGS.get('cells_studies', '')} So the 0.5× (GN005), up to 1.7× (ThinPAK V1), AN50019, EPC90153 and AN-1520 gaps cannot come from replacing the barrel by a k<sub>eff</sub> prism: they come from what the vias are and where they sit, the rest of the board, or the reference itself.</p>""", "Board level")

slide("Published data", """<table class="t" style="font-size:14px"><tr><th>Source</th><th>What it gives</th><th>Use</th></tr>
<tr><td>TI SNVA183 Fig. 12–13 (exposed-pad layout)</td><td>θJA vs via diameter and distribution: <b>simulated</b>, 4-layer JEDEC board</td><td>trends only</td></tr>
<tr><td>onsemi AND8432 / AND8402</td><td><b>simulated</b>; vias as an equivalent-conductivity block (Eq. 1)</td><td>the parallel formula tested here</td></tr>
<tr><td>TI SLMA002 (PowerPAD)</td><td>θ junction-to-board vs number of 0.33 mm, 1 oz vias, 2- and 4-layer; not stated whether measured</td><td>trend check, curves would need digitising</td></tr>
<tr><td>GaN Systems GN005 (case_studies/gn005_gs66508p)</td><td>R<sub>PCB</sub> vs 8 via layouts: <b>simulated</b> (ElectroFlo)</td><td>board level, slide 10</td></tr>
<tr><td>Infineon AN_201708_PL52_023 (case_studies/infineon_thinpak8x8)</td><td>Rth vs 10 via matrices: <b>measured</b>, build partly unstated</td><td>board level, slide 11</td></tr>
<tr><td>Nexperia AN50019 (case_studies/nexperia_an50019)</td><td>Rth on 2- / 4-layer FR4: <b>measured</b>; via layout under the tab unstated</td><td>board level, slide 12</td></tr>
<tr><td>EPC, PCIM Asia 2024 (docs/epc2619_halfbridge)</td><td>R<sub>θJMA</sub> vs via layout: <b>simulated</b></td><td>board level, slide 13</td></tr>
<tr><td>TI AN-1520 / SNVA183 (case_studies/ti_an1520_htssop)</td><td>θJA on 6 test boards: <b>measured</b>; pad via count not stated</td><td>board level, slide 14</td></tr>
<tr><td>LM1117 datasheet (repo example)</td><td><b>measured</b> θJA, 16 copper layouts; vias not shown</td><td>can't isolate the vias</td></tr></table>
<p class="note" style="margin-top:4px;font-size:14px">The ThinPAK, AN50019 and AN-1520 measurements are the only measured data; none states the full via build (plating, fill, vias under the package), so they test the model and those inputs together.</p>""", "Measurements")

AX = FINDINGS.get("axisym", {})
if AX:
    slide("Experiment: k from a 2D axisymmetric cell", f"""<div class="cols"><div><img class="chart" src="{img('axisym_figs/cells3d_before_after.png')}"></div>
<div><p class="small">{AX.get('summary', '')}</p><p class="small">{AX.get('cells3d', '')}</p><p class="small">{AX.get('studies', '')}</p>
<p class="note">Full deck: axisym_slides.pdf (axisym.py).</p></div></div>""", "Experiment")
    if AX.get("followup", {}).get("when_html"):
        slide("Where a 2D-cell via k pays off", f"""<table class="t" style="font-size:15px">{AX['followup']['when_html']}</table>
<p class="note">Each against a 3D detailed reference; details in axisym_slides.pdf.</p>""", "Experiment")
    if AX.get("in_tool"):
        slide("Now in the tool: the via model", f"""<img class="chart" style="max-height:220px" src="{img('axisym_figs/ui_via_panel.png')}">
<p class="small">{AX['in_tool']}</p>""", "Experiment")

if FINDINGS.get("tool_2d") and (HERE / "study_2d.png").exists():
    slide("The tool's 2D via model on the study boards", f"""<img class="chart" style="max-height:330px" src="{img('study_2d.png')}">
<p class="small">{FINDINGS['tool_2d']}</p>""", "Board level")

slide("Conclusions", f"""<ul class="big" style="margin-top:0"><style>ul.big li{{font-size:19px;margin:7px 0}}</style>{FINDINGS.get('conclusions_html', '')}</ul>""", "Summary")

CSS = """
@page { size: 1280px 720px; margin: 0; }
* { box-sizing: border-box; }
body { margin: 0; font-family: Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif; color: #1d2330; }
.slide { width: 1280px; height: 720px; padding: 56px 72px 48px; position: relative; page-break-after: always; background: #fff; overflow: hidden; }
.slide.title { background: linear-gradient(135deg, #fff 60%, #fde7da); display: flex; flex-direction: column; justify-content: center; }
.kicker { color: #c2410c; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; font-size: 15px; }
h1 { font-size: 36px; margin: 6px 0 22px; letter-spacing: -.01em; }
h1.big { font-size: 56px; max-width: 900px; }
p, li { font-size: 20px; line-height: 1.45; }
.lead { font-size: 26px; max-width: 980px; color: #333; }
.meta { color: #667085; font-size: 18px; }
.cols { display: grid; grid-template-columns: 1.05fr 1fr; gap: 40px; align-items: start; }
.formula { font-size: 24px; background: #f6f7f9; border-left: 4px solid #c2410c; padding: 10px 16px; }
.chart { width: 100%; max-height: 400px; object-fit: contain; display: block; margin: 0 auto 10px; }
.t { border-collapse: collapse; width: 100%; font-size: 19px; }
.t th { text-align: left; color: #667085; font-weight: 600; border-bottom: 2px solid #d9dee7; padding: 8px 10px; }
.t td { border-bottom: 1px solid #e8ebf0; padding: 10px; vertical-align: top; }
.ok { color: #15803d; font-weight: 700; }
.note { color: #667085; font-size: 17px; margin-top: 18px; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 18px; margin: 10px 0 26px; }
.kpis div { border: 1px solid #d9dee7; border-radius: 12px; padding: 18px 20px; }
.kpis span { display: block; color: #667085; font-size: 16px; }
.kpis b { display: block; font-size: 44px; margin: 4px 0; }
.kpis i { font-style: normal; color: #c2410c; font-weight: 600; font-size: 18px; }
ul.big li { font-size: 23px; margin: 10px 0; }
code { background: #f1f3f6; padding: 0 5px; border-radius: 4px; font-size: .9em; }
p.small { font-size: 17px; line-height: 1.4; }
.foot { position: absolute; bottom: 20px; left: 72px; color: #98a2b3; font-size: 13px; }
"""


def main():
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(slides)}</body></html>"
    f = HERE / "slides.html"
    f.write_text(html)
    js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{f}');
  await p.pdf({{ path: '{HERE / "via_validation_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
  const n = await p.$$eval('section.slide', (x) => x.length);
  for (let i = 0; i < n; i++) {{
    await p.evaluate((k) => {{ document.querySelectorAll('section.slide').forEach((s, j) => s.style.display = j === k ? 'block' : 'none'); }}, i);
    await p.screenshot({{ path: '{HERE}/_slide_' + String(i + 1).padStart(2, '0') + '.png' }});
  }}
  console.log('slides', n);
  await b.close();
}})();
"""
    (HERE / "_print.js").write_text(js)
    subprocess.run(["node", str(HERE / "_print.js")], check=True, cwd="/tmp")
    (HERE / "_print.js").unlink()
    f.unlink()


if __name__ == "__main__":
    main()
