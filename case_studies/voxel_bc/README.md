# Voxel method: boundary conditions, solder mask and interface layers

**Phase 3 of the voxel plan.** Does the voxel method (`kitherm/voxel`) apply every boundary
condition, the solder mask and the thermal interface materials (TIM) as the mesh method
(Gmsh + SPARTA) does? Checked on the 4-layer buck DC-DC example (`examples/buck_dcdc`, 3.5 W in
Q2 2 W, Q1, L4 and U1 0.5 W each) with 15 boundary set-ups. Deck: [`voxel_bc_slides.pdf`](voxel_bc_slides.pdf).

**Answer:** yes. The boundary that takes most of the heat agrees within 0.3 % (cold plate
3.360 W against 3.358 W; 1.2 % for the heatsink on the part tops), the small second boundaries
(0.14 to 1.2 W) within 4 %, and both methods balance their energy within 0.1 %. Part temperatures
read slightly higher on the voxel grid: 1.0 to 2.8 % of the rise with convection, 3 to 6.6 %
(0.5 to 1.2 K) with a cold plate, the same discretisation gap the feasibility study found
(`case_studies/voxel_gpu`, REPORT 5.5). About half of the cold-plate gap is the mesh's: on a
converged adaptive mesh the gap-pad case's Q2 rises from 45.50 to 46.11 °C (voxel 46.73).

## How both methods apply them

Neither method has solder-mask or TIM cells: both are series resistances on the boundary faces,
and the voxel method calls the mesh method's own code for them (`elmer.bc_parts`).

| Project setting | Applied as |
|---|---|
| Convection, natural or fixed h, radiation | per surface group; the natural h from each group's mean temperature (horizontal or vertical board) |
| Solder mask read from the board (`geometry.solder_mask: board`) | board faces in openings split off (`*_open`); mask t/k in series with h; exposed copper radiates like its finish |
| Fixed temperature (cold plate, heatsink) | exposed copper touches it; masked faces through the mask, or not at all (`masked: none`) |
| Interface layers (`interface`, `contact_h`) | R″ = Σ t/k + 1/h_c, solved as h = 1/R″ to the temperature (`project.effective_bc`) |
| Heat flux | q·A into each face |
| Region (`geometry.region`) | only the rectangle; parts wholly outside are left out with their heat; the cut sides are edges |

On the voxel grid a face sits on a cell, so a fixed temperature reaches the cell centre through
the half cell (A / (r_half + R″)); in 1D this is exact.

## Results (Apple M4 GPU, 0.2 mm cells; mesh: 2.7 M elements, SPARTA)

`results/table.md` has every part; the main ones:

| Case | Q2 mesh / voxel °C | U1 mesh / voxel °C | Worst rise difference |
|---|---|---|---|
| Natural convection + radiation | 88.49 / 90.26 | 73.33 / 74.34 | +2.8 % |
| Same, board standing up | 93.57 / 95.43 | 77.90 / 78.97 | +2.7 % |
| Fixed h 10 + radiation | 90.94 / 92.67 | 75.02 / 75.91 | +2.6 % |
| Fixed h 15, no radiation | 94.75 / 96.65 | 78.70 / 79.74 | +2.7 % |
| Q2's top at h 500 | 73.86 / 74.83 | 65.91 / 66.75 | +2.1 % |
| Cold plate, through the mask | 41.14 / 41.66 | 32.35 / 32.83 | +6.6 % |
| Cold plate, no mask | 40.93 / 41.43 | 32.15 / 32.60 | +6.3 % |
| Cold plate, mask k 0.1 | 41.28 / 41.81 | 32.49 / 32.97 | +6.5 % |
| Cold plate + grease 50 µm | 42.05 / 42.83 | 32.53 / 33.03 | +6.6 % |
| Cold plate + gap pad 0.5 mm | 45.50 / 46.73 | 33.18 / 33.69 | +6.3 % |
| Grease + contact 5000 W/m²K | 46.07 / 47.32 | 33.33 / 33.84 | +6.2 % |
| Grease, masked faces insulated | 44.38 / 45.19 | 35.98 / 36.44 | +4.2 % |
| Heatsink on the part tops (45 °C) | 47.18 / 47.21 | 45.63 / 45.69 | ±8 % of 0.7–2 K |
| 500 W/m² into the bottom | 113.36 / 115.62 | 99.40 / 101.00 | +2.6 % |
| Region around Q1, Q2, L4 | 122.99 / 124.12 | (left out) | +1.2 % |

The voxel runs took 6 to 48 s each (5 min for all 15); the mesh method 30 to 113 s per case on
an existing mesh in the cloud, plus about 10 minutes for the mesh.

## Which method moves: an adaptive mesh

The gap grows with the interface resistance (Q2's gap-pad step: mesh +4.36 K, voxel +5.07 K), so
the gap-pad case was re-run with `python -m kitherm adapt` (3 passes, converged, 18 min):

| Mesh | Tetrahedra | Q2 °C | U1 °C |
|---|---|---|---|
| Uniform (the comparison above) | 2.7 M | 45.50 | 33.18 |
| Adaptive, start | 1.14 M | 45.22 | 33.04 |
| Adaptive, pass 1 | 1.76 M | 45.79 | 33.23 |
| Adaptive, pass 2 | 2.29 M | 46.04 | 33.30 |
| Adaptive, pass 3 (converged, +0.04 K predicted) | 2.67 M | 46.11 | 33.32 |
| Voxel, 0.2 mm | 3.15 M cells | 46.73 | 33.69 |

With the same number of elements put where the error is, Q2 reads 0.6 K higher: the uniform mesh
under-reads it, and the remaining gap is 0.6 K (2.8 % of the rise).

The voxel side does not move with its grid: at 0.1 mm cells (12.4 M cells, Apple M4) Q2 reads
46.84 °C under the gap pad (116 s) and 90.29 °C in natural convection (297 s), within 0.27 K of the
0.2 mm runs for every part (`results/voxel_m4_0p1/`).
`results/mesh_adaptive/cold_plate_gap_pad.json` has the passes.

## Also in this phase

- **Region crop on the voxel grid** (`raster.crop_region`): it was refused before.
- **Fixed temperatures and heat fluxes with the voxel airflow** (`airdomain.held_faces`): their
  faces get no air and do not radiate, as in the mesh method.
- **Bug fixed, voxel air grid:** the mask's t/k was put on the wrong faces for surface groups
  that hold faces in several directions (`top_bare`, `bottom_bare`), including 768 of 1687
  faces that sit between two solid cells (copper walls, laminate under partly filled copper
  cells); now per face, and only where air is across the face
  (`tests/test_voxel_bc.py::test_air_mask_only_on_solid_air_faces`). Re-run of phase 6's seven
  air cases on the M4 (`case_studies/voxel_air`, *After phase 3's solder-mask fix*): every part
  reads cooler, Q2 by 1.9 K, L4 by 1.1 K, Q1 and U1 by 0.6 K. Against the mesh method Q2 now
  reads −0.7 to +1.1 K (it was +1.2 to +3.1 K), but Q1 and L4 read 1.0 to 2.9 K cooler, which
  is not explained yet.
- **Bug fixed, mesh method with airflow:** a cold plate behind interface layers, or the masked part
  of any cold plate, is solved as a convection part (`via_interface`) and the airflow replaced it
  with air; now only true convection parts get the air (`airbox.air_bcs`).

## Running it

```
python case_studies/voxel_bc/compare.py --method mesh             # every case, mesh method
python case_studies/voxel_bc/compare.py --method voxel            # every case, voxel method (Metal GPU)
python case_studies/voxel_bc/compare.py --table                   # results/table.md
python case_studies/voxel_bc/slides.py                            # voxel_bc_slides.pdf
```

Both methods read the copper with KiTherm's built-in reader (`copper_source: builtin`), so the
boards are the same. Tests: `tests/test_voxel_bc.py`. Log: [`LOG.md`](LOG.md).
