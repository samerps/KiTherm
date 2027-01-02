# kitherm/voxel: the voxel method, for the people working on it

The user-facing description is in `kitherm/README.md` (*Voxel method
(experimental)*). This note is the hand-off for the work that follows
phase 2 of the plan ("Plan: adding the voxel solver alongside the mesh
solver", Dec 2026): what is here, how it fits together, how to run it on a
Mac, and what each next phase starts from.

## Decisions it follows

- The voxel method sits **alongside** the mesh method; each project picks
  one (`"method": "voxel"`), existing projects stay on the mesh method.
- Metal and CUDA (through CuPy) for GPUs; OpenCL for CPUs and GPUs.
  **No PyTorch**. The C++ shim (`msl_host.py`) is retained for kernel tests.
  Production CPU solves use the OpenCL runtime.
- Offered in *Board › Method* for every project since 0.4.0 (it was behind
  *Settings › Experimental* until the measured-board checks,
  `case_studies/voxel_studies`).
- A feature the voxel method cannot do stops the run with a message; it is
  never simplified quietly (`__init__.unsupported`, `__init__.notes`).

CUDA is selected with `KITHERM_VOXEL_BACKEND=cuda`. It requires an NVIDIA
GPU, a compatible CUDA driver, and CuPy (install the `voxel-cuda` project
extra in a source checkout). Board, airflow, and coupled energy kernels
compile on first use through NVRTC. Airflow uses host-side setup for the
grid and energy coefficients, while flow and energy iterations run on the
GPU.

## Module layout

| Module | What it does |
|---|---|
| `__init__.py` | `VoxelUnavailable`, `available()`, `unsupported(proj)` (refusals), `notes(proj)` (differences shown with the results) |
| `grid.py` | rectilinear grids: face lines in x, y, z (metres) |
| `raster.local_lines`, `raster._refine_zones` | local refinement: `cell_part_mm` cells under each heat source (+ `margin_mm`), its pad edges as grid lines, growing by `grading` per cell up to `cell_mm`; `raster._span`: part cells growing in z away from flat faces up to `dz_part_max_mm` |
| `raster.py` | the project onto the grid: KiTherm's own board reader, copper fractions and sub-row face conductances (`G_over`), vias as k_eff columns (`via_conductivities`: the mesh method's k per via group), parts as boxes or STEP solids (`partgrid.py`), z planes on the stack-up |
| `partgrid.py` | a part's STEP model (tessellated) into cells: s x s sub-cells per cell, the later solid winning where solids overlap (the mesh method's fragment order; the added die and attach last), mixed cells blending their materials like the copper, the die's heat by sub-cell share; roles and materials from the Part models step |
| `fv.py` | cell-centred finite volumes: `Model`, `Faces` (with per-face `dirs`), `boundary_faces`, `assemble` (fixed / conv / flux), `energy_balance` |
| `surfaces.py` | boundary faces into KiTherm's surface groups (`top_cu`, `bottom_bare`, `edges`, `src_<ref>_top`, ...), the mask split (`*_open`), and the boundary parts from `elmer.bc_parts` |
| `mg.py` | geometric multigrid set-up on the host: 2 x 2 aggregation in x-y, Galerkin coarse levels, coarsest level factorised (SciPy) |
| `linalg.py` | `ZLine` (the z-column pivots the GPU smoother uses), `direct_solve` (reference, tests only) |
| `msl.py` | every GPU kernel, in Metal Shading Language: `MSL_MG` (7-point apply, zebra z-line Gauss-Seidel, restriction, prolongation), `MSL_CG` (vector ops, two-pass dots, CG scalars on the device) |
| `metal.py` | Metal from plain Python: ctypes onto macOS's Metal and Objective-C runtime libraries (`objc_msgSend` cast per method signature), shared-storage buffers, autorelease pools; no PyObjC, nothing to install |
| `native.py` | the GPU solve: `MetalBackend` (on `metal.py`, shared-storage buffers viewed as NumPy), `ShimBackend` (tests), `backend()` (cached; `KITHERM_VOXEL_BACKEND`), `NativeGMG`, `solve_refined_native` (float32 MG-CG on the device + float64 defect correction on the host) |
| `msl_host.py` | compiles the MSL as C++ for the shim |
| `solve.py` | `solve_project` (natural-convection and radiation loops, KiTherm's rules), `results` (results.json in the mesh method's shape), `run(proj, case)` |
| `gridview.py` | the app's Voxel grid step: `describe(proj)` (grid lines, levels, parts, sizes, via k; with the air simulated the air run's grid from `airdomain.air_raster` + `air.grid_args`, its air and blocked cells and obstacles) and `plane(proj, ax, index, key)` (cell classes on one plane; `{stale}` if the project or board file changed since the grid with that key), from the same `raster.build` the solve uses, cached by project content and `project.board_stamp`; `stamp(proj)` (key and board stamp, no grid made) |
| `case.py` | the case folder (`case.json`, `results.json`, `voxel.npz`, `grid.vtr`, with air also `air.npz`) and `VoxelCase`, which answers the server's view calls: `surface3d` (with air: each face's own h), `surface_view`, `slice_view`, `probe`, `probe_surface`, `analyse`, `air_payload` (the Results step's air sections) |
| `msl_flow.py` | the air's GPU kernels, in MSL: momentum residual (QUICK advection, wall shear, buoyancy), coefficients, the z-line momentum solve, boundary rules (inlet, outlet, slip, wall, still-room open sides), divergence and correction, local time step, LVEL (`lvel_nut`), and the non-symmetric 7-point energy system (`apply_ns`, `resid_ns`, `zline_ns`, Gram-Schmidt dots) |
| `flowsolve.py` | `SteadyFlow` (SIMPLEC with a local pseudo-time step; the pressure correction by `PoissonGMG`, MG-CG on `native.py`), `Turbulence` (LVEL / wake-only LVEL every 10 iterations; the wall distance once on the host) |
| `energy.py` | the conjugate energy (board, parts and air in one grid): couplings on the host, `DevMG7` (multigrid V-cycle for the non-symmetric system), `FGMRES`, `solve7` (float64 defect correction around float32 device FGMRES), `steady_energy` (with the radiation Newton loop) |
| `airdomain.py` | the air box around the board (KiTherm's rules: `airbox.settings`), the grid through it, obstacles (blocked cells), face conductances with the mask in series, open-face radiation |
| `turb.py` | the wall distance for LVEL |
| `studies.py` | the studies and post-processing on a voxel case (`kitherm.analysis` calls them): `Units` (the case linearised at its temperatures, one operator and one multigrid set-up, a field with no power and one per source at 1 W), `coupling`, `network` / `network_of` (heat between cell sets from the face conductances), `heatpaths`, `surface_cells` (components), `compare_faces` / `face_map` (compare, also against a mesh case), `case_grid` (a case's own grid settings) |
| `refine.py` | the grid check: finer grids (× `grid_factor`) until every Tmax settles, by `kitherm.adapt`'s rule; `results.json` gets `adapt` (kind `grid`). `check`: one cell size at × 1.5, × 1, × 0.75 (*Check this cell size*, `kitherm grid --check`), reporting the change to the finer grid; `results.json` gets `grid_check` |
| `autosize.py` | the automatic in-plane cell size (`cell_mm: "auto"`): copper bottleneck next to each source (`bottleneck`, an opening on a 20 µm raster) / 2.5, source size / 16, nice sizes, the GPU cell budget (`gpu_cells`: 60 % of Metal's working set, 400 B a cell); `choose` (cached), `features`, `brief` |
| `raster.layout`, `raster.grid_counter` | the grid's lines without rasterising (`build` uses `layout`); `grid_counter(proj)(cell_mm)` counts the cells of any size, for the budget |
| `blender.py` | the Blender viewer's `view.npz` from a voxel case: five tetrahedra per cell, node temperatures, the case's surface groups |
| `air.py` | the air run: `solve_air` (iterate the flow, solve the temperatures every `check_every` iterations, `Settle`), `face_heat`, `results` (results.json with `airflow` for the Results step), `write`, `run`, and `box_info` (the Airflow card before any run) |

## How it is wired in

- `project.method(proj)`, `project.METHODS`; `project.validate` adds
  `voxel.unsupported` for voxel projects.
- CLI (`kitherm/__main__.py`): `--method` overrides the project's method;
  `build` does nothing for voxel; `solve` / `run` call
  `cmd_solve_voxel` -> `voxel.solve.run`; `report` uses
  `results.open_case`, which returns a `VoxelCase` when `voxel.npz` exists.
- App: `server.api_run` sends voxel projects to `solve` + `report` (no
  mesh stage); `server.get_case` and `api_result` read `voxel.npz`;
  `analysis.solve_stamp` too; `api_voxel_grid` (the Grid step; `stamp`
  and plane `key`), `api_board` (the board again after a save in KiCad) and
  `environment()["voxel"]` (`voxel.gpu_info()`: the GPU's name).
- `web/app.js`: `isVoxel()`, `applyMethod()` (the `voxel` class on
  `<body>`: `.meshonly` controls hide, `.voxelonly` ones show; step 7
  is named *Voxel grid*), `renderMethod()` (Board › Method card),
  `offInUse`, the Solve step (no engine / tolerance / adaptive rows, only
  the general study, *Run on the GPU*), the airflow card (still air and
  fan: the voxel card, `renderAirCardVoxel`, no quick or saved-h method), Materials (copper source and region greyed), the Results
  cards (*Grid*, *Solver*) and Blender button; `web/gridview.js`: the
  Voxel grid step (cell sizes, grid size, one plane view with x / y / z
  buttons, KT_ZOOM zoom, and an isometric `createViewer` view with the
  three planes);
  `web/analysis_ui.js`: post-processing replaced by a note on voxel cases.
- Settings: no switch (an old settings.json `features.voxel_method` is
  ignored). A voxel project's air needs no experimental switch (the mesh method's `airflow_simulation` and
  `buoyancy` do not apply).
- Air: `solve.run` sends a project with `airflow.enabled` to `air.run`;
  `server.api_airbox` asks `air.box_info` for voxel projects (there is no
  model.json); `server.api_air3d` reads `air.npz` through
  `VoxelCase.air_payload`; `api_result` sets `air_view`, `air_obstacles`
  and `air_parts` from the results. `web/app.js`: `renderAirCardVoxel`,
  `airAdviceVoxel`, `renderAirResultVoxel`.

## Air flow (phase 6)

Board, parts and a box of air around them are one grid; flow and energy
run on the GPU. There is no air mesh and no board-air tile loop: the heat
crosses from a solid cell into the air cell next to it. Ported from the
study's PyTorch solver (`case_studies/voxel_gpu/voxel/steady.py`,
`op7.py`) and checked against it (`tests/test_voxel_air.py`: ten flow
iterations within 1e-3; in the port, forced and still air matched to
float32 round-off, LVEL to 4e-7, the energy to 1e-8 K).

- Flow: SIMPLEC, steady, with a local pseudo-time step
  (tau = cfl / rate; cfl 5, or 2 with buoyancy and a speed floor of
  0.5 m/s in the rate), QUICK advection, zebra z-line momentum solves,
  pressure correction by MG-CG. Boundaries: inlet (speed or CFM over the
  box's inlet face), outlet, slip or wall (Box walls), and for still air
  every far side open to a still room (pressure fixed).
- Turbulence: laminar (the default, "auto"), LVEL or wake-only LVEL
  (Spalding's wall law per cell; turbulent Prandtl 0.9), as the mesh
  method's SPARTA flow.
- Energy: every `check_every` iterations (20) on the current flow; with
  buoyancy the air temperature drives the flow (Boussinesq), relaxed 0.5.
- Stops: *settled* (the parts' temperatures within 0.1 K over 4 checks,
  their trend under 0.1 K over the next 10 checks, and the momentum
  residual below 3e-3), *swaying* (an unsteady wake: the residual stalls,
  the mean over 8 checks stops moving and the temperatures go up and down,
  not one way; the results are the means, `band_K` the half range), otherwise `FlowNotSettled` after
  `max_iterations` (1000), with no results.
- Settings (project `"voxel"`): `air_cell_mm` 0.8 (in-plane cells near the
  board; they grow to 4 mm, ratio 1.15), `air_dz_part_mm` 0.5,
  `air_dz_wall_mm` (0: as the cell), `max_iterations`, `check_every`.
- Fixed-temperature and heat-flux boundaries keep their faces with the air
  (`airdomain.held_faces`, as the mesh method's airflow): no air across
  them, no radiation; a fixed temperature through interface layers or the
  mask reaches the cell centre through A / (r_half + R″). The quick and
  saved-h methods are mesh-method only: a voxel project always simulates
  the air.
- The solder mask's t/k goes in series only on faces between a solid cell
  and air (per face, from `Faces.dirs`), never between two solid cells.

Caveats still open (the study's, REPORT 5.4-5.5):

1. Against the mesh method's airflow simulation, the buck's Q2 reads
   −0.7 to +1.1 K and U1 −0.8 to +1.4 K, but Q1 and L4 read 1.0-2.9 K
   cooler (case_studies/voxel_air, after phase 3's mask fix; 1.3-3.2 K
   hotter for Q2 before it). Not explained yet.
2. Laminar 2 m/s past the buck's tall parts never settles (shedding): it
   ends *swaying*, mean ± range. "Unsettled" can also be a step-size
   artefact (try a smaller cfl).
3. Still air uses the open-side rule above. A box about twice as far out
   on every side moved the buck's parts by 0.01 K (case_studies/voxel_air),
   so the sides are far enough; it was not compared with the mesh method's
   closed box.
4. Air cells: 0.4 mm instead of 0.8 mm in the board's plane moved the
   buck's parts by at most 0.5 K (LVEL 2 m/s, still air, 0.3 m/s); z was
   not refined in those checks.
5. Buoyancy with a fan was checked on the flat board at 0.3 m/s only.
6. Before the trend check, the M4 still-air run (case_studies/voxel_air)
   stopped while Q2 still crept 0.03 K per check.
7. Turning buoyancy on also makes the box taller (KiTherm's rule), so the
   two runs differ in more than buoyancy.

## Running it on a Mac

```
git clone https://github.com/samerps/KiTherm && cd KiTherm
/opt/homebrew/bin/python3 -m venv ~/voxel-venv && source ~/voxel-venv/bin/activate   # Python 3.10+: Homebrew's, not macOS's 3.9
pip install -e .                                                 # numpy + scipy; Metal needs nothing extra
python -m kitherm run examples/buck_dcdc/buck_dcdc.thermal.json --method voxel --case voxel
python -m pytest tests/test_voxel_method.py -q                   # the shim tests; Metal is checked by the run above
```

The first run compiles the kernels (a second or two). One GPU run at a time
on a 16 GB Mac.

## Tests

`tests/test_voxel_air.py`: channel flow against the parabola, LVEL against
`kitherm.flow.lvel_nut`, the energy against a direct solve and its
balance, and the buck at 2 m/s with LVEL on 3 mm air cells end to end
(about 20 s on the shim).

`tests/test_voxel_method.py`: the native MG-CG (shim) against a direct
solve; the message without a GPU; refused features; the buck board end to
end on a 1 mm grid (shim): energy balance, part temperatures, every case
file and every view.

`tests/test_voxel_gpu.py`: the checks that came from the feasibility study,
on this package (shim): the analytic flux-channel series, the exact 1D case
and a small source within the grid error, the via k_eff column against the
detailed barrel, the MG-CG with inactive cells, and a turned STEP part on the
grid.

`case_studies/voxel_gpu` is a frozen archive of the study (its PyTorch
kernels and air-flow solvers included). Nothing in `kitherm` or `tests`
imports it. Its own checks, among them these flow kernels against the
study's PyTorch solver, run by hand: `python -m pytest
case_studies/voxel_gpu/test_study.py` (needs PyTorch and pyamg).

## What the next phases start from

- **Phase 3, boundary-condition parity** (with solder mask and TIM):
  `solve.solve_project` already takes every boundary part from
  `elmer.bc_parts`, fixed temperatures, convection with the mask in series,
  interface layers as a conductance (`via_interface`) and heat flux. To
  check against the mesh method: the cold-plate buck and its interface table,
  `masked: none`, per-via tenting, `geometry.solder_mask: none`, the
  vertical board. The KiCad copper source (`copper_source: "kicad"`) is
  still read by the built-in reader (`notes()` says so).
- **Phases 4-5, STEP parts and local refinement**: done in
  `partgrid.fill_part` (overlap order, mixed cells) and
  `raster.local_lines` / `_span` (graded grids); checked in
  `case_studies/voxel_parts` against the TO-247, DPAK and TO-220 studies,
  a thermal-relief spokes board, a QFN-32 thermal pad board and the buck
  with four STEP parts. Per-solid results come from
  `Raster.sources[ref]["solids"]` and carry the solids' names. With no
  copper under a part, `raster._fill_gap` fills the copper layer's height
  under its attach. Packages 1.6-3.2 % above the mesh method at 0.2 mm
  (1.2-2.1 % local), buck 1.8-2.8 %. The phase 5 1 % gate is not met as
  written: the mesh method's per-part sizes and adaptive mesh leave its
  answer 1-4 % low, and refined from both sides the two are 1.2-2.1 % apart
  and still closing (`case_studies/voxel_parts/README.md`).
- **Phase 6, air flow**: done (above, *Air flow*); the caveats stay open.
- **Phase 7, everything that uses the solve**: done for conduction cases
  (`studies.py`, `refine.py`, `blender.py`; `kitherm.analysis` sends a voxel
  case there; `tests/test_voxel_studies.py`; checked against the mesh
  method in `case_studies/voxel_studies`). With the air simulated only the
  general study runs (board, parts and air together are not linear in the
  powers); the grid check does not refine the air yet.
- **Automatic cell size**: done (`autosize.py`, the Voxel grid step's
  *auto* box and *Check this cell size*, `kitherm grid`;
  `tests/test_voxel_autosize.py`). Calibrated on 12 boards on the M4: within
  1.7 % of the finest grids (fixed 0.2 mm: up to 4.8 %)
  (`case_studies/voxel_autosize`).

## Studies on the grid (phase 7)

- **Unit solves** (`studies.Units`): the project with every source at
  1 W goes through `solve.solve_project` with `frozen_h` (the case's
  natural h, case.json `natural_h`) and `rad_lin` (each face's solved
  temperature: radiation as h_rad = eps sigma (Tf^2 + Ta^2)(Tf + Ta), the
  secant through the case, so the problem is linear and exact there). The
  operator is assembled once, one `NativeGMG` set up once
  (`solve_refined_native(gmg=...)`), and solved for the boundaries alone
  (T0) and for each source's heat cells at 1 W. On the two-pad board and
  the buck the superposed fields rebuild the case within 1e-6 K.
- **Network**: the heat from a part into its solder, the solder into the
  board and the part straight into the board is the sum of
  G (theta_a - theta_b) over the faces between those cell sets (exact);
  the face temperature is interpolated with the two half-cell
  resistances. Junction = the hottest heat cell.
- **Heat paths**: the z faces of each dielectric layer (its bottom, its
  top, and between its cells), averaged; a cell holding part of a via
  gives the via (kz - k_resin) / kz of its heat.
- A case solved with the grid check keeps its finer grid in case.json; the
  studies read the grid from there (`studies.case_grid`), so they solve on
  the grid the case was solved on.

## OpenCL CPU and GPU backend

Install `python -m pip install -e ".[voxel-opencl]"`, plus an OpenCL 1.2 runtime
with a compiler for the target device. PyOpenCL does not include that runtime.
For Intel/AMD GPUs, install their OpenCL-capable graphics driver. For a CPU,
install a CPU OpenCL runtime that supports the processor and operating system
(for example Intel's CPU runtime for supported Intel processors, or PoCL where
available). A graphics driver alone does not necessarily expose the CPU.

Choose **Voxel Grid (OpenCL)** in Board > Method, then pick the CPU or GPU from
the **OpenCL device** dropdown. Automatic prefers any supported GPU (including NVIDIA), then a CPU.
Among GPUs, the first device in runtime enumeration order is used. The existing **Voxel Grid (Metal/CUDA)** option continues to
use CUDA on NVIDIA and Metal on macOS.

For scripted runs, set `voxel.backend` to `"opencl"` and optionally
`voxel.opencl_device` to the integer device index listed by
`gpu_info()["opencl_devices"]`. Without a project device selection,
`KITHERM_OPENCL_DEVICE` supplies the index (default `auto`).
Indices refer to the current runtime enumeration; reselect after changing runtimes.
Board and airflow kernels use the same equations as CUDA and Metal. Grid creation,
multigrid setup and double-precision defect correction still run on the host.
Existing projects with `voxel.backend: cpu` must select OpenCL before solving.

Validated on Windows with an NVIDIA GeForce RTX 3070 (8 GB), driver 617.42,
Python 3.14 and PyOpenCL 2026.1.5. Checks cover conduction with inactive cells
against a direct solve, channel flow against the parabolic profile, and coupled
heat transport against a direct solve and energy balance. A 56,700-cell buck
DC-DC board with natural convection and radiation gave 89.078508 C on both
OpenCL and CUDA (maximum-temperature difference below 1e-8 C). This validates
the implementation on NVIDIA. The same OpenCL regression checks also pass on
this Windows PC's AMD CPU through PoCL 7.2, including conduction, channel flow
and coupled heat transport. A user-run project also runs successfully on the
CPU. AMD GPUs and Intel CPUs/GPUs still need testing on physical hardware; the NVIDIA
timings and temperature comparison above are not CPU performance measurements.

To run the OpenCL regression checks in PowerShell:

```powershell
$env:KITHERM_TEST_OPENCL = "1"
# Optional: explicitly select the CPU's index from gpu_info()["opencl_devices"].
# $env:KITHERM_OPENCL_DEVICE = "0"
python -m pytest tests/test_voxel_opencl.py -q
```
