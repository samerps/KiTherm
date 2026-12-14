"""Results deck of the voxel GPU study (the comparison with KiTherm today): HTML slides at 16:9
printed by Chrome, every number from results/mac_m4/steady_runs_20261212.json.

    python case_studies/voxel_gpu/figures_steady.py
    python case_studies/voxel_gpu/slides_results.py        # -> voxel_gpu_results_slides.pdf
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
D = json.loads((HERE / "results/mac_m4/steady_runs_20261212.json").read_text())
V, K, C = D["voxel"], D["kitherm"], D["voxel_conduction"]
VOX, KIT, KIT2 = "#c2410c", "#2a78d6", "#a9c9f0"      # voxel; KiTherm's solve; KiTherm's board mesh
SRC = ("Q2", "Q1", "L4", "U1")
MESH = K["board_mesh_s"]
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
slides = []


def slide(title, body, kicker="", foot="", zoom=1.0):
    body = f'<div style="zoom:{zoom}">{body}</div>'
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}'
                  f'<div class="foot">{foot or "Buck DC-DC example board, 3.5W, on one Apple M4 Mac"}</div></section>')


def img(name, style="width:100%"):
    return f'<img style="{style}" src="data:image/png;base64,{base64.b64encode((HERE / name).read_bytes()).decode()}">'


def table(head, rows, cls="t"):
    return (f'<table class="{cls}"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(c if str(c).startswith("<td") else f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


# ---- the cases: name, KiTherm's solve (s), voxel (s)
kc = sum(K["conduction"]["from_scratch_s"]) / 2
CASES = [("Conduction only", kc - MESH, C["0.2"]["s"]), ("2m/s, laminar", K["laminar"]["wall_s"], V["laminar"]["total_s"]),
         ("2m/s, LVEL", K["lvel"]["wall_s"], V["lvel"]["total_s"]), ("0.3m/s, buoyancy", K["slow"]["wall_s"], V["slow"]["total_s"]),
         ("Still air", K["still"]["wall_s"], V["still"]["total_s"])]
RATIO = [(k + MESH) / v for _, k, v in CASES]
lo, hi = min(RATIO), max(RATIO)


def times_chart():
    x0, w, row = 190, 780, 78
    sc = w / 800
    o = ['<svg viewBox="0 0 1136 450" style="width:100%">']
    for t in range(0, 801, 200):
        o.append(f'<line x1="{x0+t*sc}" y1="34" x2="{x0+t*sc}" y2="424" stroke="#e8ebf0"/><text x="{x0+t*sc}" y="444" class="ax" text-anchor="middle">{t}s</text>')
    for x, c, n in ((x0, VOX, "Voxel, everything"), (x0 + 210, KIT2, "KiTherm, board geometry and mesh"), (x0 + 520, KIT, "KiTherm, solve")):
        o.append(f'<rect x="{x}" y="4" width="14" height="14" rx="3" fill="{c}"/><text x="{x+22}" y="16" class="lg">{n}</text>')
    for i, (n, k, v) in enumerate(CASES):
        y = 44 + i * row
        o.append(f'<text x="{x0-16}" y="{y+35}" class="lb" text-anchor="end">{n}</text>')
        o.append(f'<rect x="{x0}" y="{y}" width="{v*sc}" height="22" rx="4" fill="{VOX}"/><text x="{x0+v*sc+9}" y="{y+17}" class="v">{v:.0f}s</text>')
        o.append(f'<rect x="{x0}" y="{y+26}" width="{MESH*sc-2}" height="22" fill="{KIT2}"/><rect x="{x0+MESH*sc}" y="{y+26}" width="{k*sc}" height="22" rx="4" fill="{KIT}"/>')
        o.append(f'<text x="{x0+(k+MESH)*sc+9}" y="{y+43}" class="v">{k+MESH:.0f}s</text>')
        o.append(f'<text x="1136" y="{y+35}" class="rt" text-anchor="end">{RATIO[i]:.0f}×</text>')
    return "".join(o) + "</svg>"


def delta(a, b):
    d = a - b
    c = f"rgba(194,65,12,{min(.5, .13*abs(d)):.2f})" if d > 0 else f"rgba(42,120,214,{min(.5, .13*abs(d)):.2f})"
    return f'<td style="background:{c};text-align:center;font-weight:600">{d:+.1f}°C</td>'.replace(">-", ">−")


slides.append(f"""<section class="slide title"><div class="kicker">Case study · voxel grid on the GPU</div>
<h1 class="big">Solving a board without a mesh, {lo:.0f} to {hi:.0f}&nbsp;times faster</h1>
<p class="lead">A voxel grid on the Mac's GPU, compared with KiTherm's Gmsh mesh and SPARTA solver on the same board and the same machine.</p>
<p class="meta">KiTherm · December 2026 · draft</p></section>""")

slide(f"The voxel method is {lo:.0f} to {hi:.0f} times faster in every case tested", times_chart(), "Speed",
      "Time from project file to part temperatures. Voxel: 0.2mm cells for conduction, 0.8mm in air. "
      "If KiTherm's board mesh already exists, the gain is "
      f"{min(k/v for _, k, v in CASES):.0f} to {max(k/v for _, k, v in CASES):.0f} times.")

slide("It skips the meshing and solves the board and the air together", f"""
<div class="flow"><div class="fl" style="color:{KIT}">KiTherm today</div><div class="st">Export and merge the copper</div><i>→</i><div class="st">Gmsh: board mesh<br><b>{MESH}s so far</b></div><i>→</i><div class="st">Gmsh: air mesh</div><i>→</i>
<div class="st wide">Solve the air, then the board, and swap heat between them (3 rounds)</div></div>
<div class="flow"><div class="fl" style="color:{VOX}">Voxel</div><div class="st v">Fill a grid from the board file<br><b>about 1s</b></div><i>→</i><div class="st wide v" style="display:flex;align-items:center">Solve board and air on the same grid, on the GPU, until both are steady</div></div>
<ul class="big"><li><b>The layers keep their real thickness.</b> Grid lines follow the stack-up, so 70µm copper is one cell thick.</li>
<li><b>Changing a part or its power</b> costs about a second of setup, not a new mesh.</li>
<li><b>The price:</b> curved or rotated edges become steps, and small features need small cells.</li></ul>""", "How it works", zoom=1.12)

slide("Air and board come out of one solve", f"""<div class="cols" style="grid-template-columns:1.45fr 1fr"><div>{img('fig_steady_flow.png')}
<p class="cap">2m/s from the left. Grey parts block the air; orange is the board. The air is slow behind C1.</p>
<div style="display:flex;gap:14px;align-items:center">{img('fig_steady_still.png','width:68%')}<p class="cap">Still air. The heated board draws air in around its edges and sends it up in a plume.</p></div></div><div>{img('fig_steady_board.png')}<p class="cap">Top copper at 2m/s. White areas have no copper on that layer.</p></div></div>""", "What it shows")

slide("Conduction: 0.2mm cells are enough on this board", f"""<div class="cols" style="grid-template-columns:1.25fr 1fr"><div>""" + table(
    ["Grid", "Cells", "Time", "Q2", "U1"],
    [[f"Voxel {h}mm", f"{c['cells']/1e6:.1f} million", f"{c['s']:.0f}s", f"{c['Q2']:.1f}°C", f"{c['U1']:.1f}°C"] for h, c in C.items()]
    + [["<b>KiTherm</b>", "2.7 million", f"<b>{kc:.0f}s</b>", f"<b>{K['conduction']['sources']['Q2']:.1f}°C</b>", f"<b>{K['conduction']['sources']['U1']:.1f}°C</b>"]])
    + f"""</div><div><ul class="big" style="margin-top:0"><li>From 0.4mm to 0.05mm, Q2 moves by only {C['0.05']['Q2']-C['0.4']['Q2']:.1f}°C.</li>
<li>Below 0.2mm, time grows much faster than the answer changes.</li><li>The voxel grid reads Q2 about 2°C hotter than KiTherm at every cell width. Cell height inside the parts is part of the reason (see <i>The Q2 gap</i>).</li></ul></div></div>""", "Conduction",
      "Natural convection and radiation from formulas, no simulated air.", zoom=1.1)

M = D["voxel_marching_before_fix"]
slide("Air flow became fast once the solver stopped stepping through time", table(
    ["Case", "Stepping through time", "Solving for steady flow", "KiTherm, mesh ready"],
    [["2m/s, laminar", f"{M['laminar_s']}s, not settled", f"<b>{V['laminar']['total_s']:.0f}s</b>, still swaying", f"{K['laminar']['wall_s']:.0f}s"],
     ["2m/s, LVEL", f"{M['lvel_s']}s", f"<b>{V['lvel']['total_s']:.0f}s</b>", f"{K['lvel']['wall_s']:.0f}s"],
     ["2m/s, LVEL in the wake only", f"{M['lvel_wake_s']:,}s", f"<b>{V['lvel_wake']['total_s']:.0f}s</b>", "did not settle"],
     ["Still air", "stopped after about 55min", f"<b>{V['still']['total_s']:.0f}s</b>", f"{K['still']['wall_s']:.0f}s"]])
    + """<ul class="big"><li>The first voxel air solver followed the air in real time, about 20,000 tiny steps. It lost to KiTherm in every case KiTherm finished.</li>
<li>The new one goes straight to the steady flow in 180 to 400 passes.</li>
<li>Laminar air at 2m/s keeps swaying behind the parts, so it is reported as a mean and a range.</li></ul>""", "Air flow",
      "LVEL: a simple turbulence model. The stepping times were measured before the copper fix, which changes temperatures, not the method.", zoom=1.12)

slide("The solver matches known answers and balances its heat", table(
    ["Check", "Result"],
    [["Conduction formulas, 12 cases on plain FR-4", "within 0.1% once extrapolated to fine cells"],
     ["Conduction formulas, 12 cases with a buried copper plane", "within 1.4% at the finest grid"],
     ["Air between two plates", "0.25% from the textbook profile"],
     ["1W heated block at 2m/s", "about 49.2°C at 1mm and 48.2°C at 0.5mm"],
     ["Heat in against heat out, all buck runs", "3.500W against 3.500W"],
     ["Three solver step sizes, LVEL", f"Q2 {V['lvel_cfl10']['sources']['Q2']:.2f} to {V['lvel_cfl2']['sources']['Q2']:.2f}°C"],
     ["Air grid 0.8mm or 0.4mm, 0.3m/s", f"Q2 {V['slow']['sources']['Q2']:.1f} or {V['slow_h0p4']['sources']['Q2']:.1f}°C"]])
    + "<p class='note'>The heated block has no exact answer to compare with. It still falls as the grid gets finer, and KiTherm\'s meshes give 46.2 to 46.8°C.</p>", "Checks", "Block and channel use their own grids, so the copper fix does not affect them.")

rows = [["Conduction only"] + [delta(C["0.2"][s], K["conduction"]["sources"][s]) for s in SRC]]
for n, k in (("2m/s, laminar", "laminar"), ("2m/s, LVEL", "lvel"), ("0.3m/s, buoyancy", "slow"), ("Still air", "still")):
    rows.append([n] + [delta(V[k]["sources"][s], K[k]["sources"][s]) for s in SRC])
alld = [V[k]["sources"][s] - K[k]["sources"][s] for k in ("laminar", "lvel", "slow", "still") for s in SRC]
slide("Temperatures are within about 3°C of KiTherm; Q2 is always hotter", table(["Voxel minus KiTherm", *SRC], rows)
      + f"""<ul class="big"><li>Q1 and L4 agree within 0.6°C, except in laminar flow at 2m/s and in still air, where voxel reads up to 2°C cooler.</li>
<li>Q2, the 2W part, reads {min(V[k]['sources']['Q2']-K[k]['sources']['Q2'] for k in ('laminar','lvel','slow','still')):.1f} to {max(alld):.1f}°C hotter in air.</li>
<li><b>Neither result has been checked against a measured board,</b> so the gap does not say which one is right.</li></ul>""", "Agreement",
      "Orange: voxel hotter. Blue: voxel cooler. Parts run at 54 to 106°C in these cases.")

Q = json.loads((HERE / "results/mac_m4/q2_gap_20261212.json").read_text())
fine = next(g for g in Q["voxel_grids"] if g["variant"] == "base" and g["h_mm"] == 0.2 and g["cell_heights"] == {"dz_body": 1e-4})["Tmax_Tmean_C"]
kf = Q["kitherm_adaptive_cloud"]["Tmax_C"]
mean_gap = lambda n, r: Q["variants"][n]["voxel_0p2mm"][r][1] - Q["variants"][n]["kitherm"][r][1]
slide(f"With finer grids in both methods, the Q2 gap falls from {C['0.2']['Q2']-K['conduction']['sources']['Q2']:.1f} to {fine['Q2'][0]-kf['Q2']:.1f}°C", f"""<div class="cols"><div><h3>Average gap, one change at a time</h3>""" + table(["Voxel minus KiTherm", *SRC],
    [[n] + [delta(mean_gap(k, r) + 0.0, 0.0) for r in SRC] for n, k in (("As compared", "base"), ("Vias off", "novia"), ("Mask off", "nomask"), ("Solder under the whole part", "body"))])
    + f"""</div><div><h3>Hottest point, finer grids</h3>""" + table(["", "Voxel", "KiTherm", "Gap"], [[r, f"{fine[r][0]:.1f}°C", f"{kf[r]:.1f}°C", delta(fine[r][0], kf[r])] for r in SRC])
    + """</div></div><ul class="big"><li>The gap comes from heat squeezing through solder that sits only on the pads. Vias and mask are not the cause.</li>
<li>Voxel read hot because its cells inside the parts were too tall; KiTherm read cool because its mesh was too coarse.</li>
<li>In air, a voxel bug had added up to 2°C more. It is fixed in all results here.</li></ul>""", "The Q2 gap", "Conduction only. Finer grids: 0.1mm tall voxel cells in the parts; KiTherm's adaptive mesh after 3 passes, run in the cloud with the built-in copper reader. The other slides use the coarser grids.")

slide("Obstacles and buoyancy work too", f"""<div class="cols"><div><h3>Tall parts in the air stream, 2m/s</h3>""" + table(["Q2", "Without", "With"],
      [["LVEL", f"{V['lvel']['sources']['Q2']:.1f}°C", f"{V['lvel_obstacles']['sources']['Q2']:.1f}°C"],
       ["Laminar", f"{V['laminar']['sources']['Q2']:.1f} ± {V['laminar']['band']['Q2']:.1f}°C", f"{V['laminar_obstacles']['sources']['Q2']:.1f} ± {V['laminar_obstacles']['band']['Q2']:.1f}°C"]])
      + f"""<p>Five parts that make no heat now block the air, as in KiTherm. A run takes {V['lvel_obstacles']['total_s']:.0f} to {V['laminar_obstacles']['total_s']:.0f}s.</p></div>
<div><h3>Rising warm air</h3>""" + table(["Q2", "Off", "On"], [["0.3m/s", f"{V['slow_no_buoyancy']['sources']['Q2']:.1f}°C", f"{V['slow']['sources']['Q2']:.1f}°C"], ["Still air", "–", f"{V['still']['sources']['Q2']:.1f}°C"]])
      + """<p>With a slow fan it makes only about half a degree of difference on this flat board. In still air it is the only thing moving the air.</p></div></div>""", "Features",
      "The runs with obstacles never counted as fully settled: some air keeps moving. Not compared with KiTherm yet.", zoom=1.22)

slide("Before users can choose it in KiTherm", """<div class="cols"><div><h3>Must be answered</h3><ul class="big"><li><b>How close is it to a real board?</b> Compare both methods with published measurements.</li>
<li><b>Does it hold on other boards?</b> The full comparison covers one board so far.</li><li><b>Air runs with finer cells in the parts,</b> to see how far the Q2 gap closes there.</li></ul></div>
<div><h3>Must be built</h3><ul class="big"><li>Part shapes from STEP models; only boxes so far</li><li>Cold plates and interface materials: in the conduction solver but untested, and missing in air</li>
<li>A run on NVIDIA GPUs, and a way to work without a GPU</li><li>Results in KiTherm's own views and reports</li></ul></div></div>""", "Gaps", zoom=1.12)

slide("The plan: offer both methods, chosen when a project is set up", table(["", "Voxel grid", "Gmsh mesh (as now)"],
    [["<b>Best for</b>", "Fast answers, many variations of one board", "Detailed or curved parts, final checks"],
     ["<b>Parts</b>", "Boxes now; dies, pads and moulded parts next", "Boxes or full STEP models"],
     ["<b>Needs</b>", "A GPU for this speed; only tried on Apple so far", "Any computer"],
     ["<b>Same for both</b>", '<td colspan="2">The board, parts, materials, solder mask and cooling settings</td>']])
    + """<p class="box">Gmsh stays, and the user picks the method per project. Next: real part shapes, solder mask and interface materials, then measured boards.</p>""", "Decision", zoom=1.12)

CSS = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
svg text{font-family:inherit;fill:#1d2330} .ax{font-size:14px;fill:#667085!important} .lg{font-size:16px} .lb{font-size:19px;font-weight:600} .v{font-size:17px;font-variant-numeric:tabular-nums} .rt{font-size:34px;font-weight:700}
.flow{display:flex;align-items:center;gap:12px;margin:0 0 18px} .fl{width:130px;font-weight:700;font-size:20px} .flow i{font-style:normal;color:#98a2b3;font-size:24px}
.st{border:1px solid #a9c9f0;background:#f2f7fd;border-radius:10px;padding:14px 16px;font-size:17px;line-height:1.35;width:190px;min-height:80px} .st.wide{flex:1} .st.v{border-color:#f0c3ab;background:#fdf4ef}
.cap{font-size:15px;color:#667085;margin:4px 0 12px} h3{font-size:22px;margin:0 0 10px} .cols3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:36px} .num{font-size:44px;font-weight:700;margin:16px 0 0}
.box{background:#fdf4ef;border-left:4px solid #c2410c;padding:14px 20px;font-size:22px;margin-top:26px} .foot{right:72px} h1{line-height:1.15}
"""


def main():
    html = f"<!doctype html><meta charset='utf-8'><title>Voxel grid on the GPU: results</title><style>{CSS}</style>" + "".join(slides)
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "s.html"; f.write_text(html)
        base = [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={t}/profile", "--hide-scrollbars"]
        subprocess.run(base + ["--no-pdf-header-footer", f"--print-to-pdf={HERE / 'voxel_gpu_results_slides.pdf'}", f"file://{f}"], check=True, capture_output=True, timeout=120)
        if "--png" in sys.argv:                # one tall picture per four slides, to look at
            d = Path(sys.argv[sys.argv.index("--png") + 1])
            for i, s in enumerate(slides, 1):
                g = Path(t) / f"{i}.html"; g.write_text(f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{s}")
                subprocess.run(base + ["--window-size=1280,720", f"--screenshot={d}/s{i:02d}.png", f"file://{g}"], check=True, capture_output=True, timeout=120)
    print(len(slides), "slides")


if __name__ == "__main__":
    main()
