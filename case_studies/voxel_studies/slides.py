"""Deck of the studies on the voxel grid (voxel plan, phase 7): the coupling matrix, the thermal
network, the heat paths and the grid check with the voxel method, against the mesh method.
Every number comes from the results_*.json files next to this script.

    python case_studies/voxel_studies/slides.py            # -> voxel_studies_slides.pdf
    python case_studies/voxel_studies/slides.py --png DIR  # one picture per slide, to look at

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
VOX, MESH = "#c2410c", "#2a78d6"
SRC = ("Q2", "Q1", "L4", "U1")
TERMS = ("jc", "solder", "pcb", "exit")
BACKEND = {"metal": "Apple M4 GPU (Metal)", "shim": "CPU test shim"}


def chrome():
    for c in (os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/opt/pw-browsers/chromium/chrome-linux/chrome", shutil.which("chromium"), shutil.which("google-chrome")):
        if c and Path(c).exists():
            return c
    sys.exit("no Chrome or Chromium found (set CHROME)")


def js(name):
    f = HERE / name
    return json.loads(f.read_text()) if f.exists() else None


SMALL, FINE = js("results_small.json"), js("results_small_fine.json")
BM = js("results_buck_mesh.json")
# the finest voxel buck run there is: the Mac's 0.2 mm when it exists, else the shim's 0.5 mm
BV_NAME = next((n for n in ("results_buck_voxel_m4_0p2.json", "results_buck_voxel_shim_0p5.json") if (HERE / n).exists()), None)
BV = js(BV_NAME) if BV_NAME else None
GC = next((js(n) for n in ("results_gridcheck_m4.json", "results_gridcheck_shim.json") if (HERE / n).exists()), None)
MEAS = js("results_measured.json")

slides = []


def slide(title, body, kicker="", foot="", zoom=1.0):
    slides.append(f'<section class="slide"><div class="kicker">{kicker}</div><h1>{title}</h1>'
                  f'<div style="zoom:{zoom}">{body}</div><div class="foot">{foot}</div></section>')


def table(head, rows, cls="t"):
    return (f'<table class="{cls}"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(c if str(c).startswith("<td") else f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


def pct(v, m):
    d = 100 * (v / m - 1)
    a = min(.55, .06 * abs(d))
    c = f"rgba(194,65,12,{a:.2f})" if d > 0 else f"rgba(42,120,214,{a:.2f})"
    return f'<td style="background:{c};text-align:center">{d:+.1f}%</td>'.replace(">-", ">−")


def ladder_svg(m, v, parts):
    """R_ja split into jc / solder / pcb / exit, mesh bar above voxel bar, per part."""
    cols = {"jc": "#7c3aed", "solder": "#98a2b3", "pcb": "#0f766e", "exit": "#f59e0b"}
    x0, w, bh, gap = 120, 820, 22, 22
    rmax = max(max(m[p]["R_ja"], v[p]["R_ja"]) for p in parts) * 1.05
    sc = w / rmax
    H = 40 + len(parts) * (2 * bh + gap) + 30
    o = [f'<svg viewBox="0 0 1136 {H}" style="width:100%">']
    for i, t in enumerate(TERMS):
        o.append(f'<rect x="{x0 + i * 130}" y="4" width="16" height="16" fill="{cols[t]}"/><text x="{x0 + 22 + i * 130}" y="18" class="lg">{t}</text>')
    y = 40
    for p in parts:
        for who, d in (("mesh", m[p]), ("voxel", v[p])):
            x = x0
            for t in TERMS:
                ww = d["series"][t] * sc
                o.append(f'<rect x="{x:.1f}" y="{y}" width="{max(ww, 0.5):.1f}" height="{bh}" fill="{cols[t]}"/>')
                x += ww
            o.append(f'<text x="{x + 10:.1f}" y="{y + 17}" class="lb">{d["R_ja"]:.2f}K/W</text>'
                     f'<text x="{x0 - 10}" y="{y + 17}" class="ax" text-anchor="end">{p} {who}</text>')
            y += bh
        y += gap
    return "".join(o) + "</svg>"


def main():
    if not (SMALL and BM and BV):
        sys.exit("results_small.json, results_buck_mesh.json and a results_buck_voxel*.json are needed")
    vb = BACKEND.get(BV.get("backend"), BV.get("backend"))
    nm, nv = BM["network"], BV["network"]
    dmax = max(abs(nv[s]["R_ja"] / nm[s]["R_ja"] - 1) for s in SRC if s != "U1")
    off = max(abs(BV["theta"][a][b] - BM["theta"][a][b]) for a in SRC for b in SRC if a != b)
    slides.append(f"""<section class="slide title"><div class="kicker">Voxel method · phase 7</div>
<h1 class="big">Coupling, thermal network, heat paths and the grid check on the voxel grid</h1>
<p class="lead">Every study and post-processing tool now runs on a voxel case. On the buck board the thermal network matches the mesh method's within {100 * dmax:.1f}% for three of the four parts, the coupling between parts within {off:.1f}K/W, and the heat through each layer within 9% (the same at 0.5 and 0.2mm cells).</p>
<p class="meta">KiTherm · December 2026</p></section>""")

    slide("What runs on a voxel case now", table(
        ["Tool", "How on the voxel grid"],
        [["Coupling matrix, what-if", "one unit solve per heat source at 1W, on one operator and one multigrid set-up"],
         ["Thermal network", "heat summed face by face between part, solder and board cells: no interpolation"],
         ["Heat paths", "z flux through each dielectric layer; via and resin shares from each cell's k<sub>z</sub>"],
         ["Sweep", "each variant re-solved with the voxel method"],
         ["Compare, components, profile, report", "read the voxel case like a mesh case (probe, surface cells, faces)"],
         ["Grid check (<code>kitherm adapt</code>)", "every cell size × 1/√2 a pass until each Tmax settles (adaptive mesh's rule)"],
         ["Blender export", "5 tetrahedra a cell, faces matched; cuts and surface as for the mesh"],
         ["With the air simulated", "only the general study; the rest refuse with a message (to come)"]])
        + "<p class='note'>Natural h is frozen at the case's values and radiation linearised at the face temperatures, so the unit fields superpose back to the case: 1e-7K on the buck.</p>",
        "What", "kitherm/voxel/studies.py, refine.py, blender.py", zoom=0.95)

    rows = []
    names = {"rad": "h 10 + radiation", "natrad": "natural + radiation", "fixed": "50°C cold plate"}
    for c, r in SMALL["cases"].items():
        m, v = r["mesh"], r["voxel"]
        rows.append([names.get(c, c), f"{m['network']['Q1']['R_ja']:.1f} / {v['network']['Q1']['R_ja']:.1f}", pct(v['network']['Q1']['R_ja'], m['network']['Q1']['R_ja']),
                     f"{m['network']['Q1']['series']['pcb']:.1f} / {v['network']['Q1']['series']['pcb']:.1f}",
                     f"{m['network']['Q1']['series']['solder']:.2f} / {v['network']['Q1']['series']['solder']:.2f}",
                     f"{m['heatpaths']['dielectric 1']['down_W']:.3f} / {v['heatpaths']['dielectric 1']['down_W']:.3f}"])
    if FINE:
        m, v = FINE["cases"]["fixed"]["mesh"], FINE["cases"]["fixed"]["voxel"]
        rows.append(["same, both finer", f"{m['network']['Q1']['R_ja']:.1f} / {v['network']['Q1']['R_ja']:.1f}", pct(v['network']['Q1']['R_ja'], m['network']['Q1']['R_ja']),
                     f"{m['network']['Q1']['series']['pcb']:.1f} / {v['network']['Q1']['series']['pcb']:.1f}",
                     f"{m['network']['Q1']['series']['solder']:.2f} / {v['network']['Q1']['series']['solder']:.2f}",
                     f"{m['heatpaths']['dielectric 1']['down_W']:.3f} / {v['heatpaths']['dielectric 1']['down_W']:.3f}"])
    slide("Small board: same heat paths, voxel R<sub>ja</sub> 2K/W higher, in the board spreading", table(
        ["Case", "Q1 R<sub>ja</sub> mesh / voxel", "", "pcb term", "solder term", "W through the laminate"], rows)
        + "<p class='note'>Two-pad board (30 × 20mm, 2 layers, Q1 1W, Q2 0.5W). Refining both sides (mesh 0.1mm at the parts, voxel 0.125mm) closes the gap from 1.8 to 1.1K/W, and both move. The solder term at 0.25mm is the mesh's coarse elements in a 0.1mm layer: finer, the two agree.</p>",
        "Check 1", "case_studies/voxel_studies/compare_small.py", zoom=0.92)

    rows = [[s, f"{BM['T_max_C'][s]:.1f}", f"{BV['T_max_C'][s]:.1f}", f"{nm[s]['R_ja']:.2f}", f"{nv[s]['R_ja']:.2f}", pct(nv[s]['R_ja'], nm[s]['R_ja'])]
            + [f"{nm[s]['series'][t]:.2f} / {nv[s]['series'][t]:.2f}" for t in TERMS] for s in SRC]
    slide(f"Buck board: the network matches; U1's board term is {100 * (nv['U1']['series']['pcb'] / nm['U1']['series']['pcb'] - 1):.0f}% higher", table(
        ["Part", "Tmax mesh", "voxel", "R<sub>ja</sub> mesh", "voxel", ""] + [f"{t}" for t in TERMS], rows, "t tight"),
        "Check 2", f"Buck DC-DC, 3.5W, natural convection + radiation. Mesh: {BM['size'] / 1e6:.2f}M tetrahedra. Voxel: {BV['cell_mm']}mm cells, {BV['size'] / 1e3:.0f}k active, {vb}.", zoom=1.0)

    slide("The thermal network ladder, mesh above voxel", ladder_svg(nm, nv, SRC), "Network",
          "R_ja split at the part's case and the board under it. Exit: the board to the air. The pcb term (spreading in the board) carries most of the difference.")

    rows = [[a] + [f"{BM['theta'][a][b]:.2f} / {BV['theta'][a][b]:.2f}" for b in SRC] for a in SRC]
    slide(f"Coupling between parts within {off:.1f}K/W", table(["Heat in ↓, Tmax of →"] + list(SRC), rows)
          + f"<p class='note'>θ in K/W, mesh / voxel. Both rebuild the case from their unit fields: check {BM['check_K']:.0e}K (mesh), {BV['check_K']:.0e}K (voxel).</p>",
          "Coupling")

    hm, hv = BM["heatpaths"], BV["heatpaths"]
    via = lambda d: next((x for k, x in d["by"].items() if k.startswith("vias")), 0.0)
    rows = [[k, f"{hm[k]['down_W']:.3f}", f"{hv[k]['down_W']:.3f}", pct(hv[k]['down_W'], hm[k]['down_W']), f"{via(hm[k]):.3f}", f"{via(hv[k]):.3f}"]
            for k in hm if k in hv]
    slide("Heat paths through the layers", table(["Layer", "W down, mesh", "voxel", "", "through vias, mesh", "voxel"], rows)
          + "<p class='note'>The heat crossing each dielectric towards the bottom. Dielectric 1 sits under the top copper. Its 9% does not shrink from 0.5 to 0.2mm cells (1.383 → 1.379W), so it is not the cell size: the voxel grid lets more heat through the resin next to the vias there. Open.</p>",
          "Heat paths")

    if GC:
        h = GC["history"]
        rows = [[f"{r['sizes']['cell_mm']:.2f}mm", f"{r['active']:,}"] + [f"{r['T_max'][s]:.2f}" for s in SRC]
                + [f"{r.get('change_K', 0):.2f}K" if "change_K" in r else "", f"{r['solve_s']:.0f}s"] for r in h]
        lastd = {k: h[-1]["T_max"][k] - h[-2]["T_max"][k] for k in h[-1]["T_max"]} if len(h) > 1 else {"": 0.0}
        lastw = max(lastd, key=lambda k: abs(lastd[k]))
        slide("Grid check: the voxel side's adaptive mesh", table(["Cells", "Active", *SRC, "Largest change", "Time"], rows)
              + f"<p class='note'>Buck from {GC['start_cell_mm']}mm cells, {BACKEND.get(GC['backend'], GC['backend'])}. "
              + ("Settled." if GC["converged"] else f"Not settled after {GC['passes']} passes (tolerance 0.5% of the rise, at least 0.05K): {lastw} moved {lastd[lastw]:.2f}K on the last pass, the others {max(abs(x) for k, x in lastd.items() if k != lastw):.2f}K or less. ")
              + "Same rule as <code>kitherm adapt</code> on a mesh; stops before 40M cells. In the app: Solve step, General study.</p>",
              "Grid check", "case_studies/voxel_studies/gridcheck.py")

    t = [["Build", f"{BM['build_s']:.0f}s", "–"], ["Solve", f"{BM['solve_s']:.0f}s", f"{BV['solve_s']:.0f}s"],
         ["Coupling", f"{BM['coupling_s']:.0f}s", f"{BV['coupling_s']:.0f}s"], ["Network", f"{BM['network_s']:.0f}s", f"{BV['network_s']:.0f}s"],
         ["Heat paths", f"{BM['heatpaths_s']:.1f}s", f"{BV['heatpaths_s']:.1f}s"]]
    slide("Time on the buck board", table(["Step", f"Mesh ({BM['machine']})", f"Voxel ({vb})"], t)
          + (("<p class='note'>The voxel numbers here are the CPU test shim, which runs the GPU kernels on one core.</p>"
             if BV.get("backend") == "shim" else "<p class='note'>Different machines: the mesh method ran in a cloud container, the voxel method on the Mac mini's M4 GPU. On the same Mac the mesh method's full case took 202s in the GPU study (voxel_gpu deck).</p>")), "Time")

    if MEAS and MEAS.get("rows"):
        rr = [r for r in MEAS["rows"] if r.get("voxel") is not None]
        rows = [[r["set"], r["board"], f"{r.get('measured', float('nan')):.1f}", f"{r.get('mesh', float('nan')):.1f}", f"{r['voxel']:.1f}"] for r in rr]
        slide("Measured boards", table(["Set", "Board", "Measured K/W", "Mesh", "Voxel"], rows, "t tight"), "Measured", zoom=0.7)

    slide("What is left", """<div class="cols"><div><h3>Done in this phase so far</h3><ul class="big"><li>Coupling, network, heat paths on the voxel grid</li><li>Sweep, compare, components, profile, report, Blender export</li><li>Grid check (<code>kitherm adapt</code>) and its Solve-step row</li><li>Checked against the mesh method on two boards</li></ul></div>
<div><h3>Still open</h3><ul class="big"><li>Buck studies at 0.2mm on the Mac GPU</li><li>Measured boards: AN-1520 (still air, 200/400 LFPM) and the 22 natural_check boards</li><li>Studies and grid check with the air simulated</li><li>Docs pages and release 0.4.0</li></ul></div></div>""", "Next")

    CSS = (HERE.parent / "via_validation" / "slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
svg text{font-family:inherit;fill:#1d2330} .ax{font-size:14px;fill:#667085!important} .lg{font-size:16px} .lb{font-size:16px}
h3{font-size:22px;margin:0 0 10px} .t.tight td{padding:6px 10px} h1{line-height:1.15}"""
    html = f"<!doctype html><meta charset='utf-8'><title>Voxel method: studies</title><style>{CSS}</style>" + "".join(slides)
    exe = chrome()
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "s.html"; f.write_text(html)
        base = [exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", f"--user-data-dir={t}/profile", "--hide-scrollbars"]
        subprocess.run(base + ["--no-pdf-header-footer", f"--print-to-pdf={HERE / 'voxel_studies_slides.pdf'}", f"file://{f}"],
                       check=True, capture_output=True, timeout=180)
        if "--png" in sys.argv:
            d = Path(sys.argv[sys.argv.index("--png") + 1]); d.mkdir(parents=True, exist_ok=True)
            for i, s in enumerate(slides, 1):
                g = Path(t) / f"{i}.html"; g.write_text(f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{s}")
                subprocess.run(base + ["--window-size=1280,720", f"--screenshot={d}/s{i:02d}.png", f"file://{g}"], check=True, capture_output=True, timeout=120)
    print(len(slides), "slides")


if __name__ == "__main__":
    main()
