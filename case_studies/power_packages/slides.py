"""Slide deck (PDF) of the TO-247 and DPAK study: HTML slides at 16:9 printed
with Chromium (Playwright), from study_results.json and the figures.

    python case_studies/power_packages/tools/figures.py
    python case_studies/power_packages/slides.py      # -> power_packages_slides.pdf
                                                      #    (page PNGs in /tmp/power_packages_slides/ to check)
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
<div class="foot">KiTherm · TO-247 and DPAK · case_studies/power_packages</div></section>""")


def th(k):
    return f"{R[k]['theta_JA']:.1f}"


def build():
    slides.append("""<section class="slide title"><div class="kicker">Case study · Part models</div>
<h1 class="big">TO-247 and DPAK</h1>
<p class="lead">The TO-220 check carried over to two more power packages from KiCad's library: a TO-247 standing up, and a DPAK on its pad. Both work; each needed one fix in the tool, found here.</p>
<p class="meta">KiTherm 0.3 · SPARTA · KiCad 10.0.8 · 2026-12-10</p></section>""")
    slide("Same board, two more packages", f"""{img('boards.png', 'max-height:300px')}
<ul class="big"><li>KiCad's <code>TO-247-3_Vertical</code> and <code>TO-252-2</code> footprints and STEP models, on the TO-220 study's 50 × 50 mm, 1.6 mm, 2-layer board (1 oz), lying flat</li>
<li>1 W, still air at 25 °C, natural convection + radiation (ε 0.9); copper from <code>kicad-cli</code></li>
<li>TO-247: pads only, or a 24 × 14 mm drain pour. DPAK: footprint only, or a 1 in² drain pad (the datasheets' two boards)</li></ul>""", "The question")
    slide("Setups", """<table class="t small">
<tr><th>Setup</th><th>TO-247 (die on the side of the tab)</th><th>DPAK (die on the tab)</th></tr>
<tr><td>suggestion</td><td>one solid: all of it makes the heat</td><td>tab and leads are solids already: the body makes the heat</td></tr>
<tr><td>split</td><td>metal split off by colour; the body makes the heat</td><td>(as the suggestion)</td></tr>
<tr><td>die</td><td>6 × 6 × 0.25 mm silicon on 25 µm SnPb, <i>Sits on: the side of a tab</i></td><td>3 × 3 × 0.25 mm silicon on 25 µm SnPb, <i>Sits on: a pad</i></td></tr>
<tr><td>edited model</td><td><code>tools/join_tab.py</code>: tab joined to the centre lead (KiCad's model leaves 2.74 mm of moulding), leads cut 2 mm below the board</td><td></td></tr></table>""", "Setups")
    slide("θJA by setup", img("theta_ja.png", "max-height:560px"), "Results")
    slide("TO-247: tab joined to the centre lead, on the drain pour", f"""<div class="cols"><div>{img('section_to247_pour_edited_die.png', 'max-height:500px')}</div><div><ul class="big">
<li>θJA <b>{th('to247_pour_edited_die')} K/W</b>; datasheets rate 40 K/W max in free air (IRFP460A, IRFP4668)</li>
<li>With KiCad's model as it is, {th('to247_pour_die')} K/W: the tab has no metal path to the board, as in the TO-220</li>
<li>The board carries {R['to247_pour_edited_die']['heat_from_board_W']:.2f} W of the 1 W</li></ul></div></div>""", "Results")
    slide("DPAK: footprint only and one square inch", f"""{img('section_dpak_1in2_die.png', 'max-height:330px')}<ul class="big">
<li>1 in² drain pad: <b>{th('dpak_1in2_die')} K/W</b> against <b>50</b> max "mounted on 1 in square PCB (FR-4)" (IRLR024N); the board carries {R['dpak_1in2_die']['heat_from_board_W']:.2f} W</li>
<li>Footprint only: <b>{th('dpak_min_die')} K/W</b> against 110 max (board not given; this case runs to {R['dpak_min_die']['T_max_C']:.0f} °C at 1 W)</li></ul>""", "Results")
    slide("Three fixes in the tool", """<ul class="big">
<li><b>DPAK die on its tab:</b> the die was centred on the moulding and hung 0.37 mm past the tab's inner edge. Now centred on the part of the pad the body covers; it says when a die reaches past the pad. Centred pads (QFN, HTSSOP) unchanged.</li>
<li><b>TO-247 crashed Gmsh:</b> polygon solder on KiCad's true-arc oval pads left crescents of bare copper with zero-angle tips; the threaded surface mesher segfaulted every time. Solder on a through-hole pad's own side now stays 50 µm inside the pad (TO-220 study: ≤ 0.11 K/W change).</li>
<li><b>TO-247 die in the mounting hole:</b> the hole goes through the moulding; the default put the die's top in air. A tab die is now checked against the moulding and slides down to fit (here 1.5 mm), or stops with a message if the user set an offset.</li></ul>""", "New in the tool")
    slide("What it shows, and the limits", f"""<ul class="big">
<li><b>Vertical TO-247 and SMD DPAK both work</b>, with the dies placed by the tool</li>
<li><b>Match the datasheet's board and you land near its rating:</b> TO-247 {th('to247_pour_edited_die')} vs 40, DPAK {th('dpak_1in2_die')} vs 50 K/W</li>
<li><b>KiCad's through-hole power models cut the tab off the drain lead</b> (TO-220, TO-247): join them for heat through the leads</li>
<li>Mesh: half the sizes moved θJA by 0.02 (TO-247) and 0.9 K/W (DPAK)</li>
<li>Limits: datasheet boards and fixtures are not given, so these are plausibility checks; TO-92 (die on a hidden paddle) not covered yet</li></ul>""", "Summary")
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(slides)}</body></html>"
    f = HERE / "slides.html"
    f.write_text(html)
    shots = Path("/tmp/power_packages_slides")
    shots.mkdir(exist_ok=True)
    js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{f}');
  await p.pdf({{ path: '{HERE / "power_packages_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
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
