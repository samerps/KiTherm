# Voxel grid on the GPU: report

**Status:** draft. It is updated as results come in; numbers marked *pending* are not measured yet. Log: [`LOG.md`](LOG.md). Deck: [`voxel_gpu_slides.pdf`](voxel_gpu_slides.pdf).

## 1. Question

A KiTherm build is mostly single-core CPU work, and no GPU tetrahedral mesher handles its merged solids. On the 4-layer buck DC-DC board (`examples/buck_dcdc`, 2.69 M tets, 4-core container, fresh run of main):

| Stage | Time |
|---|---|
| copper export (kicad-cli) | 12 s |
| OCC fragment ("merge") | 123 s, one core |
| surface + volume mesh | 181 s |
| 3 natural-convection solves (SPARTA) + report | 140 s |
| **total** | **471 s**, 3.8 GB peak |

Air flow adds more on the same machine:
- an air mesh: 113 s, 0.86 M tets;
- the board ↔ air tile loop: forced air at 2 m/s took **17.6 min** in all, still air with buoyancy **34 min**.

**The study's question:** can a rectilinear grid with its z planes on the stack-up skip the fragment and both meshes, and solve conduction and air flow in one domain on a GPU? Apple Metal is the first target, CUDA (Colab) the second.

## 2. Backend survey and choice

| Backend | CUDA | Apple GPU | float64 on the GPU | Verdict |
|---|---|---|---|---|
| PyTorch | mature | MPS (float32; weak sparse support, irrelevant for a matrix-free solver; `torch.mps.compile_shader` for custom MSL) | CUDA only | **chosen**: one host for CPU, MPS and CUDA |
| NVIDIA Warp | excellent | none (macOS runs on the CPU only) | yes | no Metal |
| CuPy | yes (RawKernel, cuSPARSE) | none | yes | used only as the CUDA kernel launcher |
| JAX | best compiler | jax-metal unmaintained | yes | no Metal |
| Apple MLX | experimental `mlx[cuda]` | best native (`metal_kernel`) | CPU only | fallback host for Metal |
| Taichi | yes | yes | CUDA/CPU | upstream has not released since 2024 |
| wgpu / Vulkan | via the EGL ICD | yes | none | about 2k lines of shaders, no float64 |

You chose **PyTorch with fused kernels**. The hot loops are written once in the C subset that Metal Shading Language and CUDA C share. That one source runs three ways:
- on Apple GPUs through `torch.mps.compile_shader`;
- on NVIDIA GPUs after a mechanical translation compiled by CuPy's NVRTC (`voxel/cuda_host.py`);
- on the CPU through a C++ shim (`voxel/msl_host.py`), so every kernel is tested against its eager PyTorch twin in a container without a GPU.

## 3. Method

### Grid and rasterisation (`voxel/grid.py`, `voxel/raster.py`)

**Grid:**
- **x-y lines:** uniform cells of size h between mandatory lines (the board's bounding box, the part boxes); graded out to the air box for air flow.
- **z planes:** on KiTherm's stack-up levels (`model.stack_levels`):
  - copper: 1 cell (or 2);
  - dielectric: cells of at most `dz_diel`;
  - then the attach and body tops.

**Geometry comes from KiTherm's own built-in reader:**
- zones (`kicad.unfracture`), tracks (`track_polygon`), pads (`pad_polygons`, custom pads included), via lands, the board outline;
- vias from `via_cell.board_levels_holes` (the dielectric span between the outer lands), with `model.via_k_eff`;
- heat sources as KiTherm's box model (`Footprint.box_board`, attach on the pads, power by volume), or as a real part from its STEP model.

**STEP parts (`voxel/partgrid.py`):** KiTherm's triangle surface of each solid (colour split and added die included) is sliced at the mid-height of every cell layer, and the copper's scanline gives each solid's share of a cell. The solid with the largest share takes the cell when the solids fill at least half of it. Grid planes lie on every flat face of the part; solder follows KiTherm's rules for STEP parts.

**Conductivity of a mixed copper layer:**
- **Through the layer (z):** area-parallel.
- **In-plane:** face conductances computed sub-row by sub-row (`face_G_inplane`). Along each of s sub-rows, the path from one cell centre to the next is in series; a gap of air (outer layers) or resin (inner layers) blocks only the sub-row it lies on.
  - The first version mixed whole cells in series. That cut the copper around pads, and the parts read 1.5 K hotter at 0.4 mm.

**Vias:**
- the drill-disk area fraction φ per cell column;
- kz = φ·k_eff + (1−φ)·k_d;
- in-plane: Maxwell-Garnett.

**Overlap priority** is KiTherm's: dielectric < via < copper < attach < source.

**Rasterising buck takes 0.7–0.9 s** at 0.2 mm (1.25 M cells, 0.67 M active), against 150 s for KiTherm's copper export, fragment and geometry.

### Boundary conditions (`voxel/surfaces.py`, `voxel/drive.py`)

**Surface groups are KiTherm's:**
- `top_cu`, `top_bare`, `bottom_cu`, `bottom_bare`, `edges`, `src_<ref>_top`, `src_<ref>_sides`;
- outer-copper walls go to `*_bare`;
- partly filled outer-copper cells split their top face between copper and bare laminate.

**The solder mask:** faces whose centres lie in an opening go to `<group>_open`, from `mask.openings`.

**The boundary settings** come from `elmer.bc_parts` itself: the mask's t/k in series, the finish emissivity, one part per natural-convection group.

**Loops:**
- the natural-h loop is `elmer._natural_iterations`' rule: per-group mean surface temperature, `natural.h_value`, stop at 1 % or 6 solves;
- radiation by Newton at the face temperature.

**Measured:** surface areas match KiTherm's within 1–2 %, and the energy balance is 1e-10.

### Conduction solvers (`voxel/fv.py`, `voxel/mg.py`, `voxel/device.py`, `voxel/kernels.py`)

**Discretization:** 7-point finite volumes with harmonic face conductances, solving for θ = T − T_amb.

**Reference solver:** float64 NumPy with pyamg.

**GPU solver:** geometric multigrid as the CG preconditioner.
- **Coarsening:** x-y semicoarsening only; z is kept because thin layers make the operator stiff in z.
- **Coarse operators:** aggregation-Galerkin, with the x-y faces scaled by ½. They stay 7-point, so every level runs the same kernel.
- **Smoother:** zebra z-line Gauss-Seidel, one Thomas solve per column.
- **Coarsest level:** a direct solve.

**Precision:** float32 on the device, with float64 defect correction on the host (the same idea as SPARTA's float32 factor refined in double). On buck at 0.4 mm:
- 46 CG iterations to a 1e-5 residual, which is 1e-4 K;
- the float32 + float64 solve lands within 9e-9 K of the float64 answer.

### Air flow (`voxel/flow.py`, `voxel/flow_kernels.py`, `voxel/conjugate.py`, `voxel/airdomain.py`, `voxel/turb.py`)

**Discretization:**
- staggered (MAC) grid; incompressible Navier–Stokes with Boussinesq buoyancy;
- QUICK advection, wall shear at blocked faces;
- incremental pressure projection, which makes the steady state exact;
- implicit z diffusion (Thomas), so the thin board-slab cells do not limit the time step;
- per-cell CFL.

**Pressure:** the pressure Poisson equation is the conduction operator (G = A/δ on open faces). It is solved by the same multigrid-CG on the device, 3–4 iterations per step.

**Boundaries:** KiTherm's kinds (inlet, outlet, slip, wall, open).

**Domain and coupling:**
- the air box follows `airbox.domain`'s margins;
- solid and air are one grid, so there is no tile loop;
- the mask's resistance sits in series on the masked solid–air faces;
- radiation leaves from the solid faces.

**Energy:** steady conjugate advection–diffusion. pyamg's AIR solver (built for advection) needs 17 iterations and 2.4 s, against 100 s for a direct solve at 116 k unknowns.

**Still air:** the flow is marched in windows with the temperature frozen. Each window ends with a steady energy solve, then θ is relaxed. This replaces marching the solid's thermal time constant (minutes) with flow steps (about 0.1 ms).

**Turbulence:** LVEL and wake-only LVEL.
- eddy viscosity from `kitherm.flow.lvel_nut`;
- wall distance from a distance transform of the solid mask;
- air conductivity k + ρc_p ν_t / 0.9.

## 4. Verification

### 4.1 Analytic series (KiTherm's analytic deck)

The deck's flux-channel series (Muzychka) is rebuilt in `voxel/analytic.py`. It reproduces all 26 tabulated values within 3e-4, and the deck's centre values within 2e-6.
- Stack A is 1.6 mm FR-4.
- Stack B is 1.4 mm FR-4 / 70 µm Cu / 0.2 mm FR-4. This and the source placements were recovered by fitting the series to the deck's tables.

**Stack A**, 13 cases, three grids (results/analytic.json):

| | Value |
|---|---|
| finest-grid error (about 0.5–2 M cells) | +0.02 … +0.74 % |
| observed order | 1.5–1.8 |
| Richardson-extrapolated error | ≤ 0.06 % |
| pass mark | ±0.5 % |
| energy balance | 1e-12 |

KiTherm's tets, for comparison: −1.3 … −0.0 % at a quarter of the default mesh.

**Stack B**, 13 cases, three grids:

| | Value |
|---|---|
| finest-grid error | +0.02 … +0.45 %, except the 2 mm square: +1.34 % |
| error ratio per refinement | 2.0–2.8, rising with refinement |
| three-grid observed order | 0.7–0.9: not yet asymptotic |
| energy balance | 1e-10 |

**Why stack B converges more slowly:**
- Under the source, heat crosses 0.2 mm of FR-4 into the 70 µm copper, so the gradients at the source edges are steep across a thin layer.
- The finest x-y cell, 0.1 mm, is still half that layer's thickness.
- Every case approaches the series from above, and the ratio of successive errors grows (6.99 → 3.46 → 1.34 % for the 2 mm square). The three-grid Richardson estimate therefore over-corrects, so it is not used for stack B.

The 2 mm square on stack B is the one case outside ±0.5 % at the finest grid. It needs cells below about 0.05 mm under a small source above a buried plane. KiTherm's tets grade towards such sources on their own.

### 4.2 Via cells (KiTherm's via_validation)

One via in a pitch × pitch cell of the board, 1 W into a 50 µm solder pad, the bottom held; R is the mean pad rise. The reference is the detailed-barrel Elmer run of `case_studies/via_validation` (`z_ref_L1`). Two voxel models:
- **k_eff column:** KiTherm's via model on voxels (drill-area fraction φ, kz = φ·k_eff + (1 − φ)·k_FR4, Maxwell-Garnett in-plane), as `raster.py` does on boards;
- **resolved barrel:** the plated annulus and its fill drawn with 10–20 µm cells.

All 16 cases of the sweep (error of R against the reference):

| Case | KiTherm fine tets | k_eff 0.2 mm | k_eff 0.1 mm | k_eff 0.05 mm | barrel 20 µm | barrel 10 µm |
|---|---|---|---|---|---|---|
| baseline (0.3 mm drill, 25 µm, 1 mm pitch) | +1.27 % | −2.15 % | −1.04 % | −0.23 % | +0.23 % | +0.55 % |
| drill 0.2 | +0.69 % | −1.26 % | −0.92 % | −0.28 % | +0.38 % | +0.67 % |
| drill 0.45 | +1.67 % | +2.62 % | −0.75 % | −0.51 % | −0.10 % | +0.25 % |
| drill 0.6 | +0.79 % | −1.90 % | −1.65 % | −1.54 % | −0.95 % | −0.63 % |
| plating 15 µm | +1.38 % | −2.35 % | −1.22 % | −0.55 % | −0.06 % | +0.44 % |
| plating 35 µm | +1.23 % | −1.81 % | −0.73 % | +0.20 % | +0.40 % | +0.73 % |
| pitch 0.8 | +1.17 % | −3.34 % | −1.19 % | −0.37 % | +0.17 % | +0.48 % |
| pitch 1.5 | +1.33 % | −0.20 % | −0.43 % | −0.11 % | +0.33 % | +0.57 % |
| pitch 2.5 | +1.19 % | −3.47 % | −0.33 % | −0.05 % | +0.30 % | +0.51 % |
| board 0.8 mm | +2.53 % | −2.46 % | −1.46 % | −0.29 % | +0.38 % | +1.02 % |
| copper 70 µm | +1.32 % | −2.83 % | −1.57 % | −0.71 % | +0.93 % | +1.57 % |
| fill epoxy | +1.26 % | −2.16 % | −1.05 % | −0.25 % | +0.23 % | +0.54 % |
| fill epoxy, k 3 | +1.26 % | −2.14 % | −1.04 % | −0.23 % | +0.20 % | +0.50 % |
| fill copper | −0.73 % | −1.50 % | −0.45 % | +1.06 % | +0.79 % | +0.99 % |
| 2 inner planes | +1.37 % | −4.29 % | −3.04 % | −1.98 % | +0.35 % | +1.25 % |
| 4 inner planes | +1.46 % | −6.50 % | −5.10 % | −3.78 % | +0.46 % | +1.98 % |

**Findings:**
- **k_eff column at 0.05 mm:** within ±0.75 % in 12 of 16 cases. The four outside are drill 0.6 (−1.5 %), fill copper (+1.1 %), 2 inner planes (−2.0 %) and 4 inner planes (−3.8 %). Each run is 4–47 k cells and takes under a second.
- **At coarser cells the column mostly reads low (too conductive).**
  - At 0.2 mm: −1.3 … −6.5 % in 14 of 16 cases. Drill 0.45 reads +2.6 % and pitch 1.5 −0.2 %, so the sign and size there depend on how the drill disk falls on the cells.
  - Without inner planes: within 1.6 % at 0.05 mm, and within 3.5 % at 0.1–0.2 mm (either sign at 0.2 mm).
- **Inner planes are the weak case.**
  - With 2–4 planes the column reads 2–4 % low at 0.05 mm, and 3–6.5 % low at 0.1–0.2 mm. The error falls slowly: 6.5 → 5.1 → 3.8 % for 4 planes.
  - In both voxel via models (`check_vias.py`), every copper plane is solid across the drill. The resolved barrel shares that treatment and reads high, not low. So the low reading comes from the homogenised column itself; the mechanism has not been found.
  - On boards, `raster.py` also keeps solid copper over the drill, but restores the via kz in an inner layer's clearance; the via cell does not test that case.
  - A run with the drill left open in the planes would separate the two effects.
- **The resolved barrel at 10 µm** is within ±1 % in 12 of 16 cases. It is still rising with refinement, though: by 0.3–1.5 points from 20 to 10 µm, most on the inner-plane, 70 µm copper and 0.8 mm board cases. Those values are not converged, and these runs cannot tell whether the reference is low there.
- **KiTherm's fine tets** read +0.7 … +2.5 % on all cases but fill copper (−0.7 %).
- **For boards:** a k_eff column at 0.1–0.2 mm cells carries a few-percent via error, and up to 6.5 % with stitched inner planes. Resolving the barrels themselves (10–20 µm) is affordable only for a via cell, not a whole board.

### 4.3 Buck DC-DC conduction against KiTherm

**KiTherm references:**
- default mesh: Q2 88.63, Q1 81.51, L4 79.09, U1 73.33 °C;
- mesh ×0.75 (4.19 M tets): +0.14 … +0.22 K;
- built-in copper instead of KiCad's export: within 0.01 K.

**Voxel, refined in x-y** (z grid: 1 cell per copper layer, dielectric cells ≤ 0.2 mm; the last two rows refine z too). Tier T1 freezes KiTherm's converged h; tier T2 runs the voxel solver's own natural-h loop.

| h | cells (active) | Q2 | Q1 | L4 | U1 | T1 time | T2 time (12 solves) |
|---|---|---|---|---|---|---|---|
| KiTherm, 2.69 M tets | | 88.63 | 81.51 | 79.09 | 73.33 | 471 s end to end | |
| 0.4 mm | 0.31 M (0.17 M) | 90.58 | 81.32 | 79.47 | 74.94 | 9 s | 21 s |
| 0.2 mm | 1.25 M (0.67 M) | 90.56 | 81.41 | 79.34 | 74.39 | 46 s | 130 s |
| 0.1 mm | 4.9 M (2.6 M) | 90.72 | 81.53 | 79.50 | 74.50 | 287 s | 809 s |
| 0.05 mm | 19.5 M (10.4 M) | 90.88 | 81.54 | 79.60 | 74.56 | 4040 s (GMG) | |
| 0.2 mm, z refined | 1.9 M (1.3 M) | 90.44 | 81.33 | 79.25 | 74.35 | 224 s | |
| 0.1 mm, z refined | 10.8 M (8.4 M) | 90.48 | 81.37 | 79.33 | 74.42 | 1111 s | |

"z refined" = 2 cells per copper layer and the dielectric cells halved (32 and 46 z planes instead of 21). Times are float64 on the 4-core container, including the rasterising: pyamg, except the 0.05 mm run (geometric multigrid, 5.7 GB peak).

**Findings:**
- **Grid convergence.**
  - **z fixed** (21 planes): from 0.2 to 0.05 mm, Q2 rises 90.56 → 90.72 → 90.88 °C, +0.16 K per halving with no sign of levelling off. From 0.4 to 0.2 mm it was flat (−0.02 K). This sequence is not converging.
  - **z refined as well** (0.2 mm with 32 planes, then 0.1 mm with 46): Q2 Tmax moves +0.03 K (90.44 → 90.48 °C) and Tmean +0.11 K. The other parts move by under 0.1 K.
  - So most of the x-y-only drift is tied to the coarse z grid. The mechanism has not been isolated: no run refines x-y on a fixed, refined z grid.
  - **Best estimate: Q2 ≈ 90.5 °C, uncertain by a few tenths of a kelvin.** Two grids give no observed order, and only one level of z refinement was tried. A third grid (0.05 mm with z refined, about 40 M cells) would bound it.
- **The voxel model settles about 1.8 K above KiTherm's default mesh on Q2 and 1.1 K above on U1.** Q1 and L4 agree within 0.3 K. KiTherm's own finer mesh moves only +0.14 … +0.22 K.
- **The voxel natural-h loop reproduces KiTherm's:** T2 is within 0.05 K of T1 at every h, in 3 natural-h iterations (32 % → 2.3 % → 0.3 %).
- **Where the difference sits** (per-body maxima, voxel 0.2 mm against KiTherm):
  - **The same in both:**
    - copper area per layer, within 2.5 %;
    - the via set (289 holes, same drills and spans);
    - Q2's attach area (23.1 mm²);
    - the body-to-attach drop (1.1 K) and the attach-to-copper drop (under 0.1 K);
    - the board-average surface temperatures (top copper 62.96 against 62.99 °C).
  - **Different:** every layer under Q2 is about 2 K hotter in the voxel model (F.Cu 89.4 against 87.5 °C, the bottom dielectric 86.4 against 84.8).
  - So the difference is the spreading resistance of the board around Q2, not the part or its contact.
- **Part of the gap is KiTherm's own mesh error, but two meshes cannot say how much.**
  - Linear tetrahedra are too stiff and read low; the analytic deck shows −1.3 … 0 %.
  - KiTherm's 0.75× mesh moved Q2 up by 0.22 K.
  - Extrapolated with the nominal size ratio 4/3: Q2 = 89.15 °C (order 2) to 89.5 °C (order 1).
  - The tet count rose only 1.56× (4.19 M against 2.69 M; a uniform 0.75 scale would give 2.37×), so the effective linear ratio is nearer 1.16. With that ratio: 89.5 °C (order 2) to 90.3 °C (order 1).
  - **So the model difference on Q2 is somewhere between about 0.2 and 1.3 K** (0.3–2 % of its 64 K rise).
- **Against the pre-set T1 criterion** (ΔTmax within the larger of 0.5 K and KiTherm's own mesh gap): against KiTherm's default mesh, Q1 and L4 pass, and U1 (+1.1 K) and Q2 (+1.8 K) do not. Against the extrapolated KiTherm, Q2 is borderline.
- **What is ruled out, and what is not:**
  - Copper areas match within 2.5 %, with slightly more copper on the voxel side.
  - The vias are unlikely to be the cause. In the via cells closest to the buck's (0.3 mm drill, with and without 2 inner planes), the k_eff column reads 1–4 % too conductive at 0.1–0.2 mm, which would make the voxel board cooler. Their effect on Q2 has not been measured directly (for example, both codes with vias off).
  - Whatever difference is left after KiTherm's mesh error is a difference between the models, in how heat spreads sideways through the thin copper and FR-4 around Q2. Neither code's verified discretisation error explains it, and it has not yet been located.

### 4.4 Air flow

- **Channel flow:** the exact discrete parabola, in float64 and in float32 with the device multigrid.
- **KiTherm check B:** a 1 W block on a board in a 2 m/s duct, half model.

| Grid | Cells | Block Tmax | Steps to settle | Time |
|---|---|---|---|---|
| KiTherm coupled, nominal | 410 k tets | 46.16 °C | | |
| KiTherm, uniform finer (check F) | 984 k tets | 46.67 °C | | |
| KiTherm, 0.12 mm cells on the block's faces (check H) | 723 k tets | 46.78 °C | | |
| KiTherm check F fit T∞ − c·h (not a firm reference, see below) | | about 47.8 °C | | |
| voxel 2 mm | 37 k | 50.45 °C | 2000 | 455 s |
| voxel 1 mm | 101 k | 49.25 °C | 2000 | 1272 s |
| voxel 0.5 mm | 325 k | 48.27 °C | 3500 | 9401 s |
| voxel 1 mm, 0.1 mm air cells on every z face | 212 k | 49.07 °C | 1500 | 3803 s |

The voxel grids' cells next to the solids (z, first air cell):

| Grid | Under the board | Board top, beside the block | Block top | Block sides (x-y) |
|---|---|---|---|---|
| 2 mm | 0.49 mm | 1.0 mm | 0.49 mm | 2 mm (y over the block 2.5 mm) |
| 1 mm | 0.49 mm | 1.0 mm | 0.49 mm | 1 mm |
| 0.5 mm | 0.49 mm | 0.5 mm | 0.49 mm | 0.5 mm |
| 1 mm, `--dz-wall 0.1` | 0.10 mm | 0.11 mm | 0.11 mm | 1 mm |

Notes:
- A run counts as settled when block Tmax changes by less than 0.02 K between checks 500 steps apart. The energy equation is solved, steady, on the flow frozen at each check. Settling took 3.6, 2.2 and 2.1 flow-throughs of the 200 mm duct (0.36, 0.22 and 0.21 s of flow time). Tmax overshoots its final value before settling from below: by 0.03 K at 2 mm and by 0.08 K at 0.5 mm (48.35 °C at step 1500).
- Each step's pressure Poisson solve takes 18, 19 and 27 AMG-CG iterations on the host (2, 1 and 0.5 mm; 43 with the 0.1 mm wall cells). In float64 on the CPU a flow step costs 0.23, 0.63 and 2.6 s; with the energy solves, 0.23, 0.64 and 2.7 s. The 0.5 mm run peaked at 1.1 GB.
- Outlet heat equals the 0.5 W input to within 1e-10 W on every grid.
- **Grid convergence: not shown.** The block cools by 1.21 K from 2 to 1 mm and by 0.98 K from 1 to 0.5 mm.
  - The three grids are not a systematic refinement, so no order or extrapolation can be taken from them. The y cells over the block go 2.5 → 1 → 0.5 mm. The z grid is identical at 2 and 1 mm, and the board-top air cells halve only in the last step. The air cells under the board and on the block top stay 0.49 mm on all three, and the far-field cells stay capped at 4 mm in x-y (about 2.6 mm in z).
  - Those fixed cells also mean that even a clean extrapolation of this sequence would tend to the fixed-wall-cell answer, not the continuum one.
  - The earlier first-order estimate of about 48.0 °C, from the two coarser grids, is withdrawn.
  - The board-top air cell (1 mm on the two coarser grids) is the coarsest cell on a heat-carrying face and a likely main cause of the falling Tmax. The laminar boundary layer on the block top is about 1.4 mm thick at its trailing edge (flat-plate estimate, Re about 1250 over 10 mm; the thermal layer about 1.6 mm; leading-edge separation ignored), so a 0.5 mm cell is about a third of it.
  - The run at 1 mm with `--dz-wall 0.1` puts a 0.1 mm first air cell on every z face of board and block (the x-y cells at the block's sides stay 1 mm). It reads 49.07 °C, only 0.18 K below the plain 1 mm grid (49.25 °C), with the same 0.5 W at the outlet. **So the z wall cells are not the main cause.** Most of the 0.98 K fall from 1 to 0.5 mm comes from the in-plane cells: the 1 mm cells on the block's sides and over it in y, and the board-top cell beside the block. The next useful run is 0.5 mm in x-y with `--dz-wall 0.1` (about 0.7 M cells, roughly 8 h on this CPU), which belongs on a GPU.
- **Against KiTherm:** KiTherm's own study says its 47.8 °C fit is not a firm reference. Uniform refinement mixes two opposite effects: cells on the part's faces raise Tmax, cells on the board around it lower it. KiTherm's meshes span 46.2–46.8 °C, and "the converged value may be higher still" (airflow_verification, check H; mesh uncertainty 3–7 % of the rise).
  - The 0.5 mm voxel result is 1.5 K above KiTherm's face-refined 46.78 °C (7 % of the rise) and 2.1 K above the nominal 46.16 °C.
  - KiTherm rises as its mesh is refined at the faces; the voxel result falls as its grid is refined. On current evidence the answer lies between about 46.8 and 48.3 °C.
- **Buck board in forced air** (KiTherm loop: Q2 74.46, Q1 67.15, L4 64.30, U1 59.41 °C, 17.6 min), with LVEL, and in still air (Q2 104.44 °C, 34 min): run on the Apple M4, see §5.2.

### 4.5 Kernels

Every fused kernel matches its eager PyTorch twin when the MSL source is compiled as C++ in the container, within float32 rounding (0 to 2e-7):
- multigrid: apply, zebra z-line, restrict, prolong;
- air flow: momentum right-hand side with every boundary kind, blocked faces, graded grids and a variable eddy viscosity; the implicit z solve.

The GPU runners repeat this comparison on the device before using the kernels.

## 5. Performance

### 5.1 Container CPU (the reference)

The 4-core cloud container, float64, everything included (rasterising, the natural-h loop of 4 linear solves). pyamg, except the 0.05 mm run (geometric multigrid).

**Buck conduction (tier T1):**

| h | z grid | cells | time | per million cells |
|---|---|---|---|---|
| 0.4 mm | stack-up | 0.31 M | 9 s | 27 s |
| 0.2 mm | stack-up | 1.25 M | 46 s | 37 s |
| 0.2 mm | refined | 1.90 M | 224 s | 118 s |
| 0.1 mm | stack-up | 4.92 M | 287 s | 58 s |
| 0.1 mm | refined | 10.8 M | 1111 s | 103 s |
| 0.05 mm | stack-up | 19.5 M | 4040 s | 208 s |
| KiTherm (Gmsh + SPARTA) | | 2.69 M tets | 471 s | |

The cost per cell rises with size and with z refinement: thinner z cells make the operator more anisotropic, and pyamg's setup grows. At 0.2 mm the voxel run already beats KiTherm end to end by 10×, because the 331 s of geometry and meshing disappear.

**Air flow (check B, 2 m/s):**

| h | cells | steps | time | per step |
|---|---|---|---|---|
| 2 mm | 37 k | 2000 | 455 s | 0.23 s |
| 1 mm | 101 k | 2000 | 1272 s | 0.63 s |
| 0.5 mm | 325 k | 3500 | 9401 s | 2.7 s |
| 1 mm, 0.1 mm wall cells | 212 k | 1500 | 3803 s | 2.5 s |

About 6–12 µs per cell per step, almost all in the pressure Poisson solve (18–27 AMG-CG iterations per step, 43 once the thin wall cells make the grid anisotropic). Air flow is the part a GPU must speed up: a buck board in air at 0.2 mm would be several million cells and hours on this CPU.

### 5.2 Apple M4 (10-core GPU, 16 GB, PyTorch 2.15 on MPS)

**Probe (M0):** `torch.mps.compile_shader` works. The fused MSL stencil runs at 46–78 GB/s (eager PyTorch 13–15 GB/s), the z-line Thomas solve at 56–99 GB/s, against a triad of 93 GB/s. A kernel launch costs 1.6 µs, an eager op 3.1–3.5 µs, a host sync about 160 µs. MLX 0.32 reaches about the same speed as the Metal kernels. Apple GPUs have no float64: every host-device copy casts in NumPy (`voxel/tdev.py`), and the defect correction stays on the host.

**Same machine, buck board, full case** (natural-convection loop and radiation, from the project file to the part temperatures):

| Method | Cells / elements | Time | Q2 °C |
|---|---|---|---|
| KiTherm (geometry + Gmsh + SPARTA) | 2.69 M tets | 202 s, 195 s (≈122 s geometry and mesh, ≈80 s solve) | 88.65 |
| KiTherm, solve only on the existing mesh | 2.69 M tets | 67 s (without the report) | 88.65 |
| voxel 0.4 mm, Metal kernels | 0.31 M | 5.0 s, 4.5 s | 90.59 |
| voxel 0.2 mm, Metal kernels | 1.25 M | 15.9 s, 15.8 s | 90.59 |
| voxel 0.2 mm, eager PyTorch on MPS | 1.25 M | 52.2 s | 90.59 |
| voxel 0.2 mm, M4 CPU (pyamg) | 1.25 M | 52.8 s | 90.59 |
| voxel 0.1 mm, Metal kernels | 4.92 M | 121 s | 90.75 |
| voxel 0.05 mm, Metal kernels | 19.5 M | 802 s | 90.91 |

- At 0.2 mm the voxel path is about 12× faster than a KiTherm build and about 4× faster than a KiTherm re-solve on an existing mesh. GPU and CPU agree to three decimals on all four parts.
- The gain comes from the fused kernels: eager PyTorch on the GPU is no faster than the CPU.
- 0.1 mm costs 7.6× the 0.2 mm time for 4× the cells: the float32 multigrid-CG needs 2,420 inner iterations against 1,035. Below 0.2 mm the cost grows faster than the answer moves (Q2 +0.3 K from 0.2 to 0.05 mm).
- The Q2 offset against KiTherm (about +2 K) is the same at every grid size (§4.3).

**Air flow on the M4** (float32, Metal kernels; `results/mac_m4/`):

| Case | Cells | Steps | M4 time | Per step | Result |
|---|---|---|---|---|---|
| Channel (exact parabola) | 64 k | 1630 | 34 s (eager 71 s) | 20 ms | within 0.25 % |
| Check B, 1 mm | 101 k | 18,000 | 524 s | 29 ms (CPU 630 ms) | 49.21 °C |
| Check B, 0.5 mm | 325 k | 9,000 | 658 s (CPU 9401 s) | 66 ms (CPU 2.7 s) | 48.33 °C |
| Buck 2 m/s laminar, 0.8 mm | 0.50 M | 18,420 | 12.3 min | 36 ms | Q2 77.8 °C, **not settled** (8–9 % flow change per check, capped at 3 flow-throughs) |
| Buck 2 m/s LVEL wake | 0.50 M | 27,410 | 20.4 min | 36 ms | Q2 74.9, Q1 64.9, L4 61.1, U1 58.3 °C, settled at 2.5 flow-throughs |
| Buck 2 m/s LVEL | 0.50 M | 21,885 | 16.4 min | 34 ms | Q2 73.9, Q1 63.8, L4 60.0, U1 57.2 °C, settled at 2 flow-throughs |
| Buck still air, 0.8 mm | 0.50 M | 24,813 | stopped at ~55 min | | Q2 102.5–103.9 °C over windows 5–10, **not settled** |

- Per flow step the M4 is 20–40× faster than the 4-core container. Check B ran more steps on the M4 (checks every 1500 steps, and its float32 Tmax needed more checks to settle within 0.02 K), so its wall-clock gain is 2.4× at 1 mm and 14× at 0.5 mm.
- **Laminar forced air over the buck board does not become steady** at 0.8 mm: the flow keeps changing by 8–9 % between checks with no trend (probably shedding behind the tall parts). KiTherm's steady laminar solver cannot show this. The LVEL runs settle. `run_forced` now takes `max_ft` and reports `settled`.
- **Still air** (windows of 0.1 s of flow, energy relaxed between them): the parts rose from 95 to 103.5 °C (Q2) over six windows and then swung by 1–1.5 K. Q2 lands 0.5–2 K under KiTherm's 104.44 °C; Q1, L4 and U1 sit 3.5–5.5 K under (KiTherm 97.11, 95.23, 87.90). Half of each window is the steady energy solve on one CPU core (about 2.5 min per window): it belongs on the GPU. A time average over the swinging windows is the next step.

**Same Mac, every case, both methods** (`results/mac_m4/kitherm_air_20261212.json`; KiTherm's air runs reuse the 122 s board mesh, added back for "from scratch"):

| Case | KiTherm from scratch | KiTherm, mesh ready | Voxel GPU | Faster |
|---|---|---|---|---|
| Conduction (natural convection) | ≈200 s | 67 s | 15.9 s (0.2 mm) | voxel ≈12× |
| 2 m/s laminar | ≈520 s | 398 s | 738 s, not settled | KiTherm 1.4× |
| 2 m/s LVEL | ≈535 s | 413 s | 982 s | KiTherm 1.8× |
| 2 m/s LVEL wake | no result (flow stalled at 1.9 %, stopped at 148 s) | | 1222 s | only voxel finished |
| Still air | ≈746 s | 624 s | > 3300 s, not settled | KiTherm ≥ 4× |

Temperatures, KiTherm / voxel (°C):

| Case | Q2 | Q1 | L4 | U1 |
|---|---|---|---|---|
| Conduction | 88.7 / 90.6 | 81.5 / 81.4 | 79.1 / 79.4 | 73.3 / 74.4 |
| 2 m/s laminar (voxel not settled) | 74.4 / 77.8 | 67.1 / 67.6 | 64.3 / 63.9 | 59.4 / 60.9 |
| 2 m/s LVEL | 69.6 / 73.9 | 62.3 / 63.8 | 59.6 / 60.0 | 54.5 / 57.2 |
| 2 m/s LVEL wake | – / 74.9 | – / 64.9 | – / 61.1 | – / 58.3 |
| Still air (voxel range) | 104.4 / 102.5–103.9 | 97.1 / 92.2–93.6 | 95.2 / 89.6–91.0 | 87.9 / 83.4–84.5 |

- KiTherm solves for the steady flow directly (a few pseudo-time steps per round); the voxel solver marches the air through physical time, about 20,000 steps per case. That, not the hardware, is why KiTherm wins every air case it finishes.
- Q2 and U1 read hotter in the voxel model in every case but still air, conduction included, so most of that offset sits in the board model, not in the air.
- Neither model is checked against a measured board here; a gap does not say which is right.

### 5.3 CUDA (Colab)

*Pending:* the Colab notebook.

### 5.4 Steady air solver (Apple M4)

The time-marching air solver lost every air case to KiTherm (§5.2) because it marched about 20,000 physical time steps. A steady solver (SIMPLEC-type: implicit upwind momentum with QUICK deferred correction, a pressure correction scaled by the momentum diagonal, LVEL updates, Boussinesq buoyancy with the air temperature fed back every 20 iterations) was built and run on the Mac on 12 Dec (`results/mac_m4/steady_20261212.json`; the code comes in a later commit).

| Buck, 0.8 mm air grid | KiTherm (incl. 122 s mesh) | Steady voxel | Q2 KiTherm / voxel °C | U1 KiTherm / voxel °C |
|---|---|---|---|---|
| 2 m/s laminar | 520 s | 73 s | 74.4 / 77.1 ± 0.3 | 59.4 / 60.2 |
| 2 m/s LVEL | 535 s | 32 s | 69.6 / 73.9 | 54.5 / 57.2 |
| 2 m/s LVEL wake | no result | 57 s | – / 75.0 | – |
| Still air (buoyancy) | 746 s | 87 s | 104.4 / 108.0 | 87.9 / 89.6 |
| 0.3 m/s, buoyancy | 537 s | 83 s | 93.9 / 98.8 | 78.4 / 81.7 |

- All cases without obstacles settle; heat balances close at 3.500 W; LVEL Q2 moves less than 0.02 K across three step sizes. Check B 49.2 °C (1 mm, 15 s) and 48.2 °C (0.5 mm, 63 s); channel within 0.25 %.
- **Obstacles** (KiTherm's boxes: C1, J1, J2, L2 on top, L3 below): LVEL Q2 73.91 → 73.99 °C (63 s); laminar 77.1 → 75.0 ± 0.8 °C (102 s). Neither run is flagged settled; the parts hold within 0.04 K.
- **Buoyancy** at 0.3 m/s on the flat board: Q2 98.8 °C on, 99.4 °C off (same air box). Switching buoyancy in a project also resizes the air box (KiTherm's rule): with the smaller box and buoyancy off Q2 reads 98.6 °C.

### 5.5 The Q2 gap

Buck with no tracks, zones or vias (pads kept), natural convection and radiation, 4-core container (`results/q2gap_nocu.json`, `fig_q2gap.png`):

| Run | Q2 °C | U1 °C |
|---|---|---|
| KiTherm uniform mesh (1.72 M tets) | 298.08 | 146.38 |
| KiTherm adaptive, converged (4 passes, 0.81 M tets) | 299.97 | 147.48 |
| voxel 0.2 mm, board cells up to 0.2 mm thick | 305.54 | 152.74 |
| voxel 0.2 mm, board cells up to 0.05 mm thick | 304.33 | 152.03 |

- Without copper or vias the gap stays, so it is not the copper or via rasterisation. The solder contact areas match (Q2 23.10 / 23.1 mm², U1 7.69 / 7.63), and so do the materials and the surface heat losses (within 2 %).
- KiTherm's uniform mesh reads low (as the adaptive study in the kitherm skill found, about 3 % of the rise), and the voxel model's thick board cells read high. What remains, 4.3 K on a 275 K rise (1.6 %), is within how far each code still moves with its grid (KiTherm's error indicator is still about 14 % near the parts; voxel Q2 rises with in-plane refinement).
- In air the gap is larger (Q2 +5 K at 0.3 m/s). The 0.8 mm air grid is the next suspect; a 0.4 mm run is under way.

### 5.6 Q2 as a real part, native solver, thinner cells in air (Apple M4)

Run on the Mac on 12 Dec (`results/mac_m4/step_part_native_air_20261212.json`).

**Q2 from its STEP model** (`voxel_gpu_part.py`): moulding, lead frame and pads from KiCad's `TDSON-8-1.step`, plus KiTherm's default die (2.65 × 2.06 × 0.25 mm, not the real one) and 25 µm die attach. Q1, L4 and U1 are boxes. Conduction, natural convection and radiation; Tmax in °C:

| Run | Q2 die | Q1 | L4 | U1 | Total |
|---|---|---|---|---|---|
| KiTherm adaptive, 3 passes, converged (2.18 M tets) | 88.96 | 80.47 | 78.86 | 73.61 | 478 s |
| voxel 0.4 mm, 0.1 mm tall in the parts | 90.08 | 80.83 | 79.04 | 74.72 | 8 s |
| voxel 0.2 mm, 0.1 mm tall | 89.87 | 80.70 | 79.15 | 74.25 | 34 s |
| voxel 0.2 mm, 0.05 mm tall | 89.86 | 80.69 | 79.14 | 74.25 | 59 s |
| voxel 0.1 mm, 0.1 mm tall | 89.75 | 80.82 | 79.16 | 74.16 | 283 s |

- At 0.2 mm the die is 0.9 °C hotter than KiTherm's (pass mark 1 °C). KiTherm expects further passes to add about 0.07 °C.
- KiTherm's 478 s covers four meshes and solves; its last mesh and solve took 137 s.
- The solids' volumes at 0.2 mm are within about 1 % of the model; the 25 µm die attach is 3 % over.

**Native Metal solver** (`voxel/native.py`) against the PyTorch path, all parts as boxes: temperatures agree within 2e-10 °C; 3.1 s against 3.7 s at 0.4 mm, 11.9 against 13.6–13.8 s at 0.2 mm, and 32.4 against 36.3 s at 0.2 mm with 0.1 mm tall part cells.

**Air with 0.1 mm tall cells in the parts** (0.8 mm grid, boxes; `--dz-part 0.1`). "Default" is the copper-corrected run with 0.5 mm tall cells (`steady_runs_20261212.json`), which replaces the voxel figures in §5.4:

| Q2 °C | Default | 0.1 mm tall | KiTherm | Time |
|---|---|---|---|---|
| 2 m/s LVEL | 72.48 | 71.76 | 69.57 | 80 s |
| 2 m/s laminar | 75.68 ± 0.32 | 75.58 ± 1.25 (swaying) | 74.43 | 155 s |
| 0.3 m/s, buoyancy | 97.02 | 97.08 | 93.85 | 102 s |
| Still air | 106.30 | 106.41 | 104.43 | 124 s |

Only the LVEL case gains from thinner part cells; the rest of the air gap is open. KiTherm's board mesh was not refined for its air runs.

### Caveats

1. Still air uses a new open-side rule (outside = still room, fixed pressure): the earlier rule diverged in the steady solver. Its effect on the temperatures is not measured.
2. "Not settled" can be a step-size artefact; laminar 2 m/s is reported as mean ± range; runs with obstacles are not flagged settled.
3. The air-case gap (above) is open.
4. No buck run on an air grid finer than 0.8 mm yet.
5. Buoyancy is checked only on the flat board at 0.3 m/s, and is off in the 2 m/s runs.
6. The steady solver's kernel tests ran on the Mac without pytest; the full tests run in the cloud after it is committed.

## 6. Recommendation

**Offer the voxel method alongside the mesh method** (decided with Sam, 12 Dec): the user picks mesh or voxel for each project at setup, and both stay supported. The voxel method runs on the GPU only (Metal now, CUDA later), without PyTorch.

- **Conduction:** about 12× faster from project file to result on the same Mac, with no geometry or mesher, so a design change costs seconds. It agrees with KiTherm within the grid uncertainty of both (§5.5).
- **Air flow:** with the steady solver, 5–17× faster than KiTherm on every case, in one conjugate domain (no tile loop, no air mesh), and it finishes the LVEL wake case KiTherm stalls on.
- **Thin layers** are represented exactly; vias as columns within about 1 % (§4.2).

Before the voxel method covers every project feature:
- close or explain the air-case gap (air grid refinement);
- STEP part models on more parts (Q2 done, §5.6), and in the air solver;
- graded cells near fine-pitch parts and thermal-relief spokes (staircasing, features under 2 cells);
- CUDA timings (Colab notebook ready);
- solder mask settings and thermal interface layers checked against the mesh method;
- measured boards (AN-1520);
- the method choice in the app.

What it gives up, as before:

- **Staircasing** of curved and rotated outlines, and features narrower than about 2 cells: thermal-relief spokes, fine-pitch pads. In-plane cells must come down towards 0.1 mm near small parts.
- **Vias become columns:** within about 1 % (§4.2).
- **STEP part models** are voxelised too; tested on one part so far (§5.6).
- **A tensor grid spreads fine cells in bands** across the board and air: about 50× more unknowns than KiTherm's adaptive tets in the air.
