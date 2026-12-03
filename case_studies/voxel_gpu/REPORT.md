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
- heat sources as KiTherm's box model (`Footprint.box_board`, attach on the pads, power by volume).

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

**Stack B:** *pending.*

### 4.2 Via cells (KiTherm's via_validation)

| Via model | Error against the detailed-barrel reference |
|---|---|
| KiTherm's k_eff via, as a voxel column (0.1 mm) | −1.0 % |
| the real plated barrel resolved at 20 µm | +0.23 % |
| KiTherm's own fine-tet result, for comparison | +1.3 % |

Baseline cell shown. The 16-case sweep is *pending*.

### 4.3 Buck DC-DC conduction against KiTherm

**KiTherm references:**
- default mesh: Q2 88.63, Q1 81.51, L4 79.09, U1 73.33 °C;
- mesh ×0.75 (4.19 M tets): +0.15 … +0.23 K;
- built-in copper instead of KiCad's export: within 0.01 K.

**Voxel, 0.4 mm, with KiTherm's converged h frozen (tier T1):** Q2 90.58, Q1 81.32, L4 79.47, U1 74.94 °C.
- The board surfaces match KiTherm closely: top copper mean 62.98 vs 62.99 °C.
- The remainder is in the parts' contact path at this cell size.

**Refinement 0.4 / 0.2 / 0.1 / 0.05 mm, z refinement, and tier T2:** *pending.*

### 4.4 Air flow

- **Channel flow:** the exact discrete parabola, in float64 and in float32 with the device multigrid.
- **KiTherm check B** (1 W block on a board in a 2 m/s duct; KiTherm coupled 46.16 °C, extrapolated 47.8): *pending.*
- **Buck board in forced air** (KiTherm loop: Q2 74.46, Q1 67.15, L4 64.30, U1 59.41 °C, 17.6 min), with LVEL, and in still air (Q2 104.44 °C, 34 min): *pending GPU runs.*

### 4.5 Kernels

Every fused kernel matches its eager PyTorch twin when the MSL source is compiled as C++ in the container, within float32 rounding (0 to 2e-7):
- multigrid: apply, zebra z-line, restrict, prolong;
- air flow: momentum right-hand side with every boundary kind, blocked faces, graded grids and a variable eddy viscosity; the implicit z solve.

The GPU runners repeat this comparison on the device before using the kernels.

## 5. Performance

*Pending:* the Mac probe (M0), the Mac conduction and air-flow runners, and the Colab notebook.

## 6. Recommendation

*Pending the GPU measurements.* Two judgments can be made already:

**Where a voxel path should win:**
- **No meshing at all:** rasterising takes about 1 s against KiTherm's 150 s of geometry and 181 s of meshing. A design change (moving a part, changing power) costs a rasterise, not a rebuild.
- **Air flow without the tile loop or an air mesh.**
- **Thin layers** are represented exactly.

**What it gives up:**
- **Staircasing** of curved and rotated outlines, and features narrower than about 2 cells: thermal-relief spokes, fine-pitch pads. In-plane cells must come down towards 0.1 mm near small parts.
- **Vias become columns:** within about 1 % (§4.2).
- **STEP part models** need a separate voxelisation; boxes only so far.
- **A tensor grid spreads fine cells in bands** across the board and air: about 50× more unknowns than KiTherm's adaptive tets in the air.
