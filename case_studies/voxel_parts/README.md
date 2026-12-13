# Voxel method: STEP part models and local refinement

**Phases 4 and 5 of the voxel plan.** Do parts built from their STEP models (the *Part models*
step) give the same answers on the voxel grid (`kitherm/voxel`) as with the mesh method (Gmsh +
KiTherm's FE)? And does a grid refined locally, under small parts and fine-pitch pads, close the
gap to the mesh method? Deck: [`voxel_parts_slides.pdf`](voxel_parts_slides.pdf). Day-by-day
notes: [`LOG.md`](LOG.md).

**Answer.** STEP parts: close to the plan's gates. The six power-package cases read 1.6 to
3.2 % above the mesh method on the default 0.2 mm grid and 1.2 to 2.1 % with local refinement
(gate 3 %: only DPAK on 1 in² misses it, at 0.2 mm, by 0.2 %); the buck DC-DC board with Q1, Q2,
U1 and L4 as STEP parts 1.8 to 2.8 % (gate 2 %). Local refinement works and is in the
Voxel grid step, off by default. The phase 5 gate (thermal-relief spokes and a QFN within 1 % of
the mesh method) is **not met as written, because the mesh method's own answer is not
converged**: refined next to the part, the mesh answer rises and the voxel answer falls. At the
finest grids tried they are 1.3 % apart without copper (210.4 rising, 213.2 falling), 1.2 % on
the spokes board (44.15 / 44.68) and 2.1 % on the QFN board (57.89 / 59.11), still closing.

## How a STEP part goes onto the grid (`partgrid.py`)

- Each solid is tessellated once and cut at every cell's mid-height; each cell is sampled on
  4 × 4 sub-cells and counts as filled when half of it is.
- Where solids overlap the **later solid wins**, as the mesh method's fragments do; the added
  die attach and die come last. (Bug found here: the old rule gave a tied cell to the first
  solid, and KiCad's DPAK draws the moulding over the tab, so the moulding took the tab's
  cells: 83.9 K/W against the mesh method's 48.5.)
- A cell shared by two materials conducts like a copper layer's mixed cell: in series along
  each sub-row, in parallel across, the mean in z.
- The die's heat goes to the cells it fills, by share; a heat-making solid that fills no cell
  stops the run.
- Where no copper lies under a part (`raster._fill_gap`), its attach or solder fills the copper
  layer's height down to the laminate, as the mesh method's attach volume does. (Bug found
  here: the attach floated over empty cells, 1025 K against 203 K on a board with no copper.)

## Local refinement (`raster.local_lines`, `_refine_zones`, `_span`)

Settings in the project's `"voxel"` block (Voxel grid step):

| Setting | Default | What it does |
|---|---|---|
| `cell_mm` | 0.2 | cell size in the board's plane |
| `cell_part_mm` | 0 (off) | cells of this size under each heat source and `margin_mm` round it; its pads' edges become grid lines |
| `margin_mm` | 1.0 | how far the fine cells reach past the part |
| `grading` | 1.25 | growth from one cell to the next, out to `cell_mm` |
| `dz_part_mm` | 0.1 | part cell height next to the board and the part's faces |
| `dz_part_max_mm` | 0 (off) | part cells grow upwards to this height |

It pays for one small part on a large board (the packages: the same answer in a fraction of the
cells). With several parts the lines it adds cross the whole board, making long thin cells that
slow the multigrid: on the buck board it took 217 s against 42 s for the same answer
within 0.3 K. Uniform 0.2 mm stays the default.

## Results

### Power packages, 1 W (mesh: the package studies' results)

| Case | Mesh K/W | Voxel 0.2 mm | Voxel local | Cells (0.2 / local) | Time (0.2 / local) |
|---|---|---|---|---|---|
| TO-247 upright, pour | 38.44 | 39.04 (+1.6 %) | 39.12 (+1.8 %) | 17.2 M / 4.4 M | 164 s / 153 s |
| TO-247 upright, plain | 53.26 | 54.45 (+2.2 %) | 54.38 (+2.1 %) | 17.2 M / 4.3 M | 109 s / 53 s |
| DPAK, 1 in² pad | 48.51 | 50.04 (+3.2 %) | 49.40 (+1.8 %) | 2.4 M / 0.9 M | 15 s / 9 s |
| DPAK, minimum pad | 126.61 | 128.90 (+1.8 %) | 128.15 (+1.2 %) | 2.4 M / 0.9 M | 17 s / 9 s |
| TO-220 upright, pour | 60.88 | 61.95 (+1.8 %) | 62.10 (+2.0 %) | 12.8 M / 2.3 M | 124 s / 59 s |
| TO-220 upright, plain | 92.24 | 93.73 (+1.6 %) | 93.52 (+1.4 %) | 12.8 M / 2.2 M | 189 s / 40 s |

Voxel on an Apple M4 (Metal). Local: 0.1 mm under the part, graded to 0.8 mm, part cells
growing to 0.5 mm (`local_dz`). Mesh: the package studies' own results (KiCad copper export).

### Buck DC-DC board with four STEP parts (3.5 W)

| Part | Mesh rise K | Voxel 0.2 mm | Voxel local |
|---|---|---|---|
| Q2 | 61.98 | 63.73 (+2.8 %) | 63.83 (+3.0 %) |
| Q1 | 51.51 | 52.41 (+1.8 %) | 52.60 (+2.1 %) |
| L4 | 52.62 | 53.75 (+2.1 %) | 54.05 (+2.7 %) |
| U1 | 47.34 | 48.34 (+2.1 %) | 48.52 (+2.5 %) |

Voxel: 42 s (3.6 M cells) uniform, 217 s local, on the M4. Mesh method: the default mesh,
1.73 M elements, 45 min in the cloud (the adaptive run did not fit in the session).

### Convergence: spokes and QFN boards (`make_fine_boards.py`, `bias.py`)

Two 30 × 30 mm 2-layer FR4 boards with natural convection and radiation: a 4 × 4 mm part at
0.5 W on a 3 × 3 mm pad tied to a pour by four 0.4 mm spokes, and a QFN-32 (0.5 mm pitch) at
1 W with a 3.3 mm pad and nine vias to a bottom pour. `bias.py` strips the spokes board down
(fixed h = 10 W/m²K, then no copper) to separate the effects.

| Case | Mesh: default / adaptive | Mesh, forced next to the part (0.1 / 0.05 / 0.03 mm) | Voxel 0.2 mm | Voxel, cells under the part (0.1 / 0.05 / 0.025 mm) |
|---|---|---|---|---|
| No copper, fixed h | 203.33 / 203.04 | 207.99 / 209.79 / 210.45 | 218.37 | 215.50 / 213.99 / 213.21 |
| Spokes, fixed h | – / 56.17 | – | 57.48 | 57.98 / 57.44 / 57.24 |
| Spokes board | 42.93 / 43.90 | 43.94 / 44.15 / – | 44.88 | 45.26 / 44.84 / 44.68 |
| QFN board | 56.66 / 57.89 | 57.41 / 57.49 / – | 59.96 | 59.80 / 59.44 / 59.11 |

Rise of the part in K. The voxel's refined grids (`conv_*`) also make the laminate and part
cells as thin (graded to 0.8 mm away from the part); 9 to 12 M cells at 0.025 mm, 6 to 14 min
on the M4. Finest pairs: no copper 1.3 % apart, spokes board 1.2 %, QFN 2.1 % (there neither
side has settled: the voxel still moves 0.33 K a step, and the adaptive mesh, which refines the
tracks and vias too, reads above the runs refined only next to the part).

- An independent 3D finite-volume code (SciPy, no KiTherm code) gives the voxel's numbers on
  the no-copper case: 219.16 K at 0.25 mm, 218.35 K at 0.2 mm (voxel 218.37 K). The voxel solve
  is right for its grid.
- The mesh method's per-part sizes ("U1 near 0.35, inside 0.25 mm") follow the part's size, not
  the Mesh step's sizes, so halving or quartering those left the no-copper case at 203.3 K, and
  six adaptive passes did not refine at the part's edge either (203.0 K, 0.45 K estimated to
  come). With the per-part sizes off and 0.1 / 0.05 / 0.03 mm forced next to the part it climbs
  to 208.0 / 209.8 / 210.4 K. Linear tetrahedra read cool on a coarse mesh; cell-centred finite
  volumes read hot.
- **Worth a change in the mesh method**: let the adaptive estimate refine next to the parts, or
  scale the per-part sizes with the Mesh step's sizes.

## Files

| File | What |
|---|---|
| `study.py` | the voxel runs: projects, grids (`uniform`, `local_dz`, `conv_*` ...), results per machine in `results/<machine>/` |
| `mesh_refs.py` | mesh-method references for the boards made here: default, half, adaptive, `fine_*` |
| `bias.py` | the spokes board stripped down step by step, both methods; `results/bias.json` |
| `make_fine_boards.py`, `make_buck_parts.py` | the spokes and QFN boards; the buck with four STEP parts |
| `slides.py` | the deck |

Runs: `python case_studies/voxel_parts/study.py dpak_1in2_die --grid uniform` on an Apple
Silicon Mac; `KITHERM_VOXEL_BACKEND=shim` runs the same kernels on the CPU (slow, for checks).
One run at a time.
