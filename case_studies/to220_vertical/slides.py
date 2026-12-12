"""Slide deck (PDF) of the TO-220 vertical study: HTML slides at 16:9 printed
with Chromium (Playwright), from study_results.json and the figures.

    python case_studies/to220_vertical/tools/figures.py
    python case_studies/to220_vertical/slides.py      # -> to220_vertical_slides.pdf
                                                      #    (page PNGs in /tmp/to220_slides/ to check)
"""
from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = json.loads((HERE / "study_results.json").read_text())
CSS = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0]
CSS += """
.img { width: 100%; object-fit: contain; display: block; margin: 0 auto; }
.t.small td, .t.small th { font-size: 16px; padding: 6px 8px; }
.hl td { background: #fff4ec; font-weight: 700; }
"""


def img(name, style=""):
    p = HERE / name
    return f"<img class='img' style='{style}' src='data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}'>"


slides = []


def slide(title, body, kicker=""):
    slides.append(f"""<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}
<div class="foot">KiTherm · TO-220 standing upright · case_studies/to220_vertical</div></section>""")


def th(k):
    return f"{R[k]['theta_JA']:.1f}"


def build():
    slides.append("""<section class="slide title"><div class="kicker">Case study · Part models, Vias</div>
<h1 class="big">A TO-220 standing upright</h1>
<p class="lead">Through-hole parts in KiTherm: KiCad's own TO-220 footprint and 3D model on a small board, a die on the tab, solder in the holes, and the datasheet's θJA.</p>
<p class="meta">KiTherm 0.3 · SPARTA · KiCad 10.0.8 · 2026-12-10</p></section>""")
    slide("Does a through-hole part work? Yes", f"""{img('boards.png', 'max-height:300px')}
<ul class="big"><li>KiCad's <code>TO-220-3_Vertical</code> footprint and STEP model, embedded in a 50 × 50 mm, 1.6 mm, 2-layer board (1 oz, solder mask), lying flat</li>
<li>1 W in the part, still air at 25 °C, natural convection + radiation (ε 0.9); copper from <code>kicad-cli</code></li>
<li>Every setup meshes and solves in under 10 s (50–115 k elements); the heat balance closes to 0.00 %</li></ul>""", "The question")
    slide("How the tool builds a through-hole part", f"""<div class="cols"><div><ul class="big">
<li><b>Plated holes:</b> 8-sided prisms of the drill's area. A component's hole is the plating plus <b>solder</b> round the lead (new: <i>Through-hole pad fill</i>, 58 W/mK)</li>
<li><b>Leads</b> pass through the holes; where they overlap, the lead wins</li>
<li><b>Fillets</b> on the far side (new): a solder cone on each plated pad, 0.5 mm high</li>
<li><b>Die on the tab</b> (new): the die stands against the tab, inside the moulding</li></ul></div>
<div>{img('section_plain_die.png', 'max-height:560px')}</div></div>""", "The model")
    slide("Die inside: on a tab standing up", f"""<div class="cols" style="grid-template-columns:1.5fr 1fr;gap:28px"><div>{img('ui_die_on_tab.png', 'max-height:560px')}</div><div><ul>
<li><i>Sits on</i> → <b>the side of a tab standing up</b> (TO-220, TO-247…)</li>
<li>The tab must be its own solid: <i>Split by colour</i> first</li>
<li>The die's attach goes against the largest metal face that the body covers; the die reaches into the moulding</li>
<li>Width along the tab, length up it, thickness into the moulding; default 60 % × 50 % of the covered face, 0.25 mm</li>
<li>Before, a vertical die could only be faked by height</li></ul></div></div>""", "New in the tool")
    slide("Six ways to set up the part", """<table class="t small">
<tr><th>Setup</th><th>What it is</th></tr>
<tr><td>one solid</td><td>the library model as it comes (body, tab, leads one solid); the default suggestion puts the heat in all of it at 20 W/mK</td></tr>
<tr><td>split</td><td><i>Split by colour</i>: tab and leads become C194 lead frame (260 W/mK); the body makes the heat</td></tr>
<tr><td>die on the tab</td><td>split + a 4 × 4 × 0.25 mm silicon die on 25 µm of solder against the tab; body = moulding (0.8 W/mK)</td></tr>
<tr><td>edited model</td><td><code>tools/join_tab.py</code>: the tab joined to the centre lead (the library model leaves 1.26 mm of moulding between them), leads trimmed to 2 mm below the board (from 8.15 mm)</td></tr>
<tr><td>holes empty, no fillet</td><td>as the tool was before this change</td></tr>
<tr><td>boards</td><td>pads only, or a 20 × 12 mm drain pour on both sides</td></tr></table>""", "Setups")
    slide("θJA by setup", img("theta_ja.png", "max-height:560px"), "Results")
    slide("The tab joined to the centre lead, on the drain pour", f"""<div class="cols"><div>{img('section_pour_edited_die.png', 'max-height:560px')}</div><div><ul class="big">
<li>θJA <b>{th('pour_edited_die')} K/W</b>, against {th('pour_die')} with the library model's gap</li>
<li>The board now carries {R['pour_edited_die']['heat_from_board_W']:.2f} W of the 1 W (0.22 W with the gap)</li>
<li>With pads only, joining changes little ({th('plain_die')} → {th('plain_edited_die')} K/W): no copper to draw the heat into</li></ul></div></div>""", "Results")
    slide("Against the datasheet", f"""<ul class="big">
<li>TO-220 MOSFET datasheets rate θJA at <b>62 K/W</b> (Infineon IRFB7540: maximum, "TO-220", measured at Tj ≈ 90 °C; others 62.5). A package rating: its board, leads and fixture are not given. No fully specified measurement was found, so this is a plausibility check.</li>
<li>Drain pour, edited model: <b>{th('pour_edited_die')} K/W, 2 % under</b>. Pads only: {th('plain_edited_die')} K/W, 40 % over.</li>
<li>With pads only, {R['plain_edited_die']['heat_from_part_W']:.2f} W leaves through the package's own ~550 mm² at ~18 W/m²K (10.5 convection + 8 radiation), about 98 K/W on its own. Getting to 62 K/W needs more surface, or heat drawn off through the leads (a test fixture or socket).</li>
<li><b>Die to tab:</b> 0.7–0.85 K at 1 W; datasheet θJC 0.95 K/W max. Not a θJC test (the tab is not held at a fixed temperature), but the right size.</li>
<li>Mesh: half the sizes (238 k elements) moved θJA by 0.1 K/W.</li></ul>""", "Check")
    slide("What it shows", f"""<ul class="big">
<li><b>Through-hole parts work:</b> leads through plated holes, copper on both sides, KiCad's copper export included</li>
<li><b>Where the heat is made matters:</b> heat in the whole body reads 12–17 K/W cooler than a die behind the moulding</li>
<li><b>The model matters more than the solver:</b> KiCad's TO-220 has its tab cut off from the centre lead; joining them takes θJA from {th('pour_die')} to {th('pour_edited_die')} K/W on the pour board</li>
<li><b>Solder in the hole and fillets change little:</b> {th('pour_edited_die_nofill')} → {th('pour_edited_die')} K/W (under 0.5 %): the lead fills most of the hole. On by default, at almost no cost</li></ul>""", "Summary")
    slide("Not modelled, and what's next", """<ul class="big">
<li>Heat drawn off by a test fixture, socket or wires on the leads</li>
<li>A heatsink on the tab: needs a surface group for the tab's back face</li>
<li>Tin-plated tab and leads: lower emissivity than the 0.9 used here</li>
<li>The fillet on the part's own side</li>
<li>A measured TO-220 in still air with its board and leads given would turn this check into a validation</li></ul>""", "Limits")
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(slides)}</body></html>"
    f = HERE / "slides.html"
    f.write_text(html)
    shots = Path("/tmp/to220_slides")
    shots.mkdir(exist_ok=True)
    js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{f}');
  await p.pdf({{ path: '{HERE / "to220_vertical_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
  const n = await p.$$eval('section.slide', (x) => x.length);
  for (let i = 0; i < n; i++) {{
    await p.evaluate((k) => {{ document.querySelectorAll('section.slide').forEach((s, j) => s.style.display = j === k ? 'block' : 'none'); }}, i);
    await p.screenshot({{ path: '{shots}/slide_' + String(i + 1).padStart(2, '0') + '.png' }});
  }}
  console.log('slides', n);
  await b.close();
}})();
"""
    js_f = shots / "_print.js"
    js_f.write_text(js)
    subprocess.run(["node", str(js_f)], check=True, cwd="/tmp")
    f.unlink()


if __name__ == "__main__":
    build()
