# kitherm/voxel: the voxel method, for the people working on it

The user-facing description is in `kitherm/README.md` (*Voxel method
(experimental)*). This note is the hand-off for the work that follows
phase 2 of the plan ("Plan: adding the voxel solver alongside the mesh
solver", Dec 2026): what is here, how it fits together, how to run it on a
Mac, and what each next phase starts from.

## Decisions it follows (Sam, Dec 2026)

- The voxel method sits **alongside** the mesh method; each project picks
  one (`"method": "voxel"`), existing projects stay on the mesh method.
- **GPU only**: Metal now, CUDA later (through CuPy). **No PyTorch**, and
  **no CPU solve path**. The C++ shim (`msl_host.py`) exists only so tests
  can run the same kernels on machines without a GPU.
- Behind *Settings › Experimental › Voxel method (GPU)* until the
  measured-board checks pass.
- A feature the voxel method cannot do stops the run with a message; it is
  never simplified quietly (`__init__.unsupported`, `__init__.notes`).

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
| `gridview.py` | the app's Voxel grid step: `describe(proj)` (grid lines, levels, parts, sizes, via k) and `plane(proj, ax, index)` (cell classes on one plane), from the same `raster.build` the solve uses, cached by project content |
| `case.py` | the case folder (`case.json`, `results.json`, `voxel.npz`, `grid.vtr`) and `VoxelCase`, which answers the server's view calls: `surface3d`, `surface_view`, `slice_view`, `probe`, `probe_surface`, `analyse` |

## How it is wired in

- `project.method(proj)`, `project.METHODS`; `project.validate` adds
  `voxel.unsupported` for voxel projects.
- CLI (`kitherm/__main__.py`): `--method` overrides the project's method;
  `build` does nothing for voxel; `solve` / `run` call
  `cmd_solve_voxel` -> `voxel.solve.run`; `report` uses
  `results.open_case`, which returns a `VoxelCase` when `voxel.npz` exists.
- App: `server.api_run` sends voxel projects to `solve` + `report` (no
  mesh stage); `server.get_case` and `api_result` read `voxel.npz`;
  `analysis.solve_stamp` too; `api_voxel_grid` (the Grid step) and
  `environment()["voxel"]` (`voxel.gpu_info()`: the GPU's name).
- `web/app.js`: `isVoxel()`, `applyMethod()` (the `voxel` class on
  `<body>`: `.meshonly` controls hide, `.voxelonly` ones show; step 7
  is named *Voxel grid*), `renderMethod()` (Board › Method card),
  `offInUse`, the Solve step (no engine / tolerance / adaptive rows, only
  the general study, *Run on the GPU*), the airflow card (still air and
  fan greyed), Materials (copper source and region greyed), the Results
  cards (*Grid*, *Solver*) and Blender button; `web/gridview.js`: the
  Voxel grid step (cell sizes, grid size, one plane view with x / y / z
  buttons, KT_ZOOM zoom, and an isometric `createViewer` view with the
  three planes);
  `web/analysis_ui.js`: post-processing replaced by a note on voxel cases.
- Settings: `elmer.FEATURES["voxel_method"]`.

## Running it on a Mac

```
git clone https://github.com/samerps/KiTherm && cd KiTherm      # GIT_LFS_SKIP_SMUDGE=1 if git-lfs is missing
python3 -m venv ~/voxel-venv && source ~/voxel-venv/bin/activate
pip install -e .                                                 # numpy + scipy; Metal needs nothing extra
python -m kitherm run examples/buck_dcdc/buck_dcdc.thermal.json --method voxel --case voxel
python -m pytest tests/test_voxel_method.py -q                   # the shim tests; Metal is checked by the run above
```

The first run compiles the kernels (a second or two). One GPU run at a time
on a 16 GB Mac.

## Tests

`tests/test_voxel_method.py`: the native MG-CG (shim) against a direct
solve; the message without a GPU; refused features; the buck board end to
end on a 1 mm grid (shim): energy balance, part temperatures, every case
file and every view. The feasibility study's own tests
(`tests/test_voxel_gpu.py`) keep checking `case_studies/voxel_gpu`, which
stays as the study's record (its PyTorch kernels and the air-flow solvers
included).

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
  `Raster.sources[ref]["solids"]` and carry the solids' names.
- **Phase 6, air flow**: the steady SIMPLEC solver, LVEL, obstacles and
  buoyancy are still in `case_studies/voxel_gpu/voxel/` (`steady.py`,
  `op7.py`, `airdomain.py`), written against PyTorch; they move here as MSL
  kernels on `native.py`'s backend. Then `unsupported()` drops the airflow
  refusal. Track the caveats in the study's REPORT (air-case Q2 gap 2-3 K).
- **Phase 7, everything that uses the solve**: coupling, network, sweep,
  adapt, the post-processing tools (they call `results.Case` methods such as
  `gradients`, which `VoxelCase` does not have yet), Blender export, the PDF
  report.
