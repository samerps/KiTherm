# Log: voxel boundary conditions (phase 3)

Newest last. Times UTC, 12 Dec 2026.

- 22:05 Started from main after PR 48. Reading `kitherm/voxel`: the conduction solve already takes
  every boundary part from `elmer.bc_parts` (mask split, `masked: none`, interface layers as
  h = 1/R″, heat flux), so phase 3 is mostly checking. Refused so far: region crop; with
  PR 49 (merged 22:44) also fixed/flux boundaries together with the airflow.
- 22:10 Cloud set-up: `pip install scipy gmsh sparta-solver`, apt `libglu1-mesa libxcursor1
  libxinerama1 libxft2`. Without SPARTA the mesh solve falls back to SciPy (6 GB, very slow).
- 22:30 `compare.py`: 15 boundary set-ups of the buck board, `copper_source: builtin` in both.
  Buck mesh 2.7 M elements, about 10 min to build in the cloud, then 30 to 113 s per case.
- 22:35 Region crop on the voxel grid (`raster.crop_region`, `extent`): grid lines only inside
  the rectangle, sources wholly outside left out (0.5 mm margin, as `model.py`), the cut sides
  classify as `edges`; the natural-convection outline gets the rectangle as `model.py` adds it.
- 22:50 Merged main (PR 49). Fixed/flux with the voxel air: `airdomain.held_faces` (fixed parts,
  `via_interface` parts and fluxes), `insulate` (solid-air conductance cut where air is across),
  `held_terms` (A / (r_half + R″) to the temperature, q·A), energy balance with them.
- 22:55 Found: `airdomain.conductances` read `Faces.dir`, but `top_bare` / `bottom_bare` are
  concatenations with `dir == "mixed"` (per-face `dirs`), so the mask went onto y faces of those
  cells. Now per face, and only on faces with air across them.
- 23:00 Found: the mesh method's airflow takes every `type == "convection"` part as an air face,
  which includes a fixed temperature behind layers or the mask (`via_interface`); the air
  replaced the cold plate there. `airbox.air_bcs` leaves those out.
- 23:05 Tests (`tests/test_voxel_bc.py`, 8): analytic series slab, same parts as the mesh method,
  cold-plate ladder, flux, part-top h, region, mesh `air_bcs`, cold plate + flux with voxel air.
  Full suite 97 pass, 10 skipped.
- 23:06–23:11 Mac M4 (Metal, 0.2 mm): 15 cases in 5 min 5 s, results in `results/voxel/`.
- 23:15 Comparison (`results/table.md`): main boundary's heat within 0.3 %, second boundaries
  within 4 %; rises +1.0 to +2.8 % with convection, +3 to +6.6 % (0.5 to 1.2 K) with a cold
  plate, growing with the TIM's resistance. Heatsink: parts 0.7 to 2 K above the sink, ±0.1 K.
- 23:15–23:33 Adaptive mesh on the gap-pad case (`kitherm adapt`, 3 passes, converged, 17.9 min):
  Q2 45.22 → 45.79 → 46.04 → 46.11 °C (uniform 45.50, voxel 46.73), U1 33.04 → 33.32 (voxel
  33.69). About half the cold-plate gap is the uniform mesh's.
- 23:20–23:32 Mask fix effect on the voxel air (shim in the cloud, buck 2 m/s LVEL, obstacles,
  2 mm air cells): the old code put the mask on 768 of 1687 masked faces between two solid cells.
  New − old: Q2 −2.22, L4 −1.24, U1 −1.38, Q1 +0.13 K.
- 23:45 Test `test_air_mask_only_on_solid_air_faces`: every face the mask changes has a solid
  and an air cell; 12 masked faces (copper-layer side walls) carry no in-plane conductance to
  air (the copper conducts through the sub-row `G_over`), so the mask leaves them alone.
  Voxel tests 17 pass, 1 skipped.
- 13 Dec 00:00–00:13 Mac M4 (Metal), 12.8 min: (1) voxel at 0.1 mm (12.4 M cells): natural Q2
  90.29 (297 s), gap pad 46.84 (116 s); every part within 0.27 K of 0.2 mm, so the voxel side does
  not converge towards the mesh. (2) phase 6's seven air cases with the mask fix: Q2 −1.85 to
  −1.96 K, L4 −1.0 to −1.1, Q1/U1 −0.5 to −0.6; Q2 − mesh now −0.7 to +1.1 K (was +1.2 to +3.1),
  but Q1 and L4 read 1.0 to 2.9 K below the mesh method. voxel_air README/deck and
  kitherm/voxel/README.md updated (that README still said fixed/flux are refused with air).
