"""Own FEM solver (SPARTA) and the end of ElmerGrid: a 16:9 PDF deck (HTML
printed by Chromium through Playwright, as docs/natural_convection).

    python docs/own_solver/make_deck.py      -> own_solver_slides.pdf

Numbers come from results.json (assembled from kitherm.fem_check runs
and the measurements in LOG.md).
"""
from __future__ import annotations

import base64
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
R = json.loads((HERE / "results.json").read_text())
OUT = HERE / "own_solver_slides.pdf"

C_E, C_O, C_G, C_R, C_OK = "#98a2b3", "#2563eb", "#cbd5e1", "#ea580c", "#15803d"
LABEL = {"fixed": "cold plate (fixed T)", "conv": "convection only", "conv_rad": "convection + radiation",
         "rad_hot": "radiation, 20× power (820 °C)", "fixed_conv_rad": "fixed T + conv + rad",
         "two_fixed": "two fixed T (25 / 60 °C), touching", "flux": "heat flux in + convection",
         "interface": "cold plate behind a TIM (h = 1/R)", "natural": "natural convection h + radiation", "natural_all": "natural h on every face (parts, edges)", "mask_conv_rad": "solder mask: conv + rad",
         "mask_fixed": "solder mask: cold plate + conv", "mask_natural": "solder mask: natural h"}


def img(name):
    f = HERE / name
    return f"data:image/png;base64,{base64.b64encode(f.read_bytes()).decode()}" if f.exists() else ""


def fmt(v, d=2):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    return f"{v:.{d}g}" if abs(v) < 1e-2 else f"{v:.{d}f}"


def logbars(rows, lo=1e-6, hi=100.0, w=1100, h=None, unit="K", rh=None):
    """Horizontal bars on a log axis: rows = [(label, value, ghost or None, color)]."""
    L, Rr, T, B = 360, 190, 30, 40
    rh = rh or (34 if len(rows) <= 9 else 25)
    h = h or T + B + rh * len(rows)
    pw = w - L - Rr
    X = lambda v: L + (math.log10(max(v, lo)) - math.log10(lo)) / (math.log10(hi) - math.log10(lo)) * pw
    g = [f'<svg viewBox="0 0 {w} {h}" width="100%" font-family="Inter,system-ui" font-size="15">']
    e = math.log10(lo)
    while e <= math.log10(hi) + 1e-9:
        x = X(10 ** e)
        g.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{T - 6}" y2="{h - B}" stroke="#e8ebf0"/>'
                 f'<text x="{x:.1f}" y="{h - B + 20}" text-anchor="middle" fill="#667085">1e{int(e)}</text>')
        e += 1
    g.append(f'<text x="{L + pw / 2}" y="{h - 4}" text-anchor="middle" fill="#344054">largest node difference, {unit} (log scale)</text>')
    for i, (lab, v, ghost, col) in enumerate(rows):
        y = T + i * rh
        g.append(f'<text x="{L - 10}" y="{y + 21}" text-anchor="end" fill="#344054">{lab}</text>')
        if ghost is not None and ghost > v * 1.5:
            g.append(f'<rect x="{L}" y="{y + 6}" width="{X(ghost) - L:.1f}" height="20" fill="{C_G}" rx="3"/>')
        g.append(f'<rect x="{L}" y="{y + 6}" width="{max(X(v) - L, 2):.1f}" height="20" fill="{col}" rx="3"/>'
                 f'<text x="{X(max(v, ghost or 0)) + 8:.1f}" y="{y + 21}" fill="#344054" font-weight="600">{fmt(v)}'
                 + (f'<tspan fill="#98a2b3" font-weight="400"> (was {fmt(ghost)})</tspan>' if ghost and ghost > v * 1.5 else "")
                 + '</text>')
    g.append("</svg>")
    return "".join(g)


def timebars(rows, w=1100, h=None):
    """Grouped horizontal bars (seconds, linear): rows = [(label, elmer_s, own_s)]."""
    L, Rr, T, B = 360, 70, 34, 36
    rh = 36 if len(rows) <= 9 else 30
    h = h or T + B + rh * len(rows)
    pw = w - L - Rr
    vmax = max(max(e or 0, o or 0) for _, e, o in rows) * 1.05
    X = lambda v: L + v / vmax * pw
    g = [f'<svg viewBox="0 0 {w} {h}" width="100%" font-family="Inter,system-ui" font-size="15">',
         f'<rect x="{L}" y="4" width="14" height="14" fill="{C_E}"/><text x="{L + 20}" y="16" fill="#344054">Elmer 9.0 (whole run)</text>',
         f'<rect x="{L + 230}" y="4" width="14" height="14" fill="{C_O}"/><text x="{L + 250}" y="16" fill="#344054">own + SPARTA (whole solve)</text>']
    for i, (lab, e, o) in enumerate(rows):
        y = T + i * rh
        g.append(f'<text x="{L - 10}" y="{y + 20}" text-anchor="end" fill="#344054">{lab}</text>')
        if e:
            g.append(f'<rect x="{L}" y="{y + 2}" width="{X(e) - L:.1f}" height="14" fill="{C_E}" rx="2"/>'
                     f'<text x="{X(e) + 6:.1f}" y="{y + 14}" font-size="13" fill="#344054">{e:.0f} s</text>')
        g.append(f'<rect x="{L}" y="{y + 18}" width="{max(X(o) - L, 2):.1f}" height="14" fill="{C_O}" rx="2"/>'
                 f'<text x="{X(o) + 6:.1f}" y="{y + 30}" font-size="13" fill="{C_O}" font-weight="600">{o:.1f} s</text>')
    g.append("</svg>")
    return "".join(g)


PIPE = """
<svg viewBox="0 0 1130 210" width="100%" font-family="Inter,system-ui" font-size="15">
 <defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="#667085"/></marker></defs>
 <g font-weight="700">
 <rect x="5" y="20" width="150" height="56" rx="10" fill="#eef2f7"/><text x="80" y="54" text-anchor="middle">KiCad board</text>
 <rect x="190" y="20" width="150" height="56" rx="10" fill="#eef2f7"/><text x="265" y="54" text-anchor="middle">Gmsh: model.msh</text>
 <rect x="375" y="20" width="170" height="56" rx="10" fill="#dbeafe"/><text x="460" y="46" text-anchor="middle">mesh_io.py</text>
 <text x="460" y="66" text-anchor="middle" font-weight="400" font-size="13">replaces ElmerGrid</text>
 <rect x="580" y="20" width="170" height="56" rx="10" fill="#eef2f7"/><text x="665" y="46" text-anchor="middle">case.sif + mesh</text>
 <text x="665" y="66" text-anchor="middle" font-weight="400" font-size="13">write_sif (unchanged)</text>
 <rect x="790" y="0" width="150" height="46" rx="10" fill="#f1f5f9" stroke="#cbd5e1"/><text x="865" y="29" text-anchor="middle">ElmerSolver</text>
 <rect x="790" y="56" width="150" height="62" rx="10" fill="#dbeafe"/><text x="865" y="82" text-anchor="middle">fem.py</text>
 <text x="865" y="102" text-anchor="middle" font-weight="400" font-size="13">assembly + BCs</text>
 <rect x="790" y="130" width="150" height="46" rx="10" fill="#fde68a"/><text x="865" y="159" text-anchor="middle">SPARTA LDLᵀ</text>
 <rect x="975" y="20" width="150" height="56" rx="10" fill="#eef2f7"/><text x="1050" y="46" text-anchor="middle">VTU result</text>
 <text x="1050" y="66" text-anchor="middle" font-weight="400" font-size="13">results.py, UI</text></g>
 <g stroke="#667085" stroke-width="2" fill="none" marker-end="url(#a)">
 <path d="M155 48H188"/><path d="M340 48H373"/><path d="M545 48H578"/><path d="M750 40L788 24"/><path d="M750 56L788 84"/>
 <path d="M865 118V128"/><path d="M940 24L973 40"/><path d="M940 86L973 60"/></g>
 <text x="865" y="200" text-anchor="middle" fill="#667085" font-size="13">K x = f (real symmetric, factor once per mesh)</text>
</svg>"""

CSS = (REPO / "case_studies/via_validation/slides.py").read_text().split('CSS = """', 1)[1].split('"""', 1)[0] + """
.slide.title { background: linear-gradient(135deg, #fff 55%, #dbeafe); }
.kicker { color: #2563eb; }
.formula { border-left-color: #2563eb; }
.kpis i { color: #2563eb; }
.t.small td, .t.small th { font-size: 15px; padding: 6px 9px; }
.verdict { font-size: 21px; background: #f0fdf4; border-left: 4px solid #15803d; padding: 12px 18px; margin: 4px 0 16px; }
.warn { font-size: 19px; background: #fff7ed; border-left: 4px solid #ea580c; padding: 10px 16px; }
td.ok { color: #15803d; font-weight: 700; }
"""

S = []
FOOT = f'<div class="foot">KiTherm · own FEM solver with SPARTA · {R["date"]}</div>'


def slide(body, cls=""):
    S.append(f'<section class="slide {cls}">{body}{FOOT}</section>')


an = R["boards"]["an1520"]
M = R["bc_matrix"]["an1520"]
sc = R["scaling"]

slide(f"""<div class="kicker">KiTherm · solver</div>
<h1 class="big">Our own heat solver, and the end of ElmerGrid</h1>
<p class="lead">A finite-element assembly of our own, with SPARTA (a sparse direct solver) for the linear system, checked against Elmer on the same meshes.</p>
<p class="meta">Exploration, not yet the tool's solver · {R["env"]}</p>""", "title")

slide(f"""<div class="kicker">Why</div><h1>What Elmer costs us today</h1>
<div class="cols"><div>
<ul><li><b>Install:</b> the hardest step for users (no pip; build from source on macOS). In the cloud: a 0.7 GB Docker image run with chroot.</li>
<li><b>Iterative solvers stall:</b> the CG → UMFPACK → BiCGStab → multigrid fallback chain exists because CG stalls on graded and high-contrast meshes; each failure costs minutes.</li>
<li><b>Two programs, text files in between:</b> ElmerGrid to convert the mesh, a .sif to describe the case, a VTU to read back.</li>
<li><b>Every case is a new solve</b>, although the matrix does not depend on power (superposition, sweeps).</li></ul>
</div><div>
<p><b>The idea</b></p>
<p>Steady conduction on linear tetrahedra is a small, well-known FE problem: we can assemble it ourselves in NumPy. The hard part is the large sparse solve, and SPARTA does exactly that.</p>
<p class="formula">∫ ∇v · k ∇T dV + ∫<sub>Γ<sub>h</sub></sub> h v T dA + ∫<sub>Γ<sub>r</sub></sub> εσ v T⁴ dA = ∫ v q dV + boundary terms</p>
</div></div>""")

slide(f"""<div class="kicker">Architecture</div><h1>What SPARTA is, and what we write</h1>
{PIPE}
<div class="cols"><div>
<p><b>SPARTA</b> (github.com/FennisRobert/SPARTA): sparse direct LDLᵀ / LU for FEM matrices, nested-dissection ordering, own dense kernels, GPU (Metal / Vulkan) or CPU in double precision. <code>pip install sparta-solver</code>, no compiler. <b>It only solves Ax = b.</b></p>
</div><div>
<p><b>fem.py</b>: P1 tets, k scalar or 3×3 tensor (via blocks), sources; fixed T eliminated symmetrically; convection with the consistent face mass; radiation by Newton with Gauss points on each face; heat flux. Reads the case Elmer would run, writes Elmer's VTU, so the results code is unchanged.</p>
</div></div>""")

slide(f"""<div class="kicker">Verification</div><h1>Exact solutions first</h1>
<div class="cols"><div>
<p><b>Slab, conduction + source + convection, anisotropic k</b> (k<sub>x</sub> 3, k<sub>y</sub> 1, k<sub>z</sub> 0.5)</p>
<table class="t small"><tr><th>Mesh</th><th>max error / rise</th></tr>
<tr><td>4 × 4 × 20 cubes</td><td>{R['exact']['conv_err_pct'][0]} %</td></tr>
<tr><td>8 × 8 × 40 (h/2)</td><td>{R['exact']['conv_err_pct'][1]} %</td></tr></table>
<p class="small">Converges as expected for P1 elements; the solver itself agrees with SciPy's SuperLU to 3e-12 K.</p>
</div><div>
<p><b>Slab, fixed bottom, radiating top (ε 0.8)</b></p>
<div class="kpis"><div><span>own</span><b>{R['exact']['rad_fem']:.5f}</b><i>K</i></div>
<div><span>exact (1D, root-found)</span><b>{R['exact']['rad_exact']:.5f}</b><i>K</i></div></div>
<p class="small">Newton converges in {R['exact']['rad_newton']} steps (quadratic: 4 K, 2e-3 K, 2e-10 K).</p>
</div></div>""")

conv = R["converter"]
slide(f"""<div class="kicker">ElmerGrid</div><h1>Step 1: our own mesh converter</h1>
<div class="cols"><div>
<p><code>mesh_io.py</code> turns Gmsh's model.msh into Elmer's mesh files: what <code>ElmerGrid 14 2 -autoclean -names</code> did. 3D (tets + triangles) and 2D (the via cells: triangles + lines).</p>
<table class="t small"><tr><th>Checked against ElmerGrid, file by file</th><th></th></tr>
<tr><td>header, names, elements</td><td class="ok">identical</td></tr>
<tr><td>node coordinates</td><td class="ok">≤ {conv['node_coord_diff_mm']:g} mm (ElmerGrid rounds)</td></tr>
<tr><td>boundary ids, parent elements</td><td class="ok">identical</td></tr>
<tr><td>boundary triangle node lists</td><td>rotated, same orientation (unused)</td></tr></table>
</div><div>
<table class="t small"><tr><th>Elmer on our mesh vs on ElmerGrid's</th><th>max |ΔT|</th></tr>
<tr><td>TI AN-1520</td><td>{conv['elmer_on_own_vs_elmergrid_K']['an1520']:.1e} K</td></tr>
<tr><td>9 via types, 2D axisymmetric cells</td><td class="ok">tool_check.json byte-identical</td></tr></table>
<p class="small">Conversion: 3–4 s for 0.6–0.7 M tets. Used everywhere (solve, via cells, the via-validation scripts). ElmerGrid stays available for one release: setting <code>"mesh_converter": "elmergrid"</code>.</p>
</div></div>""")

slide(f"""<div class="kicker">Same mesh as Elmer</div><h1>A real board</h1>
<table class="t"><tr><th>Board</th><th>Boundaries</th><th>Mesh</th><th>Elmer</th><th>Own + SPARTA</th><th>max |ΔT|</th></tr>
<tr><td>{an['label']}</td><td>{an['bcs']}</td><td>{an['nodes'] / 1e3:.0f} k nodes, {an['tets'] / 1e3:.0f} k tets</td>
<td>{an['elmer_s']:.0f} s, {an['elmer_MB']} MB<br><span class="small">{an['elmer_solver']}</span></td>
<td><b>{an['own_solve_s']:.1f} s</b> solve + {an['own_assemble_s']:.1f} s assembly<br><span class="small">{an['own_newton']} Newton steps</span></td>
<td><b>{an['max_dT_K']:.1e} K</b><br><span class="small">of a {an['rise_K']:.0f} K rise</span></td></tr>
</table>
<p>Everything the Results step shows (θJA, heat per surface and boundary, body temperatures, energy balance) agrees to about 1e-5. Remaining differences are Elmer's iterative tolerance: a direct solve is exact to round-off.</p>""")

FL = R.get("fields") or {}
for key, bd in (("an1520", an),):
    f = FL.get(key)
    if not f:
        continue
    slide(f"""<div class="kicker">Temperature fields · {bd['label']}</div><h1>3D surface temperature: Elmer, own, difference</h1>
<img src="{img(f'fields_{key}_3d.png')}" style="display:block;margin:-8px auto 0;height:478px;max-width:100%">
<p class="small" style="margin-top:4px">{f['title']}. Same colour scale for both solvers ({f['T_min']:.1f} – {f['T_max']:.1f} °C); difference in mK, largest {1e3 * f['max_dT_K']:.3g} mK at any node.
Top row: the whole board (vertical × {f['zscale']:g}); bottom row: ± {f.get('crop_mm', 1.5 * f['zoom_mm']):g} mm around the hottest node, true scale.</p>""")
    note = "The difference is the same tiny offset everywhere (< 0.04 mK): the solve tolerance, with nothing local at the die, the leads or the vias."
    slide(f"""<div class="kicker">Temperature fields · {bd['label']}</div><h1>Cross-section through the heat source</h1>
<img class="chart" src="{img(f'fields_{key}_section.png')}" style="width:100%;margin-top:-4px">
<p class="small">Vertical plane at board y = {f['section_y_mm']:.2f} mm through the centre of the heat source, ± {f['zoom_mm']:g} mm wide, vertical axis stretched.
Values interpolated from the raw nodal fields of both solvers on the same tetrahedra; largest difference in this plane {1e3 * f['max_dT_section_K']:.3g} mK. {note}</p>""")

order = ["conv", "flux", "natural", "natural_all", "mask_natural", "conv_rad", "mask_conv_rad", "interface", "mask_fixed",
         "two_fixed", "fixed_conv_rad", "fixed", "rad_hot"]
rows = [(LABEL[k], M[k]["max_dT_K"], M[k].get("max_dT_K_v1"), C_O) for k in order if k in M and "max_dT_K" in M[k]]
slide(f"""<div class="kicker">Boundary conditions</div><h1>{len(rows)} boundary-condition cases on TI AN-1520 (package with 32 solids, vias)</h1>
{logbars(rows)}
<p class="small" style="font-size:15px">{len(rows)} cases on {an['nodes'] / 1e3:.0f} k nodes: the die, leads, mould compound and via prisms as separate bodies with their own k; "convection + radiation" is the board's own case (TI's h and emissivities). Own side end to end (its own natural loop and mask split, mesh from model.msh); a direct solve is exact to round-off, so what is left is Elmer's solver tolerance.</p>""")

trows = [(LABEL[k], M[k].get("elmer_total_s"), M[k]["own_s"]) for k in order if k in M and "own_s" in M[k]]
slide(f"""<div class="kicker">Speed</div><h1>Time per case, TI AN-1520 ({an['nodes'] / 1e3:.0f} k nodes)</h1>
{timebars(trows)}
<p class="small" style="font-size:14px">Both: the whole <code>solve</code>, natural convection with its 2–3 solves to converge h. Own: the binary mesh, assembly (≈ 2 s) and solve; radiation adds one refactor per Newton step (0.4 s; the analysis is reused).</p>""")

DR = R.get("direct")
if DR:
    def stackbars(rows, w=1100, h=180):
        """rows = [(label, [(segment, seconds, colour)])], linear seconds."""
        L, Rr, T, rh = 250, 90, 4, 56
        vmax = max(sum(v for _, v, _ in segs) for _, segs in rows) * 1.02
        X = lambda v: v / vmax * (w - L - Rr)
        g = [f'<svg viewBox="0 0 {w} {h}" width="100%" font-family="Inter,system-ui" font-size="15">']
        for i, (lab, segs) in enumerate(rows):
            y = T + i * rh
            g.append(f'<text x="{L - 12}" y="{y + 26}" text-anchor="end" fill="#344054" font-weight="600">{lab}</text>')
            x = L
            for nm, v, col in segs:
                g.append(f'<rect x="{x:.1f}" y="{y + 8}" width="{max(X(v), 1.5):.1f}" height="26" fill="{col}"><title>{nm} {v:.2f} s</title></rect>')
                if X(v) > 70:
                    g.append(f'<text x="{x + X(v) / 2:.1f}" y="{y + 26}" text-anchor="middle" fill="#fff" font-size="13">{nm}</text>')
                x += X(v)
            tot = sum(v for _, v, _ in segs)
            g.append(f'<text x="{x + 8:.1f}" y="{y + 27}" fill="#344054" font-weight="700">{tot:.1f} s</text>')
        g.append("</svg>")
        return "".join(g)
    u, m, o = DR["umfpack"], DR["mumps"], DR["own"]
    chart = stackbars([
        ("Elmer + UMFPACK", [("mesh", u["load_s"], "#cbd5e1"), ("assemble, factor, solve, write", u["total_s"] - u["load_s"], C_E)]),
        ("Elmer + MUMPS", [("mesh", m["load_s"], "#cbd5e1"), ("assemble, factor, solve, write", m["total_s"] - m["load_s"], "#64748b")]),
        ("own + SPARTA", [("read", o["read_s"], "#93c5fd"), ("assemble", o["assemble_s"], "#60a5fa"), ("analyse", o["analyze_s"], "#2563eb"),
                          ("factor + solve", o["factor_solve_s"], "#1d4ed8"), ("write", o["write_s"], "#bfdbfe")]),
    ])
    lin = o["analyze_s"] + o["factor_solve_s"]
    slide(f"""<div class="kicker">Speed, fairly</div><h1>Direct against direct: Elmer's UMFPACK and MUMPS vs SPARTA</h1>
{chart}
<div class="cols"><div>
<table class="t small"><tr><th>{DR['case']}, {DR['nodes'] / 1e3:.0f} k nodes</th><th>total</th><th>agreement</th></tr>
<tr><td>Elmer + UMFPACK (the pipeline's "direct" step)</td><td>{u['total_s']:.0f} s</td><td>–</td></tr>
<tr><td>Elmer + MUMPS 5.4</td><td>{m['total_s']:.0f} s</td><td>{m['vs_umfpack_K']:.0e} K vs UMFPACK</td></tr>
<tr><td><b>own + SPARTA</b> (linear solve {lin:.1f} s)</td><td><b>{o['total_s']:.1f}&nbsp;s</b></td><td>{o['vs_mumps_K']:.0e} K vs MUMPS</td></tr></table>
<p class="small" style="font-size:14px;color:#667085">Totals include reading the mesh and writing the result file (VTU) for all three; the per-case times on the other slides leave out own's ≈ 1 s write.</p>
</div><div>
<p class="small"><b>All three are exact solves</b> (agree to 1e-5 K): the earlier 4–40× was mostly against Elmer's <i>iterative</i> solvers.</p>
<p class="small">Against Elmer's best direct solver here: <b>≈ {m['total_s'] / o['total_s']:.0f}× end to end</b>, roughly 15–20× on the linear solve (estimated: Elmer's log does not split it out).</p>
<p class="small"><b>Caveat:</b> this Elmer build uses the reference BLAS; built with OpenBLAS / MKL (or MKL Pardiso) the gap would narrow. Not measured.</p>
<p class="small"><b>Done for Elmer itself:</b> the pipeline's direct step is now MUMPS when the Elmer build has it (UMFPACK as fallback): 2.8× faster and half the memory (864 MB vs 1.5 GB) on this case.</p>
</div></div>""")

MS = R.get("memory_scaling")
if MS:
    rows_ = MS["rows"]

    def memchart(w=640, h=380):
        L, Rr, T, B = 64, 20, 16, 52
        pw, ph = w - L - Rr, h - T - B
        xmax, ymax = 800, 7
        X = lambda n: L + n / 1e3 / xmax * pw
        Y = lambda mb: T + ph - mb / 1024 / ymax * ph
        g = [f'<svg viewBox="0 0 {w} {h}" width="100%" font-family="Inter,system-ui" font-size="14">']
        for yt in range(0, ymax + 1):
            g.append(f'<line x1="{L}" x2="{L + pw}" y1="{Y(yt * 1024):.1f}" y2="{Y(yt * 1024):.1f}" stroke="#e8ebf0"/>'
                     f'<text x="{L - 8}" y="{Y(yt * 1024) + 5:.1f}" text-anchor="end" fill="#667085">{yt}</text>')
        for xt in range(0, xmax + 1, 200):
            g.append(f'<text x="{X(xt * 1e3):.1f}" y="{T + ph + 20}" text-anchor="middle" fill="#667085">{xt} k</text>')
        g.append(f'<text x="{L + pw / 2}" y="{h - 6}" text-anchor="middle" fill="#344054">mesh nodes</text>'
                 f'<text transform="translate(16 {T + ph / 2}) rotate(-90)" text-anchor="middle" fill="#344054">peak memory (GB)</text>')
        series = [("Elmer + UMFPACK", "#98a2b3", [(r["nodes"], r["umfpack"]["peak_MB"]) for r in rows_ if "peak_MB" in (r.get("umfpack") or {})]),
                  ("Elmer + MUMPS", "#475569", [(r["nodes"], r["mumps"]["peak_MB"]) for r in rows_]),
                  ("SPARTA, whole process", "#2563eb", [(r["nodes"], r["sparta"]["process_MB"]) for r in rows_]),
                  ("SPARTA, solver only", "#93c5fd", [(r["nodes"], r["sparta"]["solver_MB"]) for r in rows_])]
        for i, (nm, col, pts) in enumerate(series):
            d = " ".join(f"{'M' if j == 0 else 'L'}{X(n):.1f},{Y(mb):.1f}" for j, (n, mb) in enumerate(pts))
            g.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="3"/>')
            g += [f'<circle cx="{X(n):.1f}" cy="{Y(mb):.1f}" r="4.5" fill="{col}"/>' for n, mb in pts]
            g.append(f'<rect x="{L + 14}" y="{T + 8 + i * 22}" width="14" height="4" fill="{col}"/>'
                     f'<text x="{L + 34}" y="{T + 14 + i * 22}" fill="#344054">{nm}</text>')
        fail = [r for r in rows_ if (r.get("umfpack") or {}).get("failed")]
        for r in fail:
            g.append(f'<text x="{X(r["nodes"]):.1f}" y="{Y(2900):.1f}" text-anchor="middle" fill="{C_R}" font-weight="700" font-size="20">✕</text>'
                     f'<text x="{X(r["nodes"]):.1f}" y="{Y(2900) + 18:.1f}" text-anchor="middle" fill="{C_R}" font-size="12">UMFPACK fails</text>')
        g.append("</svg>")
        return "".join(g)

    trs = "".join(
        f"<tr><td>{r['nodes'] / 1e3:.0f} k</td>"
        f"<td>{(str(round(r['umfpack']['s'])) + ' s') if 'peak_MB' in (r.get('umfpack') or {}) else ('fails' if (r.get('umfpack') or {}).get('failed') else '–')}</td>"
        f"<td>{r['mumps']['s']:.0f} s</td><td><b>{r['sparta']['linear_s']:.1f} s</b></td>"
        f"<td>{r['mumps']['peak_MB'] / 1024:.2f}</td><td><b>{r['sparta']['process_MB'] / 1024:.2f}</b></td></tr>" for r in rows_)
    big = rows_[-1]
    slide(f"""<div class="kicker">Memory</div><h1>Memory on real meshes: UMFPACK, MUMPS, SPARTA</h1>
<div class="cols"><div>{memchart()}</div><div>
<table class="t small"><tr><th>nodes</th><th>UMFPACK</th><th>MUMPS</th><th>SPARTA solve</th><th>MUMPS GB</th><th>SPARTA GB</th></tr>{trs}</table>
<p class="small" style="font-size:15px">AN-1520 cold plate, the mesh refined 4 ways; same Tmax from all solvers. Elmer: whole run and ElmerSolver's peak. SPARTA: linear solve, and the whole Python process (mesh, matrix, factors); the factors alone {big['sparta']['solver_MB'] / 1024:.1f} GB at {big['nodes'] / 1e3:.0f} k.</p>
<p class="small" style="font-size:15px">MUMPS and SPARTA grow <b>almost linearly</b> on boards (thin, nearly 2D): MUMPS ≈ 8.5 kB/node, SPARTA ≈ {big['sparta']['process_MB'] * 1024 / big['nodes']:.1f} kB/node. UMFPACK fails at 410 k (its 32-bit interface). The pipeline now lets MUMPS take meshes that fit in 60 % of free memory (≈ 1 M nodes on 16 GB).</p>
</div></div>""")

slide(f"""<div class="kicker">Scaling</div><h1>Large meshes: memory is the limit, not time</h1>
<div class="cols"><div>
<table class="t small"><tr><th>Synthetic board 80 × 80 × 1.6 mm</th><th>{sc[0]['nodes'] / 1e3:.0f} k nodes</th><th>{sc[1]['nodes'] / 1e6:.2f} M nodes</th></tr>
<tr><td>tets</td><td>{sc[0]['tets'] / 1e6:.1f} M</td><td>{sc[1]['tets'] / 1e6:.1f} M</td></tr>
<tr><td>assembly</td><td>{sc[0]['assemble_s']:.0f} s</td><td>{sc[1]['assemble_s']:.0f} s</td></tr>
<tr><td>analysis (ordering)</td><td>{sc[0]['analyze_s']:.0f} s</td><td>{sc[1]['analyze_s']:.0f} s</td></tr>
<tr><td>factor + solve</td><td>{sc[0]['factor_solve_s']:.0f} s</td><td>{sc[1]['factor_solve_s']:.0f} s</td></tr>
<tr><td>solver memory</td><td>–</td><td>≈ {sc[1]['solver_GB']} GB</td></tr></table>
<p class="small">Assembly in chunks of 250 k tets: peak {sc[1]['assembly_peak_GB']:.1f} GB at 1 M nodes (first version: {sc[1]['assembly_peak_GB_before']} GB).</p>
</div><div>
<ul><li>Elmer on the full inverter (956 k nodes): ≥ 3 GB and stopped early. Own: 1.06 M nodes in ≈ 34 s.</li>
<li>On boards the memory grew almost linearly (previous slide): ≈ 4 kB per node for the whole own solve, so a 16 GB machine takes about 3 M nodes.</li>
<li>Beyond that an iterative fallback is needed (AMG-preconditioned CG); boards rarely need it.</li></ul>
</div></div>""")

AF = R.get("all_features")
VC = R.get("via_cells_own") or {}
if AF:
    worst_vc = max(abs(v["dk_pct"]) for v in VC.values()) if VC else None
    slide(f"""<div class="kicker">Gaps closed</div><h1>Every feature, end to end, with Elmer out of reach</h1>
<div class="cols"><div>
<p><b>{AF['case']}</b>, {AF['nodes'] / 1e3:.0f} k nodes. Our side ran with Elmer unreachable (no ElmerSolver on the path, no command prefix).</p>
<table class="t small"><tr><th></th><th>Elmer</th><th>own + SPARTA</th></tr>
<tr><td>via k from the 2D cells (W/mK)</td><td colspan="2">{AF['via_k']['via_1']} and {AF['via_k']['via_2']}: identical</td></tr>
<tr><td>natural h, 8 surface groups</td><td colspan="2">identical (≤ {AF['natural_h_worst_rel']:.0e} relative), {AF['solves']} solves each</td></tr>
<tr><td>T<sub>max</sub></td><td>{AF['Tmax_elmer']:.4f} °C</td><td>{AF['Tmax_own']:.4f} °C</td></tr>
<tr><td>largest node difference</td><td colspan="2">{AF['max_dT_K']:.1e} K</td></tr>
<tr><td>whole solve</td><td>{AF['elmer_s']:.0f} s</td><td><b>{AF['own_s']:.1f} s</b></td></tr></table>
</div><div>
<p><b>The four gaps</b></p>
<ul class="small" style="font-size:17px">
<li><b>Natural convection:</b> the same h loop drives either solver (<code>elmer._run_case</code>); same h to 1e-7, 6 cases.</li>
<li><b>Solder mask:</b> the masked / exposed split also on the binary mesh; 6 cases within 0.01 – 1.2 mK.</li>
<li><b>2D axisymmetric via cells</b> in fem.py: 9 via types, k and R within {worst_vc:.0e} % of Elmer's, {AF['viacell_s_own']} s per type instead of {AF['viacell_s_elmer']} s.</li>
<li><b>Mesh straight from model.msh:</b> one binary file (mesh.npz) instead of Elmer's text files; the mask split works on it.</li></ul>
<p class="small" style="font-size:15px">The matrix caught one more bug on the way: during the natural loop the results code could not see the mask split on the binary mesh (2.1 K); fixed.</p>
</div></div>""")

slide(f"""<div class="kicker">Risks</div><h1>What to weigh before making it the solver</h1>
<div class="cols"><div>
<p class="warn"><b>Licence: SPARTA is AGPL-3.0.</b> As an optional pip dependency the tool stays usable without it (SciPy fallback). Bundling it, or serving the tool over a network, carries AGPL obligations.</p>
<ul><li>SPARTA is young (0.3.x, two authors): keep Elmer as the reference and fallback for a while.</li>
<li>Internally complex storage: roughly double the memory of a real factorization.</li></ul>
</div><div>
<p><b>Still open</b></p>
<ul><li>quadratic elements (the pipeline uses linear only)</li>
<li>the case still goes through sif text (write_sif → parse_sif); structured data would be cleaner</li>
<li>the natural loop re-assembles and re-reads the VTU each solve (≈ 10 s of a 37 s case)</li>
<li>GPU path (Metal / Vulkan) built, with checks and a CPU fallback, but not yet run on a GPU: <code>fem_bench</code> measures it</li></ul>
</div></div>""")

slide(f"""<div class="kicker">Status</div><h1>Where we are, and next</h1>
<p class="verdict"><b>Feature-complete for the pipeline and accurate:</b> within a few millikelvins of Elmer on two boards and 24 boundary-condition cases (13 + 11), via cells to 1e-7, 4–40× faster per case, exact energy balance. It runs without Elmer or ElmerGrid.</p>
<div class="cols"><div>
<p><b>Done</b></p>
<ul><li>fem.py: 3D and 2D axisymmetric assembly, every boundary type, Newton radiation</li>
<li>natural convection, solder mask, via cells, mesh from model.msh</li>
<li>mesh_io.py replaces ElmerGrid; Elmer's direct step is MUMPS</li>
<li>fem_check.py: the boundary-condition matrix against Elmer</li>
<li>Run step › Solver: Elmer | Own + SPARTA (per project)</li></ul>
</div><div>
<p><b>Next</b></p>
<ul><li>decide the licence (AGPL-3.0, optional dependency)</li>
<li>wider use of the Run step's new Solver setting (Elmer | Own + SPARTA)</li>
<li>regression tests from fem_check.py; the via-validation re-run with the own solver</li>
<li>keep the mesh and the factorization between natural-loop solves</li></ul>
</div></div>""")

html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(S)}</body></html>"
TMP = Path(tempfile.mkdtemp())
(TMP / "deck.html").write_text(html)
shots = "--shots" in sys.argv
js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch(); const p = await b.newPage({{ viewport: {{ width: 1280, height: 720 }} }});
  await p.goto('file://{TMP / "deck.html"}'); await p.waitForTimeout(400);
  await p.pdf({{ path: '{OUT}', width: '1280px', height: '720px', printBackground: true }});
  if ({'true' if shots else 'false'}) {{
    const n = await p.$$eval('section.slide', (x) => x.length);
    for (let i = 0; i < n; i++) {{
      await p.evaluate((k) => {{ document.querySelectorAll('section.slide').forEach((s, j) => s.style.display = j === k ? 'block' : 'none'); }}, i);
      await p.screenshot({{ path: '{TMP}/s' + String(i + 1).padStart(2, '0') + '.png' }});
    }}
  }}
  await b.close();
}})();"""
(TMP / "print.js").write_text(js)
subprocess.run(["node", str(TMP / "print.js")], check=True, cwd=TMP)
print("deck:", OUT, len(S), "slides", ("shots: " + str(TMP)) if shots else "")
