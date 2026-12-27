"""Slide deck (PDF) of the study: HTML slides at 16:9 printed with Chromium
(Playwright), from study_results.json and the figures.

    python case_studies/current_in_copper/tools/figures.py
    python case_studies/current_in_copper/slides.py      # -> current_in_copper_slides.pdf
                                                         #    (page PNGs in /tmp/current_in_copper_slides/ to check)
"""
from __future__ import annotations

import base64
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tools"))
import tables as TB  # noqa: E402

R = TB.R
CSS = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0]
CSS += """
.img { width: 100%; object-fit: contain; display: block; margin: 0 auto; }
.t.small td, .t.small th { font-size: 18px; padding: 8px 8px; }
.kpis b { font-size: 36px; }
"""


def img(name, style=""):
    return f"<img class='img' style='{style}' src='data:image/png;base64,{base64.b64encode((HERE / name).read_bytes()).decode()}'>"


def bullets(*items):
    return "<ul class='big'>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"


slides = []


def slide(title, body, kicker):
    slides.append(f"""<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}
<div class="foot">KiTherm · Current in copper · case_studies/current_in_copper</div></section>""")


def build():
    slides.append("""<section class="slide title"><div class="kicker">Case study · Heat sources</div>
<h1 class="big">Current in copper</h1>
<p class="lead">Copper that heats itself, against a measured board, the IPC-2152 charts, and mesh against voxel on a real converter.</p>
<p class="meta">KiTherm 0.4.1 · SPARTA · 2026-12-27</p></section>""")
    slide("The short answer", """<div class="kpis">
<div><span>Wide track, 200mil</span><b>within 1K</b><i>of the thermocouples</i></div>
<div><span>IPC-2152, up to 30K</span><b>within 0.8K</b><i>of the charts' fit, 12 runs</i></div>
<div><span>Narrow track, 27mil</span><b>17–25% high</b><i>against the thermocouples</i></div>
<div><span>Buck at 30A</span><b>@@BUCKGAP@@</b><i>mesh against voxel, added rise</i></div></div>""" + bullets(
        "The IPC-2152 fit reads the narrow track 15 to 27% high too",
        "A lone narrow track needs FR4's <b>in-plane</b> conductivity: 0.5 to 0.7W/mK, not the 0.3 default",
        "The study found and fixed a mesh error along such tracks"), "Results at a glance")
    slide("A measured board", img("via_maps.png", "max-height:290px") + bullets(
        "Adam and Brooks, TRM Case Study No. 2 (2016): 165 × 53mm, copper 2.1mil on top, 2.9mil at the bottom",
        "27mil and 200mil tracks; the current goes through one 10mil via, top to bottom",
        "Thermocouples on the track and on the via; still air at 25°C; FR4 conductivity measured too"), "1 · Measurement")
    slide("Wide track matches, narrow track reads hot", img("via_points.png", "max-height:370px") + bullets(
        "Whether the via runs hotter than its track comes out right in all four cases",
        "One convection coefficient per board side: a narrow hot track really cools a bit better"), "1 · Measurement")
    slide("Every number", TB.html(TB.via()) + "<p class='note'>Percent of the measured rise above 25°C. TRM is the authors' own simulation. Mesh method unless it says voxel; voxel cells 0.2mm.</p>", "1 · Measurement")
    slide("FR4's in-plane conductivity decides a narrow track", TB.html(TB.fr4()) + bullets(
        "Glass cloth conducts along the board: this FR4 measured 0.68W/mK along it, 0.51 through it",
        "A wide track or a plane barely notices",
        "Set it in <i>Materials &amp; geometry</i>, <i>in-plane</i>"), "1 · Measurement")
    slide("IPC-2152 tracks", img("ipc_tracks.png", "max-height:370px") + bullets(
        "The charts' own test board: 366 × 142mm polyimide, hung upright, 305mm tracks, mean rise of the middle 152mm",
        "Against Brooks and Adam's fit of the charts (2015)"), "2 · IPC-2152")
    slide("Every IPC-2152 run", TB.html(TB.ipc()) + "<p class='note'>KiTherm's rise (mesh) and its gap to the fit, at the current where the fit gives 10, 30 and 60K. "
          f"Voxel at 30K, 2oz: {R['ipc_2oz_voxel_25mil_30K']['rise_K']:.1f}K (25mil), {R['ipc_2oz_voxel_100mil_30K']['rise_K']:.1f}K (100mil).</p>", "2 · IPC-2152")
    slide("The buck example at a rising current", img("buck_current.png", "max-height:400px") + bullets(
        "4 layers of 2oz, still air; the parts' own 3.5W stays the same",
        "The loss goes with the square of the current"), "3 · A real board")
    slide("Mesh against voxel", TB.html(TB.buck()) + "<p class='note'>First row: temperatures without current, mesh / voxel. Below: what the copper's heat adds. Voxel cells 0.4mm.</p>", "3 · A real board")
    b, n = R[TB.key("mesh", "paper", 27, 4.75, "_before")], R[TB.key("mesh", "paper", 27, 4.75)]
    slide("Found on the way: finer mesh along tracks", img("mesh_cut.png", "max-height:330px") + bullets(
        "Most of a lone track's rise is in the laminate close to it: large elements there read low",
        f"Measured board, 27mil at 4.75A: {b['track_C']:.1f}°C before, {n['track_C']:.1f}°C now, voxel {R[TB.key('voxel', 'paper', 27, 4.75, '_c02')]['track_C']:.1f}°C",
        "Exact case (track over a cold plate): 40% low before, 12% now, voxel 4%"), "New in the tool")
    slide("What to take from it", bullets(
        "Wide tracks matched the measurement within 1K",
        "A lone narrow track: set FR4's in-plane conductivity, and prefer the voxel method",
        "In the one measured case it then read 17 to 25% hot, as the IPC-2152 fit does")
          + "<p class='note'>Limits: one measured board; the charts through a fit; the buck has no current measurement; DC only (no skin or proximity effect).</p>", "Summary")
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(slides)}</body></html>"
    run = {m: [R[f"buck_{m}_{a}A"]["T_max_C"] for a in (0, 30)] for m in ("mesh", "voxel")}
    gap = max(abs((run["mesh"][1][p] - run["mesh"][0][p]) - (run["voxel"][1][p] - run["voxel"][0][p])) for p in run["mesh"][0])
    html = html.replace("@@BUCKGAP@@", f"within {gap:.1f}K")
    f = HERE / "slides.html"
    f.write_text(html)
    shots = Path("/tmp/current_in_copper_slides")
    shots.mkdir(exist_ok=True)
    js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{f}');
  await p.pdf({{ path: '{HERE / "current_in_copper_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
  const n = await p.$$eval('section.slide', (x) => x.length);
  for (let i = 0; i < n; i++) {{
    await p.evaluate((k) => {{ document.querySelectorAll('section.slide').forEach((s, j) => s.style.display = j === k ? '' : 'none'); }}, i);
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
