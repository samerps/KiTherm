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
| `measured.py` | voxel against measured boards (AN-1520 still air and 200/400 LFPM, the 22 boards of `natural_check`) | `results_measured.json` (to come, Mac GPU) |
| `slides.py` | the deck, every number from the JSON files | `voxel_studies_slides.pdf` |

Without a GPU, `KITHERM_VOXEL_BACKEND=shim` runs the voxel kernels on the
CPU (same numbers, slower). The cloud runs here used the shim.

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

Mesh: 2.73 M tetrahedra (cloud, 668 s to build, 799 s to solve). Voxel: 0.5 mm
cells, 132 k active cells (CPU shim, 100 s).

| Part | Tmax mesh / voxel (°C) | R_ja mesh / voxel (K/W) | jc | solder | pcb | exit |
|---|---|---|---|---|---|---|
| Q2 | 88.5 / 89.9 | 21.87 / 22.39 | 2.40 / 2.47 | 0.10 / 0.10 | 8.81 / 9.06 | 11.78 / 12.00 |
| Q1 | 81.4 / 82.1 | 19.78 / 20.29 | 1.69 / 1.66 | 0.08 / 0.08 | 7.04 / 7.37 | 11.94 / 12.17 |
| L4 | 79.0 / 79.3 | 21.63 / 21.57 | 3.85 / 3.49 | 0.13 / 0.17 | 9.80 / 9.73 | 13.13 / 13.42 |
| U1 | 73.3 / 74.5 | 26.59 / 28.27 | 3.39 / 3.09 | 0.20 / 0.24 | 11.80 / 13.58 | 12.44 / 12.69 |

The coupling terms between parts agree within 0.4 K/W. Heat paths (W down
through each dielectric, mesh / voxel): d3 0.99 / 0.95, d2 1.13 / 1.14,
d1 1.27 / 1.38; the via share in d2 0.84 / 0.84. Times for the studies:
coupling 62 s (mesh) vs 81 s (voxel on the CPU shim), network 100 vs 74 s,
heat paths 28 vs 0.6 s. On the Mac GPU the voxel studies should take seconds
(to come: 0.2 mm cells on the M4).

## Grid check on the buck (CPU shim, from 1 mm cells)

| Pass | Cells (active) | Q2 | Q1 | L4 | U1 | Largest change |
|---|---|---|---|---|---|---|
| 1 mm | 36,759 | 88.97 | 80.88 | 77.71 | 75.54 | |
| 0.71 mm | 92,647 | 89.50 | 81.38 | 78.56 | 75.10 | 0.85 K |
| 0.5 mm | 225,312 | 89.89 | 82.24 | 79.32 | 74.43 | 0.86 K |

Not settled after two passes from 1 mm, as expected this coarse: the check
is meant to start from the project's grid (0.2 mm on the GPU). It stops
before a grid would pass 40 M cells.

## Open

- Buck at 0.2 mm on the Mac GPU (`compare_buck.py --method voxel --cell 0.2 --tag _m4_0p2`).
- Measured boards (`measured.py`) after the STEP-part fixes of phases 4-5 are on main.
- Studies with the air simulated (only the general study runs then), and the
  grid check with air: refused for now, with a message.

See `LOG.md` for the order things were done in.
