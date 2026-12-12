"""How via prisms are meshed: a 16:9 PDF deck (HTML printed by Chromium
through Playwright, as docs/natural_convection/make_deck.py).

    python docs/via_mesh/make_deck.py   -> via_mesh_slides.pdf

Uses stats.json and the three cuts written by make_images.py.
"""
from __future__ import annotations

import base64
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ST = json.loads((HERE / "stats.json").read_text())
OUT = HERE / "via_mesh_slides.pdf"


def img(name):
    return f"data:image/png;base64,{base64.b64encode((HERE / name).read_bytes()).decode()}"


CSS = (REPO / "case_studies/via_validation/slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
.slide.title { background: linear-gradient(135deg, #fff 55%, #fee2e2); }
.shot { width: 100%; border: 1px solid #d9dee7; border-radius: 10px; }
.shot.sq { width: auto; max-height: 440px; display: block; margin: 0 auto; }
.verdict { font-size: 22px; background: #f0fdf4; border-left: 4px solid #15803d; padding: 12px 18px; margin: 4px 0 18px; }
"""
S = []
FOOT = '<div class="foot">KiTherm · how via prisms are meshed · 2026-12-10</div>'


def slide(body, cls=""):
    S.append(f'<section class="slide {cls}">{body}{FOOT}</section>')


v = ST["tets_per_small_via"]
g = ST["via_groups"]
e = ST["via_1_edge_mm"]
n_via_tets = sum(x["tets"] for x in g.values())

slide("""<div class="kicker">KiTherm · vias and mesh</div>
<h1 class="big">How via prisms are meshed</h1>
<p class="lead">Each via is a solid 8-sided prism with one effective conductivity. Is it really a volume in the mesh, and how fine?</p>
<p class="meta">Checked on the 4-layer buck DC-DC example, whole board, KiTherm 0.3.0</p>""", "title")

slide(f"""<div class="kicker">Answer</div><h1>Yes: every via is its own meshed volume</h1>
<p class="verdict">Gmsh fills each prism with tetrahedra, and it shares nodes and faces with the FR4 and copper around it, so the mesh is conformal.</p>
<img class="shot" src="{img('section_q2.png')}">""")

slide(f"""<div class="kicker">The model</div><h1>What the model builds</h1>
<div class="cols"><div>
<ul>
<li><b>8 flat sides, the drill's area</b> (0.3 mm drill: r 0.158 mm, sides 0.121 mm), from the bottom copper to the top copper.</li>
<li><b>Why not a cylinder:</b> round walls crossing 35 µm copper gave folded triangles, and Gmsh faceted a 0.3 mm cylinder to ~6 sides (−8.7 % area).</li>
<li><b>No barrel:</b> one effective k (area formula, or a 2D cell for micro and blind vias).</li>
<li><b>Copper wins overlaps:</b> a via's slice inside a copper layer is plain copper, so a through via is one piece per stretch of laminate.</li>
<li><b>Size:</b> the copper size (0.5 mm), 0.1 mm near heat sources.</li>
</ul></div><div>
<img class="shot sq" src="{img('via_zoom.png')}">
<p class="small">One element across: 8 triangles fanned from a centre node, edges shared with the FR4.</p>
</div></div>""")

rows = "".join(f"<tr><td>{k}</td><td>{x['drill']} mm</td><td>{x['count']}</td><td>{x['tets']:,}</td></tr>" for k, x in g.items())
slide(f"""<div class="kicker">Measured</div><h1>The buck DC-DC board in numbers</h1>
<div class="cols"><div>
<table class="t"><tr><th>Group</th><th>Drill</th><th>Prisms</th><th>Tets</th></tr>{rows}</table>
<ul>
<li>Mesh: {ST['nodes']:,} nodes, {ST['tets']:,} tets</li>
<li>Tets in vias: {n_via_tets:,} = <b>{ST['via_share_pct']} %</b> of the mesh</li>
<li>Per 0.3 mm via: median <b>{v['median']:.0f}</b> (min {v['min']}); <b>~{round(v['under_q2_median'], -2):,.0f}</b> under Q2</li>
<li>Edges in vias: median {e['median']:.2f} mm ({e['p5']:.3f} – {e['p95']:.2f} mm)</li>
<li>Meshed volume = CAD volume</li>
</ul></div><div>
<img class="shot" src="{img('plan_q2.png')}">
</div></div>""")

slide("""<div class="kicker">Summary</div><h1>What this means</h1>
<ul>
<li>Vias carry heat through their own elements, joined node to node with the planes and the laminate: no contact or averaging step.</li>
<li>One element across a via is enough: its conductivity is uniform, and the validation (within +1 … +2.5 % of a detailed barrel) used the same prism.</li>
<li>Vias cost little: 3.4 % of the tets on the buck board. Under a heat source they are 7× finer.</li>
<li>For very dense via fields, the experimental <code>via_mode: "blocks"</code> replaces an array with one anisotropic block.</li>
</ul>""")

html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(S)}</body></html>"
TMP = Path(tempfile.mkdtemp())
(TMP / "deck.html").write_text(html)
(TMP / "print.js").write_text(f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch(); const p = await b.newPage();
  await p.goto('file://{TMP / "deck.html"}'); await p.waitForTimeout(500);
  await p.pdf({{ path: '{OUT}', width: '1280px', height: '720px', printBackground: true }});
  await b.close();
}})();""")
subprocess.run(["node", str(TMP / "print.js")], check=True, cwd=TMP)
print("deck:", OUT, len(S), "slides")
