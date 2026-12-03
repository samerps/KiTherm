"""Slide deck (PDF) of the voxel GPU study: HTML slides at 16:9 printed with Chromium
(Playwright), from results/*.json and the figures (figures.py). Slides whose data is
not there yet say so; rebuild as results come in.

    python case_studies/voxel_gpu/figures.py
    python case_studies/voxel_gpu/slides.py          # -> voxel_gpu_slides.pdf
"""
import base64
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
SRC = ["Q2", "Q1", "L4", "U1"]


def J(name):
    p = RES / name
    return json.loads(p.read_text()) if p.exists() else None


def img(name, style=""):
    p = HERE / name
    if not p.exists():
        return f"<p class='note'>({name}: not made yet)</p>"
    return f"<img src='data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}' style='{style}'>"


slides = []


def slide(title, body, kicker="", cls=""):
    slides.append(f"""<section class="slide {cls}"><div class="kicker">{kicker}</div><h1>{title}</h1>{body}
<div class="foot">KiTherm · voxel grid on the GPU (feasibility) · case_studies/voxel_gpu</div></section>""")


def pending(what):
    return f"<p class='note'>Pending: {what}.</p>"


def build():
    kt = J("kitherm_buck_kicad.json"); kb = J("kitherm_buck_builtin.json"); kf = J("kitherm_buck_fine.json")
    kfo = J("kitherm_buck_forced.json"); kst = J("kitherm_buck_still.json")
    slides.append("""<section class="slide title"><div class="kicker">Case study · Feasibility</div>
<h1 class="big">A voxel grid on the GPU: conduction and air flow without a mesher</h1>
<p class="lead">Can a KiTherm project skip the OpenCASCADE fragment and the Gmsh meshes, and be solved on a rectilinear grid
on Apple Metal (and CUDA)? Conduction, forced air, still air with buoyancy, LVEL, in one conjugate domain.</p>
<p class="meta">KiTherm · examples/buck_dcdc and the verification cases · 4-core Linux container, Apple Silicon (Metal), Colab (CUDA) · December 2026</p></section>""")

    st = (kt or {}).get("stages", {})
    slide("Why: where a KiTherm build spends its time", f"""{img('fig_stages.png', 'width:100%;max-height:300px;object-fit:contain')}
<ul><li style="font-size:19px">Buck DC-DC, 2.69 M tets, 4 cores: copper export {st.get('copper_export_s', 0):.0f} s, OCC fragment
{st.get('fragment_done_s', 0) - st.get('fragment_start_s', 0):.0f} s, mesh {st.get('mesh_total_s', 0) - st.get('geometry_s', 0):.0f} s, 3 natural-convection solves.
The fragment and the Delaunay mesher run on <b>one core</b>; no GPU mesher handles the merged solids.</li>
<li style="font-size:19px">Air flow adds an air mesh (113 s) and a board ↔ air tile loop: <b>17.6 min</b> forced, <b>34 min</b> still air (this container).</li></ul>""", "Motivation")

    slide("The idea", """<div class="cols"><div><ul class="big" style="margin-top:0">
<li><b>Rectilinear grid:</b> x-y uniform or graded; z planes on the stack-up, so 35-70 µm copper is one or two cells.</li>
<li><b>Rasterise</b> KiTherm's own board reader (zones, tracks, pads, vias, boxes) to per-cell, per-direction conductivities, sub-row exact.</li>
<li><b>Solve on the GPU:</b> 7-point finite volumes, multigrid-preconditioned CG in float32 with float64 correction.</li>
<li><b>Air in the same grid:</b> staggered-grid Navier-Stokes, Boussinesq, LVEL: no tile loop.</li></ul></div>
<div><ul class="big" style="margin-top:0">
<li><b>Backend:</b> PyTorch + fused kernels written once in the C subset shared by Metal and CUDA (MSL via <code>torch.mps.compile_shader</code>; CUDA via CuPy/NVRTC; the CPU via a C++ shim for tests).</li>
<li><b>Survey:</b> Warp, CuPy (no Metal), JAX (jax-metal unmaintained), MLX (Metal only, CUDA experimental), Taichi (stalled upstream), wgpu (no float64, ~2k lines).</li></ul></div></div>""", "Approach")

    a = J("analytic.json")
    if a:
        A = [r for r in a if r["stack"] == "A" and r["case"] != "full"]
        B = [r for r in a if r["stack"] == "B" and r["case"] != "full"]
        worstA = max(abs(r["err_extrapolated"]) for r in A) * 100
        finB = sorted(abs(r["runs"][-1]["err_mean"]) * 100 for r in B)
        body = f"""{img('fig_analytic.png', 'width:100%;max-height:300px;object-fit:contain')}
<ul><li style="font-size:18px">KiTherm's analytic deck (flux-channel series, rebuilt in code; 26 cases + 1D). <b>Stack A</b> (1.6 mm FR-4): Richardson-extrapolated within <b>{worstA:.2f} %</b> (pass ±0.5 %).</li>
<li style="font-size:18px"><b>Stack B</b> (buried 70 µm plane): finest grid within {finB[-2]:.2f} %, except the 2 mm square at <b>+{finB[-1]:.2f} %</b>. It is still pre-asymptotic: steep gradients across the 0.2 mm FR-4 above the plane need cells below 0.05 mm. Energy balance 1e-10.</li></ul>"""
    else:
        body = pending("the analytic sweep (results/analytic.json)")
    slide("Verification 1: the analytic series", body, "Conduction")

    v = J("vias.json")
    if v:
        kk = [r for r in v if r["model"] == "keff" and r["h_mm"] == min(x["h_mm"] for x in v if x["model"] == "keff")]
        bb = [r for r in v if r["model"] == "barrel" and r["h_mm"] == min(x["h_mm"] for x in v if x["model"] == "barrel")]
        body = f"""{img('fig_vias.png', 'width:100%;max-height:330px;object-fit:contain')}
<ul><li style="font-size:17px">16 via cells (KiTherm's via_validation), against the detailed-barrel reference. <b>KiTherm's k_eff via on voxels, {min(x["h_mm"] for x in kk)} mm:</b> within ±0.75 % in {sum(abs(r['err_vs_ref']) <= 0.0075 for r in kk)} of 16 cases ({min(100*r['err_vs_ref'] for r in kk):+.1f} … {max(100*r['err_vs_ref'] for r in kk):+.1f} %). The weak case is inner planes, where the error falls slowly (4 planes: −6.5 → −5.1 → −3.8 %). At 0.2 mm cells the column reads too conductive in 14 of 16 cases (−1.3 … −6.5 %); drill 0.45 reads +2.6 %.</li>
<li style="font-size:17px"><b>Resolved barrel, 10 µm:</b> {min(100*r['err_vs_ref'] for r in bb):+.1f} … {max(100*r['err_vs_ref'] for r in bb):+.1f} %. It is still rising from 20 to 10 µm (most with inner planes), so these values are not converged. KiTherm's fine tets: +0.7 … +2.5 %.</li></ul>"""
    else:
        body = pending("the via-cell sweep (results/vias.json)")
    slide("Verification 2: via cells", body, "Conduction")

    t1 = {lab: J(f"buck_voxel_T1_h{h}.json") for lab, h in (("0.2", "0.2"), ("0.1", "0.1"), ("0.05", "0.05"), ("0.2 z×2", "0.2_z2"), ("0.1 z×2", "0.1_z2"))}
    if kt and any(t1.values()):
        rows = "".join(f"<tr><td>{s}</td><td>{kt['sources'][s]['T_max_C']:.2f}</td><td>{kf['sources'][s]['T_max_C']:.2f}</td>"
                       + "".join(f"<td>{r['sources'][s]['T_max_C']:.2f}</td>" if r else "<td>–</td>" for r in t1.values()) + "</tr>"
                       for s in SRC)
        heads = "".join(f"<th>voxel {lab}</th>" for lab in t1)
        body = f"""<div class="cols" style="grid-template-columns:1fr 1.05fr"><div>{img('fig_buck_T1.png', 'width:100%')}</div><div>
<table class="t" style="font-size:14px"><tr><th>Tmax °C</th><th>KiTherm</th><th>KiTherm fine</th>{heads}</tr>{rows}</table>
<p class="small">Tier T1: KiTherm's natural h frozen. z×2: 2 cells per copper layer, dielectric cells halved.</p>
<p class="small"><b>z fixed:</b> Q2 rises +0.16 K per halving from 0.2 to 0.05 mm, with no sign of levelling off. <b>z refined too:</b> 90.44 → 90.48 °C (0.2 → 0.1 mm). Best estimate about 90.5 °C, uncertain by a few tenths of a kelvin (two grids).
<b>Gap:</b> Q2 +1.8 K over KiTherm's default mesh. Extrapolating KiTherm's two meshes gives 89.15–90.3 °C, depending on the assumed size ratio, so the model difference is 0.2–1.3 K. U1 +1.1 K; Q1 and L4 within 0.3 K. Copper areas match and vias would cool the voxel board; the rest is in the sideways spreading around Q2, not yet located. Own natural-h loop (T2): within 0.05 K of T1.</p></div></div>"""
    else:
        body = pending("the buck refinement runs")
    slide("Buck DC-DC conduction against KiTherm", body, "Conduction")

    slide("One kernel source, three targets, tested without a GPU", """<ul class="big">
<li><b>Kernels</b>: 7-point apply, zebra z-line Gauss-Seidel, restriction, prolongation (multigrid); momentum right-hand side (QUICK advection, wall shear, all boundary kinds, eddy viscosity) and the implicit z solve (air flow).</li>
<li><b>Each has an eager PyTorch twin.</b> The MSL source compiles as C++ through a shim in this container: every kernel matches its twin (0 to 2e-7, float32 rounding), including blocked faces, graded grids and every boundary kind.</li>
<li><b>On the GPU</b> the runners repeat the comparison first and fall back to the twins on a mismatch.</li>
<li><b>CUDA</b>: the same source translated (gid from blockIdx/threadIdx), compiled by CuPy's NVRTC; syntax-checked here.</li></ul>""", "GPU")

    if kfo and kst:
        slide("KiTherm's three air models on the buck board", f"""{img('fig_kitherm_air.png', 'width:100%;max-height:330px;object-fit:contain')}
<ul><li style="font-size:18px">Fresh runs of main: forced 2 m/s Q2 {kfo['sources']['Q2']:.2f} °C ({kfo['wall_s']/60:.1f} min); still air with the buoyant air simulated Q2 {kst['sources']['Q2']:.2f} °C ({kst['wall_s']/60:.0f} min),
<b>{kst['sources']['Q2'] - kt['sources']['Q2']['T_max_C']:.0f} K hotter</b> than the default correlation h ({kt['sources']['Q2']['T_max_C']:.2f} °C).</li></ul>""", "Air flow")

    cb = [J(f"checkB_U2_h{h}.json") for h in ("2.0", "1.0", "0.5")]
    cb = [r for r in cb if r]
    cw = J("checkB_U2_h1.0_dzw0.1.json")
    body = (f"""<div class="cols"><div>{img('fig_checkB.png', 'width:100%')}</div><div><ul class="big" style="margin-top:0">"""
            + "".join(f"<li>{r['h_mm']:.1f} mm, {r['cells']/1e3:.0f} k cells: {r['Tmax']:.2f} °C (+{r['err_pct_rise']:.1f} % of KiTherm's rise), "
                      f"{r['steps']} steps</li>" for r in cb)
            + (f"<li>1 mm with 0.1 mm air cells on every z face: {cw['Tmax']:.2f} °C</li>" if cw else "")
            + "<li><b>Not grid-converged:</b> about −1 K per refinement, and not a systematic refinement "
              "(board-top air cell 1 / 1 / 0.5 mm, block-top 0.49 mm on all). KiTherm rises with face refinement "
              "(46.78 °C), the voxel falls: on current evidence the answer is between about 46.8 and 48.3 °C.</li>"
            + "</ul></div></div>") if cb else pending("check B runs")
    slide("Air flow: KiTherm's check B (1 W block, 2 m/s)", body, "Air flow")

    slide("Status and next steps", """<ul class="big">
<li><b>Done:</b> rasteriser, conduction (float64 reference, multigrid, float32 GPU path), air flow (projection, implicit z, buoyancy, LVEL), conjugate energy, fused kernels for Metal and CUDA, Mac and Colab runners.</li>
<li><b>Waiting on:</b> the Mac runs (Metal probe, conduction, air flow) and a Colab GPU run: the speed numbers that decide the question.</li>
<li><b>Then:</b> REPORT with the recommendation, and the final deck.</li></ul>""", "Status")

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
  await p.pdf({{ path: '{HERE / "voxel_gpu_slides.pdf"}', width: '1280px', height: '720px', printBackground: true }});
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
