"""Natural convection and the heat split: a 16:9 PDF deck (HTML printed by
Chromium through Playwright, as case_studies/via_validation/slides.py).

    python docs/natural_convection/make_deck.py   -> natural_convection_slides.pdf

The charts of h are computed from kitherm/natural.py. The board results
(results.json) were taken from earlier runs: the 4-layer buck DC-DC board in still
air (fixed h 10, natural h, natural h + the board's solder mask) and LM1117
layout 6 with natural h; results_table.png is the Results step's table.
The board map (hmap_top.png, hmap_bottom.png, hmap.json) is made by
make_hmap.py from a solved still-air case (the 4-layer buck DC-DC board, natural h, 2026-11-21,
with part tops found by face direction).
"""
from __future__ import annotations

import base64
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO))
DATA = json.loads((HERE / "results.json").read_text())
from kitherm import natural as N  # noqa: E402

sys.path.insert(0, str(HERE))

SIG = 5.670374e-8
C_UP, C_DN, C_V, C_R, C_G = "#2563eb", "#7c3aed", "#0d9488", "#ea580c", "#98a2b3"


def img(p):
    p = Path(p)
    return f"data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}" if p.exists() else ""


def h_rad(dT, ta=25.0, eps=0.9):
    T, Ta = ta + dT + 273.15, ta + 273.15
    return eps * SIG * (T * T + Ta * Ta) * (T + Ta)


# ------------------------------------------------------------------ charts (inline SVG)
def line_chart(series, xlab, ylab, xmax, ymax, xlog=False, xmin=None, w=560, h=360, xticks=None, yticks=None):
    L, R_, T, B = 62, 18, 16, 54
    pw, ph = w - L - R_, h - T - B
    if xlog:
        lo, hi = math.log10(xmin), math.log10(xmax)
        X = lambda x: L + (math.log10(x) - lo) / (hi - lo) * pw
    else:
        X = lambda x: L + x / xmax * pw
    Y = lambda y: T + ph - y / ymax * ph
    g = [f'<svg viewBox="0 0 {w} {h}" width="100%" font-family="Inter,system-ui" font-size="14">']
    for yt in yticks or []:
        g.append(f'<line x1="{L}" x2="{L + pw}" y1="{Y(yt):.1f}" y2="{Y(yt):.1f}" stroke="#e8ebf0"/>'
                 f'<text x="{L - 8}" y="{Y(yt) + 5:.1f}" text-anchor="end" fill="#667085">{yt:g}</text>')
    for xt in xticks or []:
        g.append(f'<line x1="{X(xt):.1f}" x2="{X(xt):.1f}" y1="{T}" y2="{T + ph}" stroke="#f1f3f6"/>'
                 f'<text x="{X(xt):.1f}" y="{T + ph + 20}" text-anchor="middle" fill="#667085">{xt:g}</text>')
    g.append(f'<line x1="{L}" x2="{L + pw}" y1="{T + ph}" y2="{T + ph}" stroke="#98a2b3"/>')
    g.append(f'<text x="{L + pw / 2}" y="{h - 8}" text-anchor="middle" fill="#344054">{xlab}</text>')
    g.append(f'<text transform="translate(16 {T + ph / 2}) rotate(-90)" text-anchor="middle" fill="#344054">{ylab}</text>')
    for item in series:
        name, color, pts, dash = item[:4]
        at, dy = (item[4] if len(item) > 4 else (1.0, -8))
        d = " ".join(f"{'M' if i == 0 else 'L'}{X(x):.1f},{Y(min(y, ymax)):.1f}" for i, (x, y) in enumerate(pts))
        g.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="3"{" stroke-dasharray=\'7 5\'" if dash else ""}/>')
        x, y = pts[min(len(pts) - 1, int(at * (len(pts) - 1)))]
        g.append(f'<text x="{X(x) - 4:.1f}" y="{Y(min(y, ymax)) + dy:.1f}" text-anchor="end" fill="{color}" font-weight="700">{name}</text>')
    g.append("</svg>")
    return "".join(g)


def bars(groups, series, ymax, ylab, w=600, h=340, yticks=()):
    L, R_, T, B = 56, 10, 34, 46
    pw, ph = w - L - R_, h - T - B
    Y = lambda y: T + ph - y / ymax * ph
    g = [f'<svg viewBox="0 0 {w} {h}" width="100%" font-family="Inter,system-ui" font-size="14">']
    for yt in yticks:
        g.append(f'<line x1="{L}" x2="{L + pw}" y1="{Y(yt):.1f}" y2="{Y(yt):.1f}" stroke="#e8ebf0"/>'
                 f'<text x="{L - 8}" y="{Y(yt) + 5:.1f}" text-anchor="end" fill="#667085">{yt:g}</text>')
    gw = pw / len(groups)
    bw = gw * 0.8 / len(series)
    for i, gname in enumerate(groups):
        for j, (sname, color, vals) in enumerate(series):
            x = L + i * gw + gw * 0.1 + j * bw
            v = vals[i]
            g.append(f'<rect x="{x:.1f}" y="{Y(v):.1f}" width="{bw - 3:.1f}" height="{Y(0) - Y(v):.1f}" fill="{color}" rx="2"/>'
                     f'<text x="{x + (bw - 3) / 2:.1f}" y="{Y(v) - 5:.1f}" text-anchor="middle" font-size="12" fill="#344054">{v:.1f}</text>')
        g.append(f'<text x="{L + i * gw + gw / 2:.1f}" y="{T + ph + 22}" text-anchor="middle" font-weight="700" fill="#344054">{gname}</text>')
    lx = L
    for sname, color, _ in series:
        g.append(f'<rect x="{lx}" y="6" width="14" height="14" fill="{color}" rx="2"/><text x="{lx + 20}" y="18" fill="#344054">{sname}</text>')
        lx += 30 + 8.2 * len(sname)
    g.append(f'<text transform="translate(16 {T + ph / 2}) rotate(-90)" text-anchor="middle" fill="#344054">{ylab}</text>')
    g.append("</svg>")
    return "".join(g)


dts = [0.5 * i for i in range(1, 121)]
board_ap = 50 * 46 / (2 * (50 + 46))           # the 4-layer buck DC-DC board, 50 x 46 mm
chart_dt = line_chart([
    ("vertical, L 46 mm", C_V, [(d, N.h_value("vertical", 46, d, 25)) for d in dts], False, (0.62, -10)),
    ("up-facing", C_UP, [(d, N.h_value("up", board_ap, d, 25)) for d in dts], False),
    ("down-facing", C_DN, [(d, N.h_value("down", board_ap, d, 25)) for d in dts], False, (1.0, 20)),
    ("radiation, ε 0.9", C_R, [(d, h_rad(d)) for d in dts], True, (0.3, -10)),
], "surface rise above the air ΔT (K)", "h (W/m²K)", 60, 14, xticks=[0, 10, 20, 30, 40, 50, 60], yticks=[0, 2, 4, 6, 8, 10, 12, 14])
Ls = [10 ** (0.02 * i) for i in range(0, 101)]
chart_L = line_chart([
    ("vertical", C_V, [(l, N.h_value("vertical", l, 30, 25)) for l in Ls], False, (0.12, -6)),
    ("up-facing", C_UP, [(l, N.h_value("up", l, 30, 25)) for l in Ls], False, (0.35, -8)),
    ("down-facing", C_DN, [(l, N.h_value("down", l, 30, 25)) for l in Ls], False, (0.35, 20)),
], "length L (mm), log scale", "h at ΔT = 30 K (W/m²K)", 100, 60, xlog=True, xmin=1, xticks=[1, 2, 5, 10, 20, 50, 100], yticks=[0, 10, 20, 30, 40, 50, 60])

R = {c: DATA["board4l_" + c] for c in ("air10", "airnat", "airnat_mask")}
refs = [s["ref"] for s in R["air10"]["sources"]]
rise = {c: [s["T_max_C"] - R[c]["T_ref_C"] for s in R[c]["sources"]] for c in R}
chart_buck = bars(refs, [("fixed h = 10", C_G, rise["air10"]), ("natural h", C_UP, rise["airnat"]),
                        ("natural h + solder mask", C_V, rise["airnat_mask"])],
                 70, "rise above the air (K)", yticks=(0, 10, 20, 30, 40, 50, 60, 70))
L6 = DATA["lm1117_L6_natural"]
bcs6 = L6["boundaries"]
cv = [b["conv_W"] for b in bcs6]
rd = [b["rad_W"] for b in bcs6]
names6 = ["board top", "copper top", "board bottom", "edges"]
chart_split = bars(names6, [("convection", C_UP, [1000 * v for v in cv]), ("radiation", C_R, [1000 * v for v in rd])],
                   300, "heat out (mW), LM1117 layout 6 at 1 W", w=600, h=320, yticks=(0, 100, 200, 300))
nat_a = R["airnat"]["boundaries"][0]
rad_share = 100 * nat_a["rad_W"] / R["airnat"]["heat_out_W"]

SVG_NEWTON = """
<svg viewBox="0 0 520 300" width="100%" font-family="Inter,system-ui" font-size="15">
  <defs><marker id="a" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#ea580c"/></marker>
  <linearGradient id="hot" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fdba74"/><stop offset="1" stop-color="#ea580c"/></linearGradient></defs>
  <rect x="40" y="190" width="440" height="40" fill="url(#hot)" rx="4"/>
  <text x="260" y="216" text-anchor="middle" fill="#fff" font-weight="700">hot surface, T_s</text>
  <text x="260" y="40" text-anchor="middle" fill="#344054">air far away, T_∞</text>
  <path d="M110 186 L110 90" stroke="#ea580c" stroke-width="4" marker-end="url(#a)"/>
  <path d="M260 186 L260 90" stroke="#ea580c" stroke-width="4" marker-end="url(#a)"/>
  <path d="M410 186 L410 90" stroke="#ea580c" stroke-width="4" marker-end="url(#a)"/>
  <text x="260" y="74" text-anchor="middle" fill="#ea580c" font-weight="700" font-size="17">q = h · (T_s − T_∞)</text>
  <path d="M40 176 Q 260 150 480 176" fill="none" stroke="#98a2b3" stroke-dasharray="5 4"/>
  <text x="480" y="252" text-anchor="end" fill="#667085" font-size="13">dashed: the thin warm air layer that h describes</text>
  <text x="40" y="285" fill="#667085" font-size="14">q in W/m² · h in W/m²K · ΔT in K</text>
</svg>"""

SVG_FLOWS = """
<svg viewBox="0 0 900 270" width="100%" font-family="Inter,system-ui" font-size="15">
  <defs><marker id="b" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#2563eb"/></marker></defs>
  <g transform="translate(20,0)">
    <text x="120" y="22" text-anchor="middle" font-weight="700">up-facing</text>
    <rect x="20" y="200" width="200" height="16" fill="#ea580c" rx="3"/>
    <path d="M40 195 Q 120 180 120 60" stroke="#2563eb" stroke-width="3" fill="none" marker-end="url(#b)"/>
    <path d="M200 195 Q 120 180 120 60" stroke="#2563eb" stroke-width="3" fill="none" marker-end="url(#b)"/>
    <path d="M90 195 L110 70" stroke="#2563eb" stroke-width="2" fill="none" marker-end="url(#b)"/>
    <path d="M150 195 L130 70" stroke="#2563eb" stroke-width="2" fill="none" marker-end="url(#b)"/>
    <text x="120" y="250" text-anchor="middle" fill="#344054">warm air rises freely: a plume</text>
    <text x="120" y="268" text-anchor="middle" fill="#2563eb" font-weight="700">Nu = 0.54 Ra¼</text>
  </g>
  <g transform="translate(320,0)">
    <text x="120" y="22" text-anchor="middle" font-weight="700">down-facing</text>
    <rect x="20" y="70" width="200" height="16" fill="#ea580c" rx="3"/>
    <path d="M120 100 Q 120 112 40 112 L 0 80" stroke="#7c3aed" stroke-width="3" fill="none" marker-end="url(#b)"/>
    <path d="M120 100 Q 120 112 200 112 L 240 80" stroke="#7c3aed" stroke-width="3" fill="none" marker-end="url(#b)"/>
    <path d="M60 180 L 100 120" stroke="#7c3aed" stroke-width="2" fill="none" marker-end="url(#b)"/>
    <path d="M180 180 L 140 120" stroke="#7c3aed" stroke-width="2" fill="none" marker-end="url(#b)"/>
    <text x="120" y="230" text-anchor="middle" fill="#344054">warm air is trapped underneath</text>
    <text x="120" y="248" text-anchor="middle" fill="#344054">and must creep out to the edges</text>
    <text x="120" y="268" text-anchor="middle" fill="#7c3aed" font-weight="700">Nu = 0.27 Ra¼ (half)</text>
  </g>
  <g transform="translate(620,0)">
    <text x="120" y="22" text-anchor="middle" font-weight="700">vertical</text>
    <rect x="100" y="40" width="16" height="180" fill="#ea580c" rx="3"/>
    <path d="M125 210 Q 132 120 150 50" stroke="#0d9488" stroke-width="3" fill="none" marker-end="url(#b)"/>
    <path d="M91 210 Q 84 120 66 50" stroke="#0d9488" stroke-width="3" fill="none" marker-end="url(#b)"/>
    <text x="120" y="250" text-anchor="middle" fill="#344054">a boundary layer runs up the face</text>
    <text x="120" y="268" text-anchor="middle" fill="#0d9488" font-weight="700">Churchill–Chu</text>
  </g>
</svg>"""

SVG_LOOP = """
<svg viewBox="0 0 560 300" width="100%" font-family="Inter,system-ui" font-size="15">
  <defs><marker id="c" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#344054"/></marker></defs>
  <rect x="10" y="20" width="230" height="60" rx="10" fill="#eff6ff" stroke="#2563eb"/><text x="125" y="46" text-anchor="middle" font-weight="700">1 · h at ΔT = 20 K</text><text x="125" y="66" text-anchor="middle" fill="#667085" font-size="13">every surface, from its correlation</text>
  <rect x="320" y="20" width="230" height="60" rx="10" fill="#fff7ed" stroke="#ea580c"/><text x="435" y="46" text-anchor="middle" font-weight="700">2 · solve (Elmer)</text><text x="435" y="66" text-anchor="middle" fill="#667085" font-size="13">same mesh every time</text>
  <rect x="320" y="200" width="230" height="60" rx="10" fill="#f0fdfa" stroke="#0d9488"/><text x="435" y="226" text-anchor="middle" font-weight="700">3 · mean ΔT per surface</text><text x="435" y="246" text-anchor="middle" fill="#667085" font-size="13">area-weighted, from the result</text>
  <rect x="10" y="200" width="230" height="60" rx="10" fill="#f5f3ff" stroke="#7c3aed"/><text x="125" y="226" text-anchor="middle" font-weight="700">4 · new h per surface</text><text x="125" y="246" text-anchor="middle" fill="#667085" font-size="13">h ∝ ΔT¼: moves little</text>
  <path d="M240 50 L318 50" stroke="#344054" stroke-width="2" marker-end="url(#c)"/>
  <path d="M435 80 L435 198" stroke="#344054" stroke-width="2" marker-end="url(#c)"/>
  <path d="M320 230 L242 230" stroke="#344054" stroke-width="2" marker-end="url(#c)"/>
  <path d="M125 200 L125 120 Q 125 100 160 100 L 330 100 L 360 84" stroke="#344054" stroke-width="2" fill="none" marker-end="url(#c)"/>
  <text x="140" y="160" fill="#344054" font-size="14">h changed by ≥ 1 %?</text><text x="140" y="178" fill="#344054" font-size="14">solve again</text>
  <text x="10" y="292" fill="#15803d" font-weight="700" font-size="15">stops when every h moves by &lt; 1 %: 2–3 solves in practice</text>
</svg>"""

CSS = (REPO / "case_studies/via_validation/slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
.slide.title { background: linear-gradient(135deg, #fff 55%, #dbeafe); }
.kicker { color: #2563eb; }
.formula { border-left-color: #2563eb; }
.kpis i { color: #2563eb; }
.cols3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 28px; }
.t.small td, .t.small th { font-size: 16px; padding: 7px 9px; }
.pill { display:inline-block; padding: 2px 10px; border-radius: 999px; background:#eff6ff; color:#1d4ed8; font-weight:600; font-size: 16px; }
.shot { width: 100%; border: 1px solid #d9dee7; border-radius: 10px; }
.verdict { font-size: 22px; background: #f0fdf4; border-left: 4px solid #15803d; padding: 12px 18px; margin: 4px 0 18px; }
"""

S = []
FOOT = '<div class="foot">KiTherm · natural convection and the heat split · 2026-11-21</div>'


def slide(body, cls=""):
    S.append(f'<section class="slide {cls}">{body}{FOOT}</section>')


slide("""<div class="kicker">KiTherm · boundary conditions</div>
<h1 class="big">Natural convection: h from the board's own temperature</h1>
<p class="lead">What the heat-transfer coefficient h is, how still air cools a board, and what the tool now does: h per surface from its solved temperature, and every watt split into convection and radiation.</p>
<p class="meta">Checked on the LM1117 study (TI datasheet data) and the 4-layer buck DC-DC board</p>""", "title")

slide(f"""<div class="kicker">Background</div><h1>What is h?</h1>
<div class="cols"><div>
<p>A surface hotter than the air around it loses heat into that air. <b>Newton's law of cooling</b> lumps everything the air does into one number:</p>
<p class="formula">q = h · (T<sub>s</sub> − T<sub>∞</sub>)</p>
<ul>
<li><b>h</b> (W/m²K) is how many watts leave each m² for each kelvin the surface is above the air.</li>
<li>It is <b>not a material property</b>. It depends on how the air moves: its speed, the shape and size of the surface, which way it faces, and ΔT itself.</li>
<li>In a thermal model it is the boundary condition that sets how hot everything gets.</li>
</ul></div>
<div>{SVG_NEWTON}
<table class="t small"><tr><th>Cooling</th><th>Typical h (W/m²K)</th></tr>
<tr><td>Still air (natural convection)</td><td>2 – 25</td></tr>
<tr><td>Fan, forced air</td><td>10 – 200</td></tr>
<tr><td>Liquid cold plate</td><td>500 – 20 000</td></tr>
<tr><td>Radiation in still air, ε 0.9</td><td>≈ 6 – 8 (as an equivalent h)</td></tr></table>
</div></div>""")

slide(f"""<div class="kicker">Background</div><h1>How still air cools a board: buoyancy</h1>
<p>Air next to a hot surface warms, becomes lighter and rises. That flow carries the heat away, so h depends on <b>which way the surface faces</b> and <b>how big it is</b>.</p>
{SVG_FLOWS}
<div class="cols"><div><p class="formula" style="font-size:20px">Ra = g β ΔT L³ / (ν α) &nbsp;·&nbsp; Nu = h L / k<sub>air</sub> = C · Ra<sup>n</sup></p></div>
<div><p class="small">Ra (Rayleigh) measures how strongly buoyancy drives the flow; Nu (Nusselt) is h made dimensionless. Textbook correlations give Nu from Ra for each orientation; L is the surface's length (A/P for a plate).</p></div></div>""")

slide(f"""<div class="kicker">Background</div><h1>Two consequences: h grows with ΔT and shrinks with size</h1>
<div class="cols"><div>{chart_dt}<p class="small">A 50 × 46 mm board. h grows like ΔT<sup>¼</sup>. Radiation adds about as much again as up-facing convection.</p></div>
<div>{chart_L}<p class="small">At ΔT = 30 K. h grows like 1/L<sup>¼</sup>: small surfaces (part sides, board edges) get several times the h of the board face.</p></div></div>
<p class="note">So one fixed h (the old default was 10 W/m²K for every surface) is a guess: right for one face size and one temperature, wrong for the others.</p>""")

slide(f"""<div class="kicker">Background</div><h1>Radiation: the other half in still air</h1>
<div class="cols"><div>
<p class="formula">q<sub>rad</sub> = ε σ (T<sub>s</sub>⁴ − T<sub>∞</sub>⁴)</p>
<ul><li>Every surface radiates; how much depends on its <b>emissivity ε</b> (0 – 1).</li>
<li>In still air radiation carries <b>about 40 %</b> of a board's heat. With a fan, much less (5 – 15 %).</li>
<li>Solder mask and FR4 radiate well; bare metal barely does. That is why the solder mask matters for radiation.</li></ul>
</div><div>
<table class="t"><tr><th>Surface</th><th>ε</th></tr>
<tr><td>Solder mask, FR4, plastic package</td><td>0.85 – 0.95</td></tr>
<tr><td>Bare copper / OSP, HASL</td><td>≈ 0.10</td></tr>
<tr><td>Immersion tin</td><td>≈ 0.07</td></tr>
<tr><td>ENIG gold, immersion silver</td><td>≈ 0.05</td></tr></table>
<p class="small">An "equivalent h" for radiation, ε σ (T² + T∞²)(T + T∞), is about 6.6 W/m²K at 40 K above 25 °C air with ε 0.9.</p>
</div></div>""")

slide(f"""<div class="kicker">What we built</div><h1>h per surface, from its solved temperature</h1>
<div class="cols"><div>
<table class="t small"><tr><th>Surface</th><th>Horizontal board</th></tr>
<tr><td>top_*</td><td>up-facing plate, L = A/P</td></tr>
<tr><td>bottom_*</td><td>down-facing plate, L = A/P</td></tr>
<tr><td>edges</td><td>vertical, L = thickness</td></tr>
<tr><td>part tops</td><td>up-facing, L = body A/P</td></tr>
<tr><td>part sides</td><td>vertical, L = body height</td></tr></table>
<p class="small">A <span class="pill">vertical board</span> setting turns the board faces into vertical plates. Air properties at the film temperature.</p>
<ul class="small" style="font-size:17px"><li>Boundary card: h = <b>fixed</b> or <b>natural convection</b>; the still-air presets use natural.</li>
<li>Coupling matrix and thermal network keep each surface's h at the case's values (linearised there, as for radiation).</li></ul>
</div><div>{SVG_LOOP}</div></div>""")

# ---- the board map: every surface coloured by its h (make_hmap.py, from a solved case)
HM = json.loads((HERE / "hmap.json").read_text()) if (HERE / "hmap.json").exists() else None
if HM:
    from make_hmap import ramp  # noqa: E402
    stops = "".join(f'<stop offset="{k / 10:.1f}" stop-color="rgb{tuple(int(x) for x in ramp(k / 10))}"/>' for k in range(11))
    hmx = HM["hmax"]
    ticks = [0, 10, 20, 30, 40] if hmx > 40 else [0, 10, 20, 30]
    cbar = (f'<svg viewBox="0 0 520 64" width="100%" font-family="Inter,system-ui" font-size="14">'
            f'<defs><linearGradient id="hg">{stops}</linearGradient></defs>'
            f'<rect x="10" y="8" width="500" height="18" rx="4" fill="url(#hg)"/>'
            + "".join(f'<text x="{10 + 500 * t / hmx:.0f}" y="46" text-anchor="middle" fill="#475467">{t}</text>' for t in ticks if t <= hmx)
            + '<text x="260" y="62" text-anchor="middle" fill="#344054">h (W/m²K)</text></svg>')
    hv = {r["group"]: r for r in HM["rows"]}
    dT = lambda g: hv[g]["T_mean"] - HM["ambient"]

    def row(name, how, groups):
        gs = [g for g in groups if g in hv]
        if not gs:
            return ""
        h = " / ".join(f"{hv[g]['h']:.1f}" for g in gs)
        t = " / ".join(f"{dT(g):.0f}" for g in gs)
        return f'<tr><td>{name}</td><td>{how}</td><td>{t}</td><td><b>{h}</b></td></tr>'
    rows = "".join([
        row("U1 sides (1 mm tall)", "vertical, L = height", ["src_U1_sides"]),
        row("Q1 / Q2 sides", "vertical, L = height", ["src_Q1_sides", "src_Q2_sides"]),
        row("board edges", "vertical, L = 1.6 mm", ["edges"]),
        row("U1 top", "up, L = A/P", ["src_U1_top"]),
        row("Q1 / Q2 top", "up, L = A/P", ["src_Q1_top", "src_Q2_top"]),
        row("L4 sides / top", "vertical / up", ["src_L4_sides", "src_L4_top"]),
        row("board top: copper / laminate", "up, L = A/P", ["top_cu", "top_bare"]),
        row("board bottom: copper / laminate", "down, L = A/P", ["bottom_cu", "bottom_bare"]),
    ])
    slide(f"""<div class="kicker">What we built</div><h1>The board map: every surface gets its own h</h1>
<div class="cols" style="grid-template-columns: 0.95fr 1.05fr; align-items:start"><div>
<img style="width:88%; display:block; margin:-6px auto 0" src="{img(HERE / 'hmap_top.png')}">
<div style="display:grid; grid-template-columns: 0.75fr 1.25fr; gap: 12px; align-items:center; margin-top:-8px">
<img style="width:100%" src="{img(HERE / 'hmap_bottom.png')}"><div>{cbar}</div></div>
<p class="small" style="font-size:14px; margin-top:6px">The 4-layer buck DC-DC board, 3.5 W, horizontal, still air at 25 °C, ε 0.9, natural h on every surface (3 solves). Above: from the top; left: from below; height × 2.</p>
</div><div>
<table class="t small" style="font-size:15px"><tr><th>Surface</th><th>Treated as</th><th>ΔT (K)</th><th>h (W/m²K)</th></tr>{rows}</table>
<p class="small" style="font-size:15px">Same air, same board: h runs from <b>5</b> under the board to <b>44</b> on the sides of U1, a factor of 9. Small vertical faces get the most; down-facing faces about half the up-facing.</p>
</div></div>""")

lm = [("1 · pads only", 110.2, 99.0, 103), ("6 · 1 in² copper", 39.83, 38.86, 47)]
slide(f"""<div class="kicker">Results</div><h1>What it changes</h1>
<div class="cols"><div>
<p><b>LM1117 TO-252</b> (TI datasheet, still air, part as a box; the study set h by hand from the measured junction rise)</p>
<table class="t small"><tr><th>Layout</th><th>θJA, hand h</th><th>θJA, natural h</th><th>measured</th></tr>
{''.join(f'<tr><td>{n}</td><td>{a:.1f}</td><td><b>{b:.1f}</b></td><td>{m}</td></tr>' for n, a, b, m in lm)}</table>
<p class="small">K/W. Natural h moves the small board towards the measurement; the large board stays about 17 % low, as before (the open question there is the test set-up, not h).</p>
<p><b>Cost</b>: 2 – 3 solves instead of 1, on the same mesh.</p>
</div><div>
<p><b>A 50 × 46 mm 4-layer buck DC-DC board</b>, 3.5 W, still air, horizontal</p>
{chart_buck}
<p class="small">Natural h lowers the rises by 6 – 7 % against the old fixed 10 W/m²K; the board's solder mask (bare HASL on exposed copper, ε 0.1) gives back about 1 %.</p>
</div></div>""")

slide(f"""<div class="kicker">Results</div><h1>Where the heat leaves: convection vs radiation</h1>
<div class="cols"><div>
<img class="shot" src="{img(HERE / 'results_table.png')}">
<p class="small">Results › <i>Where the heat leaves</i>: every convection boundary split into convection and radiation; click one for each surface's area, mean temperature, h and ε. The PDF report has the same columns.</p>
</div><div>{chart_split}
<p class="small">On the 4-layer buck DC-DC board in still air radiation carries <b>{rad_share:.0f} %</b> of the 3.5 W. Down-facing surfaces lean most on radiation (their convection is half the up-facing).</p>
</div></div>""")

slide(f"""<div class="kicker">Verdict</div><h1>Is it worth it?</h1>
<p class="verdict"><b>Yes, as the default for still air.</b> It replaces a guessed number with physics, at the cost of 2 – 3 solves.</p>
<div class="cols"><div>
<p><b>Why</b></p>
<ul><li>One fixed h cannot be right for a 50 mm board face, a 1.6 mm edge and a 1 mm part side at once: they differ by 4×.</li>
<li>h now follows power and copper: a sweep over power updates h at every point, which a fixed h never did.</li>
<li>Effect on results: 2 – 10 % here, more on small boards and hot parts; it also removed the need to guess h from a measured rise.</li></ul>
</div><div>
<p><b>Limits</b></p>
<ul><li>Correlations are for isolated plates in open air: an enclosure, nearby boards or a chimney change h.</li>
<li>Very small surfaces (≈ 1 mm part sides) sit at the edge of the vertical-plate correlation (h 40+ W/m²K).</li>
<li>Forced air is not covered: keep a fixed h there (from the fan's air speed).</li></ul>
</div></div>""")

html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(S)}</body></html>"
import tempfile  # noqa: E402
TMP = Path(tempfile.mkdtemp())
(TMP / "deck.html").write_text(html)
js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch(); const p = await b.newPage();
  await p.goto('file://{TMP / "deck.html"}'); await p.waitForTimeout(500);
  await p.pdf({{ path: '{HERE / "natural_convection_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
  await b.close();
}})();"""
(TMP / "print.js").write_text(js)
subprocess.run(["node", str(TMP / "print.js")], check=True, cwd=TMP)
print("deck:", HERE / "natural_convection_slides.pdf", len(S), "slides")
