# Own FEM solver with SPARTA (exploration), and no more ElmerGrid

Status (2026-11-19):
- **ElmerGrid is no longer used.** `mesh_io.py` converts the mesh for every
  Elmer run (solve, via cells, the via-validation scripts). ElmerGrid is
  still available for one release: setting `"mesh_converter": "elmergrid"`
  or `KT_MESH_CONVERTER=elmergrid`.
- **Own solver:** `kitherm/fem.py`, checked against Elmer. Chosen per
  project in the Solve step (Solver: Elmer | SPARTA, project
  `solver.engine`: `"own"`); Elmer stays the default. The UI calls it
  *SPARTA* (2026-11-24; before, *Own + SPARTA*). SPARTA only solves the
  linear system; the mesh reading, the assembly and the result file are our
  code (the table below).

Progress log: `docs/own_solver/LOG.md`. Slide deck:
`docs/own_solver/own_solver_slides.pdf` (`docs/own_solver/make_deck.py`,
data in `docs/own_solver/results.json`).

## What SPARTA is, and what we write ourselves

[SPARTA](https://github.com/FennisRobert/SPARTA) is a sparse **direct
linear solver** (LDLᵀ / LU, nested-dissection ordering, own dense kernels,
GPU through Metal/Vulkan or CPU in double precision). It solves `Ax = b`;
it does not mesh, assemble or apply boundary conditions. "Our own FEM
solver" is therefore:

| Part | Who |
|---|---|
| Mesh | Gmsh (unchanged) |
| model.msh → Elmer mesh files | `mesh_io.py` (replaces ElmerGrid) |
| Case description | `elmer.write_sif` (unchanged); `fem.py` parses the sif |
| Assembly: P1 tetrahedra, k scalar or 3×3 tensor, heat sources | `fem.py` (NumPy, vectorised, chunks of 250 k tets) |
| Fixed T | eliminated symmetrically; a node on two fixed boundaries keeps the first one's T (as Elmer) |
| Convection h to T_ext | consistent face mass |
| Radiation εσ(T⁴ − T_r⁴) | Newton; residual and Jacobian at 7 Gauss points per face (degree 5, as Elmer integrates; lumping to the nodes was 100× further from Elmer) |
| Heat flux | face load |
| `Kx = f` | SPARTA, CPU, LDLᵀ, real symmetric, lower triangle; one analysis per mesh, one refactor per Newton step |
| Result file | Elmer's VTU layout; "temperature loads" = bulk residual K_bulk T − f_bulk at every node (Elmer's Calculate Loads), so `results.Case` reads it unchanged |

```bash
pip install sparta-solver scipy
python -m kitherm.fem <output>/<case>            # after a normal Elmer solve
python -m kitherm.fem_check <project.thermal.json>   # the boundary-condition matrix vs Elmer
python -m kitherm.mesh_io model.msh out_dir      # the converter on its own
```

## Checks (cloud container, 4 cores, no GPU; SPARTA 0.3.9; Elmer 9.0)

![TI AN-1520 solved by Elmer 9.0 and by our own solver with SPARTA: the same temperature field, and their difference (right) within hundredths of a millikelvin](../../docs/own_solver/fields_an1520_3d.png)

![A section through the package: Elmer, own + SPARTA, and the difference](../../docs/own_solver/fields_an1520_section.png)

### Exact solutions (structured slab)
- Convection + uniform source, anisotropic k: error 0.72 % → 0.24 % of the
  rise from h to h/2.
- Radiation top face: 303.92163 K vs 303.92163 K exact, 3 Newton steps.

### Mesh converter vs ElmerGrid
- header, names, elements identical; node coordinates within 5e-11 mm
  (ElmerGrid rounds); boundary ids and parents identical; boundary triangle
  node lists rotated (same orientation; nothing uses the start node).
- Elmer on our mesh vs ElmerGrid's: AN-1520 2e-5 K.
- 9 via types (2D axisymmetric cells, `case_studies/via_validation/tool_check.py`):
  `tool_check.json` byte-identical.
- 3–4 s for 0.6–0.7 M tets.

### Boundary-condition matrix (`fem_check.py`, same mesh, max |ΔT| over all nodes)

| Case | TI AN-1520 (115 k nodes, 32 package solids) |
|---|---|
| convection only | 5.1e-6 K |
| heat flux in + convection | 6.7e-6 K |
| natural convection h + radiation (Elmer's final h) | 3.9e-5 K |
| convection + radiation | 3.7e-5 K (the board's own case) |
| cold plate behind a TIM (h = 1/R) | 1.3e-3 K |
| two fixed T (25 / 60 °C), touching | 5.0e-6 K |
| cold plate (fixed T) | 5.0e-6 K |

Every `Case.analyse` output (θJA, heat per surface and boundary, body min/max,
energy balance) agrees to ~1e-5 relative where Elmer converged tightly. On
other boards, mK left on fixed-T cases is Elmer's CG tolerance (its energy
error 0.02–0.1 %, ours ≤ 1e-5 %); on AN-1520 Elmer used UMFPACK for those and
they agree to 5e-6 K.

What the matrix caught (all fixed): radiation lumped to the nodes (44 mK →
0.4 mK); nodes shared by two fixed boundaries (35 K on that edge → 5 mK);
"temperature loads" only at fixed nodes, so a TIM cold plate showed 0 W.

Side observation: on badly shaped tets both solvers can show a T_min slightly
below the coldest boundary, with only heat sources inside. That is the P1
discrete maximum principle failing (non-Delaunay neighbourhoods), not a
solver error; it is a mesh-quality effect worth a look.

### Temperature fields
`docs/own_solver/make_figures.py` renders the 3D surface (whole board and
around the hottest node) and a section through the heat source, Elmer | own |
difference, on the same mesh. AN-1520: the difference is a uniform 0.04 mK
offset (solve tolerance).

### Time per case
AN-1520: Elmer 23–209 s, own 4–6 s (≈ 1.5 s reading the text mesh, 2 s
assembly, the rest solve). Natural
convection: Elmer's time includes its 3–5 solves to converge h.

### Scaling (synthetic 80 × 80 × 1.6 mm board, copper skins on FR4)

| Nodes | Tets | Assemble | Analyse | Factor + solve | Solver memory |
|---|---|---|---|---|---|
| 537 k | 2.9 M | 7 s | 4 s | 7 s | – |
| 1.06 M | 5.8 M | 12 s | 8 s | 14 s | ≈ 3.8 GB |

On real board meshes (AN-1520 refined to 115 k / 210 k / 410 k / 771 k nodes)
memory grew almost linearly: SPARTA ≈ 4 kB per node for the whole own solve
(2.97 GB at 771 k, of which 2.32 GB the factors; linear solve 11.6 s), against
Elmer + MUMPS ≈ 8.5 kB per node (6.37 GB, 291 s) and UMFPACK failing at
410 k. A 16 GB machine should take about 3 M nodes with SPARTA; past that an
iterative fallback (AMG-preconditioned CG) is needed.

## Why it is attractive

- 4–40× faster per case on these boards, and no "which preconditioner" chain.
- **Factor once, reuse:** the matrix does not depend on power, so
  superposition / coupling becomes one factorization plus `solve_many`.
- No Elmer install (the hardest part of setup), no sif text; pure `pip install`.
- Exact energy balance; we control the physics (e.g. natural-convection h
  inside the Newton loop).

## Costs and risks

- **Licence: SPARTA is AGPL-3.0-or-later.** It comes with KiTherm (Dec 2026):
  each release carries its wheels, its source and its licence and notices
  (`kitherm/licenses/sparta/`), and KiTherm fetches it when the computer has
  none. AGPL-3.0 and KiTherm's GPL-3.0 may be combined (§13 of both). Used
  unmodified, and served on 127.0.0.1 only, so the AGPL's network clause asks
  nothing more; modifying SPARTA, or serving KiTherm to others over a network,
  would. The SciPy fallback keeps the tool usable without it.
- SPARTA is young (0.3.x, two authors). Keep Elmer as the reference and
  fallback for a while, and `fem_check.py` as a test.
- Results are complex128 internally: roughly double a real factorization.

## Covered (the four gaps, closed 2026-11-19)

- **Engine:** `elmer.solve(proj, case, engine="own")`, the project's
  `solver.engine` (Run step), `KT_SOLVER=own` or the setting `solver_engine`
  runs the whole pipeline with fem.py.
- **Natural convection:** the same h loop as Elmer (`_natural_iterations`
  via `_run_case`); same final h to 1e-7 on 6 cases.
- **Solder mask:** the masked / exposed split, also on the binary mesh
  (`mask._split_npz`); 6 cases within 0.01–1.2 mK of Elmer.
- **2D axisymmetric via cells:** `fem.assemble_2d`; 9 via types equal to
  Elmer's to < 5e-7, 2 s per type instead of 6 s.
- **Mesh from model.msh:** `mesh_io.cached` → `mesh.npz`; no Elmer files for
  the own engine.
- Together on one board with Elmer out of reach: 26.6 s vs Elmer's 252 s,
  4.5e-5 K apart (docs/own_solver/LOG.md § 16).

## Still open

- quadratic elements (the pipeline uses linear only)
- the case still travels as sif text (write_sif → parse_sif)
- the natural loop re-assembles and re-reads the VTU every solve
- the GPU path: built (Run step › SPARTA on: Auto / GPU / CPU; single-precision
  factorization refined to a residual of 1e-10, every solve checked and
  falling back to the GPU with equilibration, then the CPU), but not run on a
  GPU yet. `python -m kitherm.fem_bench <project> --synthetic 0.5,1,2`
  measures CPU vs GPU vs hybrid on a real machine.

## Next steps

1. Decide the licence (AGPL-3.0; optional dependency with the SciPy fallback).
3. Regression tests from `fem_check.py`; coupling via `solve_many`; the
   via-validation re-run (CLAUDE.md rule) with the own solver.
4. Keep the mesh and the factorization between natural-loop solves.
