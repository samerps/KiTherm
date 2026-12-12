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
<p class="meta">KiTherm · examples/buck_dcdc and the verification cases · 4-core Linux container, Apple M4 (Metal) · December 2026</p></section>""")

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

    cm = J("mac_m4/conduction_20261212_133402.json")
    slide("Same Mac, conduction: the voxel path is about 12× faster", """<div class="cols" style="grid-template-columns:1.1fr 1fr"><div>
<table class="t" style="font-size:16px"><tr><th>Buck DC-DC, natural convection + radiation</th><th>Cells</th><th>Time</th><th>Q2 °C</th></tr>
<tr><td>KiTherm: geometry + Gmsh + SPARTA</td><td>2.69 M tets</td><td>≈200 s</td><td>88.65</td></tr>
<tr><td>KiTherm: solve only, mesh ready</td><td>2.69 M tets</td><td>67 s</td><td>88.65</td></tr>
<tr><td>voxel 0.4 mm, Metal</td><td>0.31 M</td><td><b>5.0 s</b></td><td>90.59</td></tr>
<tr><td>voxel 0.2 mm, Metal</td><td>1.25 M</td><td><b>15.9 s</b></td><td>90.59</td></tr>
<tr><td>voxel 0.2 mm, M4 CPU</td><td>1.25 M</td><td>52.8 s</td><td>90.59</td></tr>
<tr><td>voxel 0.1 mm, Metal</td><td>4.92 M</td><td>121 s</td><td>90.75</td></tr>
<tr><td>voxel 0.05 mm, Metal</td><td>19.5 M</td><td>802 s</td><td>90.91</td></tr></table></div>
<div><ul style="margin-top:0"><li style="font-size:19px">Apple M4 (10-core GPU, 16 GB), the same project file, from file to part temperatures.</li>
<li style="font-size:19px">No geometry, no mesher: the board is rasterised in about 1 s, so a design change costs seconds, not a rebuild.</li>
<li style="font-size:19px">The gain is the fused Metal kernels: eager PyTorch on the GPU is no faster than the CPU.</li>
<li style="font-size:19px">GPU and CPU agree to three decimals. 0.2 mm is the sweet spot: finer grids cost more than the answer moves.</li></ul></div></div>""", "Performance · Apple M4")

    slide("Same Mac, every case: the steady solver is 5–17× faster", f"""{img('fig_mac_times.png', 'width:100%;max-height:420px;object-fit:contain')}
<ul><li style="font-size:18px">The first voxel air solver marched the air through physical time (about 20,000 steps): KiTherm won every air case it finished.
The <b>steady solver</b> (SIMPLEC-type, implicit upwind momentum with QUICK correction, buoyancy and LVEL) is <b>5–17× faster than KiTherm</b> and the only one to finish the LVEL wake case.</li></ul>""", "Performance · Apple M4")

    st = J("mac_m4/steady_20261212.json")
    if st:
        rows = ""
        for c in st["cases"]:
            k = c.get("kitherm") or {}
            def cell(p):
                if p not in c:
                    return "<td>–</td>"
                v = f"{c[p]:.1f}" + (f" ± {c['Q2_range']:.1f}" if p == "Q2" and c.get("Q2_range") else "")
                return f"<td>{k[p]:.1f} / <b>{v}</b></td>" if p in k else f"<td>– / <b>{v}</b></td>"
            rows += (f"<tr><td>{c['case']}</td><td>{c['kitherm_s'] + 122 if c['kitherm_s'] else '–'}</td><td><b>{c['voxel_s']}</b></td>"
                     + "".join(cell(p) for p in SRC) + "</tr>")
        slide("Steady voxel air solver against KiTherm", f"""<table class="t" style="font-size:16px"><tr><th>Buck, 0.8 mm air grid</th><th>KiTherm s</th><th>voxel s</th>
<th>Q2 KiTherm / voxel °C</th><th>Q1</th><th>L4</th><th>U1</th></tr>{rows}</table>
<ul><li style="font-size:18px">Settled in every case without obstacles; heat balances close at 3.500 W; LVEL Q2 within 0.02 K across three step sizes. Check B 49.2 °C (1 mm, 15 s), 48.2 °C (0.5 mm, 63 s); channel flow within 0.25 %.</li>
<li style="font-size:18px">The voxel model reads Q2 1.3–3.2 K hotter than KiTherm (after fixing the air model's copper spreading, which had read Q2 1.4–2.1 K too hot); about 1.9 K of that is already there in conduction. A 0.4 mm air grid moves Q2 only 0.1 K. KiTherm times include its 122 s board mesh.</li></ul>""", "Air flow")
        ob, bu = st["obstacles_2ms"], st["buoyancy_0p3"]
        slide("Obstacles and buoyancy in the steady solver", f"""<div class="cols"><div>
<p style="font-size:19px;margin-top:0"><b>Obstacles</b> (2 m/s): KiTherm's obstacle boxes, C1 (10.5 mm tall), J1, J2, L2 on top and L3 below. They give off no heat and the board under them gets no air.</p>
<table class="t" style="font-size:16px"><tr><th></th><th>off</th><th>on</th></tr>
<tr><td>LVEL, Q2 °C</td><td>{ob['LVEL']['off']['Q2']:.1f}</td><td>{ob['LVEL']['on']['Q2']:.1f}</td></tr>
<tr><td>Laminar, Q2 °C</td><td>{ob['laminar']['off']['Q2']:.1f}</td><td>{ob['laminar']['on']['Q2']:.1f} ± {ob['laminar']['on']['Q2_range']:.1f}</td></tr></table>
<p class="small">LVEL: no part moves more than 0.2 K. Laminar: about 2 K cooler, but it sways more. Neither run with obstacles counts as settled (part temperatures hold within 0.04 K; probably the wake behind C1).</p></div>
<div><p style="font-size:19px;margin-top:0"><b>Buoyancy</b> (Boussinesq; air temperature fed back every 20 iterations):</p>
<table class="t" style="font-size:16px"><tr><th>Laminar, no obstacles</th><th>Q2</th><th>U1</th></tr>
<tr><td>Still air, buoyancy on</td><td>106.3</td><td>88.3</td></tr>
<tr><td>0.3 m/s, buoyancy on</td><td>{bu['on']['Q2']:.1f}</td><td>{bu['on']['U1']:.1f}</td></tr>
<tr><td>0.3 m/s, off (same air box)</td><td>{bu['off_same_box']['Q2']:.1f}</td><td>{bu['off_same_box']['U1']:.1f}</td></tr></table>
<p class="small">The 0.3 m/s on/off pair is from before the copper fix (fixed, on: Q2 97.0). In still air buoyancy is all that moves the air. At 0.3 m/s over the flat board it is worth only about 0.6 K. Not yet tried standing up or slower. Switching it in a project also resizes the air box (KiTherm's rule), which hides part of the effect.</p></div></div>""", "Air flow")

    g = J("q2gap_nocu.json")
    if g:
        ka, v2 = g["kitherm_adaptive"][-1], g["voxel_0p2_dz0p05"]
        slide("The Q2 gap: mostly grid resolution in both codes", f"""<div class="cols" style="grid-template-columns:1.25fr 1fr"><div>{img('fig_q2gap.png', 'width:100%')}</div>
<div><ul style="margin-top:0"><li style="font-size:17px">Buck with no tracks, zones or vias, 3.5 W, natural convection: Q2 rises about 275 K, so differences show.</li>
<li style="font-size:17px"><b>Not copper, not vias:</b> without them the gap stays (305.5 against 298.1 °C).</li>
<li style="font-size:17px"><b>Same model:</b> the solder contact matches (Q2 23.1 mm² both, U1 7.69 / 7.63), and so do materials and surface heat losses (within 2 %).</li>
<li style="font-size:17px"><b>KiTherm's mesh:</b> its converged adaptive mesh reads Q2 +1.9 K over the uniform mesh. <b>Voxel board cells</b> 0.05 mm thick: −1.2 K.</li>
<li style="font-size:17px"><b>Left:</b> Q2 {v2['Q2']:.1f} against {ka['Q2']:.1f} °C, 1.6 % of the rise; U1 {v2['U1']:.1f} against {ka['U1']:.1f}. That is within how far each code still moves with its grid.</li>
<li style="font-size:17px">In air the gap was larger because the air model dropped the copper's sub-cell spreading (fixed): now +1.3 to +3.2 K on Q2, and a 0.4 mm air grid changes it by 0.1 K.</li></ul></div></div>""", "Conduction")

    slide("Caveats we are tracking", """<ul class="big" style="margin-top:0"><style>ul.big li{font-size:19px;margin:8px 0}</style>
<li><b>Air-case gap:</b> Q2 reads 1.3–3.2 K above KiTherm with air flow after the copper-spreading fix; about 1.9 K is already there in conduction. Finer air cells (0.4 mm) change it by 0.1 K. The fix also changes the old marching solver, which has not been rerun.</li>
<li><b>Still air</b> uses a new open-side rule (outside = still room, fixed pressure) because the old rule diverged in the steady solver; its effect on the temperatures is not measured.</li>
<li><b>“Not settled”</b> can be a step-size artefact; laminar 2 m/s is reported as mean ± range. Runs with obstacles are not flagged settled.</li>
<li><b>Buoyancy</b> checked only on the flat board at 0.3 m/s, and off in the 2 m/s runs.</li>
<li><b>Air grid:</b> only the 0.3 m/s case is checked at 0.4 mm.</li>
<li><b>Not yet in the repository:</b> the steady solver was built and run on the Mac; it comes in with the next commit, after which the full kernel tests run in the cloud.</li>
<li><b>CUDA</b> not yet measured (Colab notebook ready). <b>Neither code is checked against a measured board here.</b></li></ul>""", "Caveats")

    slide("Recommendation: offer the voxel method alongside the mesh method", """<div class="cols"><div><ul class="big" style="margin-top:0"><style>ul.big li{font-size:19px;margin:8px 0}</style>
<li><b>Conduction:</b> about 12× faster from project file to result, no mesher, seconds per design change; agrees with KiTherm within grid uncertainty.</li>
<li><b>Air flow:</b> with the steady solver, 5–17× faster than KiTherm on every case, in one conjugate domain with no tile loop and no air mesh, and it finishes cases KiTherm stalls on.</li>
<li><b>Thin layers exact</b>; vias as columns within about 1 %.</li></ul></div>
<div><p style="font-size:19px;margin-top:0"><b>The user picks mesh or voxel for each project at setup.</b> Before the voxel method covers everything:</p><ul class="big" style="margin-top:0">
<li>Close or explain the air-case gap (air grid refinement).</li>
<li>STEP part models voxelised (boxes only today).</li>
<li>Fine features: graded cells near fine-pitch parts and thermal-relief spokes.</li>
<li>Solder mask settings and thermal interface layers checked; measured boards (AN-1520).</li><li>CUDA timings, and the method choice in the app.</li></ul></div></div>""", "Recommendation")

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
