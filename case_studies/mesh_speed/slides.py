"""Slide deck (PDF) of the mesh speed study: HTML slides at 16:9 printed with
Chromium (Playwright), as the other case-study decks.

    python case_studies/mesh_speed/stages.py     # results/stages.json
    python case_studies/mesh_speed/amdahl.py     # results/amdahl.json
    python case_studies/mesh_speed/plots.py      # fig_*.png
    python case_studies/mesh_speed/slides.py     # -> mesh_speed_slides.pdf
"""
from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"


def J(name, default=None):
    p = RES / name
    return json.loads(p.read_text()) if p.exists() else (default if default is not None else {})


ST = J("stages.json")
AM = J("amdahl.json")
FIND = json.loads((HERE / "findings.json").read_text()) if (HERE / "findings.json").exists() else {}
slides: list[str] = []


def img(name, cls="chart", style=""):
    p = HERE / name
    if not p.exists():
        return f"<p class='note'>[{name} missing]</p>"
    return f"<img class='{cls}' style='{style}' src='data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}'>"


def slide(title, body, kicker=""):
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}'
                  f'<div class="foot">KiTherm · mesh speed study · {FIND.get("date", "")}</div></section>')


def build():
    """The slides themselves come from findings.json (written from the results)."""
    t = FIND.get("title_slide", {})
    slides.append(f"""<section class="slide title"><div class="kicker">KiTherm · case study</div>
<h1 class="big">{t.get('title', 'Can meshing be made much faster?')}</h1>
<p class="lead">{t.get('lead', '')}</p><p class="meta">{t.get('meta', '')}</p></section>""")
    for s in FIND.get("slides", []):
        body = s.get("html", "")
        for k, v in (s.get("images") or {}).items():
            body = body.replace("{" + k + "}", img(v["file"], style=v.get("style", "")))
        slide(s["title"], body, s.get("kicker", ""))


CSS = """
@page { size: 1280px 720px; margin: 0; }
* { box-sizing: border-box; }
body { margin: 0; font-family: Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif; color: #1d2330; }
.slide { width: 1280px; height: 720px; padding: 48px 72px 48px; position: relative; page-break-after: always; background: #fff; overflow: hidden; }
.slide.title { background: linear-gradient(135deg, #fff 60%, #dbeafe); display: flex; flex-direction: column; justify-content: center; }
.kicker { color: #1d4ed8; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; font-size: 15px; }
h1 { font-size: 34px; margin: 6px 0 18px; letter-spacing: -.01em; }
h1.big { font-size: 54px; max-width: 1000px; }
p, li { font-size: 19px; line-height: 1.42; }
.lead { font-size: 25px; max-width: 1020px; color: #333; }
.meta { color: #667085; font-size: 17px; }
.cols { display: grid; grid-template-columns: 1.1fr 1fr; gap: 36px; align-items: start; }
.chart { width: 100%; max-height: 430px; object-fit: contain; display: block; margin: 0 auto 8px; }
.t { border-collapse: collapse; width: 100%; font-size: 16px; }
.t th { text-align: left; color: #667085; font-weight: 600; border-bottom: 2px solid #d9dee7; padding: 6px 8px; }
.t td { border-bottom: 1px solid #e8ebf0; padding: 6px 8px; vertical-align: top; }
.t td.n, .t th.n { text-align: right; font-variant-numeric: tabular-nums; }
.ok { color: #15803d; font-weight: 700; }
.bad { color: #b91c1c; font-weight: 700; }
.note { color: #667085; font-size: 15px; margin-top: 12px; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin: 6px 0 20px; }
.kpis div { border: 1px solid #d9dee7; border-radius: 12px; padding: 14px 18px; }
.kpis span { display: block; color: #667085; font-size: 15px; }
.kpis b { display: block; font-size: 38px; margin: 2px 0; }
.kpis i { font-style: normal; color: #1d4ed8; font-weight: 600; font-size: 16px; }
ul.big li { font-size: 21px; margin: 8px 0; }
code { background: #f1f3f6; padding: 0 5px; border-radius: 4px; font-size: .9em; white-space: nowrap; }
p.small, li.small { font-size: 16px; line-height: 1.38; }
.foot { position: absolute; bottom: 18px; left: 72px; color: #98a2b3; font-size: 13px; }
"""


def main():
    build()
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(slides)}</body></html>"
    f = HERE / "_slides.html"
    f.write_text(html)
    js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{f}');
  await p.pdf({{ path: '{HERE / "mesh_speed_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
  const n = await p.$$eval('section.slide', (x) => x.length);
  for (let i = 0; i < n; i++) {{
    await p.evaluate((k) => {{ document.querySelectorAll('section.slide').forEach((s, j) => s.style.display = j === k ? 'block' : 'none'); }}, i);
    await p.screenshot({{ path: '{HERE}/_slide_' + String(i + 1).padStart(2, '0') + '.png' }});
  }}
  console.log('slides', n);
  await b.close();
}})();
"""
    pj = HERE / "_print.js"
    pj.write_text(js)
    subprocess.run(["node", str(pj)], check=True, cwd="/tmp")
    pj.unlink()
    f.unlink()


if __name__ == "__main__":
    main()
