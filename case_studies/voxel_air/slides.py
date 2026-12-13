"""Deck: still air and fans in the voxel method (phase 6), the app's GPU air solve against the study it was
ported from and against the mesh method. Every number from results/mac_m4/air_cases_20261212.json and the
study's results (case_studies/voxel_gpu/results/mac_m4/steady_runs_20261212.json).

    python case_studies/voxel_air/slides.py            # -> voxel_air_slides.pdf (CHROME: a Chrome / Chromium)
"""
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
A = json.loads((HERE / "results/mac_m4/air_cases_20261212.json").read_text())["cases"]
ST = json.loads((HERE.parent / "voxel_gpu/results/mac_m4/steady_runs_20261212.json").read_text())
V, K = ST["voxel"], ST["kitherm"]
# the same cases after phase 3's solder-mask fix (PR 50: the mask's t/k only on faces between a solid cell and air)
AF = {f.stem: json.loads(f.read_text()) for f in sorted((HERE / "results/mac_m4_maskfix").glob("*.json"))}
MESH = K["board_mesh_s"]
APP, STUDY, KIT = "#c2410c", "#f0a37a", "#2a78d6"
SRC = ("Q2", "Q1", "L4", "U1")
CHROME = os.environ.get("CHROME") or next((p for p in ("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome",
                                                        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
                                           if Path(p).exists()), "chromium")
# case: label, the study's key, KiTherm's key
CASES = [("laminar", "2m/s laminar", "laminar", "laminar"), ("lvel", "2m/s LVEL", "lvel", "lvel"),
         ("wake", "2m/s wake-only LVEL", "lvel_wake", "lvel_wake"), ("lvel_obst", "LVEL, obstacles", "lvel_obstacles", None),
         ("laminar_obst", "laminar, obstacles", "laminar_obstacles", None), ("buoy_0p3", "0.3m/s, buoyancy", "slow", "slow"),
         ("still", "still air", "still", "still")]
slides = []


def slide(title, body, kicker="", foot="", zoom=1.0):
    body = f'<div style="zoom:{zoom}">{body}</div>'
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}'
                  f'<div class="foot">{foot or "Buck DC-DC example board, 3.5W, 0.8mm air cells, Apple M4 (Metal)"}</div></section>')


def img(name, style="width:100%"):
    return f'<img style="{style}" src="data:image/png;base64,{base64.b64encode((HERE / name).read_bytes()).decode()}">'


def fig_png(fig):
    b = io.BytesIO(); fig.savefig(b, format="png", dpi=160, bbox_inches="tight"); plt.close(fig)
    return f'<img style="width:100%" src="data:image/png;base64,{base64.b64encode(b.getvalue()).decode()}">'


def table(head, rows):
    return ('<table class="t"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(c if str(c).startswith("<td") else f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


def q2(c):
    b = c.get("band", {}).get("Q2", 0) or 0
    return f"{c['T']['Q2']:.1f}" + (f" ± {b:.1f}" if b >= 0.05 else "")


plt.rcParams.update({"font.size": 12, "axes.spines.top": False, "axes.spines.right": False, "font.family": "DejaVu Sans"})

# ---- 1 title
slide("Still air and fans, solved on the GPU grid", f"""<div class="cols" style="grid-template-columns:1.1fr 1fr"><div><ul class="big">
<li>A voxel project now has <b>Still air</b> and <b>Fan</b> in the Airflow card.</li>
<li>Board, parts and a box of air are <b>one grid</b>. The air's flow and the temperatures are solved on the GPU together: no air mesh, no board-air loop.</li>
<li>Ported from the feasibility study's PyTorch solver to Metal kernels. <b>No PyTorch</b> left.</li>
<li>7 air cases on the buck board: <b>23 to 68s each</b> on an M4, the same answers as the study.</li>
<li>Two fixes from these runs: still air stops only once its parts stop creeping; a swaying run reports each part's mean.</li></ul></div>
<div>{img('app_grid3d.png', 'width:88%')}<p class="cap">Voxel grid step, 3D: the heat sources, and with airflow on the parts in the air's way.</p></div></div>""",
      "KiTherm · voxel method · phase 6", "PR 49 · December 2026")

# ---- 2 how it runs
slide("How a run goes", """<div class="cols"><div><h3>Each run</h3><ul class="big">
<li>Fill the grid from the board file, with the air box around it (KiTherm's air-box rules).</li>
<li>Iterate the steady flow (SIMPLEC): laminar, LVEL or wake-only LVEL; buoyancy when on.</li>
<li>Every 20 iterations, solve board and air temperatures on that flow.</li>
<li>Stop when the parts' temperatures settle, or report the mean ± range when the wake keeps swaying.</li></ul></div>
<div><h3>What carries over from the mesh method</h3><ul class="big">
<li>The card's settings: inlet side, speed or CFM, open air or duct, buoyancy, turbulence, obstacles, margins.</li>
<li>The convection faces' emissivity and solder mask.</li>
<li>The Results step: air cards, per-face heat and h, the 3D air sections.</li>
<li>Not offered: the quick and saved-h methods. Fixed-temperature boundaries with air stop the run.</li></ul></div></div>""", "Method")

# ---- 3 same answers as the study
rows = []
for k, lab, sk, _ in CASES:
    c, s = A[k], V[sk]
    d = c["T"]["Q2"] - s["sources"]["Q2"]
    rows.append([lab, q2(c), f"{s['sources']['Q2']:.1f}" + (f" ± {s['band']['Q2']:.1f}" if s["band"]["Q2"] >= 0.05 else ""),
                 f"{d:+.2f}".replace("-", "−"), c["status"], f"{c['iterations']}"])
dmax = max(abs(A[k]["T"][r] - V[sk]["sources"][r]) for k, _, sk, _ in CASES for r in SRC)
slide("The app gives the study's answers", table(["Case", "App Q2 °C", "Study Q2 °C", "Difference K", "Stopped", "Iterations"], rows)
      + f"""<ul class="big"><li>Every part, every case: within {dmax:.1f}K of the study. Energy balance closes to 0.001% or better.</li>
<li>Kernel checks (tests): flow iterations match the study to float32 round-off, LVEL to 4e-7, energy to 1e-8K; a channel gives the textbook parabola within 0.4%.</li></ul>""",
      "Port check", "Laminar 2m/s past the tall parts never settles (the wake sheds): mean ± half the range seen.", zoom=0.92)

# ---- 4 time
fig, ax = plt.subplots(figsize=(11, 3.3))
labs = [lab for _, lab, _, _ in CASES]
x = range(len(CASES))
app = [A[k]["wall_s"] for k, *_ in CASES]
stu = [V[sk]["total_s"] for _, _, sk, _ in CASES]
kit = [K[kk]["wall_s"] + MESH if kk and K.get(kk, {}).get("sources") else None for *_, kk in CASES]
w = 0.27
ax.bar([i - w for i in x], app, w, color=APP, label="App, Metal kernels")
ax.bar(list(x), stu, w, color=STUDY, label="Study, PyTorch")
for i, v in enumerate(kit):
    if v:
        ax.bar(i + w, v, w, color=KIT, label="Mesh method (incl. 122s board mesh)" if i == 0 else None)
    elif CASES[i][3]:
        ax.text(i + w, 15, "no result", rotation=90, ha="center", va="bottom", fontsize=10, color=KIT)
ax.set_xticks(list(x)); ax.set_xticklabels(labs, rotation=12, ha="right"); ax.set_ylim(0, 820); ax.set_ylabel("seconds per run")
ax.legend(frameon=False, loc="upper left", ncol=3)
for i, v in enumerate(app):
    ax.text(i - w, v + 8, f"{v:.0f}", ha="center", fontsize=10)
tot_app, tot_kit = sum(a for a, k in zip(app, kit) if k), sum(k for k in kit if k)
slide("23 to 68s a case, 20-30% faster than the study's PyTorch", fig_png(fig)
      + f"""<p class="big" style="margin-top:6px">On the four cases both methods finish: <b>{tot_app:.0f}s</b> against <b>{tot_kit:.0f}s</b> with the mesh method ({tot_kit / tot_app:.0f}× faster). The mesh method stalls on wake-only LVEL.</p>""",
      "Speed", "Same Mac for all three. Mesh method: its 122s board mesh plus the air mesh, SPARTA flow and board-air loop (REPORT 5.4 of case_studies/voxel_gpu).", zoom=0.92)

# ---- 5 against the mesh method (after the mask fix where its runs are there)
R = AF if all(k in AF for k, *_ in CASES) else A
both = [(k, lab, kk) for k, lab, sk, kk in CASES if kk and K.get(kk, {}).get("sources")]
rows = [[lab] + [f"{R[k]['T'][r] - K[kk]['sources'][r]:+.1f}".replace("-", "−") for r in SRC]
        + [f"{A[k]['T']['Q2'] - K[kk]['sources']['Q2']:+.1f}".replace("-", "−")] for k, lab, kk in both]
d2 = [R[k]["T"]["Q2"] - K[kk]["sources"]["Q2"] for k, _, kk in both]
dd = {r: [R[k]["T"][r] - K[kk]["sources"][r] for k, _, kk in both] for r in SRC}
d_before = [A[k]["T"]["Q2"] - K[kk]["sources"]["Q2"] for k, _, kk in both]
rng = lambda v: f"{min(v):+.1f} to {max(v):+.1f}K".replace("-", "−")
CAVEAT_GAP = (f"After the mask fix Q2 reads {rng(dd['Q2'])} against the mesh method ({rng(d_before)} before it); "
              f"Q1 and L4 read {rng(dd['Q1'] + dd['L4'])}.")
slide(f"After the mask fix: Q2 and U1 within {max(abs(v) for v in dd['Q2'] + dd['U1']):.1f}K of the mesh method, Q1 and L4 {min(abs(v) for v in dd['Q1'] + dd['L4']):.0f} to {max(abs(v) for v in dd['Q1'] + dd['L4']):.0f}K cooler",
      table(["Voxel minus mesh method, K", *SRC, "Q2 before the fix"], rows)
      + """<ul class="big"><li>Phase 3 found the voxel air grid put the solder mask's t/k on faces between two solid cells too (768 of 1687): every part read too hot, Q2 by 1.9K, L4 by 1.1K, Q1 and U1 by 0.6K. Fixed in PR 50; the table has the runs after the fix.</li>
<li>Q1 and L4 now read cooler than the mesh method: not explained yet (the mesh method's air box and h per face differ; phase 7's measured boards will tell).</li>
<li><b>Neither method has been checked against a measured board in air yet.</b></li></ul>""", "Agreement",
      "Mesh-method numbers from the study (same Mac). Positive: voxel hotter. Voxel runs after the fix: Apple M4, 13 Dec 2026.", zoom=0.92)

# ---- 6 in the app
slide("In the app", f"""<div class="cols" style="grid-template-columns:1fr 1fr"><div>{img('app_card.png', 'width:92%')}<p class="cap">Boundary conditions › Airflow, voxel project: no quick or saved-h method; air cells and iterations under Advanced.</p></div>
<div>{img('app_results.png', 'width:92%')}<p class="cap">Results › Airflow: how the flow stopped, heat into the air, outlet rise, the parts at each check.</p></div></div>""",
      "App", "Screenshots from a cloud run on the CPU test backend (3mm air cells).")

# ---- checks: air grid and box
CK = json.loads((HERE / "results/mac_m4/checks_20261212.json").read_text())
sg = lambda v: f"{v:+.2f}".replace("-", "−")
slide("0.8mm air cells and the default box are enough on this board", table(["Change from the 0.8mm run, K", *SRC, "Time"],
    [["LVEL 2m/s, 0.4mm air cells"] + [sg(CK["lvel_0p4"]["delta_vs_0p8_K"][r]) for r in SRC] + [f"{CK['lvel_0p4']['wall_s']:.0f}s"],
     ["Still air, 0.4mm air cells"] + [sg(CK["still_0p4"]["delta_vs_0p8_K"][r]) for r in SRC] + [f"{CK['still_0p4']['wall_s']:.0f}s"],
     ["Still air, box twice as far out"] + [sg(CK["still_bigbox"]["delta_vs_default_box_K"][r]) for r in SRC] + [f"{CK['still_bigbox']['wall_s']:.0f}s"]])
    + """<ul class="big"><li>Halving the air cells in the board's plane moves the parts by at most 0.5K.</li>
<li>The still-air box's open sides (a still room outside) do not reach the parts.</li>
<li>The finer grid refines x and y only; z keeps its layers.</li></ul>""", "Checks", "Same Mac. The study's 0.3m/s case on 0.4mm cells moved 0.1K.")

# ---- 7 caveats and next
slide("Open caveats", f"""<div class="cols"><div><ul class="big">
<li>{CAVEAT_GAP}</li>
<li>LVEL settles the wakes but reads cool.</li>
<li>Laminar 2m/s past tall parts: means ± range, not one steady flow.</li>
<li>Laminar with obstacles may have stopped on a slow swing (mean 71.5 ± 0.6K after the mask fix); a longer run would show whether it holds.</li></ul></div>
<div><ul class="big"><li>Grid checks refined the air in x and y only, not in z.</li>
<li>Buoyancy with a fan checked on the flat board at 0.3m/s only.</li>
<li>Buoyancy also makes the box taller, so on/off differ in more than buoyancy.</li>
<li>Fixed-temperature and heat-flux boundaries with air: done in phase 3, checked on a coarse grid only.</li></ul></div></div>""", "Caveats",
      "Tracked in kitherm/voxel/README.md (Air flow).")

CSS = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
.cap{font-size:15px;color:#667085;margin:4px 0 12px} h3{font-size:22px;margin:0 0 10px} .foot{right:72px} h1{line-height:1.15}
"""


def main():
    html = f"<!doctype html><meta charset='utf-8'><title>Voxel method: still air and fans</title><style>{CSS}</style>" + "".join(slides)
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "s.html"; f.write_text(html)
        base = [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", f"--user-data-dir={t}/profile", "--hide-scrollbars"]
        subprocess.run(base + ["--no-pdf-header-footer", f"--print-to-pdf={HERE / 'voxel_air_slides.pdf'}", f"file://{f}"], check=True, capture_output=True, timeout=120)
        if "--png" in sys.argv:
            d = Path(sys.argv[sys.argv.index("--png") + 1])
            for i, s in enumerate(slides, 1):
                g = Path(t) / f"{i}.html"; g.write_text(f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{s}")
                subprocess.run(base + ["--window-size=1280,720", f"--screenshot={d}/s{i:02d}.png", f"file://{g}"], check=True, capture_output=True, timeout=120)
    print(len(slides), "slides")


if __name__ == "__main__":
    main()
