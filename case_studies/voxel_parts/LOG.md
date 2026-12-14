# Log: STEP parts and local refinement on the voxel grid (phases 4-5)

Newest last. Times UTC, 12-13 Dec 2026. Branch `claude/project-thread-p28lka`.

- 22:05 Started from main after PR 48 (010e3e0). `kitherm/voxel/partgrid.py` already sliced
  STEP solids at cell mid-height; phase 4 is mostly about making the result match the mesh
  method on the package studies.
- 22:20 Cloud set-up: `pip install scipy gmsh zstandard matplotlib shapely`, apt
  `libglu1-mesa libxcursor1 libxinerama1 libxft2`; the buck's TDSON-8-1 STEP from
  raw.githubusercontent.com/KiCad/kicad-packages3D into `KICAD10_3DMODEL_DIR`.
- 22:30 **Bug: overlapping solids.** `partgrid` gave a cell to the solid with the largest
  coverage, first one on a tie. KiCad's DPAK draws the moulding over the tab, so the moulding
  took the tab's cells: the die sat 33 K above the tab, 83.9 K/W against the mesh method's
  48.5. Now the later solid wins (the mesh method's fragment order), die attach and die last;
  each cell is sampled on s × s sub-cells and a mixed cell gets series-along / parallel-across
  conductivities (as the copper layers). Uniform 0.2 mm: 50.04 K/W (+3.2 %).
- 22:45 **Local refinement** (`raster.local_lines`, `_refine_zones`, `_span`): grid lines at
  `cell_part_mm` under each heat source plus `margin_mm`, the source footprint's pad edges as
  lines, growing by `grading` (1.25) to `cell_mm`; part cells may grow in z up to
  `dz_part_max_mm`. 0 = off; the defaults stay uniform.
- 23:00 Spokes and QFN boards for the phase 5 check (`make_fine_boards.py`), buck with four STEP
  parts (`make_buck_parts.py`), `study.py` (grids, mesh references, per-machine results).
- 23:10-23:55 Package checks. Cloud shim `local_dz`: DPAK 1 in² 49.40 (+1.8 %), DPAK minimum pad
  128.15 (+1.2 %), TO-220 pour edited 62.1 (+2.0 %, 998 s on the CPU shim). Mac M4 Metal:
  TO-247 pour edited 39.13 (+1.8 %), TO-247 plain 54.38 (+2.1 %), TO-220 plain 93.52 (+1.4 %).
  All within the 3 % gate.
- 23:30 Buck with STEP parts: mesh method default mesh (cloud, 1.73 M tets, 45 min) Q2 61.98,
  Q1 51.51, L4 52.62, U1 47.34 K; voxel uniform 0.2 mm on the Mac (45 s) +1.8 to +2.8 %.
  Local refinement on the buck: 3.5 M cells, 216 s, within 0.3 K of uniform. Several parts on
  one board make the graded lines long and thin and slow the multigrid: uniform 0.2 mm stays
  the default.
- 23:50 Phase 5 check (spokes and QFN against the mesh method's adaptive mesh): voxel 2 to 4 %
  hotter on every grid. Not a grid effect in the voxel (0.1 mm, local 0.05 mm, thinner laminate
  cells all within 0.6 K of each other). Started a bias study (`bias.py`).
- 00:10 **Bug: attach floating over an empty copper level.** With no copper under a part, the
  voxel attach ended at the copper level's top and the level's cells were empty: on the
  spokes board without copper 1025 K against 203 K. `raster._fill_gap` now fills the outer
  copper level under the attach with attach material (copper wins where there is copper), as
  the mesh method's attach volume reaches down to the laminate. 218 K.
- 00:20 Copper slivers on cell faces (round-off coverage 1e-12) made cells active that held
  no copper: `mix()` snaps coverages within 1e-6 of 0 or 1.
- 00:30 Independent check: a plain 3D finite-volume code with SciPy (no KiTherm code) on the
  no-copper spokes case with fixed h = 10 W/m²K: 219.16 K at 0.25 mm, 218.35 K at 0.2 mm;
  voxel 218.37 K at 0.2 mm. The voxel solve is right for its grid.
- 00:40 Mesh method on the same case: default 203.33, all sizes halved 201.08, quartered
  203.35, six adaptive passes 203.04 (estimates +0.45 K to come). It does not move because the
  per-part sizes near the part (`U1 near 0.35 inside 0.25`) do not follow the mesh card's sizes.
- 00:50 Committed fe78ded. Mesh method with per-part sizes off and fine sizes forced near the
  part: 0.1 mm 207.99, 0.05 mm 209.79, 0.03 mm 210.45 K (809 k tets, 4.5 GB, 5 min);
  far-field max 0.8 → 0.4 mm moves it 0.17 K. Converging from below, about first order,
  toward about 211.5 K.
- 00:55 Voxel on the same case with fine cells under the part and thin laminate cells:
  0.1 mm 215.50, 0.05 mm 213.99 K, converging from above toward about 212.5 K. **Both methods
  meet near 212 K**: the default voxel grid reads about +3 %, the default mesh about −4 %.
- 00:55 Merged main (PR 50, phase 3): conflict in `raster.build` (region crop vs local lines),
  both kept; pad lines and refinement zones clamped to the region.
- 01:20 Voxel 0.025 mm on the no-copper case (cloud shim, 9.1 M cells, 22 min; Mac 80 s):
  213.21 K. Steps 1.51 then 0.78 K: about first order, heading for about 212.4 K.
- 01:05-01:58 Mac M4 (worktree `~/kitherm-parts`): `conv_*` grids on the spokes variants and
  boards and the QFN, and every package and buck case again after the attach-fill fix (parts on
  copper pads: unchanged to 3 decimals, as expected). Results merged from the Mac's branch.
- 01:30 Spokes board, mesh with 0.1 / 0.05 mm forced next to the part: 43.94 / 44.15 K (adaptive
  43.90); voxel 45.26 / 44.84 / 44.68 K at 0.1 / 0.05 / 0.025 mm. 1.2 % apart.
- 02:15 QFN board, mesh forced 0.1 / 0.05 mm: 57.41 / 57.49 K (31 min for the 0.9 M-element
  run with its convection loop), below the adaptive mesh's 57.89; voxel 59.80 / 59.44 / 59.11 K,
  still falling 0.33 K a step. 2.1 % apart, neither side settled.
- 02:30 README, deck (`slides.py`), decks.json entry and preview, CHANGELOG. Tests: 124 pass,
  9 skipped; `test_voxel_gpu.py::test_native_solver_matches_direct` needs PyTorch, which this
  container lacks (unchanged from main).
