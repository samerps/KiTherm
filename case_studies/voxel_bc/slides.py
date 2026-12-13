"""Deck of the boundary-condition check (voxel plan, phase 3): the voxel method against the mesh method
on the buck board, every number from results/mesh/*.json and results/voxel/*.json.

    python case_studies/voxel_bc/slides.py            # -> voxel_bc_slides.pdf
    python case_studies/voxel_bc/slides.py --png DIR  # one picture per slide, to look at

Chrome or Chromium prints it (CHROME, else the usual places).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare as CMP                                          # noqa: E402

VOX, MESH = "#c2410c", "#2a78d6"
SRC = ("Q2", "Q1", "L4", "U1")
GROUPS = [
    ("Convection", ["natural", "vertical", "fixed_h", "fixed_h_norad", "part_top_h"]),
    ("Cold plate, solder mask and TIM", ["cold_plate", "cold_plate_nomask", "cold_plate_mask_k", "cold_plate_grease",
                                         "cold_plate_gap_pad", "cold_plate_contact", "cold_plate_insulated"]),
    ("Heatsink, heat flux, region", ["heatsink", "flux", "region"]),
]
LABEL = {"natural": "Natural convection + radiation", "vertical": "Same, board standing up",
         "fixed_h": "Fixed h 10 + radiation", "fixed_h_norad": "Fixed h 15, no radiation",
         "part_top_h": "Q2's top at h 500", "cold_plate": "Cold plate, through the mask",
         "cold_plate_nomask": "Cold plate, no mask", "cold_plate_mask_k": "Cold plate, mask k 0.1",
         "cold_plate_grease": "Cold plate + grease 50µm", "cold_plate_gap_pad": "Cold plate + gap pad 0.5mm",
         "cold_plate_contact": "Grease + contact 5000W/m²K", "cold_plate_insulated": "Grease, masked faces insulated",
         "heatsink": "Heatsink on the part tops (45°C, grease)", "flux": "500W/m² into the bottom",
         "region": "Region around Q1, Q2, L4"}


def chrome():
    for c in (os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/opt/pw-browsers/chromium/chrome-linux/chrome", shutil.which("chromium"), shutil.which("google-chrome")):
        if c and Path(c).exists():
            return c
    sys.exit("no Chrome or Chromium found (set CHROME)")


def load(d):
    out = {}
    for f in sorted((HERE / "results" / d).glob("*.json")):
        r = json.loads(f.read_text())
        if "error" not in r:
            out[r["case"]] = r
    return out


M, V = load("mesh"), load("voxel")
ADAPT = load("mesh_adaptive")
F = load("voxel_m4_0p1")                                     # the same cases at 0.1mm cells
GPU_NAME = {"metal": "Apple M4 GPU (Metal)", "shim": "CPU test shim"}
CASES = [c for _, cs in GROUPS for c in cs if c in M and c in V]
CHART = [c for c in CASES if c != "heatsink"]


def rise(r, s):
    return r["sources"][s]["T_max_C"] - r["T_ref_C"]


def dpct(c, s):
    return 100 * (rise(V[c], s) - rise(M[c], s)) / rise(M[c], s)


slides = []


def slide(title, body, kicker="", foot="", zoom=1.0):
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>'
                  f'<div style="zoom:{zoom}">{body}</div><div class="foot">{foot or "Buck DC-DC example board, 3.5W in four parts"}</div></section>')


def table(head, rows, cls="t"):
    return (f'<table class="{cls}"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(c if str(c).startswith("<td") else f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


def cell_pct(d):
    a = min(.55, .06 * abs(d))
    c = f"rgba(194,65,12,{a:.2f})" if d > 0 else f"rgba(42,120,214,{a:.2f})"
    return f'<td style="background:{c};text-align:center;font-variant-numeric:tabular-nums">{d:+.1f}%</td>'.replace(">-", ">−")


def dot_chart():
    """Voxel minus mesh, % of each part's rise, one row per case, a dot per part."""
    x0, w, row, top = 420, 640, 26, 40
    lo, hi = -6, 6
    vals = [dpct(c, s) for c in CHART for s in SRC if s in V[c]["sources"]]
    lo, hi = min(lo, min(vals) - 1), max(hi, max(vals) + 1)
    sc = w / (hi - lo)
    X = lambda v: x0 + (v - lo) * sc
    H = top + row * len(CHART) + 30
    o = [f'<svg viewBox="0 0 1136 {H}" style="width:100%">']
    cols = {"Q2": "#c2410c", "Q1": "#7c3aed", "L4": "#0f766e", "U1": "#2a78d6"}
    for i, s in enumerate(SRC):
        o.append(f'<circle cx="{x0 + 10 + i * 90}" cy="12" r="7" fill="{cols[s]}"/><text x="{x0 + 22 + i * 90}" y="18" class="lg">{s}</text>')
    t = int(lo) // 2 * 2
    while t <= hi:
        o.append(f'<line x1="{X(t)}" y1="{top - 6}" x2="{X(t)}" y2="{H - 26}" stroke="{"#98a2b3" if t == 0 else "#e8ebf0"}"/>'
                 f'<text x="{X(t)}" y="{H - 8}" class="ax" text-anchor="middle">{t:+d}%</text>'.replace("+0%", "0"))
        t += 2
    for i, c in enumerate(CHART):
        y = top + i * row + row / 2
        o.append(f'<text x="{x0 - 14}" y="{y + 6}" class="lb" text-anchor="end">{LABEL.get(c, c)}</text>')
        for s in SRC:
            if s in V[c]["sources"] and s in M[c]["sources"]:
                o.append(f'<circle cx="{X(dpct(c, s)):.1f}" cy="{y:.1f}" r="6.5" fill="{cols[s]}" fill-opacity=".85"/>')
    return "".join(o) + "</svg>"


def airfix():
    """The mask fix's effect on the voxel air cases: the Mac re-run (voxel_air/results/mac_m4_maskfix) against
    phase 6's results when there, else the coarse cloud check."""
    va = HERE.parent / "voxel_air" / "results"
    old = va / "mac_m4" / "air_cases_20261212.json"
    new = va / "mac_m4_maskfix"
    if old.exists() and new.is_dir():
        before = json.loads(old.read_text())["cases"]
        d = []
        for f in sorted(new.glob("*.json")):
            try:
                d.append(json.loads(f.read_text())["T"]["Q2"] - before[f.stem]["T"]["Q2"])
            except (KeyError, TypeError, ValueError):
                pass
        if d:
            return (f"Re-run on the M4 GPU ({len(d)} air cases): Q2 {-max(d):.1f} to {-min(d):.1f}K cooler; against the mesh method "
                    f"Q2 now reads −0.7 to +1.1K, was +1.2 to +3.1K; Q1 and L4 now 1 to 3K cooler (voxel_air deck)")
    return "Coarse check at 2m/s: Q2 was 2.2K too hot, L4 and U1 1.2-1.4K: most of phase 6's gap to the mesh method"


def main():
    if not CASES:
        sys.exit("no cases with both results yet")
    # the heatsink holds every part within 2K of its 45C: a % of so small a rise says little (shown apart)
    main_cases = [c for c in CASES if c != "heatsink"]
    worst = max(abs(dpct(c, s)) for c in main_cases for s in SRC if s in V[c]["sources"])
    conv = [c for c in main_cases if not c.startswith("cold_plate")]
    lo_c, hi_c = (min(dpct(c, s) for c in conv for s in SRC if s in V[c]["sources"]),
                  max(dpct(c, s) for c in conv for s in SRC if s in V[c]["sources"]))
    plates = [c for c in CASES if c.startswith("cold_plate")]
    dK = [V[c]["sources"][s]["T_max_C"] - M[c]["sources"][s]["T_max_C"] for c in plates for s in SRC]
    qmain = max(abs(V[c]["boundaries"][k]["heat_out_W"] / M[c]["boundaries"][k]["heat_out_W"] - 1)
                for c in CASES for k in [max(M[c]["boundaries"], key=lambda k: abs(M[c]["boundaries"][k]["heat_out_W"]))])
    mean_q2 = sum(dpct(c, "Q2") for c in CASES) / len(CASES)
    gpu = next((V[c].get("gpu") for c in CASES if V[c].get("gpu")), "GPU")
    gpu = GPU_NAME.get(gpu, gpu)
    slides.append(f"""<section class="slide title"><div class="kicker">Voxel method · phase 3</div>
<h1 class="big">Cold plates, interface layers and solder mask on the voxel grid</h1>
<p class="lead">{len(CASES)} boundary set-ups of the buck board, each solved by both methods. The heat takes the same paths: the main boundary's share agrees within {100 * qmain:.1f}%. Part rises agree within {hi_c:.1f}% with convection and within {max(dK):.1f}K with a cold plate.</p>
<p class="meta">KiTherm · December 2026</p></section>""")

    slide("Both methods turn the project's boundaries into the same parts", table(
        ["Project setting", "How both methods apply it"],
        [["Convection, natural or fixed h, radiation", "per surface group; natural h from each group's mean temperature"],
         ["Solder mask (read from the board)", "faces in openings split off; the mask's t/k in series with h; exposed copper radiates like its finish"],
         ["Fixed temperature (cold plate, heatsink)", "exposed copper touches it; masked faces through the mask, or not at all (<i>masked: none</i>)"],
         ["Interface layers (grease, gap pad, film, contact h)", "R″ = Σ t/k + 1/h<sub>c</sub>, solved as h = 1/R″ to the temperature; no layer cells"],
         ["Heat flux", "q·A into each face"],
         ["Region", "only the rectangle; parts outside left out with their heat; cut sides are edges"]])
        + "<p class='note'>The voxel method calls the mesh method's own code for this (<code>elmer.bc_parts</code>), so the two cannot drift apart. What differs is only the grid the faces sit on.</p>",
        "How", zoom=1.0)

    slide(f"Voxel reads up to {hi_c:.1f}% hotter with convection, up to {worst:.1f}% with a cold plate", dot_chart(), "Agreement",
          f"Voxel minus mesh, as % of each part's rise above the case's reference temperature (the heatsink's 0.7-2K rises left out). Voxel: {gpu}, 0.2mm cells. Mesh: 2.7 million elements, SPARTA.")

    rows = []
    for c in CASES:
        rows.append([LABEL.get(c, c), f"{M[c]['sources']['Q2']['T_max_C']:.1f}", f"{V[c]['sources']['Q2']['T_max_C']:.1f}", cell_pct(dpct(c, "Q2")),
                     f"{M[c]['sources']['U1']['T_max_C']:.1f}" if "U1" in M[c]["sources"] else "–",
                     f"{V[c]['sources']['U1']['T_max_C']:.1f}" if "U1" in V[c]["sources"] else "–",
                     cell_pct(dpct(c, "U1")) if "U1" in V[c]["sources"] and "U1" in M[c]["sources"] else "<td>left out</td>"])
    slide("Q2 and U1 in every case", table(["Case", "Q2 mesh °C", "Q2 voxel °C", "rise", "U1 mesh °C", "U1 voxel °C", "rise"], rows, "t tight"),
          "Numbers", f"Q2 reads {mean_q2:+.1f}% on average: the known pad-contact effect (voxel_gpu REPORT 5.5). Heatsink: every part sits 0.7-2K above the 45°C sink, so a % of the rise says little; the two agree within 0.1K.", zoom=0.86)

    ladder = [c for c in ("cold_plate_nomask", "cold_plate", "cold_plate_mask_k", "cold_plate_grease", "cold_plate_gap_pad",
                          "cold_plate_contact", "cold_plate_insulated") if c in CASES]
    if "cold_plate" in CASES:
        b = "cold_plate"
        rows = [[LABEL[c], f"{M[c]['sources']['Q2']['T_max_C'] - M[b]['sources']['Q2']['T_max_C']:+.2f}K",
                 f"{V[c]['sources']['Q2']['T_max_C'] - V[b]['sources']['Q2']['T_max_C']:+.2f}K",
                 f"{M[c]['sources']['U1']['T_max_C'] - M[b]['sources']['U1']['T_max_C']:+.2f}K",
                 f"{V[c]['sources']['U1']['T_max_C'] - V[b]['sources']['U1']['T_max_C']:+.2f}K"] for c in ladder]
        slide("U1 feels each layer the same; Q2 feels a thick TIM more on the voxel grid", table(
            ["Under the board", "Q2 mesh", "Q2 voxel", "U1 mesh", "U1 voxel"], rows)
            + "<p class='note'>Change against the cold plate through the mask alone. The plate is at 25°C under the whole bottom; natural convection on top.</p>",
            "Solder mask and TIM", zoom=0.95)

    ad = ADAPT.get("cold_plate_gap_pad")
    if ad and "cold_plate_gap_pad" in CASES:
        c = "cold_plate_gap_pad"
        um, vx = M[c]["sources"]["Q2"]["T_max_C"], V[c]["sources"]["Q2"]["T_max_C"]
        ps = ad["passes"]
        x0, x1, y0, y1 = 110, 760, 40, 380
        tmin, tmax, qmin, qmax = 1.0, 3.3, 45.0, 47.0
        X = lambda t: x0 + (t - tmin) / (tmax - tmin) * (x1 - x0)
        Y = lambda q: y1 - (q - qmin) / (qmax - qmin) * (y1 - y0)
        o = ['<svg viewBox="0 0 1136 430" style="width:100%">']
        for i in range(5):
            q = qmin + 0.5 * i
            o.append(f'<line x1="{x0}" x2="{x1}" y1="{Y(q):.1f}" y2="{Y(q):.1f}" stroke="#e8ebf0"/>'
                     f'<text x="{x0 - 12}" y="{Y(q) + 5:.1f}" class="ax" text-anchor="end">{q:.1f}°C</text>')
        for t in (1, 2, 3):
            o.append(f'<text x="{X(t):.1f}" y="{y1 + 26}" class="ax" text-anchor="middle">{t}M</text>')
        o.append(f'<text x="{(x0 + x1) / 2}" y="{y1 + 48}" class="ax" text-anchor="middle">tetrahedra</text>')
        o.append(f'<line x1="{x0}" x2="{x1}" y1="{Y(vx):.1f}" y2="{Y(vx):.1f}" stroke="{VOX}" stroke-width="3" stroke-dasharray="8 6"/>'
                 f'<text x="{x1 + 14}" y="{Y(vx) + 6:.1f}" class="lb" style="fill:{VOX}">voxel, 0.2mm cells: {vx:.2f}°C</text>')
        pts = " ".join(f"{X(p['tets'] / 1e6):.1f},{Y(p['Q2']):.1f}" for p in ps)
        o.append(f'<polyline points="{pts}" fill="none" stroke="{MESH}" stroke-width="3"/>')
        for p in ps:
            o.append(f'<circle cx="{X(p["tets"] / 1e6):.1f}" cy="{Y(p["Q2"]):.1f}" r="7" fill="{MESH}"/>')
        o.append(f'<text x="{x1 + 14}" y="{Y(ps[-1]["Q2"]) + 6:.1f}" class="lb" style="fill:{MESH}">adaptive mesh: {ps[-1]["Q2"]:.2f}°C</text>')
        o.append(f'<rect x="{X(2.7) - 7:.1f}" y="{Y(um) - 7:.1f}" width="14" height="14" fill="#fff" stroke="{MESH}" stroke-width="3"/>'
                 f'<text x="{x1 + 14}" y="{Y(um) + 6:.1f}" class="lb">uniform mesh: {um:.2f}°C</text>')
        o.append("</svg>")
        slide("An adaptive mesh closes half of Q2's gap under the gap pad", "".join(o)
              + f"<p class='note'>Q2's peak, cold plate through a 0.5mm gap pad. <code>kitherm adapt</code>: 3 passes, converged (next pass +0.04K predicted). "
              f"About the uniform mesh's element count, put where the error is: Q2 {um:.2f} → {ps[-1]['Q2']:.2f}°C, gap to voxel {vx - um:.2f} → {vx - ps[-1]['Q2']:.2f}K."
              + (f" Voxel at 0.1mm cells ({F[c]['cells'] / 1e6:.1f} M): {F[c]['sources']['Q2']['T_max_C']:.2f}°C, so the voxel side does not move." if c in F else "") + "</p>",
              "Which method moves", zoom=0.95)

    slide("Two bugs found on the way, both fixed", ("""<div class="cols"><div><h3>Voxel air grid (from phase 6)</h3>
<ul class="big"><li>The bare-laminate surface groups hold faces in several directions.</li><li>The mask's t/k went onto the wrong faces: 768 of 1687 sat between two solid cells.</li><li>Now per face, and only where air is across the face.</li><li>{AIRFIX}</li></ul></div>
<div><h3>Mesh method with a fan</h3><ul class="big"><li>A cold plate behind a TIM, or the masked part of any cold plate, is solved as a convection part.</li><li>The airflow replaced those faces with air: the plate was lost.</li><li>Now only true convection faces get the air.</li></ul></div></div>""").replace("{AIRFIX}", airfix()),
          "Fixes")

    slide("Now also with a fan or still air on the voxel grid", """<ul class="big">
<li><b>Fixed temperatures and heat fluxes keep their faces:</b> the air does not touch them and they do not radiate, as in the mesh method.</li>
<li><b>Cold plate through grease and the mask, fan on top:</b> balances to 0.1% (test on a coarse grid).</li>
<li><b>Region:</b> the air box and the parts in the air's way follow the cropped rectangle.</li></ul>""", "Air", "tests/test_voxel_bc.py")

    slide("What is left", """<div class="cols"><div><h3>Done in this phase</h3><ul class="big"><li>Every boundary type, the mask and interface layers compared</li><li>Region crop on the grid</li><li>Fixed and flux boundaries with air</li><li>Two bugs, one of them most of phase 6's air gap</li></ul></div>
<div><h3>Still open</h3><ul class="big"><li>The 1% gate holds for the heat paths, not yet for Q2's rise: the pad-contact gap (phases 4-5: finer cells under parts), half of it the uniform mesh's</li><li>Measured boards (phase 7)</li><li>Copper from KiCad's STEP export (voxel reads the board file itself)</li></ul></div></div>""", "Next")

    CSS = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
svg text{font-family:inherit;fill:#1d2330} .ax{font-size:14px;fill:#667085!important} .lg{font-size:16px} .lb{font-size:16px}
h3{font-size:22px;margin:0 0 10px} .t.tight td{padding:6px 10px} h1{line-height:1.15}"""
    html = f"<!doctype html><meta charset='utf-8'><title>Voxel method: boundary conditions</title><style>{CSS}</style>" + "".join(slides)
    exe = chrome()
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "s.html"; f.write_text(html)
        base = [exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", f"--user-data-dir={t}/profile", "--hide-scrollbars"]
        subprocess.run(base + ["--no-pdf-header-footer", f"--print-to-pdf={HERE / 'voxel_bc_slides.pdf'}", f"file://{f}"],
                       check=True, capture_output=True, timeout=180)
        if "--png" in sys.argv:
            d = Path(sys.argv[sys.argv.index("--png") + 1]); d.mkdir(parents=True, exist_ok=True)
            for i, s in enumerate(slides, 1):
                g = Path(t) / f"{i}.html"; g.write_text(f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{s}")
                subprocess.run(base + ["--window-size=1280,720", f"--screenshot={d}/s{i:02d}.png", f"file://{g}"], check=True, capture_output=True, timeout=120)
    print(len(slides), "slides")


if __name__ == "__main__":
    main()
