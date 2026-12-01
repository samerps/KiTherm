"""Slide deck (PDF) of the Gmsh 5 nightly study: HTML slides at 16:9 printed
with Chromium (Playwright), from results.json and the figures.

    python case_studies/gmsh5_nightly/figures.py charts      # + board / section / mesh3d (see figures.py)
    python case_studies/gmsh5_nightly/slides.py              # -> gmsh5_nightly_slides.pdf
"""
from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = json.loads((HERE / "results.json").read_text())
Q = ["Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8", "Q9"]


def img(name, style=""):
    p = HERE / name
    if not p.exists():
        return f"<p class='note'>({name} not made)</p>"
    return f"<img src='data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}' style='{style}'>"


def s(v) -> str:
    return str(int(v + 0.5))


slides = []


def slide(title, body, kicker="", cls=""):
    slides.append(f"""<section class="slide {cls}"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}
<div class="foot">KiTherm · Gmsh 5 nightly and multi-core meshing · case_studies/gmsh5_nightly</div></section>""")


def build():
    F, RB, BF, BR = R["bms_fresh"], R["bms_rebuild"]["runs"], R["buck_fresh"], R["buck_rebuild"]["runs"]
    t4, t5 = F["mesh_total_s"]["g4"], F["mesh_total_s"]["g5"]
    st = F["stages_s"]
    hx = R["bms_rebuild"]["Tmax_C_hxt"]["g5"]
    dT = max(abs(hx[q] - F["Tmax_C"]["g5"][q]) for q in Q)

    slides.append(f"""<section class="slide title"><div class="kicker">Case study · Mesh</div>
<h1 class="big">Gmsh 5 nightly and multi-core meshing</h1>
<p class="lead">On the LibreSolar BMS C1 power stage, Gmsh's unreleased 5.0 meshed {100 * (1 - t5 / t4):.0f} % faster than 4.15.2, with the same temperatures.
Most of a build still runs on one core; HXT is the one 3D mesher that uses more, and whether it pays depends on the board.</p>
<p class="meta">KiTherm · Gmsh 4.15.2 vs 5.0.0.dev20261201 · 4-core Linux container · 2026-12-01</p></section>""")

    slide("The board: LibreSolar BMS C1", f"""<div class="cols" style="grid-template-columns:1.25fr 1fr;gap:28px">
<div>{img('board_iso.png', 'width:100%')}</div>
<div>{img('board_top.png', 'width:100%;border:1px solid #e5e7eb')}
<p class="small" style="margin-top:12px"><b>Open hardware</b> (github.com/LibreSolar/bms-c1, CERN-OHL-W 2.0): 135 × 70 mm, 4 layers, 70 µm copper.
<b>Simulated region</b> (blue): the power stage, 58 × 39 mm, with eight TOLL MOSFETs Q2–Q9 at 1 W each, natural convection and radiation (ε 0.9).</p>
<p class="note" style="font-size:14px;margin-top:6px">Rendered with <code>kicad-cli pcb render</code> and KiCad's 3D library. LibreSolar's
manufacturer models (connectors, shunt, inductor) are not distributed, so those parts show as pads.</p></div></div>""", "Setup")

    slide("The mesh: 9.16 M tetrahedra", f"""<div class="cols" style="grid-template-columns:1.2fr 1fr;gap:28px">
<div>{img('mesh_3d.png', 'width:100%')}
<p class="note" style="font-size:14px;margin-top:4px">KiTherm's Mesh › 3D view: the MOSFET bodies (orange) on the copper of the cropped region.</p></div>
<div><ul style="margin-top:0;padding-left:22px">
<li style="font-size:18px">{F['tets']['g5'] / 1e6:.2f} M tetrahedra, 1.62 M nodes, {F['surface_triangles']['g5'] / 1e6:.2f} M surface triangles</li>
<li style="font-size:18px">0.1 mm near the MOSFETs, 0.5 mm in copper, 3 mm elsewhere; 0.025 mm along pad edges</li>
<li style="font-size:18px">Peak memory while meshing: {F['mesh_peak_GB']['g5']} GB</li></ul>
{img('mesh_section.png', 'width:100%;margin-top:8px;border:1px solid #e5e7eb')}
<p class="note" style="font-size:14px;margin-top:4px">Cut through Q2 (board y = 86 mm), height × 2: MOSFET body (orange), solder attach (grey), copper (brown), laminate (green).</p></div></div>""", "Setup")

    slide("Gmsh 5 vs 4.15.2: a fresh build", f"""<div class="kpis">
<div><span>mesh, whole</span><b>{t5} s</b><i>was {t4} s ({100 * (t5 / t4 - 1):+.0f} %)</i></div>
<div><span>volume mesh</span><b>{st['volume mesh (Delaunay)']['g5']} s</b><i>was {st['volume mesh (Delaunay)']['g4']} s</i></div>
<div><span>copper conversion</span><b>{st['copper conversion']['g5']} s</b><i>was {st['copper conversion']['g4']} s</i></div>
<div><span>end to end, with solves</span><b>{F['end_to_end_min']['g5']:.0f} min</b><i>was {F['end_to_end_min']['g4']:.0f} min</i></div></div>
{img('stages.png', 'width:100%;max-height:330px;object-fit:contain;display:block;margin:0 auto')}""", "Results")

    rows = "".join(f"<tr><td>{q}</td><td>{F['Tmax_C']['g4'][q]:.2f}</td><td>{F['Tmax_C']['g5'][q]:.2f}</td><td>{hx[q]:.2f}</td></tr>" for q in Q)
    slide("Same temperatures", f"""<div class="cols" style="grid-template-columns:1fr 1fr">
<div><table class="t" style="font-size:17px"><tr><th>MOSFET</th><th>Gmsh 4, Delaunay</th><th>Gmsh 5, Delaunay</th><th>Gmsh 5, HXT</th></tr>{rows}</table>
<p class="note" style="font-size:14px">Tmax in °C, 1 W each, 25 °C air.</p></div>
<div><ul class="big" style="margin-top:0">
<li>Gmsh 5 against 4.15.2: the same to <b>0.01 K</b>, with {F['tets']['g5'] - F['tets']['g4']:+,} tets ({100 * (F['tets']['g5'] / F['tets']['g4'] - 1):+.3f} %).</li>
<li>HXT against Delaunay: within <b>{dT:.2f} K</b>, with {RB['g5_hxt']['tets'] / 1e6:.2f} M tets instead of {RB['g5_delaunay']['tets'] / 1e6:.2f} M. Gmsh 4 and 5 give the same HXT result.</li>
<li>No degenerate tetrahedra in any run.</li></ul></div></div>""", "Results")

    slide("Which stages use the cores", f"""{img('cores.png', 'width:100%;max-height:380px;object-fit:contain;display:block;margin:0 auto')}
<ul style="margin-top:4px">
<li style="font-size:19px"><b>One core:</b> the KiCad export, OpenCASCADE's fragment (half of a fresh build; its parallel switch measured no faster) and Gmsh's Delaunay volume mesher, in both Gmsh versions.</li>
<li style="font-size:19px"><b>All cores:</b> only the surface mesh, a few percent of the build. (KiTherm capped Gmsh at 8 threads then; it now uses every core.)</li></ul>""", "Cores")

    slide("Delaunay vs HXT, from the cached geometry", f"""{img('rebuild.png', 'width:100%;max-height:390px;object-fit:contain;display:block;margin:0 auto')}
<ul style="margin-top:4px">
<li style="font-size:19px"><b>BMS C1:</b> HXT is 3× faster than Delaunay on Gmsh 4 ({s(RB['g4_hxt']['volume_s'])} s against {s(RB['g4_delaunay']['volume_s'])} s). On Gmsh 5, Delaunay on one core is already {s(RB['g5_delaunay']['volume_s'])} s, and HXT {s(RB['g5_hxt']['volume_s'])} s.</li>
<li style="font-size:19px"><b>Buck board:</b> HXT is slower ({s(BR['g5_hxt']['volume_s'])} s on 3 cores against {s(BR['g5_delaunay']['volume_s'])} s on 1), so KiTherm keeps Delaunay first.</li></ul>""", "Cores")

    b4, b5 = BF["mesh_total_s"]["g4"], BF["mesh_total_s"]["g5"]
    r4, r5 = RB["g4_delaunay"]["mesh_total_s"], RB["g5_delaunay"]["mesh_total_s"]
    slide("Gmsh 5 is not faster on every board", f"""<div class="cols"><div>
<table class="t"><tr><th>Mesh, whole (Delaunay)</th><th>Gmsh 4</th><th>Gmsh 5</th><th>Change</th></tr>
<tr><td>BMS C1, fresh build</td><td>{t4} s</td><td>{t5} s</td><td class="ok">{100 * (t5 / t4 - 1):+.0f} %</td></tr>
<tr><td>BMS C1, from the cached geometry</td><td>{s(r4)} s</td><td>{s(r5)} s</td><td class="ok">{100 * (r5 / r4 - 1):+.0f} %</td></tr>
<tr><td>buck DC-DC, fresh build</td><td>{s(b4)} s</td><td>{s(b5)} s</td><td>{100 * (b5 / b4 - 1):+.0f} %</td></tr></table></div>
<div><ul class="big" style="margin-top:0">
<li>On BMS C1 (9.2 M tets) Gmsh 5 is faster in the copper conversion, the fragment and the volume mesh, all on one core.</li>
<li>On the buck board (2.0 M tets) every stage takes the same time: fragment {s(BF['stages']['fragment']['g4'][0])} s, volume mesh {s(BF['stages']['volume mesh (Delaunay)']['g4'][0])} / {s(BF['stages']['volume mesh (Delaunay)']['g5'][0])} s.</li>
<li>One run per setting: the same run repeated differs by up to about 20 %.</li></ul></div></div>""", "Results")

    slide("On a Mac with more cores", """<div class="cols"><div><ul class="big" style="margin-top:0">
<li><b>The Mac builds can use every core:</b> the pip wheel of Gmsh 4.15.2 and the 5.0 nightly for Apple Silicon have LLVM's OpenMP built in; Homebrew's Gmsh depends on libomp.</li>
<li><b>But KiTherm's stages mostly run on one core,</b> so a faster core helps more than more cores.</li>
<li><b>HXT</b> is the stage that would gain from more cores. <i>Settings › Tool locations › Meshing</i> picks it and the threads (default: every core).</li></ul></div>
<div><p style="margin-top:0"><b>Try it</b>: <i>Settings › Meshing › HXT</i>, or for one run (the volume mesh line in the build log):</p>
<div class="formula" style="font-size:17px"><code>KT_ALGO3D=hxt KT_THREADS=$(sysctl -n hw.ncpu) kitherm build board.thermal.json</code></div>
<p class="small" style="margin-top:16px"><b>Measure the cores</b> per stage, as here:</p>
<div class="formula" style="font-size:16px"><code>python case_studies/gmsh5_nightly/cpu_sample.py run -- kitherm build board.thermal.json</code><br>
<code>python case_studies/gmsh5_nightly/cpu_stages.py run</code></div>
<p class="note" style="font-size:15px">Activity Monitor › Window › CPU History shows the same at a glance: one core busy for most of a build.</p></div></div>""", "Your computer")

    slide("Using the Gmsh nightly in KiTherm", """<ul class="big">
<li><b>Settings › Experimental › Gmsh nightly:</b> ticking it downloads this computer's nightly from gmsh.info into KiTherm's own folder, beside your Gmsh (checksum checked). <b>Update</b> fetches a newer build; the log says when the copy is over 14 days old.</li>
<li><b>Or your own Gmsh 5:</b> <code>pip install --pre --no-deps --target ~/gmsh5 -i https://gmsh.info/python-packages-dev-nox gmsh</code>, then Tool locations › Gmsh.</li>
<li><b>Switched off,</b> KiTherm goes back to the released Gmsh. Meshes made with the nightly are kept apart, never reused by 4.x.</li>
<li>Also <code>kitherm setup --gmsh-nightly</code>; <code>KT_GMSH_NIGHTLY=0/1</code> for one run.</li></ul>""", "How")

    slide("Summary", f"""<ul class="big">
<li><b>Gmsh 5 nightly:</b> the BMS C1 mesh {t4} s → {t5} s ({100 * (t5 / t4 - 1):+.0f} %), the same temperatures to 0.01 K. No gain on the smaller buck board.</li>
<li><b>Cores:</b> only the surface mesh uses them all. The fragment and the Delaunay volume mesh run on one core in both versions.</li>
<li><b>HXT</b> uses 2.5–3 of 4 cores: 3× faster than Delaunay on BMS C1 with Gmsh 4, slower on the buck board. Temperatures within {dT:.2f} K.</li>
<li><b>Caveats:</b> one run per setting (about 20 % run-to-run); the nightly changes every night; HXT crashed in about 2 of 5 full-board meshes with Gmsh 4.15.2 in earlier tests (none here).</li></ul>""", "Summary")

    css = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0]
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body>{''.join(slides)}</body></html>"
    f = HERE / "slides.html"
    f.write_text(html)
    js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{f}');
  await p.pdf({{ path: '{HERE / "gmsh5_nightly_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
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
    build()
