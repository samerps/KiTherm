# Own FEM solver: progress log

Running log of the exploration of our own heat solver (with SPARTA as the
linear solver) and of removing ElmerGrid. Newest entries last. The design
notes and current status are in `kitherm/docs/OWN_SOLVER.md`; the
slide deck is `docs/own_solver/own_solver_slides.pdf` (`make_deck.py`).

Environment for every run below: Claude Code cloud container, 4 cores,
15 GB, no GPU; Gmsh 4.15.2 (pip); Elmer 9.0 (Docker image
`caopensource/ca-elmerfem`, run with chroot, third-party build);
SPARTA 0.3.9 (PyPI wheel, CPU backend, `force_cpu=True`).

## 2026-11-19

### 1. What SPARTA is
- A sparse direct solver (LDLᵀ / LU, nested dissection "SCALPEL", own
  dense kernels). GPU via Metal / Vulkan in single precision + refinement, or
  CPU in double precision. It solves `Ax = b` only: no meshing, assembly or
  boundary conditions.
- Licence AGPL-3.0. PyPI wheels for Linux / Windows / macOS: no compiler
  needed.
- Real input is promoted to complex storage internally.

### 2. Prototype `kitherm/fem.py`
- P1 tetrahedra, k scalar or 3×3, volumetric sources; fixed T eliminated
  (symmetric), convection with consistent face mass, radiation by Newton on
  lumped face areas, heat flux.
- Reads the case folder Elmer would run (case.sif + Elmer mesh), writes
  Elmer's VTU layout so `results.Case` reads it unchanged.
- Exact solutions (structured slab): convection + source + anisotropic k,
  error 0.7 % → 0.24 % of the rise from h to h/2 (converges); radiation top
  face 303.92163 K vs 303.92163 K exact, 3 Newton steps.

### 3. Same mesh as Elmer
| Board | Nodes / tets | Elmer | Own | max \|ΔT\| |
|---|---|---|---|---|
| TI AN-1520 ideal (conv + radiation) | 115 k / 582 k | 90 s, 389 MB | 2.9 s solve | 1.2 mK of 42 K |

All `Case.analyse` outputs agree to ~1e-5.

### 4. Scaling (synthetic 80 × 80 × 1.6 mm board)
- 537 k nodes: analyse 4 s, factor + solve 7 s.
- 1.06 M nodes: analyse 8 s, factor + solve 14 s, solver ≈ 3.8 GB.
- First version's assembly held all element matrices at once (7.2 GB peak at
  1 M nodes); now chunked (250 k tets), assembly peak < 0.9 GB.

### 5. ElmerGrid removed (step 1)
- `kitherm/mesh_io.py`: Gmsh 2.2 ASCII → Elmer mesh files, 3D (tets +
  triangles) and 2D (triangles + lines, the via cells).
- Checked file by file against ElmerGrid `-autoclean -names`: header, names, elements identical; node coordinates to 5e-11 mm
  (ElmerGrid rounds); boundary ids and parent elements identical. Only
  difference: ElmerGrid rotates each boundary triangle's node list
  (same orientation). Nothing depends on it (results.py takes normals
  from the opposite tet node).
- `elmer.convert_mesh` uses it everywhere (`elmer.solve`, `via_cell.py`,
  `case_studies/via_validation/cells.py` and `axisym.py`). ElmerGrid stays
  available: setting `"mesh_converter": "elmergrid"` or
  `KT_MESH_CONVERTER=elmergrid`.
- Elmer on our mesh vs Elmer on ElmerGrid's: AN-1520 max |ΔT| 2e-5 K.
- Via cells (`case_studies/via_validation/tool_check.py`, 9 via types):
  `tool_check.json` byte-identical to the committed ElmerGrid version.
- Conversion time: 3–4 s for 580–730 k tets.

### 6. Boundary-condition matrix (`kitherm/fem_check.py`)
Each variant: a copy of the project with other boundaries (same board and
output folder, so the same mesh), solved with Elmer (on our converted mesh),
then the same case with fem.py; both through `Case.analyse`.

First pass (9 variants) found three problems:
- **two_fixed: 35 K.** Nodes on both fixed boundaries (the edge between the
  plate at 25 °C and the edges at 60 °C): Elmer keeps the first boundary's
  T, fem.py kept the last. Fix: first boundary wins.
- **interface: heat out 0 W** (temperatures fine, 0.6 mK). A fixed T behind
  a TIM becomes h = 1/R; `analyse` takes its heat from the VTU's nodal
  "temperature loads", which fem.py wrote only at fixed nodes. Fix: loads =
  bulk residual K_bulk T − f_bulk at every node, which is what Elmer's
  Calculate Loads writes.
- **Radiation: 44 mK (conv_rad), 0.9 K (rad_hot, 820 °C).** fem.py lumped
  εσT⁴ to the nodes; Elmer integrates it at Gauss points on each face. Fix:
  7-point degree-5 rule per face, residual and Jacobian (pattern inside
  K's, so SPARTA reuses its analysis).

The mK left on fixed-T cases is Elmer's CG tolerance (its energy error
0.02–0.1 %, ours ≤ 1e-5 %).

TI AN-1520 (7 cases, with the fixes): convection 5.1e-6 K, flux 6.7e-6 K,
natural 3.9e-5 K, conv + rad (the board's own case) 3.7e-5 K (was 1.2 mK
with lumped radiation), TIM 1.3e-3 K, two fixed 5.0e-6 K, cold plate
5.0e-6 K. Elmer used UMFPACK for the fixed-T cases there, hence 5e-6 K.

Times per case: AN-1520 Elmer 23–209 s vs own 4–6 s.

Not yet tested: solder-mask cases (mask.split_case_mesh), the natural-
convection loop inside fem.py (fem solves Elmer's final h), via blocks
(anisotropic k) on a board.

### 7. Deck and docs
- `docs/own_solver/make_deck.py` → `own_solver_slides.pdf` (12 slides, data
  `results.json`); entry `own-solver` in `docs/decks.json` (steps 4, 5, 6).
- `kitherm/docs/OWN_SOLVER.md` rewritten; ElmerGrid removed from the
  install instructions (README, INSTALL.md, kitherm/README.md,
  SKILL.md, the Tool locations hint).

### 8. Temperature fields side by side (`docs/own_solver/make_figures.py`)
For each board's own case: the own case is re-solved from Elmer's case
folder with the current fem.py, then rendered (matplotlib, same mesh):
- 3D boundary surface, whole board and ± a few mm around the hottest node:
  Elmer | own | own − Elmer (same colour scale for both solvers, the
  difference in mK).
- Vertical section through the centre of the heat-source body: Elmer | own
  | difference. The cut is computed from the raw nodal fields
  (results.slice_view rounds T to 1e-3 K, which made the first difference
  panel pure rounding noise). The first version cut through the hottest
  node, which can sit at a part's edge, so the plane missed the part; hence
  the heat-source centre.

| Board | Range | max \|ΔT\| any node | max \|ΔT\| in the section | Pattern |
|---|---|---|---|---|
| TI AN-1520 (conv + rad) | 39.3 – 67.0 °C | 0.037 mK | 0.023 mK | uniform offset: solve tolerance |

Four slides added to the deck (16 slides now).

### 9. Elmer's own direct solvers (fair comparison)
The Elmer 9.0 image links UMFPACK (built in) and MUMPS 5.4 (with MPI), plus
the reference BLAS / LAPACK (`libblas.so.3`), not an optimised BLAS. The
pipeline's chain uses UMFPACK as its "direct" step (≤ 300 k nodes, or first
on adapted / thin-copper meshes).

TI AN-1520, cold plate (115 k nodes, 582 k tets), same case:

| Solver | Elmer total (REAL) | Agreement |
|---|---|---|
| Elmer + UMFPACK | 61.0 s (mesh load 0.75 s) | – |
| Elmer + MUMPS (`Linear System Direct Method = Mumps`) | 27.7 s (mesh load 0.8 s) | 1e-5 K vs UMFPACK |
| own + SPARTA | 4.9 s: read 1.05, assemble 1.4, analyse 1.06, factor/solve + BCs 0.44, write 0.95 | 5e-6 K vs MUMPS |

So the speed-up is not "direct vs iterative" alone: against Elmer's best
direct solver here it is about 6× in total (both totals include writing the result file) and roughly 15–20× on the linear solve (estimated; Elmer's log does not split it out).
Part of the gap is this Elmer build's reference BLAS; an Elmer built with
OpenBLAS / MKL (or with MKL Pardiso) would narrow it. Not measured.

### 10. Elmer's direct step switched to MUMPS
- `elmer.has_mumps()`: `ElmerSolver -v` → "MUMPS library linked in.",
  cached per Elmer location (settings.json `elmer_features`).
- `solver_chain(..., direct="mumps")`: the direct step becomes MUMPS with
  UMFPACK right after it; any MUMPS failure falls through to UMFPACK.
  Setting `direct_solver`: auto (default) | mumps | umfpack.
- Via cells and the study scripts keep UMFPACK (`SOLVERS["direct"]`).
- Memory, AN-1520 cold plate (115 k nodes): MUMPS 864 MB vs UMFPACK
  1546 MB; time 24 s vs 67 s. `DIRECT_MAX_NODES` stays 300 k until measured
  on a larger mesh (MUMPS at 300 k: ≈ 3 GB by n^4/3 scaling, not measured).
- Checked through `elmer.solve` with the direct step forced first: MUMPS
  used and recorded (precond "mumps"), 1e-5 K from UMFPACK; with a broken
  MUMPS method name Elmer fails, the log says "MUMPS failed; trying
  UMFPACK" and UMFPACK's result is identical to the earlier one.

### 11. MUMPS memory on larger meshes; limit raised; SPARTA memory
The AN-1520 board with the cold plate, meshed four ways (copper 1.0 / 0.6 /
0.4 / 0.28 mm, max 3 / 1.8 / 1.2 / 0.84 mm). Elmer with one direct solver
only (peak RSS of ElmerSolver, REAL time from its log); SPARTA in a fresh
process with resident memory sampled every 20 ms (`solver` = the rise during
analyse + factor + solve, `process` = the whole Python process). Same Tmax
from every solver at every size (46.6926 / 46.7096 / 46.7361 / 46.7559 °C).

| Nodes | Tets | UMFPACK | MUMPS | SPARTA linear solve | SPARTA solver / process |
|---|---|---|---|---|---|
| 115 k | 0.58 M | 61 s, 1.55 GB | 28 s, 0.84 GB | 1.5 s | 0.31 / 0.48 GB |
| 210 k | 1.09 M | 161 s, 2.73 GB | 48 s, 1.60 GB | 2.6 s | 0.62 / 0.86 GB |
| 410 k | 2.13 M | fails ("umf4num: -1") | 125 s, 3.29 GB | 5.5 s | 1.19 / 1.59 GB |
| 771 k | 3.99 M | – | 291 s, 6.37 GB | 11.6 s | 2.32 / 2.97 GB |

- MUMPS 7.5 → 8.5 kB per node, SPARTA (whole process) ≈ 4 kB per node:
  both close to linear on a board (thin, nearly 2D), not the n^4/3 of a
  cube.
- UMFPACK's failure at 410 k came while it was the only job on a 16 GB
  machine (free memory not logged at that moment): most likely the limit of
  the 32-bit interface Elmer calls (`umf4num`), not RAM. Its 300 k limit is kept (it
  worked at 210 k; 300 k itself not tested).
- New limit (`elmer.direct_max_nodes`): MUMPS takes meshes with 10 kB/node
  ≤ 60 % of the available memory, at most 1 M nodes (966 k with 15 GB
  available here, 515 k with 8 GB). UMFPACK follows MUMPS as a fallback only
  up to 300 k.
- Checked with a normal `solve` on the 410 k mesh (thin copper → direct
  first): "direct (MUMPS)" ran first, 3.3 GB, done. Before, a mesh this size
  had no direct step at all.
- SPARTA's own estimate (`F.info["factor_bytes"]`) 353 MB / 699 MB /
  1.54 GB / 3.11 GB, close to the measured rise.
- New deck slide "Memory on real meshes" (18 slides); the scaling slide's
  n^4/3 sentence replaced by the measured ≈ 4 kB/node.

## Closing the four gaps

### 12. Gap 1: natural convection in the own solver
- `elmer.solve(..., engine="own")` (or `KT_SOLVER=own`, setting
  `solver_engine`): the same pipeline (mesh conversion, via types, mask
  split, write_sif) with fem.py instead of ElmerSolver. Not in the UI.
- `elmer._run_case(case_dir, engine)`: one runner for both engines, so
  `_natural_iterations` (solve → h per surface group from its mean T →
  re-solve until every h moves < 1 %, at most 6 solves) drives either. Same
  start values, update and stop rule, so both converge to the same h.
- `fem_check.py` now runs the own side end to end by default
  (`solve(engine="own")`, its own loop); `--sif` keeps the old mode (fem.py
  on Elmer's final case.sif). It compares the final h of each surface group.

| Case | Board | Solves | final h | max \|ΔT\| | Elmer / own |
|---|---|---|---|---|---|
| natural (top, bottom) | AN-1520 | 2 | identical | 3.8e-5 K | – / 16 s |
| natural_all (faces, edges, part top + sides) | AN-1520 | 3 | identical | 3.8e-5 K | 271 s / 25 s |

The own loop re-reads the text mesh, re-assembles and writes + re-reads the
ASCII VTU every solve; keeping the mesh and the
factorization pattern in memory between solves would cut that.

### 13. Gap 2: solder-mask cases
Three variants with `geometry.solder_mask = "board"` (the board's openings
split top/bottom faces into masked and exposed "_open" parts per case;
masked: mask t/k in series with h; exposed copper: the finish's emissivity;
cold plate: exposed copper at T, masked areas through the mask).

| Case | AN-1520 |
|---|---|
| mask: conv + rad | 3.7e-5 K |
| mask: cold plate + conv | 1.0e-5 K |
| mask: natural h | 3.7e-5 K, same h |

### 14. Gap 3: 2D axisymmetric via cells in fem.py
- `fem.assemble_2d`: linear triangles in (r, z), every integral weighted by
  r, exactly for P1 (stiffness A·r̄, sources and edge loads with the
  r-weighted shape-function integrals); fixed T, convection, flux (no
  radiation in 2D). `read_mesh_2d`, `mesh_dim`; the VTU writer takes any
  linear cell type.
- Exact solutions: annulus (log profile) and heated cylinder (parabolic):
  converging, ≈ second order on well-shaped triangles (1.9 → 0.18 →
  0.015 K of 125 K); energy balance exact.
- `via_cell._solve` goes through `elmer._run_case` with the engine.
  The 9 via types of `tool_check.py` with `KT_SOLVER=own`: k_cal and R_ref
  equal to Elmer's to < 5e-7 relative; 0.4–1.8 s per type (secant
  iterations included).

### 15. Gap 4: mesh straight from model.msh
- `mesh_io.cached(out)`: model.msh → `<out>/mesh.npz` (arrays + names,
  one binary file, rebuilt when model.msh is newer). The own engine links it
  into the case with a `mesh.names` (write_sif reads the ids from it): no
  Elmer text files.
- `mask.split_case_mesh` → `_split_npz` for such cases (same rule on
  arrays, a new mesh.npz for the case; the shared one is untouched).
- `fem.solve_case` reads mesh.npz when present; `solve` saves boundary.npz
  from it; `cleanup.py` knows mesh.npz.
- Bug found by the matrix: during the natural loop `results.surface_ids`
  had neither boundary.npz (written at the end) nor mesh.boundary, fell back
  to model.msh without the mask split, and the exposed parts kept their
  starting h (h 28 % off, 2.1 K). Fix: read the case's
  mesh.npz. All 24 cases re-run on the binary path, within the same mK as
  before.
- `solve(engine="own")` passes the engine to the via cells too.

### 16. Everything together, Elmer out of reach
AN-1520, `via_model: "2d"` (both via types as 2D cells), solder mask from
the board, natural convection + radiation on every face (8 surface groups
incl. the exposed top_bare_open), the same mesh for both (copied: Gmsh gave
114 842 vs 114 854 nodes in two builds of the same project).
- Own engine with `ELMER_CMD` unset and no ElmerSolver anywhere
  (`find_elmer()` → None): 26.6 s in all (2 via cells 2 s each, binary mesh,
  mask split, 3 natural solves).
- Elmer: 252 s (via cells 6 s each, 3 solves).
- Via k 167.317 / 80.616 W/mK both; final h equal to 2.5e-7; Tmax 63.68803
  vs 63.68801 °C; largest node difference 4.5e-5 K.

### 17. Solver setting in the UI
- Run step (renamed "Run the solver"): **Solver** = Elmer | Own + SPARTA
  (experimental), saved as the project's `solver.engine`. The status line
  says whether SciPy / SPARTA are there (or that Elmer is missing); the
  sidebar lists SPARTA as optional.
- `elmer.solver_engine(arg, proj)`: argument > `KT_SOLVER` > project >
  setting > "elmer". Every solve path (solve, adaptive, coupling / network /
  sweep studies, the `vias` command) gets it from the project.
- `elmer.own_status()` (SciPy, SPARTA version and kernels) in `/api/env`;
  `solve` stops with a clear message if SciPy is missing.
- Results: a "Solver" card, and the energy-balance text names the solver
  whose reaction heat it uses (`analyse()["engine"]` from case.json).
- Checked in the browser (Playwright) with no Elmer anywhere: choose Own,
  Run → 142 k nodes solved, 0.500 W in / 0.500 W out, Results shows
  "Solver: own + SPARTA". Elmer path re-checked from the command line
  (same chain, 575 MB, energy +0.02 %).

### 18. SPARTA on the GPU (Metal), install notes
- `fem.Linear` backends: cpu (double precision, as validated), gpu
  (single-precision LDLᵀ on Metal / Vulkan, refined in double to a relative
  residual of 1e-10), auto (gpu when `sparta.gpu_available()`). Every GPU
  solve is checked: `F.quality.usable`, the refinement status (CONVERGED),
  finite values and our own double-precision residual ≤ 1e-8. On a failure:
  the GPU again with `equilibrate=True`, then the CPU; logged and recorded
  (`fem_stats.json`, case.json `own_backend`, `own_fallbacks`, `own_gpu`).
  Optional `hybrid` (CPU and GPU factor together, Apple). The 2D via cells
  always use the CPU.
- Choice: Run step "SPARTA on" (shown with Own + SPARTA), project
  `solver.sparta_backend`; `KT_SPARTA_BACKEND` overrides; the Results card
  shows the backend that ran.
- Checked here without a GPU: auto / gpu → CPU with the reason logged; with
  a stand-in GPU whose refinement stagnates (1e-5 error) the chain went GPU
  → GPU + equilibration → CPU and the answer was exact; a converging
  stand-in was accepted on the GPU. In the browser: GPU requested, CPU used,
  "own + SPARTA (cpu)" on the Results card.
- `kitherm/fem_bench.py` (to run on the Mac): the project's case
  (radiation allowed) and generated boards (`--synthetic 0.5,1,2`, million
  nodes), each configuration (cpu, gpu, gpu + hybrid 0.3) in a fresh
  process, two solves (first with Metal start-up, second the refactor),
  peak memory, residual, max |ΔT| against the CPU, SPARTA's own report →
  `fem_bench_<host>.json`. Ran here end to end (GPU rows on the CPU).
- SPARTA's downloads are Python wheels (release page = PyPI, cp39-abi3, one
  per platform). The Linux wheel from the release page installed and ran
  here. INSTALL.md: Homebrew steps (`brew install scipy`; the wheel with
  `--user --break-system-packages --no-deps`), the GPU and the benchmark.

### 19. SPARTA from the downloaded wheel, no install
- `kitherm/sparta_loader.py`: a wheel is a zip (the `sparta` package
  + one abi3 extension, which Python cannot load from inside a zip), so the
  wheel given in Tool locations (setting `sparta_path`), `KT_SPARTA_PATH` or
  `~/.config/kicad_thermal/wheels/` is unpacked once into
  `~/.cache/kicad_thermal/wheels/<wheel>-<key>/` and put first on sys.path.
  A folder of wheels: the one for this platform, newest version. Wrong
  platform: refused with a message. Unsafe zip paths refused. The path goes
  to child processes (solve jobs, benchmark) through KT_SPARTA_PATH.
- Every `import sparta` (fem, elmer.own_status, fem_bench) goes through it;
  Tool locations shows where SPARTA came from.
- Checked on a Python with numpy + SciPy and no SPARTA: the wheel via
  KT_SPARTA_PATH, a folder with Linux / Windows / Mac and an older wheel
  (picked 0.3.9 Linux), a Windows wheel (refused), and in the browser: path
  saved in Tool locations → restart → "SPARTA 0.3.9 from …whl" → solve
  0.500 W in / out; the benchmark's child processes found it too.
- INSTALL.md: this is now the recommended way (Homebrew: `brew install
  scipy` + the wheel path), pip as the alternative.
