"""Slide deck (PDF) of the coupling-with-radiation check: HTML slides at 16:9
printed with Chromium (Playwright); the chart with matplotlib.

    python case_studies/coupling_radiation/check.py --contrast                 # results_own.json
    python case_studies/coupling_radiation/check.py --contrast --engine elmer  # results_elmer.json
    python case_studies/coupling_radiation/slides.py                           # -> coupling_radiation_slides.pdf
"""
from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    p = HERE / name
    return json.loads(p.read_text()) if p.exists() else None


OWN, ELM, BMS = load("results_own.json"), load("results_elmer.json"), load("bms_c1.json")
ENG = {"own": "SPARTA", "elmer": "Elmer"}
LABEL = {"rad": "h 10 + ε 0.9", "natrad": "natural + ε 0.9", "conv": "h 10, no radiation"}


def chart():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = []
    for R in (OWN, ELM):
        if not R:
            continue
        for k, c in R["cases"].items():
            if "unlinearised" in c:
                rows.append((f"{LABEL[k]}\n{ENG[R['engine']]}", c["unlinearised"]["max_diff_K"], c["max_diff_K"]))
    if BMS:
        rows.append(("BMS C1, 8 × TOLL\nnatural + ε 0.9, SPARTA", BMS["unlinearised"]["max_diff_K"], BMS["linearised"]["max_diff_K"]))
    fig, ax = plt.subplots(figsize=(10, 4.6), dpi=150)
    x = range(len(rows))
    floor = 1e-4
    b1 = ax.bar([i - 0.2 for i in x], [r[1] for r in rows], 0.38, color="#c2410c", label="before: radiation non-linear in the unit solves")
    b2 = ax.bar([i + 0.2 for i in x], [max(r[2], floor) for r in rows], 0.38, color="#2563eb", label="now: radiation linearised at the case")
    for bars, vals in ((b1, [r[1] for r in rows]), (b2, [r[2] for r in rows])):
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, max(v, floor) * 1.25, f"{v:.3g}" if v >= 1e-3 else "<0.001",
                    ha="center", va="bottom", fontsize=9)
    ax.axhline(0.1, color="#15803d", ls="--", lw=1)
    ax.text(len(rows) - 0.5, 0.115, "0.1 K tolerance", color="#15803d", ha="right", fontsize=9)
    ax.set_yscale("log")
    ax.set_ylim(floor * 0.8, 40)
    ax.set_xticks(list(x), [r[0] for r in rows], fontsize=9)
    ax.set_ylabel("what-if vs solved Tmax at the case's powers (K)")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    fig.tight_layout()
    fig.savefig(HERE / "max_diff.png")
    plt.close(fig)


def img(name):
    p = HERE / name
    return f"data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}" if p.exists() else ""


slides = []


def slide(title, body, kicker="", cls=""):
    slides.append(f"""<section class="slide {cls}"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}
<div class="foot">KiTherm · coupling matrix with radiation · case_studies/coupling_radiation</div></section>""")


def table(R):
    if not R:
        return "<p class='note'>not run</p>"
    out = ["<table class='t'><tr><th>Case</th><th>Solved Tmax Q1 / Q2</th><th>What-if, now</th><th>Max diff now</th><th>Before</th></tr>"]
    for k, c in R["cases"].items():
        s, w = c["Tmax_C"], c["whatif_Tmax_C"]
        before = f"{c['unlinearised']['max_diff_K']:.2f} K" if "unlinearised" in c else "(linear)"
        out.append(f"<tr><td>{LABEL[k]}</td><td>{s['Q1']:.2f} / {s['Q2']:.2f} °C</td><td>{w['Q1']:.2f} / {w['Q2']:.2f} °C</td>"
                   f"<td class='ok'>{c['max_diff_K']:.4f} K</td><td>{before}</td></tr>")
    out.append("</table>")
    return "".join(out)


def build():
    chart()
    bms_txt = ""
    if BMS:
        sv = list(BMS["solved"].values())
        wu = list(BMS["unlinearised"]["whatif"].values())
        wl = list(BMS["linearised"]["whatif"].values())
        bms_txt = (f"Full solve {min(sv):.1f}–{max(sv):.1f} °C; what-if before {min(wu):.1f}–{max(wu):.1f} °C "
                   f"(max diff {BMS['unlinearised']['max_diff_K']:.2f} K); now {min(wl):.1f}–{max(wl):.1f} °C "
                   f"(max diff {BMS['linearised']['max_diff_K']:.4f} K).")
    slides.append("""<section class="slide title"><div class="kicker">Case study · Results › Analysis</div>
<h1 class="big">Coupling matrix with radiation</h1>
<p class="lead">The what-if now reproduces the case at its own powers when the board radiates: radiation is linearised at the case's temperatures, as natural convection already was.</p>
<p class="meta">KiTherm · SPARTA and Elmer 9 · 2026-11-30</p></section>""")
    slide("The problem", f"""<div class="cols"><div>
<p>The coupling matrix solves each heat source at 1 W with the others off and superposes the fields. That needs a linear problem.</p>
<p>Natural-convection h was already frozen at the case's values. <b>Radiation was not:</b> each unit solve ran its own radiation Newton loop at its own temperatures, a few kelvin above ambient instead of 50–80 K.</p>
<p>Its radiation h, εσ(T² + T<sub>a</sub>²)(T + T<sub>a</sub>), was therefore too low, and the superposed rises too high.</p></div>
<div><p class="small"><b>Measured on the public LibreSolar BMS C1 power stage</b> (8 TOLL MOSFETs at 1 W, natural convection, ε 0.9):</p>
<p class="small">{bms_txt or 'see the README'}</p>
<p class="note">The UI said "approximate (linearised around the case's temperatures)", but the code did not linearise radiation.</p></div></div>""", "Why")
    slide("The fix: a frozen radiation h on every face", """<div class="formula">h<sub>rad</sub> = ε σ (T*² + T<sub>r</sub>²)(T* + T<sub>r</sub>), &nbsp; T* = the case's temperature there</div>
<ul class="big">
<li>The unit solves use h<sub>rad</sub>·(T − T<sub>r</sub>) in place of εσ(T⁴ − T<sub>r</sub>⁴), so they are exactly linear. Zero power gives ambient.</li>
<li>At T* the frozen law equals T⁴, so the superposed fields at the case's powers give back the case.</li>
<li><b>SPARTA:</b> h frozen at each face Gauss point, where it integrates T⁴.</li>
<li><b>Elmer:</b> one Picard step restarted from the case's field (<code>Restart File</code>, <code>Nonlinear System Max Iterations = 1</code>), so h is frozen per node.</li>
<li>Both read one <code>case.sif</code>. The boundary heat of a unit solve uses the same frozen law, so heat out per W is exactly 1.</li></ul>""", "How")
    slide("Check board: two pads on 30 × 20 mm", """<div class="cols"><div><ul class="big">
<li>2 layers, 1.6 mm FR-4, 1 oz</li><li>Q1 1 W, Q2 0.5 W: 5 × 5 mm exposed pads on 12 × 16 mm copper islands, full bottom pour</li>
<li>All surfaces to 25 °C air</li></ul></div>
<div><table class="t"><tr><th>Case</th><th>Boundaries</th></tr>
<tr><td>rad</td><td>h 10 W/m²K + ε 0.9</td></tr><tr><td>natrad</td><td>natural h + ε 0.9</td></tr>
<tr><td>conv</td><td>h 10 W/m²K (control)</td></tr></table>
<p class="note">check.py generates the board, solves each case, runs the coupling matrix and fails above 0.1 K.</p></div></div>""", "Regression check")
    slide("Results: SPARTA", table(OWN), "Regression check")
    slide("Results: Elmer 9", table(ELM) + """<p class="note">Elmer's base solve converges with Newton on nodal-interpolated T⁴, and the Picard step freezes a nodal h. The two differ at the discretisation level, 0.003 K here.</p>""", "Regression check")
    slide("LibreSolar BMS C1: the matrix now", f"""<img class="chart" style="max-height:440px" src="{img('../../docs/images/bms_c1_coupling.png')}">
<p class="small">Eight TOLL MOSFETs at 1 W, natural convection and ε 0.9, 1.62 M nodes, SPARTA (the README's picture). The what-if equals the full solve, 102.2–103.6 °C; before the fix it read 110.9–112.3 °C. Self heating fell from 13.7–15.3 to 12.6–14.2 K/W, and heating by the neighbours from 9.2–12.7 to 8.2–11.6 K/W.</p>""", "Board level")
    slide("Before and after", f"""<img class="chart" src="{img('max_diff.png')}">""", "Summary")
    slide("Summary", """<ul class="big">
<li>With radiation on, the coupling matrix and the what-if now reproduce the case at its own powers: within 0.0001 K with SPARTA and 0.003 K with Elmer, against 1.4–8.7 K before.</li>
<li>At other powers the what-if stays approximate, because both h<sub>rad</sub> and natural h would change. The UI now says so plainly.</li>
<li>The thermal network uses the same unit solves, so its heat split (part surface vs board) is now consistent: heat out per W is exactly 1.</li>
<li>The regression check is <code>case_studies/coupling_radiation/check.py</code>: about 30 s with SPARTA and 3 min with Elmer.</li></ul>""", "Summary")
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
  await p.pdf({{ path: '{HERE / "coupling_radiation_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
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
