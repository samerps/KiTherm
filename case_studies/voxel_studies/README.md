# Studies on the voxel grid (voxel plan, phase 7)

The coupling matrix, the thermal network, the heat paths, the sweep and the
post-processing tools (compare, components, profile, report, Blender export)
now run on a voxel case as they do on a mesh case. This folder checks the
voxel numbers against the mesh method's on the same projects.

| Script | What it does | Result |
|---|---|---|
| `compare_small.py` | two-pad board of `coupling_radiation`, three boundary sets, both methods | `results_small.json` (0.25 mm), `results_small_fine.json` (fixed case, finer both sides) |
| `compare_buck.py` | buck DC-DC board, natural convection + radiation, one method a run | `results_buck_mesh.json`, `results_buck_voxel<tag>.json` |
| `gridcheck.py` | `kitherm adapt` on a voxel project (the grid check) | `results_gridcheck<tag>.json` |
| `measured.py` | voxel against measured boards (AN-1520 still air and 200/400 LFPM, the 22 boards of `natural_check`) | `results_measured.json` (M4 GPU) |
| `slides.py` | the deck, every number from the JSON files | `voxel_studies_slides.pdf` |

Without a GPU, `KITHERM_VOXEL_BACKEND=shim` runs the voxel kernels on the
CPU (same numbers, slower). The cloud runs here used the shim; the `_m4` files come from the
Mac mini's M4 GPU.

## How the voxel studies work

- **Unit solves.** The case is linearised at its own temperatures: natural
  h frozen at the case's values, radiation as a secant h at the solved face
  temperatures. One operator and one multigrid set-up, then one solve with
  only the boundaries and one per heat source at 1 W. Superposed at the
  case's powers they give back the case (check: 1e-7 K on the buck).
- **Coupling** is those unit fields at each source's hottest cell; **what-if**
  works unchanged on it.
- **Network**: the heat crossing between the part, its solder and the board
  is summed face by face (G·Δθ), so the jc / solder / pcb / exit split needs
  no interpolation.
- **Heat paths**: the z flux through each dielectric layer, split into the
  via share and the resin share by the cells' kz.
- **Grid check**: the case again with every cell size × 1/√2, until each
  part's Tmax settles by the adaptive mesh's rule (0.5 % of the rise, at
  least 0.05 K). Not with the air simulated yet.

## Small board (30 × 20 mm, 2 layers, Q1 1 W, Q2 0.5 W)

Mesh: Gmsh + KiTherm's solver; voxel: 0.25 mm cells (fine: mesh 0.1/0.25/1.0 mm,
voxel 0.125 mm, dz 0.05 mm).

| Case | Q1 Tmax mesh / voxel | Q1 R_ja mesh / voxel (K/W) | pcb term | heat through the laminate (W) |
|---|---|---|---|---|
| h 10 + radiation | 108.2 / 110.4 | 67.7 / 69.9 | 23.6 / 26.1 | 0.687 / 0.696 |
| natural + radiation | 98.2 / 100.4 | 60.4 / 62.6 | 23.6 / 26.2 | 0.539 / 0.545 |
| 50 °C cold plate | 74.8 / 76.5 | 24.6 / 26.4 | 21.3 / 23.3 | 1.098 / 1.105 |
| same, both finer | 75.2 / 76.3 | 25.1 / 26.2 | 22.0 / 23.1 | 1.099 / 1.102 |

Heat paths agree within 1.3 %. The voxel side reads 2 K/W more, almost all of
it in the board-spreading (pcb) term; refining both sides halves the gap
(1.8 → 1.1 K/W) from both directions. The solder term was 0.34 vs 0.16 K/W at
0.25 mm and 0.14 vs 0.17 when finer: the mesh's coarse elements in a 0.1 mm
layer, not the method.

## Buck DC-DC board (4 layers, 3.5 W in four parts, natural convection + radiation)

Mesh: 2.73 M tetrahedra (cloud container: 668 s to build, 799 s to solve).
Voxel: 0.2 mm cells, 786 k active, Apple M4 GPU (Metal): 34 s to solve.

| Part | Tmax mesh / voxel (°C) | R_ja mesh / voxel (K/W) | jc | solder | pcb | exit |
|---|---|---|---|---|---|---|
| Q2 | 88.5 / 90.3 | 21.87 / 22.57 (+3.2 %) | 2.40 / 2.65 | 0.10 / 0.13 | 8.81 / 9.09 | 11.78 / 11.98 |
| Q1 | 81.4 / 82.1 | 19.78 / 20.27 (+2.5 %) | 1.69 / 1.73 | 0.08 / 0.11 | 7.04 / 7.24 | 11.94 / 12.17 |
| L4 | 79.0 / 79.8 | 21.63 / 22.12 (+2.3 %) | 3.85 / 3.96 | 0.13 / 0.15 | 9.80 / 10.16 | 13.13 / 13.41 |
| U1 | 73.3 / 74.3 | 26.59 / 27.96 (+5.1 %) | 3.39 / 3.56 | 0.20 / 0.25 | 11.80 / 12.75 | 12.44 / 12.69 |

The coupling terms between parts agree within 0.26 K/W (0.4 K/W at 0.5 mm on
the shim, `results_buck_voxel_shim_0p5.json`). Heat paths (W down through
each dielectric, mesh / voxel): d3 0.99 / 0.95, d2 1.13 / 1.13, d1 1.27 / 1.38.
The via share in d2 is 0.84 / 0.83. Dielectric 1's +8.6 % is the same at
0.5 mm (1.383 W) and 0.2 mm (1.379 W), so it is not the cell size: the voxel
grid passes more heat through the resin next to the vias under the top copper
(0.12 vs 0.05 W). This is still open.

Times for the studies: coupling 62 s (mesh, cloud) vs 30 s (voxel, M4), network
100 vs 30 s, heat paths 28 vs 0.4 s. These ran on different machines. On the
same Mac, the mesh method's full case took 202 s in the GPU study.

## Grid check on the buck

M4 GPU, starting from 0.4 mm cells (`results_gridcheck_m4.json`):

| Pass | Cells (active) | Q2 | Q1 | L4 | U1 | Largest change | Time |
|---|---|---|---|---|---|---|---|
| 0.4 mm | 199,503 | 90.38 | 82.10 | 79.90 | 74.89 | | 7 s |
| 0.28 mm | 547,544 | 90.24 | 82.08 | 79.82 | 74.76 | 0.14 K | 21 s |
| 0.2 mm | 1,341,136 | 90.13 | 82.16 | 79.83 | 74.30 | 0.46 K | 84 s |

The check did not settle. U1 moved 0.46 K on the last pass and the others 0.11 K
or less. The 0.2 mm run above has the same in-plane cells with coarser
through-thickness cells, and its U1 (74.34) is almost the same, so the
in-plane cell size under U1 drives the change. The CPU shim run from 1 mm
(`results_gridcheck_shim.json`: 37 k → 93 k → 225 k cells, changes of 0.85 and
0.86 K) shows the same trend from a coarser start.

## Measured boards (Apple M4 GPU, 0.2 mm cells)

These are 30 boards with published θJA, the same ones the mesh method is checked
against in `natural_check` and `airflow_verification`. The table gives the
mean |error| against the measurement.

| Set | Boards | Mesh | Voxel | Voxel vs mesh |
|---|---|---|---|---|
| TI AN-1520 (HTSSOP), still air | 6 | 14.5 % | 13.4 % | +2.2 to +5.2 % |
| LM1117 datasheet (TO-252), still air | 4 | 9.0 % | 9.5 % | −0.2 to +2.4 % |
| Nexperia AN50019 (LFPAK), still air | 12 | 10.6 % | 13.6 % | +0.1 to +4.6 % |
| AN-1520 Table 2, still air | 2 | 6.0 % | 7.5 % | −3.8 to +0.6 % |
| AN-1520 Table 2, 200 / 400 LFPM | 6 | 1.1 % | 2.7 % | −3.3 to +1.2 % |

In still air both methods miss the measurements the same way, board by board.
That error comes from the natural-convection correlations on small boards
(see `natural_check`), not from the method: the voxel method follows the mesh
method within −3.8 to +5.2 % on all 30 boards. With a fan, the voxel air on
the GPU grid is within 4.8 % of the measurements.

All 30 boards took 16 min on the M4. The still-air boards take 4 to 34 s each,
the fan cases 70 to 104 s.

Notes:

- The fan cases run on the air grid's own cells (0.8 mm by default, about
  0.7 mm in-plane at the board), not on the 0.2 mm board cells.
- None of the 6 fan cases settled to a steady flow. They stopped as
  "swaying", and the reported temperature is the mean over the last checks,
  with a band below 0.01 K.

## Open

- U1's grid dependence (one more grid check pass, 0.14 mm in-plane) and dielectric 1's resin share.
- Why the fan cases sway rather than settle (the band is tiny, but the flow is not steady).
- Studies with the air simulated (only the general study runs then), and the
  grid check with air: refused for now, with a message.

See `LOG.md` for the order things were done in.
