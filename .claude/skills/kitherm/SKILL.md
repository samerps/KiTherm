---
name: kitherm
description: Set up, run and debug steady-state 3D thermal simulations of KiCad boards with the kitherm tool in this repo (KiCad .kicad_pcb -> Gmsh mesh -> SPARTA or Elmer, or a voxel grid on the GPU -> results). Use when the user wants a thermal simulation of a PCB/module, asks about heat sources, die/package temperatures, thermal resistance, vias, boundary conditions (cold plate, convection, heatsink), the voxel method, or when kitherm meshing or solving fails.
---

# KiTherm: thermal simulation of KiCad boards (`kitherm`)

**Default solver:** SPARTA (fem.py + SciPy/SPARTA) for the board and the airflow
when a project names none (`elmer.default_engine`, `airbox.default_flow_engine`);
Elmer when SciPy is missing but Elmer is found, or when the project or the setting
names it.

The tool lives in `kitherm/` at the repo root; its README has the user
guide. This skill is the operator's checklist and the lessons learned while
building it. Always run it from the repo root (or with that folder on
`PYTHONPATH`).

## Version and build stamp

- `kitherm/version.py` holds `__version__`; pyproject reads it as a
  dynamic version. Bump it for a new feature set (0.2.0 = Part models).
- **Build number** = `git rev-list --count HEAD`, plus the short hash and
  the commit date, read from git at runtime ("modified" if the tree has
  uncommitted changes).
- **Installs without git** read `kitherm/build.json`, which `setup.py`
  writes from git whenever the package is built (wheel, sdist, installs
  from git). It is git-ignored: don't commit it (it used to be, and every
  stamp made open pull requests conflict). `python -m kitherm stamp`
  writes it by hand.
- **Where it shows:** the header (`#verInfo`, from `api_env`
  `version_text`), the guide page, `python -m kitherm version`, and
  the first line of the build and solve logs.

## Summary slide (keep it current)

The README opens with "KiTherm at a glance", one slide of the main features
(`docs/images/kitherm_summary.png`, also `docs/summary/kitherm_summary.pdf`
in Case studies). When a feature lands, give it a tile in
`docs/summary/tiles.json`, or let it replace one that matters less, then run
`python docs/summary/make_summary.py` (it warns about holes in the 8 x 5
grid, long labels and overflowing text). The rules are in
`docs/summary/README.md`; a new logo needs its credit in the footer and in
`THIRD_PARTY.md`.

## Part model suggestions and multi-edit

- **`parts3d.part_family(fp, model_path)`:** first match in
  `FAMILY_HINTS`, over the footprint name, the model's file name (not its
  directory) and the value. Patterns must start a word, so `l_` does not
  match `3DMODEL_DIR`. Otherwise it goes by reference prefix.
- **`suggest(rows, pairs, float_ids, ctx)`:** `ctx` holds the family plus
  `hmin` / `hmax` per solid (placed height above the board) and the solder
  reach, all computed in `part_info`. Precedence:
  1. name keyword (`KEYWORDS` → kind)
  2. split-by-colour piece → lead
  3. largest solid → family body rule
  4. tiny solid on the top face → marking (left out)
  5. small and (touching the solder, or metal colour) → lead
  6. metal inside the body box → internal frame
  7. colour fallback

  After that, family rules: a die exists → body becomes Mold compound 0.8;
  a winding exists → body becomes Ferrite. If nothing makes heat, the
  largest solid does (known families), else the largest dark body.
- **`colour_name`** uses HSV: hue 10–38° is copper (TI's orange lead frame
  211/84/17); below 10° is red (the T94 ferrite toroid).
- **Checked on:**
  - U1 on the 4-layer buck DC-DC board (VQFN RGY): body EFFECTIVE, 21 FRAME solids C194
  - L4 (IHLP, unnamed solids): body "Moulded inductor body (effective)" 5,
    terminals Copper
  - L1 (2220): Ferrite body makes heat
  - Q1 (TDSON split): body and lead frame
  - TSSOP / MSOP split: as before
  - T94: unchanged
- **UI (`partmodels.js`):**
  - `pmGroups` groups by stem / rgb / role / material / k (display only).
    `S.pmChecked`, `S.pmOpen`, and `S.pmLastCk` for shift-click ranges.
  - `#pmBulk` bar; `pmSetField`; `pmSplitPower` (by volume).
  - `pmPartPower` remembers the last non-zero total in `S.pmPower` (page
    memory, never saved: anything under a source changes the mesh
    fingerprint).
  - `#pmCopy` copies `body_model` and the solder to sources with the same
    `info.key`.

## Stopping jobs

- **Process groups:** `Job._run` starts each CLI stage in its own process
  group (`start_new_session` on POSIX, `CREATE_NEW_PROCESS_GROUP` on
  Windows).
- **`Job._kill_tree`:** sends SIGTERM to the group, waits for a grace
  period, then SIGKILLs the group (Windows: `taskkill /T /F`). This
  reaches Gmsh (in-process in `build`) and ElmerGrid / ElmerSolver
  (children of `solve`). Before, `terminate()` of the Python parent left
  ElmerSolver running.
- **Buttons:** *Stop meshing* (Mesh step) and *Stop* (Solve step) are
  enabled only while a job runs. On page load, `api_job` is polled once
  so a running job can still be stopped.
- **The memory guard** uses the same kill.

## Contacts are lumped in the own solver (issue #22)

`fem.assemble` adds Robin terms with the consistent face matrix, as Elmer
does, except contacts: h >= `fem.ROBIN_LUMP_H` (1000 W/m²K) is lumped onto
the nodes. A cold plate through the solder mask (h = k/t of the mask:
25,000 W/m²K on the buck board's 10 µm stack-up mask, 12,500 at the 20 µm
default) or behind a TIM otherwise breaks the discrete maximum
principle on the thin, poorly conducting laminate. The buck DC-DC cold-plate
preset read 24.03 °C under a 25 °C plate on the Auto-all-sizes mesh, and
failed the 1 K "not physical" check; lumped it reads 24.98 °C. Natural and
forced convection (h of tens) and linearised radiation are unchanged.
Airflow tiles reach the lumped range only near their 2000 W/m²K clamp.
Elmer runs keep Elmer's own consistent assembly.

The h map shows those contacts at their k/t (tens of thousands of W/m²K),
which reads like air convection unless said. The h payload
(`Case.surface3d(field="h")`) carries `contact` (boundary name → h range)
and `fixed` (fixed-temperature boundary names). With them, the Results
note says the h is the contact conductance into the plate, and that the
grey faces are copper in the mask openings held at the plate temperature.
The tooltip on a grey face says the same.

## Scripted runs (issue #29, `cli_tools.py`)

- **Set up and run without the browser:**
  - `kitherm sources P add Q1-Q8 --power 0.5`, then `set` / `remove` /
    `list`. References can be ranges, wildcards or lists; the bodies are
    sized as the browser sizes them (outline, or parts.json 3D-model sizes).
  - `kitherm run P --quiet --json --limit "Q*=125"`.
  - `kitherm current P set VOUT L4.2=10 J2.2=rest [--ripple]`, then
    `kitherm current P [--temp C] [--json]`: voltage drop and copper loss of a
    net (`kitherm/current/`); `kitherm run` adds it as heat (`current/heat.py`:
    one weight matrix spreads the loss and reads the temperature back). A drill rim
    must stay a hole with a plated wall in the sheet: tied to one voltage it
    read 4% low against 3D (buck SW), and a pad's contact edge lies 0.44 x
    the copper thickness inside the pad (another 4%).
    Lone narrow tracks need fine elements along their edges (`track_edges`,
    `model/sizes.py`; 0.7mm track on a cold plate: 40% low without, 12% with,
    voxel 4%) and FR4's in-plane k (0.3 reads twice the measured rise). The
    adaptive mesh stops too early on such a track: use the voxel method.
- **Exit codes:**
  - 0: within every limit;
  - 3: over a limit;
  - 2: a limit that names no source, or a bad limit spec;
  - 1: any other error.
- **Output:**
  - with `--json`, stdout is only the JSON, and the log goes to stderr;
  - `--quiet` is a keyword filter (`cli_tools.keep_quiet`). The browser's
    jobs don't pass it, so their logs are complete.

## Voxel method (`kitherm/voxel/`)

The second way to solve a project (`"method": "voxel"`, or `kitherm run P
--method voxel --case voxel`). Modules, air-flow caveats and the Mac how-to:
`kitherm/voxel/README.md`. What goes wrong most easily:

- **No Mac, no answer.** It solves only on Apple's Metal. In a cloud
  container `KITHERM_VOXEL_BACKEND=shim` runs the same kernels on the CPU
  (needs g++): for tests only, and its times say nothing about the GPU. Set
  `voxel.cell_mm` to 0.5-1 mm there: *auto* gives the buck board 0.2 mm,
  3 M cells, slow on the shim.
- **CI never touches Metal**, only the shim. A change to `msl*.py`,
  `metal.py` or `native.py` needs a run on a Mac too. One GPU run at a time
  on a 16 GB Mac.
- **Metal has no float64.** The device solves in float32 and the host
  corrects the residual in float64 (`solve_refined_native`). Keep fast math
  off.
- **Shared with the mesh method:** boundaries, mask split and interface
  layers are `elmer.bc_parts` itself, so a change there reaches both. The
  choice of each via's k is not: `raster.via_conductivities` repeats the
  order in `elmer.body_conductivity`. Change both.
- **Refuse, don't simplify.** What it can't do goes in
  `voxel.unsupported` (stops the run); what it does differently goes in
  `voxel.notes` (shown with the results). In the app, mesh-only controls get
  the class `meshonly` and voxel-only ones `voxelonly`.
- **Comparing with a mesh case:**
  - Set `geometry.copper_source: "builtin"` in the mesh project: the voxel
    method never reads the kicad-cli copper.
  - The voxel rises read 1-3 % higher with convection and 3-6.6 % on a cold
    plate (buck). That is not all voxel error: about half of the cold-plate
    gap closes when the mesh is refined, and the mesh's per-part sizes leave
    it 1-4 % low at a part's edge. Refine both before blaming one.
- **Cell size:** the answer jumps a little as copper edges cross cell faces,
  so never extrapolate it (Richardson); `kitherm grid P --check` reports the
  change to the finer grid. A fixed 0.2 mm was up to 4.8 % off on thin
  tracks, *auto* within 1.7 %. Local refinement (`cell_part_mm`) is off by
  default: with several parts its long thin cells slow the multigrid.
- **STEP parts** (`partgrid.py`):
  - Where solids overlap, the later one wins, as in the mesh. KiCad's DPAK
    draws its moulding over the tab: the wrong order gave 83.9 K/W
    against 48.5.
  - With no copper under a part, the attach has to fill the copper layer's
    height (`raster._fill_gap`). Left empty, the part floated: 1025 K
    against 203 K.
- **With the air simulated:**
  - The run has its own grid (`air_cell_mm`, `air_dz_part_mm`); `cell_mm`
    and the other board sizes are not used. The Voxel grid step must draw
    that one: both take it from `airdomain.air_raster` and `air.grid_args`.
  - The mask's resistance goes only on faces between a solid and air, by
    `Faces.dirs`. On the wrong faces it made Q2 1.9 K too hot.
  - Laminar flow past tall parts may never settle: it ends *swaying*, a
    mean with a ± range. `FlowNotSettled` leaves no results.
- **Not explained yet:** in air, the buck's Q1 and L4 read 1.0-2.9 K cooler
  than with the mesh method, and the heat through its first dielectric
  reads 8.6 % above the mesh's at 0.5 and 0.2 mm cells
  (`case_studies/voxel_studies`).
- **`case_studies/voxel_gpu` is a frozen archive** of the first study: don't
  fix or import its code.

## Materials

- **`project.MATERIALS`** holds names → k. Projects store the *names*,
  so never rename a key.
- **`MATERIAL_GROUPS`** gives the UI's grouping. `api_open` sends it, and
  `matGroups()` / `matOptionsHtml()` in app.js build `<optgroup>`s
  (also used by `pmMatOptions`). Ungrouped names go under "Other".
- **Lead frames:** C194 260 (the suggestion), C7025 172,
  C151/C18150 350, and Alloy 42 13 (older SOIC/TSOP/QFP). Bond wires:
  gold 318, Al 237; mould high-thermal 3.0.
- **`PIN_NOTE`** in the "why" text reminds the user to check for Alloy 42.

## Mesh speed: geometry cache, graded copper, solver, adaptive passes

- **Where the time goes** (the 4-layer buck DC-DC board full board, 4 STEP parts, cloud
  machine): copper and parts 162 s, the 807-solid fragment 516 s, mesh
  244 s (848 k tets), solve 76 s. Copper held 45 % of the tets,
  dielectric 43 %; 69 % of the tets had < 1 % of the rise across them.
- **Geometry cache (`model/cache.py`, `model/builder.py`):**
  - `geometry_key` (no `mesh`, no STEP `mesh_size`; adds the STEP solids
    that make heat, because `_drop_floating` depends on that) vs
    `geometry_hash`.
  - After the fragment, ownership and `_drop_floating`, `_save_geometry`
    writes `geometry.brep` + `geometry.json`; a fresh build then **meshes
    the geometry read back from the file** too, so both paths are one.
  - `_load_geometry` re-attaches owners by signature (centroid < 1e-5,
    volume 1e-6 relative, bbox 1e-3); tags are not kept by BREP. Via
    prisms and the copper rings round them share centroids, which is why
    the volume and bbox are in the key.
  - Part sizes are recomputed from `kinds[...]["auto_size"]` by
    `_part_size`.
  - Full board: 5 s instead of 600 s; surfaces identical.
- **Graded copper:** a Threshold on the distance to src_/att_ faces,
  restricted to cu_/via_ volumes (`copper_far`, `grade_mm`).
  - 2 mm on 71 µm copper: 613 k tets, but 10× more tets with quality <
    0.02, and **CG and BiCGStab both stall** (residual flat at 1e-5);
    UMFPACK solved it (18 s, 1.1 GB), within 0.02 K.
  - 1 mm: 691 k tets, CG fine, within 0.01 K. Auto caps it at
    min(2 × copper, 15 × the thinnest copper, max).
  - A real cut in tets would need anisotropic (prism) layers in copper,
    not tets.
- **Solver:** the system is SPD, so `SOLVERS["cg"]` (CG + ILU2) is now
  first.
  - 271 iterations / 26 s vs BiCGStab 974 / 76 s on the reference mesh.
  - CG + ILU0 stalls; ILU2 is needed.
  - Engine: `elmer.solver_engine(arg, proj)`: argument > `KT_SOLVER` >
    project `solver.engine` (Run step) > setting `solver_engine` > `default_engine()`.
    "own" = fem.py + SPARTA through `solve(engine="own")`; the same
    case.sif, natural loop (`_run_case`), mask split and via cells; binary
    mesh (`mesh_io.cached` → mesh.npz). Needs scipy (sparta-solver optional).
    Check: `python -m kitherm.fem_check <project>` (Elmer vs own).
  - Chain (`solver_chain`): cg (max 3000 iterations) → direct (MUMPS when
    `elmer.has_mumps()`, up to `direct_max_nodes("mumps")`: 10 kB/node in
    60 % of available memory, ≤ 1 M nodes; then UMFPACK as its fallback,
    ≤ 300 k nodes) → ilu (BiCGStab) → multigrid.
  - MUMPS peak memory, AN-1520 refined: 115 k 864 MB · 210 k 1.64 GB ·
    410 k 3.37 GB · 771 k 6.52 GB (7.5 → 8.5 kB/node, near linear). UMFPACK
    1.55 GB · 2.73 GB · fails at 410 k ("umf4num: -1", 32-bit interface).
  - MUMPS vs UMFPACK, AN-1520 cold plate, 115 k nodes, Elmer 9.0 (reference
    BLAS): 24 s / 864 MB vs 67 s / 1546 MB, 1e-5 K apart. Detection: `ElmerSolver
    -v` → "MUMPS library linked in.", cached per Elmer location in
    settings.json `elmer_features`. Override: setting `direct_solver`
    (auto | mumps | umfpack). Via cells and study scripts stay on UMFPACK
    (`SOLVERS["direct"]`): tiny 2D cells, cached results unchanged. BiCGStab failed on every
    mesh where CG failed, about 5 min wasted each time. With no fixed
    boundary, multigrid comes first.
  - CG also stalls (around 1e-5) on the adaptive meshes, although their
    tet quality is better than the uniform mesh's (median 0.50 vs 0.29 in
    copper). Likely cause: refinement passes let copper grow to 15 × its
    thickness (adapt's `cu_cap`), past the 10:1 rule. `solver_chain` now
    counts that size on meshes whose model.json has `adapt.pass_` ≥ 1, so
    UMFPACK goes first on them. Before, CG failed on every pass on the 4-layer buck DC-DC board
    and lost 124 / 189 / 254 s each.
  - The cluster multigrid was OOM-killed at 120–135 k nodes on this
    15 GB machine.
- **Adaptive (`adapt.py`):**
  - The ZZ estimator recovers the flux per body (across k jumps only the
    normal flux is continuous; mixing copper and FR4 at shared nodes makes
    huge false errors in FR4).
  - The relative energy-norm error is about 15 % even on fine meshes
    (singular source corners), so sizes come from an **element budget**
    (`growth` 1.8 per pass; h_new = h (eta_t / eta)^0.4, clamped ×0.5..×3,
    and to [fine / 2, max]). It stops on the Tmax change (0.5 % of the
    rise or 0.05 K), or on the predicted remaining change
    (`adapt.remaining`: d2·r/(1−r), r = d2/d1, only for 0 < r < 0.7).
    Ratios seen: 0.12–0.39 per pass. Predictions 0.018 / 0.039 / 0.026 K;
    the passes they saved moved 0.012 / 0.008 / 0.013 K.
  - The final mesh is kept: `adapt_state.json` (hash, elements, history,
    case, converged). `adapt.adapted_mesh(proj)` is valid while model.json's
    hash = `geometry_hash` and the element count matches. `run` then only
    solves (`reused` in the case's adapt.json), or carries on from the last
    pass when unconverged, same case, more passes allowed. `--again` / the
    server stage `readapt` starts over. A case's adapt.json is ignored by
    results when its `elements` differs from the VTU's.
  - The sizes go to Gmsh as a `PostView` field (`addListData("SS")`, all x
    then y then z, then 4 values), Min'ed with the STEP part constants.
  - Pass 0 uses `mesh_override` (2× fine / copper / copper_far); the
    model.json hash stays the project's, so solve accepts the mesh.
  - The 4-layer buck DC-DC board: 559 k → 994 k → 1.52 M → 2.11 M tets, 31 min (pass 1 lost
    10 min to failed CG + BiCGStab before UMFPACK; now CG → direct).
    Converged U1 31.26, L4 33.49, Q1 29.22, Q2 30.04 °C vs the uniform
    0.35 / 0.5 / 2.3 mesh 31.10 / 33.25 / 29.14 / 29.88: the uniform mesh
    is about 3 % of the rise low. Adaptive is a convergence check, not a
    speed-up.
  - The 4-layer buck DC-DC board, current code, geometry cached: 413 k → 701 k → 1.04 M, stops
    after pass 2 (predicted), 424 s (mesh 59 / 104 / 134 s, solve 12 / 30 /
    57 s; old chain + 3rd pass 1391 s). Reused run 61 s. Uniform 746 k:
    94 s. Uniform 31.09 / 33.31 / 29.22 / 29.96, pass 1 (701 k)
    31.21 / 33.46 / 29.27 / 30.06, pass 2 31.24 / 33.54 / 29.29 / 30.10 °C.
    Per-pass time is now mostly meshing. The surface mesh with the
    PostView field takes 54–65 s vs 26 s uniform.
- **Gmsh 4.15.2 HXT heap corruption** ("malloc(): invalid next size",
  "corrupted size vs. prev_size", "free(): invalid size", exit 134 / -6):
  about 2 in 5 full-board volume meshes, cached or fresh, and also with
  `KT_THREADS=1`; never in 16 runs on the U1 crop.
  - **Delaunay (Algorithm3D 1) is now first.** The 4-layer buck DC-DC board: 893 k tets in 69 s
    single-threaded vs HXT 182 s on 4 threads, results equal within 0.01 K.
  - `KT_ALGO3D=hxt` prefers HXT. The degenerate-tet repair tries the other
    mesher first.
  - Adaptive passes build in a child process (`adapt._build`). The server
    job retries build / adapt once on a crash code. Both set
    `KT_ALGO3D_RETRY=1` (swap the order) and `KT_THREADS=1`.
- **Totals on the 4-layer buck DC-DC board:** first build about 11 min (fragment). Then any
  size change: 110 s build + solve from the cache (was 943 s), every Tmax
  within 0.02 K.

## Stack-up thickness overrides (`geometry.layer_thickness`)

Dielectric layers take overrides the same way as copper (any stack-up layer
name, 0.001–5 mm). The Board step has a "typical…" preset per dielectric and a
*Keep the board thickness* button that scales all dielectrics by
(file total − copper total) / current dielectric total, so a copper change
does not change the board thickness. Checked in the browser and through
`project.load_board` (dielectric 2 at 0.71 mm → board 1.263 mm).

- `P.load_board(project)` = `kicad.load_board` + `kicad.apply_thickness`
  (`Layer.file_thickness` keeps the file value). It is used by
  `model.build`, `parts3d.part_info`, `models3d.read_parts`, server
  open / nets / auto. The board payload carries `thickness_file`; the
  browser re-applies the overrides (`applyThickness`) so the views follow
  edits at once.
- KiCad copper is still exported at the file thickness; `_kicad_copper`
  extrudes the faces to the model's thickness (logs a note).
- **1 oz vs 2 oz on the 4-layer buck DC-DC board:**
  - elements 723 k vs 746 k; copper median quality 0.13 vs 0.26
  - CG stalls at 1 oz → `solver_chain` now puts the direct solver first
    when `mesh.copper` / thinnest copper > 10
  - rises +9..+20 % (U1 7.32 vs 6.09, L4 9.57 vs 8.31, Q1 4.65 vs 4.22, Q2
    5.41 vs 4.96)
  - copper 0.35 mm changed them by ≤ 0.04 K

## Copper from KiCad (`kicad_step.py`, `model._kicad_copper`)

- **Export:** `kicad-cli pcb export step --no-board-body --no-components
  --include-pads --include-inner-copper --fuse-shapes --fill-all-vias
  [--no-extra-pad-thickness] [--include-tracks] [--include-zones]`.
  - `--no-extra-pad-thickness` only on KiCad 10: KiCad 9 has no such option
    and fails the whole export ("Unknown argument"), so before #61 KiCad 9
    always fell back to the built-in reader. KiCad 9 pads are always 5 um
    thicker: `_kicad_copper_read` drops those extra outer planes. KiCad 9
    files name zone/via/track nets by code (net table); `kicad._net_of`
    maps them. The weekly `kicad-elmer` workflow tests KiCad 10 only
    (Sam, 18 Dec); KiCad 9 was checked once with 9.0.9 (Docker
    `kicad/kicad:9.0`).
  - KiCad 9+. It is found via the `KICAD_CLI` env / `kicad_cli` setting
    (path or command line), the PATH, then the install folders.
  - Cached as `thermal_sim/copper_kicad.step` + `.json`, keyed by board
    bytes, flags and version.
  - kicad-cli exits 2 on warnings (`BOPAlgo_AlertFaceBuilderUnusedEdges`)
    with a good file: check that the file exists, not the exit code.
- **Net filter (`geometry.nets`: all | sources | power | custom):**
  - `--net-filter` takes a **comma-separated list** (`GND,SW,VIN,VOUT`
    worked, and so did names like `/5V` and `Net-(U1-OUTA)`). `|`,
    `{a,b}` and spaces give no file. Names containing `,`, `*` or `?` fall
    back to the built-in reader, which filters zones, graphics, pads,
    tracks, lands and vias by net.
  - `P.source_nets`: sources = every net of the source footprints' pads;
    power = `kicad.power_pads` (≥ 10 % of the footprint's pad area, or the
    largest pad).
  - The fingerprint drops `nets` when the mode is all (old meshes stay
    valid) and drops `list` unless the mode is custom.
  - The 4-layer buck DC-DC board: sources (18 nets) 299 s vs 361 s, U1 +0.14 K. Power (4 nets)
    242 s, but U1 +1.8 K: the controller's signal pins carry heat.
  - The built-in reader with power nets gives the same Tmax (U1 32.88 vs
    32.90).
- **All export options, measured (the 4-layer buck DC-DC board, KiCad 10.0.8):**

  | Option | Time | Result |
  |---|---|---|
  | `--fuse-shapes --fill-all-vias` (used) | 12 s | 36 solids, nets joined through vias; drill holes (r 0.15) where barrels join a layer |
  | fuse, no fill | 14 s | as above plus the barrel bore (r 0.125) open in the outer pads (278 holes per outer layer) |
  | no fuse (fill or not) | 3 s | 804 solids: pads, track pieces, via pads, 282 barrels; overlaps need a per-layer union (the slow step) |
  | board body | 0.1 s | one block 0–1.412 mm, no separate dielectric layers, inner copper inside it |
  | `--cut-vias-in-body` | 4 s | that block with round via holes (would not fit our 8-gon prisms) |
  | body + fused copper | 11 s | the body stays a separate solid |

  Silkscreen and solder mask are flat faces with no thickness (no
  conduction); components come from Part models.
- **The STEP frame:** x = board x, y = −board y, z = 0 at the board body
  bottom. Copper 71.12 µm, matching `stack_levels`.
- **Per layer:** the horizontal faces in the layer's bottom plane (planes
  sorted bottom up, two per layer) are that layer's copper, already fused.
  - Holes of a drill's radius centred on a via or plated hole are left out,
    so the copper is solid there and our 8-gon via prisms overlap it as with
    the built-in reader.
  - Faces no larger than a via pad on a via are isolated lands, dropped on inner layers only (outer lands kept, MODEL_VERSION 19).
  - Faces that touch or overlap are fused in 2D (fuzzy, `FUSE_TOL`): KiCad's
    fusing left a pad and track overlapping.
- **How the faces are rebuilt (MODEL_VERSION 17), in two scratch models:**
  - `_kicad_copper_read` (model `_kt_copper_read`): imports the STEP and
    turns every kept loop into plain data, a head-to-tail chain of lines and
    3-point arcs (`_loop_chain`; a full circle becomes two arcs), with its
    exact area (`_chain_area`: chord polygon + circular segments). Then the
    whole model is deleted: no per-entity `occ.remove`.
  - `_kicad_copper_faces` (model `_kt_copper`): each face is
    `addPlaneSurface([outer, *holes])` from **new** points, lines and arcs,
    every loop wound counter-clockwise. No boolean. Check: the face's
    `getMass` must equal the imported face's area plus its filled drill
    holes (1e-7 relative); otherwise it falls back to outline minus holes by
    one 2D cut (logged as a note; none on the boards tried).
  - Fuse groups are the faces that really touch or overlap
    (`_touch_groups`: outlines as chords within `FUSE_TOL` plus the arc
    sag, by a 0.5 mm spatial hash, or one holding a point of the other), not
    every face whose box overlaps: with pours, the box rule made each layer
    one group, 4–7 s a fuse with nothing to merge (BMS C1).
  - The faces go back to the main model through a BREP file
    (`Geometry.OCCExportOnlyVisible` with only the faces visible, so no
    leftover points or curves come along), then translate and extrude there.
  - Only lines and circles occur in KiCad 10's export (BMS C1: 24,244 lines,
    15,548 circles); another curve type raises, and the built-in reader
    takes over.
- **Traps found on the way (all measured):**
  - Loops come from `occ.getCurveLoops`, which returns **unsigned** curve
    tags. OCC's `addCurveLoop` orients a wire of existing curves by its
    first curve, so a rebuilt loop's winding is unknown: `addPlaneSurface
    (outer, holes)` from read-back loops *adds* some holes (Gmsh reverses
    hole loops itself). The 4-layer buck board came out 27–35 % over; on
    the MHz inverter 7 of the 13 holed faces were wrong. Rotating the start
    curve fixed 15 of 295 bad holes; single-curve circles cannot be
    flipped. Single-loop faces always have a positive `getMass`, so that
    gives no winding either. Hence new curves with a known winding.
  - `occ.healShapes` on one face healed (and returned) the whole model: 50 s.
  - An OCC boolean through Gmsh costs in proportion to the model it runs
    in: a 2D fuse of 19 small polygons, 0.03 s in an empty model, 6.7 s
    with ~58k entities; one `occ.remove` call costs ~1–25 s in the import
    of BMS C1. Booleans on faces made from the *imported* edges are also
    slow (MHz: 5.5 s for a 22-face fuse vs 0.6 s rebuilt) and are unified
    differently, see below.
  - Gmsh's booleans run OCC's same-domain unify (`Geometry.
    OCCBooleanSimplify`, default 1). The old faces, built on KiCad's own
    edges, were never unified across faces; rebuilt faces are. MHz
    inverter: 4 pads overlapping the B.Cu pour and one pad on F.Cu now
    merge into the copper they overlap (log: B.Cu 22 → 18 shapes, F.Cu 37
    → 36), same area to 1.4e-8. BMS C1: counts unchanged.
- **Measured (KiCad 10.0.8 export, Gmsh 4.15.2, one core):**

  | Board | Old | New | Counts | Copper area, new vs old |
  |---|---|---|---|---|
  | BMS C1, full build | ~1050 s | 35 s | unchanged | — |
  | BMS C1, `_kicad_copper` alone (empty model) | 330 s | 35 s | unchanged (72 / 22 / 16 / 220) | ≤ 2.1e-9 |
  | MHz inverter, alone | 48 s | 14 s | B.Cu 22 → 18, F.Cu 37 → 36 (unify, above) | ≤ 1.4e-8 |

  - BMS C1, full build: the heat-source stage after the copper took 15 s
    (the first `occ.synchronize` after the old import, ~395 s, is gone:
    the old import also left its ~24k points in the board model).
  - MHz inverter, full build: meshes (862k tets, no degenerate ones).
  - LM1117 L1 (built-in copper, untouched): 116.37 K/W, same as main.
- **Import cleanup:**
  - `occ.synchronize()` *before* taking the "before" entity snapshot.
    Otherwise the slabs and vias made so far count as imported (11 planes
    found instead of 8).
  - Remove imported entities top-down per dimension (volumes, surfaces,
    curves not used by the new faces). `occ.remove(..., recursive=True)`
    took 47 s, top-down 2–17 s.
- **Read each layer on its laminate side (MODEL_VERSION 18).** KiCad puts
  B.Cu at z −0.035…0, below the board body. Its outer face shows a plated
  hole only as its bore (drill − plating: 0.775 mm for a 0.8 mm hole) and no
  via at all (`--fill-all-vias`), so read there no B.Cu hole was ever filled
  ("B.Cu: … 0 drill holes filled") and every plated through-hole was cut off
  from the bottom copper. The bottom layer is now read in its top plane (drill
  radius, like the other layers). The 4-layer buck DC-DC board: B.Cu 0 → 236
  holes filled, Tmax +0.02..+0.05 K.
- **Non-plated holes (`np_thru_hole`) have no copper and take no solder**
  (`kicad.pad_has_copper` / `pad_solderable`; copper only for a pad larger
  than its drill). The solder of a STEP part used to go under them too: under
  a TO-220's tab hole it floated in the hole with KiCad's copper (none there)
  and the build stopped with "heat source … touches nothing that leads to the
  board"; the built-in reader hid it with a copper disc at the hole. Found on
  TO-220-2_Horizontal_TabUp diodes on a board's bottom side;
  `tests/test_tht_holes.py`.
- **Through-hole fill and fillets (MODEL_VERSION 20).** Footprint plated
  holes are their own groups `via_pth_*` (kind via, `pth: True`), k from
  `via_k_eff(..., materials.pth_fill_k)` (default 58 in new projects, missing
  = 0); via_cell types leave them out. `model._fillets` adds a cone per
  plated pad on the far side of a STEP source (r pad/2 → drill/2,
  `body_model.fillet`, default 0.5 mm, in the fingerprint) into `att_<REF>`.
  TO-220 check: fill + fillet move θJA by 0.3 K/W (the lead fills the hole).
  The cone's foot is `FILLET_INSET` (50 µm) inside the pad's edge: at exactly
  half the pad's width it is tangent to the pad's straight edges, and Gmsh's
  surface mesher segfaulted on a 2-layer board with four TO-220-2 horizontal
  diodes (reproduced twice; builds with the inset).
- **Die on a vertical tab** (`split.die.on = "tab"`, `parts3d._side_faces` /
  `_die_on_tab`): vertical axis-aligned plane faces of non-host rows whose
  outer side is inside the host, clipped to the host bbox; largest wins.
  KiCad's TO-220-3_Vertical: split `d2d1c7`, tab face y 1.887 facing −y,
  covered 10.24 × 7.88 mm. Its centre lead stops 1.26 mm below the tab
  (moulding between) and its leads hang 8.15 mm below a 1.6 mm board:
  `case_studies/to220_vertical/tools/join_tab.py` makes an edited model.
  On a drain pour joining them takes θJA 86.9 → 60.9 K/W.
  KiCad's TO-247-3_Vertical: one solid, split `d2d1c7` too; its mounting
  hole goes through the moulding in front of the tab, so `_die_inside`
  samples the die box (5 × 5 × 2 points, `isInside` on the host) and, with
  no `dy`, slides it in 0.25 mm steps (down first): a 6 × 6 mm die moves
  1.50 mm down. Centre lead 2.74 mm below the tab; same `join_tab.py` idea
  (`case_studies/power_packages/tools/`). Edited model's solids come back in
  write order (s2 lead 3, s3 lead 1, s4/s5 clips, s6 tab + centre lead).
- **Die on a pad, off-centre pad** (DPAK TO-252-2: separate solids body,
  tab x −1.13..4.11, body x −3.11..3.11): the die centres on the pad's up
  face clipped to the host bbox (x 0.99), dx / dy from there; the note says
  "reaches … past the pad's edge" when it overhangs.
- **Threaded Gmsh segfault on oval THT pads** (TO-247, KiCad copper):
  polygon solder (`pad_polygon`, 30° steps) vs KiCad's true arcs left lens
  faces of bare pad copper with zero-angle tips. Reproduced with 4 threads
  on the saved geometry.brep alone (any size), never with 1 thread; no
  single surface fails alone (bisected to a pad's faces). Fix: near-side
  solder on thru_hole pads from a pad shrunk by `FILLET_INSET` per side.
  The TO-220 study moved ≤ 0.11 K/W.
- **kicad-cli in the KiCad image for `KICAD_CLI`:** the copper export gets
  host paths, so bind-mount the repo and /tmp at the same paths inside the
  rootfs (plus /proc, /dev) and call `chroot … kicad-cli`. A failed export
  falls back to the built-in reader, but the geometry cache is then keyed as
  if kicad-cli worked: delete `thermal_sim/` after fixing the wrapper.
- **About 1 nm offset:** KiCad's copper vertices sit about 1 nm off ours
  (1.849999 vs 1.85). The solder / attach outlines, from `pad_polygons`,
  then left a zero-width sliver against the pad: "Invalid boundary mesh
  (overlapping facets)" on an exposed pad. Solder and
  attach outlines are now snapped onto the pad layer's copper vertices
  within 2 µm (`_plane_vertices`, `_near`), copper first, then the STEP
  model's.
- **The same 1 nm offset between two of KiCad's own copper faces.**
  - **Board:** MHz_Inverter_Design_2, F.Cu. A GND island (a fill of the
    board-wide GND zone) touches the fill of a priority-11 GND rectangle
    zone along one edge.
  - **What went wrong:** KiCad's STEP export (with `--fuse-shapes`) dropped
    a 0.36 µm vertex, so the island's wall tilts 1 nm away from the pour's
    over 0.99 mm. `_kicad_copper` grouped the two faces, but its exact 2D
    fuse kept them apart. Their extruded walls then failed the volume mesh:
    "Invalid boundary mesh (overlapping facets)", from Delaunay and HXT
    alike.
  - **The fix:** the 2D fuse runs at `FUSE_TOL` = 1e-5 mm (10 nm). The
    tolerance is saved before the fuse and restored after it. The board then
    meshes: 1.10 M tets in 363 s.
- **The same offset against the region edge** (`geometry.region` crop).
  - **Board:** LibreSolar BMS C1 (public, github.com/LibreSolar/bms-c1,
    CERN-OHL-W; not in this repository). KiCad copper, region
    [84, 60, 142, 100].
  - **What went wrong:** the volume mesh failed with "Invalid boundary mesh
    (overlapping facets) on surface 3841 surface 8407", then "Gmsh could not
    mesh the volume". 3841 was the crop face at model x = 29.0. 8407 was a
    plane only 0.6 µm wide (x 28.9994..29.0): a copper edge that KiCad's
    STEP put at 141.9994 instead of 142. `overlap_hint` found no shared
    triangles, so the log said nowhere.
  - **Cause:** `_kicad_copper` places KiCad's faces unsnapped. Only the
    built-in reader goes through `local()`, whose 2 µm snap to the board /
    region edge prevents this. Copper 2–5 µm off the edge was not snapped
    either.
  - **The fix:** `_clear_region_edges`, before anything is cropped.
    - It moves a region edge 10 µm outward (`REGION_EDGE_SHIFT`) when copper
      runs along it or touches it within 5 µm (`REGION_EDGE_TOL`). Copper is
      read from the board file: zones, copper graphics, tracks, pads, vias.
      Each move is logged ("region x1 142 -> 142.01 mm: …"). `model.json`
      records the region modelled; the project keeps the one set.
    - `MODEL_VERSION` 15: a region near copper now builds a different model,
      so cached geometry from before is rebuilt.
    - What counts (`_sliver_hit`): an outline edge running along the line,
      or an outline whose outermost point touches it.
    - Copper crossing the line does not count. A first version counted
      every vertex within 5 µm. On BMS C1 it moved x1 three times, because
      flattened zone arcs have µm-short edges, and it moved y0 for vias
      centred on y = 60, which the crop cuts straight through.
  - **After the fix**, same region:
    - one move, x1 142 → 142.01 (an F.Cu zone edge);
    - 981 k tets, no degenerate ones;
    - 1712 s, peak memory 3.6 GB.
    - Where the time went: copper import 855 s, crop 1028 s, fragment of
      652 solids 607 s, volume mesh 58 s (default mesh sizes, no heat
      sources).
  - Moving the region by hand to [84.37, 60.41, 142.53, 99.63] also worked.
  - Test: `tests/test_region_edge.py`. Unit cases, plus a synthetic 4-layer
    board whose zones end on the crop line, or 0.6 / 3 µm short of it. It
    meshes with both copper sources (kicad-cli 10.0.8 from the
    cloud-cad-tools image). The plain rectangles there meshed even before
    the fix: the failure needs a crowded crop face like BMS C1's.
- **The geometry cache was never read back** (fixed with the above).
  - **Cause:** the via-grouping loop in `build()` reused the name `gkey`
    for its group key. That overwrote the cache key from `geometry_key`, so
    `geometry.json` held `key: [0.2]`.
  - **Effect:** every board with vias logged "the geometry could not be
    read back; building once more without the cache", and fragmented twice.
  - **Fix:** the via group key is `vkey`. Fresh builds now fragment once
    (the 4-layer buck DC-DC board 560 → 326 s). A cached rebuild of the MHz board took 77 s.
- **Tried and dropped:**
  - Intersecting the fused solids with per-layer boxes: over 10 min for one
    layer.
  - Fusing 8-gons into the faces to fill drill holes: 120 s.
  - Via **cylinders** of the drill radius fitted into KiCad's holes. The
    merge was fast (104 s), but surface meshing failed on thin boards: the
    test boards gave "unable to find …" or segfaulted with
    algorithms 6, 1 and 5. A full via cylinder at the 0.5 mm copper size
    also gets 2 segments per circle and overlapping facets unless curvature
    sizing is on.
- **The 4-layer buck DC-DC board, fresh:** copper 31 s (13 s cached) vs 80 s; fragment 231 s vs
  336 s; build 361–384 s vs 554 s. Tmax within 0.04 K. Fallback (kicad-cli missing) logs why and matches the built-in.

## What the fragment costs (the 4-layer buck DC-DC board, measured)

`KT_STOP_AFTER=fragment_stats` stops right after the fragment and writes
`thermal_sim/fragment_stats.json` (time, solids, volumes, faces, per-group
volumes). Runs on the same machine, single-threaded unless noted:

| Run | Fragment | Solids in | Faces |
|---|---|---|---|
| baseline (16-gon land on every layer a via crosses) | 727 s | 807 | 24,994 |
| `Geometry.OCCParallel=1`, 4 threads | 728 s (one core busy) | 807 | 24,994 |
| + `OCCBooleanSimplify=0` | 693 s | 807 | 24,994 |
| no vias | 119 s | 225 | 6,357 |
| no zones (pads / tracks no longer absorbed) | 2,133 s | 1,691 | 36,472 |
| no tracks | 715 s | 749 | 23,977 |
| no lands | 282 s | 514 | 17,806 |
| 8-gon lands aligned with the via prism | 666 s | 894 | 23,480 |
| **isolated lands left out (now the default)** | **336 s** | 544 | — |

- **Isolated lands:** 263 of the 4-layer buck DC-DC board's via lands touched no copper on their
  layer (the via in a plane's clearance hole): 164 on In1, 46 on In2, 53
  on B.Cu. Each was a separate solid pierced by the via. `_land_touches`
  keeps a land only if it is inside a zone, touches a zone fill, a pad or a
  track; `KT_KEEP_ISOLATED_LANDS=1` keeps them all. MODEL_VERSION 10.
  - **Outer layers keep them (MODEL_VERSION 19).** Under a cold plate a
    via without its B.Cu land ends 71 µm up in the laminate and touches the
    plate through its 0.07 mm² end (≈566 K/W through a 10 µm mask, vs ≈159
    K/W for the plated barrel): 13 SW vias by Q2 ran at 33 °C at their
    bottoms, Q2 read 2.1 K too hot, and copper fill looked useless.
  - **Via tenting** (`mask.via_tenting`): per via `(tenting (front no)
    (back no))`, else setup `(tenting ...)`, else KiCad 8 `viasonmask`;
    untented vias get a land opening (size + 2 × pad_to_mask_clearance).
    The buck board tents by default; 19 vias (the SW vias) are untented.
  - The 4-layer buck DC-DC board: Tmax +0.02..+0.08 K, towards the adaptive-converged values.
- **Synthetic:** 3 slabs + N 8-gon via prisms: 36 / 72 / 144 vias take
  0.9 / 2.5 / 7.7 s (about N^1.6).
  - Pre-cutting the holes in 2D and filling them with prisms is much
    *slower* (118 s at 144 vias; glue "full" 27 s), as is tiling the slabs.
  - OCC splits a pierced face faster than it merges faces with many holes.
- **KiCad's export:** `kicad-cli pcb export step --no-board-body
  --no-components --include-tracks --include-pads --include-zones
  --include-inner-copper` (KiCad 10.0.8 from Docker Hub) takes 3 s, or
  16 s with `--fuse-shapes`.
  - Fused, copper joins across layers by net through round via barrels: 36
    solids, 1,894 curved faces, copper volume equal to ours.
  - Outer pads are 5 µm thicker unless `--no-extra-pad-thickness`.
  - Fused copper + 3 dielectric slabs merged in 112 s (no STEP parts). But
    vias lose their own conductivity, barrel walls (25–35 µm) would need
    tiny elements, and curved barrels are what we replaced with prisms. Not
    adopted; a possible source of copper outlines only (3 s vs our 80 s
    copper step).
- **Numba / C / Python threads:** no help; the time is inside OCC's C++
  general fuse.
- **Booleans cost what the model holds, not just their arguments.** A 2D
  fuse of 19 small polygons: 0.03 s in an empty model, 6.7 s in one with
  ~58k entities. So any 2D boolean that `build()` needs before the fragment
  belongs in a scratch model (`gmsh.model.add(...)`, then
  `gmsh.model.remove()` and `setCurrent`), or is better avoided:
  - KiCad copper (`_kicad_copper`), LibreSolar BMS C1 (135 × 70 mm, 4
    layers, 805 vias): one 2D cut per face in the main model, ~1050 s
    (563 s cropped to ~20 × 23 mm); the same cuts in a scratch model
    holding only the import, 99 s; faces rebuilt without booleans in a
    second scratch model, 35 s in a full build (vias done at 1 s, last
    copper line at 37 s; ~22 s of it is the STEP import itself).

## Gmsh 5 and the nightly (experimental feature `gmsh_nightly`)

- Gmsh 5.0.0 was released on 18 Dec 2026 (PyPI, Homebrew). `fetch.ACCEPT`
  takes 4.11 to 5.x; the pinned copy (`PINS`) and the `[all]` / `[gmsh]`
  extras stay on 4.x. CI runs 4.x on Python 3.10 and 5.x on Python 3.13.
- Gmsh 5's own default 3D algorithm is 11 (parallel Delaunay); KiTherm sets
  `Mesh.Algorithm3D` itself, so its meshes don't change algorithm.
- A copy outside the accepted versions is named with the reason
  (`gmsh_loader.passed_over`) in `kitherm env` and on the start page.

- `fetch.fetch_gmsh_nightly` downloads `gmsh.info/bin/<OS>/<asset>-sdk.tgz|zip`
  (Linux `gmsh-nox-git-Linux64-sdk.tgz`, macOS `gmsh-git-MacOSARM-sdk.tgz` /
  `gmsh-git-MacOSX-sdk.tgz`, Windows `gmsh-git-Windows64-sdk.zip`), checks
  the `.sha256` next to it, keeps `gmsh.py` + libs in
  `<tools>/gmsh-nightly/` with `.ok` (version, build date, sha). Same sha
  upstream = no download. `KT_GMSH_NIGHTLY_URL` points it at a fake site
  (tests); `KT_GMSH_NIGHTLY=0/1` overrides the setting.
- While on: the loader tries the nightly first and skips the remembered
  Gmsh; `geometry_hash` gets
  `_gmsh_nightly`, so 4.x and nightly meshes never reuse each other.
  Not fetched -> a Gmsh 5 of the user's own first (`gmsh_loader.own_gmsh5`:
  Tool locations, GMSH_PYTHON, system dirs, this Python, other Pythons; no
  import), then the normal order, with a log note.
- `gmsh_loader.planned()` says what the next build loads without importing;
  the server loads Gmsh once (`describe()`, cached in sys.modules), so
  Settings › Tool locations adds "Next build: …" after a switch or fetch
  (builds are subprocesses and pick it up). Ticking the switch with no copy
  and no own Gmsh 5 starts the fetch.
- Own development build side by side: `pip install --pre --no-deps --target
  ~/gmsh5 -i https://gmsh.info/python-packages-dev-nox gmsh`, then
  GMSH_PYTHON=~/gmsh5 (checked: loads and meshes). A plain `pip install --pre
  -i …` into a venv with system site-packages says "already satisfied" by 4.x.
- BMS C1 power-stage region (9.16 M tets, 8 TOLL sources), 4.15.2 vs
  5.0.0.dev20261201, same machine, back to back: copper conversion 676 ->
  345 s, fragment 643 -> 505 s, surface 80 -> 60 s, volume 599 -> 227 s,
  mesh 2135 -> 1300 s (-39 %); tets +0.008 %; per-source Tmax identical to
  0.01 K; mesh peak memory 6.5 GB both. No code change was needed for the
  KiTherm build on 5.0 (the changelog's boolean/transform changes didn't
  bite). The buck board, same container: fresh build 289 s (4.15.2) vs
  287 s (nightly), every stage the same; another session had measured
  170 vs 279 s fresh and 49 vs 106 s rebuild on its machine.
- Cores busy per stage (case_studies/gmsh5_nightly, cpu_sample.py +
  cpu_stages.py, 4 cores): export 1, fragment 1, tags 1, surface 3.6-3.7,
  Delaunay volume 1, checks 1, in both versions. HXT volume: BMS C1 2.4-2.5
  cores, 162 s (4.15.2) / 131 s (nightly) vs Delaunay 485 / 145 s, 8.30 M vs
  9.16 M tets, Tmax within 0.03 K; buck 3.0-3.1 cores, 142-146 s vs Delaunay
  90 s. So neither mesher wins everywhere; Delaunay stays first.
- Mac builds have OpenMP: pip 4.15.2 macosx arm64 and the MacOSARM nightly
  SDK embed LLVM openmp 14 (strings in libgmsh); Homebrew gmsh depends on
  libomp. KiTherm used to cap General.NumThreads at min(8, cpu_count); now
  `model.gmsh_threads()`: KT_THREADS, else settings.json gmsh_threads (0 =
  every core), else os.cpu_count(). `model.algo3d()`: KT_ALGO3D, else
  mesh_algo3d (delaunay | hxt), else delaunay; Settings › Tool locations ›
  Meshing; not in the mesh fingerprint (applies from the next build).
- Run-to-run noise is about 20 % (4.15.2 Delaunay volume on BMS C1: 599 s,
  later 485 s). One run per setting is not enough for <20 % claims.
- Deck figures: `kicad-cli pcb render` works in the KiCad 10 chroot; fetch
  the board's standard 3D models from gitlab.com/kicad/libraries/
  kicad-packages3D raw URLs (reachable) into a folder, point KISYS3DMOD /
  KICAD6..10_3DMODEL_DIR at it, and write renders beside the board (the
  chroot only sees the scratchpad). LibreSolar's manufacturer models are
  not distributed. The Mesh › 3D view screenshots fine in headless Chromium,
  but zooming in hard (Ctrl+wheel x45) crashed the page; use
  MeshPreview._cut for a close-up section instead (figures.py section).

## Custom pads

- **Reading:** `kicad._pad_primitives` turns `(primitives ...)` into
  `Pad.prims`, in the pad frame before rotation:
  - gr_poly / gr_rect / gr_circle are filled, via `_shape_points`
  - gr_line / gr_arc / gr_curve are thickened by their width (`_thick`,
    `_bezier`)
  - the outline width of closed shapes is ignored
- **`kicad.pad_polygons(p, custom)`:** returns the anchor (unless it is
  under 1 µm) plus the primitives, rotated by `p.angle` (absolute, like
  `pad_polygon`) and moved to the pad.
- **Used by:** model copper, `_solder` (with the `custom` parameter
  through `_step_source`), the box attach (`_pad_attach`, see "Box attach on
  many overlapping pads" in the traps), `parts3d.pad_contacts` (samples
  over all shapes; the size is the shapes' bounding box) and
  `server.board_json` (one pad entry per shape).
- **Option:** `geometry.custom_pads` (default on).
- **Fingerprint:** `geometry_hash` adds `_custom_pads` only when the board
  bytes contain custom pads (by regex), so other boards' meshes stay
  fresh.
- **The 4-layer buck DC-DC board check:** Q1 and Q2 each have 3 custom drain pieces (5.02 +
  0.41 + 0.41 mm²). The tabs line up with pins 1 and 4. Solder per FET
  grows from 21.5 to 23.1 mm² (the pieces overlap the drain pad). The F.Cu
  copper is unchanged because the pieces lie inside the SW pour.

## Mesh sizes

`mesh` = {fine (near heat sources), copper, max, source (in heat sources,
optional)}.
- **With `source` set:** the near-source Threshold field is wrapped in a
  `Restrict` field limited to the board volumes, and a Constant field
  (`IncludeBoundary`) gives `source` inside the box-source and attach
  volumes. Where they meet, the Min field takes the smaller.
- **With `source` unset:** the old behaviour is kept exactly (fine at the
  body surfaces, growing inside). The mesh fingerprint is unchanged, so old
  projects keep their meshes.
- **STEP part auto size** uses `source` (else fine) as its lower bound.
- **Auto values:** `project.auto_mesh(proj, board)` returns
  {key: {value, why}} via `api_mesh_auto` (POST, the browser's project).
  Values are rounded to 2 significant digits by `_r`.

## Memory (sysmem.py): watch and stop, no estimates

The user decided against pre-run estimates; only watching and an automatic
stop are wanted.
- **`system()`:** total and available memory (psutil, else `/proc/meminfo`,
  macOS `sysctl` + `vm_stat`, or Windows `GlobalMemoryStatusEx`; capped by
  a cgroup limit).
- **`tree_rss(pid)`:** the job's process tree (psutil, Linux `/proc`,
  macOS `ps`; Windows needs psutil).
- **Peaks:** `peak_self` / `peak_children` (`resource`) become `peak_mem`
  in `model.json` and `case.json`.
- **Guard:** `server.Job._watch` samples every second. Above
  `limit_pct()` (setting `memory_limit_pct`, default 90, 0 = off; edited
  in Settings › Tool locations), it terminates the job (then kills it after
  10 s) and emits a "stopped by the memory guard" line. `JOB.status()["mem"]`
  feeds the readout above the log.
- **Action:** `sysmem.guard_action()`: KT_MEMORY_GUARD, else setting
  `memory_guard_action` (`stop` default / `warn`). In `warn`, `_watch` emits
  one "memory above the limit ... Keeping going" line per crossing, sets
  `mem.over` (the readout turns red) and never kills.
- **Not covered:** command-line runs are not guarded.
- **Own solver memory:** `fem.solver_memory()`: KT_LINEAR, else setting
  `solver_memory` (`direct` / `lowmem`); `_default_kind(None)` returns
  `"lowmem"`, so solve_case and solve_case_units (coupling) use it; the air
  (unsymmetric) stays direct. `Linear._lowmem`: CG with pyamg smoothed
  aggregation if importable, else Jacobi; rtol 1e-10 and the true residual
  checked (<= 1e-7), with up to 3 restarts from x because Jacobi-CG's own
  residual drifts over thousands of iterations (buck: CG said converged at
  a true 6e-6). In `solve_system` the Newton step is solved for the new T
  from the current T (the work shrinks as Newton converges), and
  `fem._WARM` starts each natural-convection round from the last field.
- **BMS C1 one linear solve** (1.5 M nodes, 21.5 M nnz, 4 cores): SPARTA
  direct 31 s / 5.4 GB peak (its analyse predicted 14.3 GB: factor_bytes +
  front_bytes overestimates); CG + pyamg SA 241 s / 1.3 GB, 330 its, setup
  9.5 s; CG + Jacobi 352 s / 0.39 GB, 5560 its; all within 2e-10 K.
- **Measured peaks** (Linux, Gmsh 4.15, Elmer 26.2):

  | Run | Mesh | Mesh peak | Solve |
  |---|---|---|---|
  | inverter crop T94 | 820 k | 1.0 GB | 170 k, 638 MB |
  | inverter full | 4.9 M | 3.3 GB | 956 k, ≥ 3.0 GB (stopped early) |

- **Elmer note:** on the T94 inductor case, ILU(2) factorised for 5 min and
  failed with "Too many iterations", while the automatic multigrid retry
  solved it in 24 s. Consider multigrid first for STEP-part cases.

## Installation guide

`kitherm/docs/INSTALL.md` is the one source. GitHub renders it, and
the app shows it at `/guide.html` through `api_doc?name=INSTALL`, with a
small built-in Markdown renderer (headings, lists, tables, fenced code with
a copy button). `api_doc` serves only the names in `Handler.DOCS`. The
Elmer instructions cover:
- **Ubuntu:** PPA `ppa:elmer-csc-ubuntu/elmer-csc-ppa`, package
  `elmerfem-csc`
- **Windows:** the `.exe` installer from CSC's binaries page
- **macOS:** build from source (`macOS.md` in ElmerCSC/elmerfem); there is
  no official Homebrew formula
- **Docker:** wrapper (untested)

## 3D painted mesh (mesh preview)

`MeshPreview.shells()` returns the shell of each body: the tetrahedra faces
seen once, or shared by two different bodies, found with lexsort and
adjacent-row compare.
- **Payload:** per-body triangles and unique edges, model frame, cached as
  `preview/shells_<key>_<limit>.bin`.
- **Large meshes:** above 3 M triangles, the laminate's inner faces go
  first, then the copper-laminate interfaces.
- **Viewer:** `view3d.meshScene` uses compact per-body vertex buffers;
  `userData.set()` handles zScale, explode, edges, show per kind, and the
  clip plane. `renderer.localClippingEnabled` is on in `createViewer`.
- **Stale responses:** `loadMeshPreview` uses a request token
  (`S.mpReq`), so a slower earlier PNG cannot overwrite the 3D view.

## Pipeline

1. `kicad.py` reads the `.kicad_pcb`: stack-up, Edge.Cuts outline, footprints,
   pads, zones (filled polygons), tracks, vias. No dependencies.
2. `project.py`: a project file `<board>.thermal.json` next to the board
   holds the heat sources, materials, region, boundary conditions and mesh sizes.
3. `model/` (`build()` in `builder.py`, one module per stage) builds the Gmsh OCC geometry and mesh: `thermal_sim/model.msh`
   plus `model.json`.
4. `elmer.py` converts `model.msh` with `mesh_io.py` (ElmerGrid only with
   the setting `mesh_converter: elmergrid`), writes `case.sif` and runs ElmerSolver into
   `thermal_sim/<case>/`.
5. `results.py`: per-source Tmax, rise, Rth, heat out per boundary, energy
   balance. Fixed-temperature heat comes from Elmer's nodal "temperature
   loads" in the VTU (a node shared by fixed groups split equally); the
   scalars.dat total is the fallback, shared out by the gradient estimates.
   **Never judge the mesh by the P1 gradient estimate** (−k ∇T·n A of the
   tet behind each face): the 4-layer buck DC-DC board full board +8.9 % while Elmer's reaction
   heat was 2.0004 W for 2 W, and it gave −1.07 W through the insulated
   `top`. Insulated groups now report 0 W. Two fixed BCs at different T
   that touch exchange heat along the shared edge (test: 25 / 30 °C, ±321 W
   for a 0.5 W part); `notes` says so. Also maps and sections.
6. `server/` + `web/`: the 7-step browser UI (`python -m kitherm`).
   - The 3D views are in `web/view3d.js`, using three.js vendored in
     `web/vendor/` (no CDN, works offline). Coordinates: KiCad x -> X,
     KiCad y -> Z, height -> Y.
   - Board layers are exaggerated by the thickness factor. Part bodies are
     drawn at their real height (`server.part_height()` estimates heights
     for non-source parts).
   - Test the views headless with Playwright, launching Chromium with
     `--use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader`.
   - **Opacity:** every viewer has an opacity slider. Materials made with
     `fadeMat()` follow it; it is remembered per viewer in `localStorage`
     and defaults to 0.8 (1.0 for results).
7. `models3d.py`: component sizes from the 3D models, on request only
   (`python -m kitherm parts`, or the UI button), written to
   `<output>/parts.json`.
   - **Path variables**, in order: env, KiCad's `kicad_common.json`, the
     `model_dirs` setting, then the standard library folders. A defined
     `KICADn_3DMODEL_DIR` stands in for the other versions.
   - **Bounding boxes:** STEP via Gmsh `importShapes` with
     `Geometry.OCCBoundsUseStl=1` (tight bounds); WRL by parsing `point
     [...]` (units are 0.1 inch, so x2.54). Cached in
     `~/.cache/kitherm/model_bbox.json`.
   - **Transform:** scale, then rotate by -x, -y, -z degrees, then offset.
     Model y is up, footprint y is down; bottom-side parts are mirrored.
   - **Embedded models** (`kicad-embed://`, zstd + base64): need `zstandard`
     (a required dependency on Python < 3.14; the setup page asks for it) or
     Python 3.14's `compression.zstd`. If missing, the model is skipped with
     one hint line, never an error, and never installed automatically.
   - **User edits:** `parts_override` in the project file (`{ref: {t}}`)
     takes priority. `bodyOf()` / `withBodies()` in app.js merge estimate,
     model and edit.
8. `preview.py`: the mesh preview, painted on the server with numpy point
   sampling and line drawing, PNG via zlib, cached in `<output>/preview/`.
   It reads `model.msh` directly (`read_msh`), so no Elmer is needed.
   - **Sections:** cut tetrahedra like `Case.slice_view`.
   - **Timing:** a small board about 2 s per image; inverter 5 s for the top
     view and 10 s for a section.
10. **Layer previews and vias.** `MeshPreview.layer(name)` is a horizontal
   tetrahedron cut (vectorised, in `_cut`, shared with sections) at the
   middle of a stack-up layer.
   - Vias come from `model.json["vias"]` (x, y, drill, z0, z1, written by
     `model.build`; no `MODEL_VERSION` bump). Older meshes fall back to the
     board's via list.
   - They are drawn as magenta rings; sections get markers where a via
     crosses the plane.
   - The 3D painted view (`paintedStack`) stacks every image at its z.
11. **Blender viewer** (`blender/`), adapted from the author's earlier coil
   EM mesh viewer.
   - `view_core.py` (numpy): `slice_tets`, surface, edges, cut, layer cut,
     vias, inferno colours. `__init__.py`: GPU shader with a clip plane, a
     polyline wireframe, the `Thermal Clip` empty and a depsgraph handler.
   - The data comes from `blender-export` as `view.npz`, with nodes in mm.
   - **Tested headless** with the pip `bpy==5.0.*` wheel in a Python 3.11
     venv: register, load, every option, clip and unregister all work. The
     GPU drawing itself needs a display.
11b. **coilsim-view/1 export** (`blender_export.export_coilsim`), written
   alongside `view.npz`. It is a generic mesh-viewer layout: SI
   units, 0-based linear tets oriented positively, `"id:name"` bodies and
   boundaries, `scalar_T` (°C), and `cell_qmag` / `cell_Q` / `cell_k`.
   - Per-tet values are computed in msh tet order, from the nodal T mapped
     through `_match_nodes`.
   - Checks: ∫Q dV = 3.000 W and positive volumes.
12. **Clean-up** (`cleanup.py`, `api_disk` / `api_clean`, `clean`
   command).
   - It deletes only inside `output_dir`, removes symlinks without
     following them, and counts sizes per inode.
   - `elmer.solve` hard-links the shared Elmer mesh into each case
     (`os.link`, with a copy as fallback); this saved about 240 MB per
     case on the inverter.
13. **Results colour range:** `view_range` (per case) in the project.
   `colourRange()` in app.js; the 3D surface recolours in place via
   `group.userData.recolor`.
9. **3D results:** `Case.surface3d()` sends a binary payload (uint32 header
   length, JSON header, float32 xyz, float32 T, uint32 indices), shown by
   `resultsScene()` in view3d.js.
   - The inverter is 635 k triangles, 12.7 MB.
   - Above 1.5 M triangles only the up/down faces and the heat sources are
     sent.

The command line mirrors the UI:

```bash
python -m kitherm init board.kicad_pcb        # default project file
python -m kitherm check board.thermal.json    # validate
python -m kitherm run board.thermal.json      # build if needed + solve + report
python -m kitherm env                         # which Gmsh / Elmer are found
```

To force a rebuild after changing code, run `build` explicitly.

## Part tops and the h map

- `src_<REF>_top` = faces of a heat source that `model._faces_away` says
  look away from the board (|n_z| > 0.95 at the face's parametric centre,
  inside the part just below / outside just above), or the old rule with
  1e-4 tolerance. The old 1e-6 bbox rule missed STEP models whose tolerance
  pads bboxes (TDSON-8: no top, tops at the sides' 40 W/m²K).
  `_surface_groups` 3 (meshes re-mesh, geometry caches stay).
- Results "h map": `/api/view3d?field=h` → `Case.surface3d(field="h")`,
  un-indexed (3 nodes per triangle) so each face is flat; h per group from
  results.json `surfaces[g].h_W_m2K`, NaN (grey) where none.
  `resultsScene` paints with viridis when `head.field == "h"`.
- Deck map: `docs/natural_convection/make_hmap.py <out> <case>` (PIL).

## Pad-edge mesh sizes and the adaptive stop rule

- `model._pad_edge_fields`: per source, the curves of `cu_` volumes in the
  outer copper level within one near size of its outline → Distance
  (Sampling 40) → Threshold(near × 0.25 at the edge, to max over
  h + 4·near + 2·max) → Restrict(board vols); kept in adaptive passes.
  MODEL_VERSION 13. Measured on the analytic study (see README table) and
  The 4-layer buck DC-DC board (+27 % elements).
- Dead ends: a second ring at near/20 along a 50 mm strip meshed for > 10
  min; a grading that held near size out to 5 near sizes made the whole
  board 0.2 mm (2.5 M el); env vars are not in the mesh fingerprint (use
  mesh settings for experiments, or nothing rebuilds).
- adapt: converged = two passes in a row within tolerance on Tmax and on
  each source's coolest source/attach node; the predicted stop only from
  the third refinement and with this change within tolerance.

## Solve robustness (from the analytic verification study)

- Box source over bare laminate: `z_base` is the top of the outer copper
  level, so with no copper under it the attach floated 35 µm above the
  laminate (the outer level's gaps are empty) and MUMPS returned ~-8e15 C
  with energy error -100 % and exit 0. Now the attach footprint minus that
  layer's copper is filled down to the laminate (MODEL_VERSION 12), and
  `_check_box_sources` stops the build if a box source still has no face
  path to diel_/cu_/via_ volumes.
- `results.physical_problems` (non-finite T, T below every boundary T
  unless a negative flux BC, rise > 1e4 K, |energy error| > 5 % unless from
  the gradient estimate) → `res["problems"]`; `report` / `run` exit 1,
  `adapt` and the coupling / network base cases raise (`results.check`).
- `T_mean_C` of sources and solids is volume-weighted (`Case._vol_mean`).

## Per-part mesh sizes (`mesh.per_part`)

- `project.part_sizes(proj, mesh)` → {ref: near, inside, step, user, why};
  `auto_mesh` returns it as `parts` and `per_part` (Auto all switches it
  on). near = smaller side / 10 within 0.02..max (not the copper size:
  copper keeps its own field); attach / solder = min(near, copper); box
  inside = min(t/4, side/8) or `source.mesh_size`; 3D solids =
  `_part_size` with floor near/2 via `mesh["_near"]` (build-local, stripped
  from model.json, which gets `part_sizes`).
- model/sizes.py: per source one Distance → Threshold → Restrict(board vols)
  field (its near), Constant fields for its box body and attach; the
  global near / in-source fields are skipped. `source.mesh_size` is popped
  from the geometry key (mesh only).
- Why: with one size, Auto all on the 4-layer buck DC-DC board set "in heat sources" 1 mm from
  the 4 mm L4 box, and that was also the floor inside the 3D models (U1 is
  0.9 mm tall).

## STEP part models (Part models step, `parts3d/`)

- **Data:** `source["body_model"]` = {enabled, file (override path), path,
  key, split {"<solid index>": ["rrggbb"]}, mesh_size?, solids: [{id, name,
  rgb, volume_mm3, role source|conductor|ignore, material, k, power}]}.
  - `source.power` is kept equal to the sum of the source solids
    (`P.source_power`).
  - `attach.t/k` is the solder; contact is forced to pads.
  - The UI's internal step id is 9, shown as "3"; the later steps keep
    their ids 3–7 and show 4–8.
- **Die inside:** `split["die"]` = {host, w, l, t, attach_t, on "pad" |
  "height", z, dx, dy} (mm, model coordinates; `{}` = all defaults).
  `load_shapes` → `add_die`: boxes cut out of every row they overlap (the
  host becomes the cavity's mould), rows `die` / `die_attach` with `added`,
  `host`, `place`, `size`. "pad" = the highest *piece* (per volume, not per
  row: a colour split's leads + pad are one row) under the die centre whose
  top is below the host's mid-height. Being in `split`, it is in the inspect
  cache key and the mesh fingerprint for free. The die's host gets no
  colour groups (its cavity faces have no colour). part-inspect prints a
  ValueError's message alone so the UI shows it (a die that does not fit).
  `{}` is falsy: test `isinstance(split.get("die"), dict)`.
  **Pad height from the face, not the bbox:** OCC bounding boxes are padded
  by the shape tolerance (5 µm on KiCad's HTSSOP-28). A die placed on the
  bbox top sat on a 5 µm gap, was not merged with the pad (no shared mesh
  nodes) and gave θJA 54.8 instead of 21.2 K/W on AN-1520's ideal board.
  `_up_faces` evaluates each upward plane face's z on the surface. Check a
  new die with shared nodes between `src_<REF>_die_attach` and the pad
  group in model.msh.
- **Solid ids:** `s<i>` (import order), `s<i>c<hex>` (pieces split off by
  colour), `die`, `die_attach` (added die). `load_shapes()` is shared by the viewer (`part-inspect`
  subprocess, cached by file key + split + `INSPECT_VERSION`) and by
  `model._step_source`.
- **Gmsh/OCC traps found on the T94 inductor** (keep these):
  1. `occ.affineTransform` turns every face into an approximated B-spline,
     and the booleans then destroy solids. `parts3d.transform()` splits the
     placement into dilate + rotate + translate (it is a similarity; checked
     against `apply()` to 1e-13 mm).
  2. `affineTransform` segfaults if `Geometry.OCCBoundsUseStl=1` is on. Turn
     that option on only after the fragment.
  3. Curved faces touching tangentially (a wire on a toroid) break the
     fragment (`AcquiredSelfIntersection`; the solid loses most of its
     volume). `contacts()` fragments copies of each touching pair, checks
     the volumes and measures the shared area. `resolve_conflicts` drops the
     heat-free member of each failing pair, and `floating()` drops solids
     with no face contact (≥ 1e-4 mm²) to a grounded solid. This happens
     **before** the board fragment, otherwise their line contacts still cut
     the other solids' faces, and those faces then fail to mesh.
  4. A round wire on a flat pad is a line contact. The solder is extruded to
     2 × t (the model is lifted by t) so it cuts the leads transversally.
     **Except** under a flat-bottomed lead: if a kept solid has a horizontal
     Plane face at z_base + t overlapping ≥ 30 % of the pad's box, that pad's
     solder is t thick (up to the lead's underside, full contact anyway).
     Reason: the 4-layer buck DC-DC board U1 (VQFN RGY) pins have semicircular ends exactly as
     wide as their pads, so a rising solder wall is tangent to the pin end
     and leaves a crescent thinning to zero; Gmsh then fails with "Found two
     overlapping facets" (HXT) on faces 7 µm wide. A 1 µm boolean tolerance
     on a solder − model cut made it worse (the pins' 4.5 µm corner
     roundings stop meshing). An MSOP part: Rth 13.91 → 13.95 K/W.
     Also, the solder outline's x / y are snapped to model vertices within
     2 µm (pin walls 0.1 µm off the pad edge).
  5. Cutting a face that has zero-length (pole) edges makes Gmsh lose those
     edges' vertices ("1D mesh not forming a closed loop", "Impossible to
     mesh periodic surface"). `_solder` cuts keep-out boxes around such
     faces out of the solder.
  6. Curvature sizing needs `Mesh.MeshSizeMin`, or tiny spline details
     explode the mesh (the T94 wire alone ran for over 10 min without it,
     and takes 2 s with it).
  7. Meshed volumes of curved solids are smaller than the CAD volumes (the
     T94 wire is 7 % smaller), so `model.json` `volume_mm3` is now the
     **meshed** volume (`cad_volume_mm3` keeps the CAD one), and Q = P / V
     integrates exactly (Elmer reaction 0.9989 W for 1 W).
  8. After the board fragment, every piece a STEP solid became (including
     pieces shared with an overlapping solid, from `mapping`) must add up
     to ≥ 99 % of its volume, else the build stops and names the solid.
     **Do not** check the volume it *owns*: models draw solids
     overlapping (the 4-layer buck DC-DC board L4, an IHLP: terminals reach 6.7 mm³ each into
     the body, 414 → 400 mm³ owned), and the overlap legitimately goes to
     the later group. That is logged as a note, not an error. `unmeshed()` catches
     partial HXT failures, so a volume with no tets is never accepted.
- **`contacts()` speed (QFN / QFP with many pins).** It used to copy,
  fragment and remove the body once per touching lead: U1 of an imported 4-layer reference board
  (DRV8350R, RGZ0048L, 54 solids, 228-face body) took 165 s and the
  MSP430 (PT0048A) 106 s, so the Part models viewer sat on "Reading the 3D
  model" with a busy CPU and looked hung. Now:
  1. bounding-box prefilter (getDistance is about 0.1 s per body / lead
     pair on that body);
  2. one fragment of copies of all candidates (`_contacts_together`);
  3. only pairs with a solid whose volume that fragment did not keep go
     to the old per-pair test (`_contact_pair`, after getDistance), which
     still names the pair that cannot be merged.
  Pairs with no shared face are left out of `areas` (only `floating()`
  reads it, threshold 1e-4 mm²). U1 8 s, U2 7 s; conflicts and areas equal
  to the old code on all 16 embedded models of an imported 4-layer reference board.
- **Solder prisms (`model._merge_extrude`).** `_solder` used to fuse all
  pad prisms in one 3D `occ.fuse`: U1 of an imported 4-layer reference board (61 pieces; pad 49 is a
  big square plus 12 paste squares inside it) took 14 s on a crop and about
  2 min in the full board model. Now faces of one height are fused in 2D
  per cluster of overlapping boxes (`_clusters`), extruded, and only
  overlapping prisms of different heights are fused in 3D. Crop: 4 s;
  fragment topology identical (364 in, 504 volumes, 5,986 faces, 13,965
  curves), so MODEL_VERSION was not bumped.
- **Exposed pads.** A footprint with an exposed pad often points to a model
  without one: e.g. a `TSSOP-8_1EP_…` footprint with the plain TSSOP-8
  model, body 0.10 mm standoff, so a 50 µm air gap over pad 9.
  - `parts3d.pad_contacts` probes each pad by vertical rays against the
    placed viewer tessellation. Per-volume bounding boxes are not enough:
    a split group's combined bbox covers the exposed pad too.
  - Pads the solder cannot reach go into `part_info["pads"]`.
  - `body_model.fill_gap` (default 0.2 mm, in the mesh fingerprint) makes
    `model._solder` raise that pad's solder to the lowest model surface
    plus t. The gap comes from `pad_contacts` on the cached inspection
    (`gaps` argument, keyed by pad index `i`). `_lowest_above` (OCC
    intersect of a pad prism with copies of the solids) is only the
    fallback: inside the full board model it took minutes per part (U1: 25
    pads × 22 solids), which looked like a hung build.
- **Diagnosing "overlapping facets":** HXT prints it to stdout, not to the
  Gmsh logger. On a failed volume mesh, `overlap_hint` scans all surface
  triangles for ones shared by two faces and logs where, and which solids
  they bound (`KT_DEBUG=1` adds face types, areas and curves). First, for
  the surfaces Gmsh names ("… on surface A surface B", from the logger or
  the exception), it logs their KiCad-coords box, size in µm, area and the
  volumes they bound. It flags a face under 5 µm wide, and names the region
  edge when the face lies on one. Bisect by
  cropping the region around one part (`geometry.region`, `sources`
  filtered): a crop builds in under a minute, the full 4-layer buck DC-DC board
  takes about 15 min here (the 807-solid fragment alone is 9 min).
  - The better fix is a model with the pad, e.g.
    `MSOP-8-1EP_3x3mm_P0.65mm_EP1.68x1.88mm.step`, split by colour.
- **Suggestion keywords:** no "ep". KiCad package names contain it
  ("…-1EP_…_EP1.68x1.88mm"), and it turned the whole body into copper.
- **Physics note:** KiCad library models have no die or leadframe. A
  TSSOP-8 at 0.5 W with the whole body as the source gives 153 °C with
  k = 0.8 and 50 °C with k = 20 (box model 32.6 °C). That is why the
  suggestion is "IC package body (effective)" = 20 W/mK.

## Generated example boards (make_boards.py)

Every example must start from a `.kicad_pcb` that KiCad 10 opens. Check
with `kicad-cli pcb drc` (KiCad 10.0.8 image, cloud-cad-tools skill).
- **No board-level `(net "NAME")` lines.** KiCad 10 boards (version
  20260206) name nets only on pads, zones and vias; a board-level
  `(net "X")` fails to load ("need a number for 'net number'"). Our own
  reader ignores board-level nets, so this went unnoticed for a long time.
- **3D models are embedded**, never referenced by an absolute path or a
  library variable: `models3d.embedded_files_block({name: bytes})` writes
  KiCad's `(embedded_files ...)` block (zstd + base64), and the footprint's
  model path becomes `kicad-embed://<name>`. The checksum must be the
  lower-case SHA-256 of the uncompressed file: KiCad's loader accepts it
  and swaps in its own 128-bit hash on the next save. A wrong checksum makes
  KiCad drop the model with "Checksum error in embedded file". pcbnew's
  Python API does not expose `EMBEDDED_FILES::AddFile`.
- **Don't regenerate a study's projects** just to change one field:
  `default_project()` gains new defaults over time (solder mask, finish)
  that change the published results. Patch the field in the committed
  project instead.

## Setting up a case (what to ask the user / decide)

- **Heat sources.** Footprint references and watts. Pick a preset:
  `bare_die`, `smd_package`, `exposed_pad`, `resistor` or `custom`.
  - Body size defaults to the fab-layer package outline
    (`kicad.Footprint.body_box`), else the courtyard; correct it for bare
    dice (e.g. 1.00 x 1.56 x 0.27 mm). The fab box must span 35 % of the
    pads' extent on each axis and lie within the courtyard (a lone pin-1
    mark or a 0.06 mm fragment falls back). `local_box` (courtyard first)
    stays for part heights, outlines and airflow obstacles. Stored bodies
    are never recomputed. The project's `body_outline` ("fab" default, or
    "courtyard": `local_box`) picks the outline (`P.body_outline`,
    `new_source(..., outline=)`, the UI's *New bodies* select). Each source card has its own outline select (`outlineSelect` in app.js), derived by matching the stored box to `body_box` / `local_box`, else "own size";
    `case_studies/lm1117_to252/make_boards.py` pins "courtyard" so its
    committed results regenerate.
  - `contact: full` puts the attach layer under the whole body;
    `contact: pads` puts it under the footprint pads only. Use `pads` for
    soldered packages.
- **Boundary conditions.** Each one is assigned to surface groups:
  `bottom_cu`, `bottom_bare`, `top_cu`, `top_bare`, `edges`, `sources_top`, `sources_sides`
  (or the per-source groups `src_<REF>_top` / `src_<REF>_sides`). Anything
  unassigned is insulated. At least one fixed-temperature or convection
  boundary is required.
- **Large boards.** Crop with `geometry.region` = `[x0, y0, x1, y1]` in KiCad
  mm around the parts of interest. The crop faces become `edges`.
- **Mesh.** Start with the defaults. For accuracy, halve the sizes once and
  check that Tmax moves by less than a few %.

## Reference results (regression checks)

Use the public studies in `case_studies/` as regression checks. Their boards are
generated by each folder's `make_boards.py`, and each README lists the
expected results. The quickest is the LM1117 TO-252 study (still air, 2 oz):

| Project | Expected θJA (baseline) |
|---|---|
| `case_studies/lm1117_to252/lm1117_to252_L1.thermal.json` | 116.3 °C/W |
| `case_studies/lm1117_to252/lm1117_to252_L3.thermal.json` | 66.5 °C/W |
| `case_studies/lm1117_to252/lm1117_to252_L6.thermal.json` | 40.5 °C/W |
| `case_studies/lm1117_to252/lm1117_to252_L9.thermal.json` | 80.8 °C/W |

Run one after any change to `model/` or `elmer.py`, and re-run the
affected study (`study.py`) for a larger change. Restore the project file
with `git checkout` if the UI modified it.

The timings and checks quoted elsewhere in this file were mostly measured on
the two example boards: the 50 × 46 mm 4-layer buck DC-DC board
(`examples/buck_dcdc`, 3.5 W, still air or cold plate) and the MHz inverter
(`examples/mhz_inverter`).

## Installing the tools

- **Gmsh and SPARTA are not dependencies** (only `kitherm[all]` installs
  them). `fetch.py`, `gmsh_loader.py` and `sparta_loader.py` look in this
  order, and use the first copy that loads:
  1. the setting or `GMSH_PYTHON` / `KT_SPARTA_PATH`;
  2. `~/.cache/kitherm/found.json`, the last find;
  3. Homebrew, apt, conda and the Gmsh SDK (Gmsh only);
  4. the Python KiTherm runs on;
  5. a pip install in another python3 on PATH (`find_spec` run by that
     Python; only `gmsh.py` or the `sparta` folder is symlinked into
     `~/.cache/kitherm/linked/`, never the whole site-packages);
  6. `~/.cache/kitherm/fetched/` (`kitherm setup`: the pinned PyPI
     wheel, sha256-checked and unpacked; `gmsh.py` sits next to `libgmsh`).

  More on finding them:
  - `gmsh.py` uses `realpath(__file__)` to find libgmsh, so a symlink works.
    Outside Gmsh 4.11–5.x and outside SPARTA 0.3.9–0.4 is passed over.
  - `KT_FIND_EXISTING=0` skips steps 3 and 5. Use it to test the
    nothing-installed path in a container, which has its own copies under
    `/usr/local`.
  - The setup page's fetch button hands over to the app on the same port.
    The shutdown waits 2.5 s, or the page never sees "ready".
- **KiTherm has no required dependencies.** `uv tool install` puts only
  KiTherm (the release's wheel, under 1 MB) into its environment. At start, `pyenv.maybe_relaunch`
  re-executes it on the Python that has NumPy and SciPy:
  1. `KT_PYTHON` or the "python" setting (Settings, the setup page,
     `kitherm setup --python`);
  2. PATH;
  3. Homebrew's.

  More on the switch:
  - NumPy and SciPy are compiled for one Python version, so they can't be
    borrowed into uv's Python; running on the user's Python avoids that.
  - **Inside a venv,** `_candidates` keeps the base interpreter (same
    realpath, other packages).
  - **Before a relaunch,** `relaunch` clears the `GMSH_PYTHON` and
    `KT_SPARTA_PATH` values that the loaders set (marked by `KT_AUTO_*`).
    Without that, a 3.13 site-packages leaked into a 3.12 run and broke
    numpy.
  - **A Gmsh found in a folder is always linked on its own** (`fetch.link`).
    A site-packages folder on `sys.path` would put its numpy first.
  - **`kitherm[all]`** brings everything, and then no relaunch happens.
  - **zstandard is optional:** it doesn't block the start.
  - The library and the Python must have the same architecture (arm64 vs
    x86_64).
  - On headless Linux the pip wheel needs `libglu1-mesa libxcursor1 libxft2
    libxinerama1`.
- **Elmer.** Use ElmerSolver 9.0 or newer (26.2 tested); ElmerGrid is no
  longer needed (`mesh_io.py` converts the mesh, identical to ElmerGrid
  `-autoclean -names` apart from the start node of boundary faces). In a
  cloud container, see "Running Elmer in a Claude Code cloud container"
  below.
  - Found via the `elmer_bin` setting, the PATH, `~/elmer/bin`, etc.
    `HWLOC_COMPONENTS=-darwin` is set on macOS.
  - In a cloud container with no packages, build from source. Only GitHub
    (via git) and apt were reachable here; Launchpad and conda-forge have no
    usable package.

    ```bash
    git clone --depth 1 --branch release-26.2.1 https://github.com/ElmerCSC/elmerfem
    cmake -S elmerfem -B build -DCMAKE_BUILD_TYPE=Release -DWITH_MPI=OFF -DWITH_ELMERGUI=OFF -DWITH_OpenMP=OFF -DWITH_LUA=OFF -DWITH_Mumps=OFF -DWITH_Hypre=OFF -DCMAKE_INSTALL_PREFIX=<dir>
    make -C build -j4 && make -C build install
    ```

    Needs `gfortran cmake libopenblas-dev liblapack-dev`; takes about 25 min
    on 4 cores. Install somewhere writable (a scratch dir), not `/opt`.

## Running Elmer in a Claude Code cloud container

This is for the cloud container only. Never install into, or change, the
user's own machine or their local Elmer.

**What's available.** apt and conda don't have Elmer, and the PPA and GitHub
downloads are blocked, but Docker Hub works. Use the `cloud-cad-tools` skill.
- It lives in `.claude/skills/cloud-cad-tools/` in this repository
  In another repo, copy
  that folder into its `.claude/skills/` first.

**Setup:**

```bash
python3 .claude/skills/cloud-cad-tools/pull_image.py caopensource/ca-elmerfem latest /opt/elmerroot
.claude/skills/cloud-cad-tools/run_in_root.sh /opt/elmerroot <case-dir-in-repo> ElmerSolver case.sif
```

- The download is about 0.7 GB. "HTTP 429" is Docker Hub's rate limit; the
  script retries by itself.
- The image is a third-party build (Elmer 9.0, July 2025). Say so when
  reporting results.

**Using it with kitherm.** Point the command prefix at the wrapper:

```bash
export ELMER_CMD="$PWD/.claude/skills/cloud-cad-tools/run_in_root.sh /opt/elmerroot"
python -m kitherm run <project>.thermal.json
```

Or put the same string in the UI's "Tool locations › command prefix".
- `elmer.run()` passes the case folder relative to one base folder per run
  (the git top level, else the project folder) and sets `REPO` to it, which
  `run_in_root.sh` bind-mounts at `/work`.
- `/work` stays mounted after the first call. Before switching to a project
  under a different base folder, unmount `<rootfs>/work`.

**Read `cloud-cad-tools/SKILL.md` before debugging.** It covers:
- degenerate elements / NaN (sliver tets from unsnapped coordinates)
- `Heat Source` being per kg (needs `Density`)
- VTU output in metres with `Coordinate Scaling 0.001`
- mounts vanishing after a worker restart
- why you must `umount <rootfs>/work` (and `<rootfs>/proc`) before deleting
  the rootfs: while mounted, `<rootfs>/work` *is* the repository

**Conflicting advice.** cloud-cad-tools' Gmsh notes ("fuse copper in 3D,
not 2D") were written for older board-specific thermal scripts.
`kitherm` merges copper in 2D on purpose, because it is about 20x
faster. The 2D failures were most likely the hole-winding bug described
below. Keep the 2D merge.

**Fallback:** building from source with `git clone` (recipe above) also
worked in one session; git reached GitHub through the session's git proxy
even though plain downloads were blocked. It takes about 25 min. The Docker
image is quicker when Docker Hub is reachable.

## Lessons learned / traps (keep these in the code)

- **Zone holes.** KiCad stores a zone with holes as one fractured outline
  joined by zero-width bridges.
  - `kicad.unfracture()` splits it back into outer + holes.
  - Gmsh wants hole loops wound the **same** way as the outer loop (it
    reverses them itself). Holes wound opposite, as KiCad stores them, get
    **added** to the face.
  - The resulting malformed faces were silently dropped or left unmerged by
    the fragment: copper went missing, `top` area exceeded the region area,
    and the volume mesher failed with "duplicated / self-intersecting facets".
  - Sanity check: the `top_cu` + `top_bare` area should be close to the region area.
- **Top split (`top_cu` / `top_bare`).** Classified like the bottom (horizontal
  faces of cu_/via_ volumes). `P.migrate` (in `P.load`) and
  `expand_surfaces` / app.js `expand` read an old `"top"` as both. The mesh
  fingerprint has `_surface_groups: 2` (mesh only, not `geometry_key`), so
  meshes rebuild but the cached geometry is reused. For bare-copper
  emissivity studies (LM1117 copper-area sweep).
- **Vias are 8-sided prisms with the drill's area**, not cylinders.
  - Curved cylinder walls crossing the 35 µm inner copper levels produced
    folded surface triangles and HXT failures.
  - At typical element sizes Gmsh facets a 0.3 mm cylinder into about 6
    sides and loses 8.7 % of the via area, which made small bare dice ~2 % too
    hot.
  - Via conductivity: `k_cu * barrel area / drill area` (+ fill).
  - Meshed as their own volumes, conformal (fragment order diel -> via -> cu:
    a via's slice inside a copper layer becomes copper). Copper size field
    (`cu_` + `via_`), 0.1 mm near sources. The buck DC-DC board, whole
    (2.73 M tets, 462 s build, 4 cores): 289 prisms, 92 k tets (3.4 %),
    median 162 tets per 0.3 mm via, ~1,200 under Q2; one element across
    (8 triangles fanned from a centre node). `docs/via_mesh/` (make_images.py
    slices model.msh by volume group).
- **Speed.**
  - Union copper outlines in 2D, then extrude once: 3D fusing took ~20x
    longer.
  - Crop faces to the region in 2D before extruding: a 3D box crop took
    ~20 min on an 85 mm board.
  - Simplify outlines (Douglas-Peucker, 5 µm).
  - Skip pads and tracks lying wholly inside a zone.
  - Do not set `Geometry.ToleranceBoolean`; it did not help and slowed the
    fragment.
- **Snap** points within 2 µm of the board or region edge onto it, to avoid
  sliver volumes.
- **Solver choice.**
  - With a fixed-temperature boundary: BiCGStab + ILU2. ILU1 stalled at
    1e-9 on prism-via meshes.
  - With only convection/flux boundaries the system is nearly singular. ILU,
    CG and GCR stall or diverge (residual stuck around 1 or growing to 1e8)
    and row equilibration does not fix it. Use Elmer's cluster multigrid
    preconditioner: `Linear System Preconditioning = Multigrid`,
    `MG Method = Cluster`. `elmer.py` picks this automatically and retries
    with the other choice on "Too many iterations".
- **Linear tolerance.** Set per project with `solver.linear_tolerance` (UI
  step 6). `auto` gives 1e-8, or 1e-7 above 1 M elements.
  - Measured on the 4.3 M-element inverter board: 1e-7 vs 1e-8 changed every
    Tmax by at most 0.3 mK (< 0.001 % of the rise), the energy balance stayed
    exact, and the solve took 1,101 s vs 1,284 s (-14 %). It needed 6
    radiation iterations instead of 5, but 21 % fewer linear iterations.
  - Below 1 M elements the saving is negligible, and keeping 1e-8 keeps
    reference results exactly reproducible. On the 4.3 M-element
  inverter mesh, multigrid levelled off at about 1.4e-10, so 1e-10 never
  converged. Smaller boards give the same results at either tolerance
  (within 0.01 K).
- **Flat (zero-volume) tetrahedra.** Gmsh occasionally leaves one where
  coplanar faces meet, e.g. on a F.Cu/dielectric plane. Elmer prints `ERROR:: ElementMetric: Degenerate 3D element: N` and
  carries on.
  - `model/meshing.py` checks `minSICN < 1e-6` after meshing. If it finds any, it
    re-meshes the volume with the Delaunay mesher, then with HXT at
    `MeshSizeFactor` 0.97. That cleared the case in +25 s.
  - **Do not call `optimize("Netgen")` by default.** It segfaulted (exit
    -11, uncatchable from Python) with the user's local Homebrew Gmsh,
    although it worked with the pip 4.15 wheel. It is opt-in via
    `KT_NETGEN=1`.
  - Any flat tetrahedra that remain are logged with their location, and the
    run continues.
  - `elmer.check_solver_log()` treats a run as successful when Elmer printed
    `ALL DONE`, wrote the VTU, and shows no fatal message (Numerical Error,
    diverged, Too many iterations, crash). Degenerate elements become a
    warning, not a failure. Never test for a bare `ERROR` in the log.
  - `results.py` refuses NaN/inf temperatures.
- **Elmer's boundary-sum operator.** Only request `"Temperature Loads"` with
  `boundary sum` when a fixed-temperature boundary has `Save Scalars`.
  Otherwise Elmer prints an ERROR, which the runner treats as a failure.
- **Energy balance.**
  - Convection boundaries: compute heat out from `h(T-Ta) + eps*sigma*(T^4 -
    Ta^4)` on the boundary faces.
  - Flux boundaries: `q*A`.
  - Fixed temperature: use Elmer's reaction heat (and the element-gradient
    estimate). The gradient estimate under weak convection read -57 % on a
    correct solution.
- **Box attach on many overlapping pads (`model._pad_attach`).** A box
  source with `contact: "pads"` used to extrude every pad shape on the outer
  copper and fuse all prisms in one 3D `occ.fuse`, then build the copper
  fill the same way and `occ.cut` it against the copper.
  - **What went wrong:** a TOLL MOSFET footprint with thermal vias
    (PG-HSOF-8-1: a custom tab of 3 rectangles plus 42 plated-hole circles
    inside it, all pad "3"; 54 shapes on F.Cu) took over 20 min in that fuse
    on the public LibreSolar BMS C1 board (Q2–Q9, `exposed_pad`).
  - **Why:** an OCC boolean through Gmsh costs in proportion to the model it
    runs in, not just to its arguments. The same 54 prisms fuse in 1.5 s in
    an empty model; 19 polygons fuse in 2D in 0.03 s alone and in 6.7 s next
    to ~58k entities. With KiCad's copper loaded, even a 2D fuse of the
    remaining pads took ~18 s and the fill's cut ~26 s, per FET.
  - **The fix:** `_drop_contained` leaves out shapes wholly inside a larger
    one (every vertex inside and clear of its edges, no edge crossing, so a
    concave custom pad cannot swallow a pad that pokes out; 54 → 19 on the
    TOLL: the 7 circles straddling the tab's inner edges stay). `_union_polys`
    unites the rest in a scratch Gmsh model (`gmsh.model.add`, then
    `remove` and `setCurrent` back) and returns the merged outlines with
    their holes. Those are built in the board model with `poly_surface`
    (still snapped onto the copper's vertices with `_near`) and extruded
    once: no boolean runs in the board model. If the scratch union fails,
    it falls back to `_merge_extrude` in the board model.
  - **Holes snap too:** `poly_surface` snaps hole loops as well as the outer
    loop when given `snap` (only `_pad_attach` passes both), so a hole edge
    on a copper edge ~1 nm off leaves no sliver (MODEL_VERSION 16; check 4).
  - **Copper fill under pad contact:** built only from the pads on nets left
    out. Both copper readers keep every pad of a kept net, so the other pads
    always have copper under them (the fill added nothing for the TOLLs and
    cost ~45 s each). Contact "full" fills under the outline as before.
  - **Timings** (BMS C1, whole board, KiCad 10 copper, heat-source stage for
    Q2–Q9): fix in board-model 2D fuses 1098 s (Q2 509 s, then ~75 s per
    FET); scratch-model union 498 s (Q2 478 s, then 2.4–2.8 s per FET).
    Q2's lump is the first `occ.synchronize` after the KiCad copper import
    (py-spy: ~395 s in the old code too), paid once whatever the attach
    does; the copper import itself (~18 min, the per-face hole `occ.cut` in
    `_kicad_copper`) had the same model-size cost; it now takes 35 s, with
    no boolean in the board model (MODEL_VERSION 17, see "Copper from
    KiCad").
    Old code: ~13 min per FET (3D fuse ~6 min, fill cut ~7 min; stopped
    at 30 min in Q3). Attach area 95.1 mm² per FET, the 2D union of all 54
    shapes. Built-in copper, region cropped to one FET: 57 s → 3 s.
    ThinPAK 8×8 V2 (box source, pads) Rth 12.99 → 12.98 K/W.
  - **Check:** `case_studies/attach_pads_check/attach_pads_check.py` (a
    generated TOLL-like footprint; area, snapping, holes, build time).
  - **Not changed:** `_solder` (3D part models) still uses `_merge_extrude`
    in the board model, as its pads are indexed for the gap data. If a part
    model with many overlapping pads is slow, apply `_drop_contained` /
    `_union_polys` there too.
- **Stale meshes.**
  - The mesh fingerprint covers the project's geometry inputs, the board
    file and `MODEL_VERSION`. **Bump `MODEL_VERSION` in `model/keys.py` whenever
    the geometry code changes.**
  - Numbers are normalised in the fingerprint because the browser writes
    `1.0` as `1`.
  - `model.json` is deleted at the start of a build, and an empty mesh is
    never "up to date".

## Debugging a failing build

- **Build log.** The log is timestamped per stage (copper per layer, crop,
  fragment, surface mesh, volume mesh). Find the slow stage first.
- **`KT_STOP_AFTER=fragment`.** Stops after surface classification and writes
  `debug_geometry.brep` + `debug_dups.json`. The log warns about coincident
  unmerged faces, with board coordinates.
- **`KT_DEBUG=1`.**
  - Logs faces bounding a volume twice, faces with 0 or more than 2
    volumes, and tiny volumes.
  - On a volume-mesh failure, also saves `debug_surface.msh` +
    `debug_geometry.brep`.
  - Tags change when a .brep is reloaded, so check topology inside the build.
- **Reproduce on a small `region`.** A board area of ~20 mm builds in under
  a minute. Then switch features off (`include_tracks`, `include_vias`,
  `include_zones`, `contact`) and binary-search the offending items, e.g.
  by monkeypatching `kicad.load_board` to keep a subset of vias.
- **Overrides.** `KT_VIA_SIDES` (default 8) and `KT_TOL` (boolean tolerance,
  default 0) can be set in the environment for experiments.
- **Mesh quality.** Check with
  `gmsh.model.mesh.getElementQualities(tags, "minSICN")`. A few elements
  below 1e-3 are common in 35-100 µm layers and are tolerable with the
  multigrid/ILU2 choices above.
- **Scratchpad pitfall.** Do not name helper scripts after stdlib modules
  (e.g. `bisect.py`): Python imports them instead of the real module.

## Analyses of a solved case (`analysis.py`, `report.py`, Results > Analysis)

- **Variant solves:** a deep copy of the project, changed, solved as case
  `_<tag>` on the existing mesh, which is valid because powers, k and
  boundaries are not in `geometry_hash`. Keep the extract and `_drop` the
  folder. `list_cases` and Clean up hide or list `_*` cases.
  `project.set_source_power` scales a STEP model's heat-making solids in
  proportion.
- **Coupling:**
  - Unit fields are stored per source body's nodes (`coupling.npz`), with
    keys `"j|i"` and `"T0|i"`.
  - A zero-power solve runs only when the boundaries aren't all at T_ref.
  - Node order is the same across cases on one mesh.
  - The 4-layer buck DC-DC board results:
    - 4 solves, 111 s (one solve per source)
    - at the case's powers, within 0.0055 K (solver tolerance and VTU
      digits)
    - Q2 at 0.5 W reproduced the q2_half solve to 0.01 K
    - the matrix is not symmetric: Tmax sits at different nodes
  - **One factor for all unit solves (own engine, `KT_CPL_BATCH`, default on).**
    With natural h and radiation frozen, every unit solve has the same
    matrix. `_coupling_batch` writes one case `_cpl_<case>_batch` (every
    source at 1 W) through `elmer.solve(..., runner=)`, and
    `fem.solve_case_units` assembles once with the source bodies' Heat
    Source left out, factors once (`Linear.solve_many`: SPARTA factorize +
    back-substitutions, GPU solves residual-checked; SciPy splu), and solves
    T0 (no power) and u_j (source j's 1 W vector, built like `assemble`
    adds body heat). `T_j = T0 + u_j`; nodal heat `Kb T_j - (fb + f_j)`.
    `_unit_view` is a shallow copy of the batch `results.Case` with `temp`,
    `node_loads` and the meta's powers swapped, so `analyse()` and
    `network_of` run unchanged (their caches are geometry only).
    - Same results: theta 9e-8 K/W, boundary heat 3e-10 W, network 3e-6
      relative, on the radiation check board (rad, natrad, conv, and a 50 C
      fixed plate); the residue is the old path's VTU digits (%.10g).
    - The 4-layer buck DC-DC board (4 sources, natural + radiation): coupling
      120 -> 53 s, network 161 -> 91 s, theta within 4.5e-8 K/W.
    - Elmer, and unlinearised radiation (`linearise_radiation=False`), keep
      one solve per source; a failed batch logs a note and falls back.
  - **Radiation is linearised at the case** (`_variant(..., rad_lin=base)`
    → `proj["_rad_lin"]` → `elmer.write_rad_lin`), like natural h
    (`_natural_h`). Unfrozen, each unit solve ran its own radiation Newton at
    its own, much cooler temperatures, and the what-if overstated the rises.
    The overstatement was 8.7 K on the public BMS C1 power stage (8 TOLL at
    1 W, natural, ε 0.9), and 2.3 K / 1.4 K on `case_studies/coupling_radiation`.
    With the fix, BMS C1 matches to 1e-7 K (8 linear unit solves, 913 s on
    1.62 M nodes); its K/W drop from 13.7–15.3 / 9.2–12.7 to 12.6–14.2 / 8.2–11.6
    (`case_studies/coupling_radiation/bms_c1.json`, the README picture).
    - Secant h_rad = εσ(T*² + Tr²)(T* + Tr) at the case's field T*. Zero
      power then gives T_ref, and at T* it reproduces the non-linear
      residual exactly.
    - **One sif, both solvers:** `Restart File = "rad_lin.result"` and
      `Nonlinear System Max Iterations = 1`.
      - Elmer makes one Picard step from the restart: nodal h_rad at T*,
        then one linear solve. `Newton After Iterations = 3` never starts.
      - `fem.py` reads `<case>/rad_lin.npy` (the same field, K) and puts the
        frozen h in K at each face Gauss point. No Newton.
    - **Elmer ASCII restart layout:** ` ASCII 3`, `temperature : n n 1 :
      heat equation`, then `Perm: n n` with identity pairs, then values.
      `ASCII 1` / `Perm: use previous` are rejected ("Could not dertemine
      file format").
    - **Initial condition:** Elmer applies it first and the restart then
      overrides it (default `Restart Before Initial Conditions` False).
    - **Node order:** the result VTU keeps the mesh's node order (`mesh.npz`
      X / `mesh.nodes`) with both solvers. `write_rad_lin` checks the
      coordinates.
    - **Check board results:** SPARTA reproduces the case within 1e-4 K.
      Elmer is within 0.003 K (0.014 K with the parts at 2 / 1 W): its base solve converges with Newton on the
      nodal-interpolated T⁴, and the Picard step's interpolated h·T differs
      from that at the discretisation level.
    - **Boundary heat of a linearised variant:** `results.rad_flux(...,
      T_lin_C)` uses the frozen law (`Case.rad_lin_face`), as do
      `analyse()` and `analysis._boundary_q`. Heat out per W is then exactly
      1. With T⁴ at the unit solve's temperature it was not.
- **Heat through a dielectric layer:**
  - The flux through one horizontal plane (`plane_flux`: tet cut area ×
    k dT/dz) is off by up to 5 %, because linear elements are not
    conservative plane by plane.
  - The average over 10 planes in the slab came within 0.05 % of 3.5 W.
  - A volume integral over the tets whose centroid is in the slab
    over-counts tall via tets that reach outside it (+5 %).
- **Probes:**
  - `results.Locator` is a uniform cell grid over simplex bounding boxes
    (CSR via argsort) plus barycentric tests. 2000 node probes take 0.2 s
    and are exact.
  - `probe_surface` takes the uppermost (or lowest) surface triangle, as
    the maps do.
  - Board coordinates are KiCad's sheet position (the 4-layer buck DC-DC board centre 148.5,
    105.0).
- **Report:** matplotlib Agg, `tripcolor` of `surface_view` with the y axis
  inverted. matplotlib was installed only in the cloud test venv.
- **UI:**
  - `web/charts.js` holds SVG line, bar and heatmap charts, with the
    dataviz reference palette (light and dark steps).
  - Text inside SVG must be coloured with `style="fill:"`: page CSS
    overrides the `fill` attribute.
  - `analysis_ui.js` hooks: `anaOverlay` (end of drawMap), `S.diffMaps`
    (the ΔT map replaces top/bottom), `anaJobDone` (pollJob), `#logA`.

## Cases solved on an earlier mesh (torn results views)

- Cases share `thermal_sim/model.msh` and `model.json`. After a rebuild (net filter, sizes, ...)
  an older case's VTU belongs to the old mesh. `Case._boundary` used to take the surface triangles
  from the shared model.msh: `_match_nodes` returned -1 for nodes it couldn't match, and indexing
  with -1 tore the surfaces (the 4-layer buck DC-DC board q2_half: 78,024 of 82,740 triangles, top area -9 %, energy
  balance -0.84 %).
- Each case's VTU holds its own boundary triangles (type 5). Their GeometryIds are BC numbers
  (100, 101), not surface ids. The case's own `mesh/mesh.boundary` has the same triangles in the
  same order, with the surface id in column 2, and `mesh.nodes` is in the VTU's point order.
- The solve now saves `<case>/boundary.npz` (surface id per VTU triangle; survives Clean up) and
  `<case>/model.json`. `results.surface_ids` reads boundary.npz, else mesh.boundary. The shared
  model.msh is only the last fallback, and it raises an error on a node mismatch.
  `blender_export._case_temps` interpolates with `Case.probe` when the meshes differ.

## Thermal network (`analysis.network`, Results > Analysis > Thermal network)

- **Interfaces:** `_faces(c)` returns the internal faces between different
  bodies (sorted triples, lexsort pairing, normal oriented a → b; 208 k
  faces in 1.7 s on the 4-layer buck DC-DC board). Face flux is the mean of both tets'
  −k∇T·n. It is only used as the weight for interface temperatures
  (Σ max(q,0)·T / Σ max(q,0)), because summed it gives 81–95 % of a part's
  power: linear elements are not conservative face by face.
- **Q_down:** the part's power less Q_top (boundary-law heat out of the
  part's and attach layer's own boundary faces, `_boundary_q`).
- **Series terms:** jc, solder, pcb and exit all use Q_down, so they add
  up exactly to (Tj − Ta) / Q_down. The parallel branch is (Tj − Ta) /
  Q_top.
- **Body sets:** part = kind source with ref (all solids, conductors
  included); heat = role source. Attach is `att_<ref>`, and the board is
  copper / via / dielectric. Part → board faces count both as case and as
  board top.
- **In-situ values are misleading with several sources:** The 4-layer buck DC-DC board Q1 in the
  case had Tb > Tc, because the neighbours heat the board under it. That is
  why each source gets its own unit solve, via
  `coupling(..., on_unit=...)`. With a single source and uniform
  boundaries, the case is scaled instead (no solve).
- **Diagram (`netDiagram` in analysis_ui.js):**
  - layout: ladder at x = 0.45·W, node labels on two lines, resistor
    labels at mid-step, step 5.8 rem·0.8
  - the parallel branch sits at the right edge with right-anchored labels
  - the ground symbol sits 1.8 fs below the ambient node, so the dashed
    return doesn't cross the label
  - the layout fits from about 760 px wide

## Solve step: What to run (`solver.study`)

- `solver.study = {type: general|coupling|network|sweep, sweep: {param, values}}`. A missing value
  means general.
- `server.api_run` builds the stages as: build (if the mesh isn't fresh) + solve + report (adapt +
  report for a general solve with adaptive on), then the study stage (coupling / network / sweep),
  so the case itself is always solved first.
- `api_analysis_start` only does report-pdf now. CLI `sweep` with no --param reads
  `solver.study.sweep`.
- `api_sweep_params` takes the project from the POST body. Reading the file raced the page's save
  and returned an empty-JSON 400, and the page then reset the chosen setting. The page now also
  keeps the setting when the list fails to load.
- `pollJob` jumps to Results with `AN.open = <study>` when the log has `=== <study> ===`.
  analysis_ui groups the panel into Study results (view only: `studyRow` / `wireStudyRow`, which
  sets `study.type` and goes to step 6) and Post-processing.

## Forced air: the board <-> air loop (`airflow.py`, case_studies/airflow_verification)

Phases 1–4 of `kitherm/docs/AIRFLOW_PLAN.md`: core, verification, the air box, the loop on a real board and the UI.
- **Elmer FlowSolve that converged:**
  - `Stabilization Method = Stabilized`;
  - BiCGStabl(4) + ILU1, tolerance 1e-8;
  - nonlinear relaxation 0.7, Newton after 6 iterations;
  - about 10 iterations.
  Cost: 318 k air tets, about 3–5 min single core (0.75 GB for the 410 k-tet
  coupled run).
  `Bubbles` diverged (the norm blew up to 1e54 with no Elmer error):
  `airflow.run_sif` now fails a run whose `(NRM,RELC)` norm blows up or turns NaN.
- **Heat rounds reuse the flow:** `Output File = flow.result` in the flow run,
  then `Restart File = flow.result` plus FlowSolve with `Exec Solver = Never`
  in each heat SIF. Elmer writes the restart file and the VTU *into the mesh
  directory* (`mesh/flow_t0001.vtu`, not the case directory).
- **"Use Mesh Names" renumbers GeometryIds:** the VTU's boundary GeometryIds
  are then the SIF's BC numbers (100 + … for boundaries without a BC). Take
  the ids from the mesh's own `bnd_id` (same order as the VTU's boundary
  triangles): `airflow.read_vtu(path, m["bnd_id"])`.
- **The loop's flow needs no-slip on the solid's tiles.** Forgetting it left a
  uniform potential flow through the board: Tmax 34 °C instead of 44 °C, and
  an air energy error of 62 %. The air energy check caught it.
- **Air energy check (outlet enthalpy against the heat in):** a few % on the
  plate and 22 % on the block at 2 m/s (nominal mesh), 2 % at 0.1 m/s.
  Stabilised P1/P1 is not exactly divergence-free. The wall heat the loop
  uses is still right (plate local h within 5 %, board balance within
  0.2 %). Check F: it stays about 20 % as the surface mesh is refined, set by the coarse air downstream; the block Tmax itself still moves about first order with the surface mesh (about 7 % of the rise low at 0.5 mm): boundary-layer cells next.
- **Loop:** Robin per tile (h_f, T_ext). No relaxation; stop on the heat
  mismatch < 0.5 % and dTmax < 0.5 % of the rise; 3–7 rounds from 0.1–10 ×
  the flat-plate h. A relative change of h per tile is a bad stop test: cool
  tiles carry no heat but their h jumps.
- **The solder mask under forced air:** `elmer.write_sif`'s `tile_bcs`
  replaces the masked convection parts with one Robin part per tile, so the
  mask had to be put back.
  - `airbox.tile_mask_r` gives each tile on a masked face (`mask.SPLIT`
    groups, not `_open`) its t/k. `write_sif` puts it in series (h_eff),
    and the loop hands the air T_e + (T − T_e)/(1 + h·R).
  - **Saved h:** the file is measured at the copper under the mask, so
    `save_frozen` takes the mask out (1/h − R) and `run_frozen` puts the
    current mask back. Without that, saved h was 1.2 K too hot in the
    stress check (the mask counted twice).
  - Keep the boundary name "Airflow" for every tile: `results.Case
    ._airflow_faces` groups the tiles by that name.
- **Naming:** the UI calls the own solver *SPARTA* (Solve › Solver; the
  key stays `solver.engine: "own"`, `KT_SOLVER=own`). Say what is ours when
  describing it: `fem.py` / `mesh_io.py` read the mesh, assemble, apply the
  boundaries and write Elmer's result layout; SPARTA only solves K T = f.
- **Own solver for the air:** `fem.solve_advection`, P1 + SUPG (Tezduyar
  length), within about 1 % of Elmer's air solve. Unsymmetric:
  `Linear(symmetric=False)` uses SPARTA's `REAL_UNSYMMETRIC` / `triangle="full"`
  LU, factored once and back-substituted every round (0.2 s on 62 k nodes;
  factor 3.0 s against SciPy's 12.4 s).
- **SPARTA for the flow itself? No (feasibility test, `flow_feasibility.py`):**
  - one Oseen step, P1/P1 with SUPG + PSPG, unsymmetric LU;
  - 205 k unknowns: factor 8–10 s, refactor 7–8 s, peak memory 5.2 GB;
  - estimated flow solve about 135 s, against FlowSolve's 286 s;
  - the factor grows about as (unknowns)^1.3, so a real board's air box would
    need 15–30 GB.

  So no coupled LU. That led to the next item.
- **The flow without Elmer (`flow.py`; `airflow.flow_engine: "sparta"`):** FGMRES
  with a block preconditioner (one shared momentum LU and a SIMPLEC Schur
  LDLᵀ). The 4-layer buck DC-DC board at 2 m/s: 327–392 s against FlowSolve's 504 s, 3.3 GB. What
  was learned:
  - **Elmer's stabilisation constants matter.** Franca–Frey τ on the element
    diameter, the div-div term and the stress form: one step from Elmer's
    answer, 4.8 % → 2 % of U. Shakib's streamline-length τ is not Elmer's.
  - **A preconditioner that pins the outlet pressure stalls GMRES for good.**
    The outlet's pressure is an unknown of the coupled system. Keep those
    nodes in the Schur approximation.
  - **The SIMPLEC product reaches two rings of neighbours,** which is 4× the
    factor's fill. Kept on the mesh's own stencil, it is both cheaper and
    needs fewer iterations.
  - **Newton diverged from a 3–10 % change** on the 4-layer buck DC-DC board's wake (twice), so it
    is off. Elmer's tool path is Picard-only for the same reason.
  - **Elmer's convergence measure is the change of the solution's norm,** not
    of the field: loose. Its flow at FLOW_TOL carries about 0.17 K of
    convergence error on the 4-layer buck DC-DC board. Ours stops at a 1 % field change (0.09 K).
  - **Loose linear solves (η 0.1–0.2)** cut both GMRES and Picard steps.
    Slicing CSR sub-blocks every step cost seconds: use index maps on the one
    pattern.
  - **Tall obstacles (C1, J1, J2) shed eddies: no steady flow.**
    - Unsettled iterates put the parts 2–3 K cool.
    - A flow that does not settle raises `airbox.FlowNotSettled`: no results,
      nothing cached, and the CLI prints `ERROR:` (exit 3).
    - **Time-averaging didn't settle** (`flow.solve(unsteady=...)`, off: `UNSTEADY_ON`).
      After 371 ms of air (74 min) the window's halves were still 8.7 % apart.
    - **Plain LVEL settles but reads cool:** TI AN-1520 θJA −4.6 / −5.5 %;
      The 4-layer buck DC-DC board obstacles off 4.2 K below laminar. It mixes the laminar boundary
      layers.
    - **Wake-only LVEL** (cut-off c·δ, δ the laminar layer at the trailing edge):
      - c = 0.5–1 stays within 1 % on AN-1520, but the obstacles-on flow stalls
        (2–3.5 %);
      - c = 0.25 levels off at 1.2 % and cools obstacles-off the 4-layer buck DC-DC board by 3 K;
      - so the tool stays laminar (an error when it won't settle), with LVEL as
        an explicit opt-in (`airflow.turbulence`).
    - **LVEL needs** ν_t under-relaxed at 0.5 and a fresh start (from the
      stalled laminar flow it oscillated), plus a gentler stall rule
      (`stall_ratio` 0.8: stop only when the change is flat).
    - **Buoyancy with flow.py** (`air_solve_buoyant_own`) matches Elmer:
      - check L within 0.1 K, 1.4–4.2× faster;
      - The 4-layer buck DC-DC board in still air within 0.12 K, 27 min against 66;
      - round 1 needed 60 pseudo-time steps (`BUOY_OWN_MAX_IT` is now 90 / 30).
    - **The air solve takes per-node k** (`fem.assemble_advection`): k +
      ρ·c_p·ν_t/0.9 from `nut.npy` next to the flow.
    - **LVEL in buoyant rounds:** `flow.solve` calls `force(u, nut)` when
      turbulence is on, so the heat solve inside the Boussinesq force uses the
      turbulent k. The round saves `nut.npy` in `<case>/flow`.
    - **The 4-layer buck DC-DC board with its obstacles, still air to 2 m/s**
      (`buck_obstacles_sweep.py`; results.json `buck_obstacles*`; `--report`
      prints the tables):
      - **Laminar settles** forced at ≤ 0.25 m/s, and at 0.5 m/s with
        buoyancy. It does not settle at 0.5 m/s forced, 1 or 2 m/s. Without
        obstacles it settles at every speed.
      - **The obstacles add** Q2 +3 K at 0.1–0.25 m/s, +1.6 K at 1 and
        +0.6 K at 2 m/s.
      - **LVEL − laminar:** −0.3 K at 0.1, −1.2 at 0.25, −2.1 at 0.5, −3.4 at
        1 and −4.2 K at 2 m/s.
      - **Ours against Elmer** without obstacles: within 0.3 K from 0.1 to
        2 m/s.
      - **Cost:** buoyant cells 24–66 min at 5.9 GB (before the pressure
        restart below).
    - **Restart buoyant rounds from the last pressure too** (`flow.solve(p0=)`).
      - The first guess had `p * 0.0`. With buoyancy the pressure holds the
        warm air's weight, so the first restarted step (eta 0.2) knocked the
        velocity out by about 28 %, and the round took 8–24 steps.
      - With `p0` the first change is 0.4–4 % and rounds take 1–4 steps.
        The 4-layer buck DC-DC board still air went to 3 rounds from 4, and U1 moved 0.03 K.
      - What's left of a one-step round is mostly the polish solve (GMRES to
        1e-6, 35–123 iterations).
    - **A looser polish in the middle buoyant rounds:** 1e-5
      (`BUOY_POLISH_LOOSE`, env `KT_BUOY_POLISH`), tight 1e-6 once the tile
      temperatures moved under 0.5 % of the rise. `run_loop(accept=)` only
      stops on a tight round.
      - The air's heat balance can't show the loose error: it stays exact
        for any velocity. Watch the tile heats and the round count instead.
      - At 1e-4 the tile heats moved about 1 % and the loop needed 7 rounds,
        not 3. At 1e-5: 3 rounds, about 7 % faster at 0.25 m/s, 1–2 % in
        still air, the same temperatures.
    - **Round 1's steps: where the time goes and what helped** (the user's
      The 4-layer buck DC-DC board, laminar, still air, two runs on 4 cores side by side; old
      code from a `git archive` of the commit before):
      - **The split per step, old code:** body force 12.1 s (the air's
        temperature, assembled and factored from scratch), flow assembly
        6.4 s, flow factor 8.0 s, GMRES 4.8 s: 31.3 s. Round 1 has 52
        steps, rounds 2–3 one step each.
      - **`fem.AdvectionStepper`** keeps the geometry and the pattern for
        the round: assembly 4.5 → 1.7 s, the same matrix (T to 6e-14 K).
        Body force 12.1 → 7.7 s; round 1 1707 → 1510 s (−12 %); the same 52
        steps, Q2/U1 to 0.01 K; peak memory the same (5.83 GB). LVEL still
        air: round 1 1530 → 1334 s (−13 %), 45 steps each, all four parts
        identical to 0.01 K, peak 5.73 → 5.90 GB (the kept geometry).
      - **Keeping the air-T factor** (FGMRES on the new matrix, the last
        factor as preconditioner; `KT_BUOY_REUSE=1`): 2.5 s alone, but round
        1's flow changes fast, so 17–25 iterations and 7.1 s under load;
        round 1 1433 s (−16 %) for +0.6 GB peak. Opt-in only.
      - **Reusing the flow's preconditioner for 3 steps hurt:** step 2 reused
        step 1's zero-velocity factor and hit FGMRES's 600 cap; with eta 0.2
        the inexact steps follow the preconditioner, and the change sat at
        68 % for six steps. A step whose solve hits its limit no longer
        counts as settling (it had stopped a round on one).
      - **A looser round-1 stop (3 %) gains nothing:** round 1 44 steps
        (1305 s) but round 2 then took 8 (293 s); the air total 1700 s against
        1730.
      - **The flow's assembly** already adds into one pattern (bincount); its
        6 s is the stabilisation arithmetic.
    - **Buoyant rounds print their steps.** `air_solve_buoyant_own` passes a
      prefixed log to `flow.solve`, whose step line now reads `flow it N of at
      most M: change … (stops at …); …; body force X s, assemble …`. Before,
      a round was silent for 8–27 min, and on a Mac M4 Air it looked stuck.
    - **Buoyant rounds stop at 1 %, or once levelled off below 2 %**
      (`flow.solve(level_tol=)`, `airbox.BUOY_LEVEL_TOL`).
      - Near 1 % a still-air plume drifts slowly with flutter, so the first
        dip under 1 % was chance: the same the 4-layer buck DC-DC board setup took 45 steps here
        and over 90 on a Mac.
      - Averaging failed: the window's halves were 2.8 % apart, a drift.
      - A growing pseudo-time step was dropped: it scales the flutter up.
      - A flat 2 % stop left the loop's heat mismatch wandering at 0.6–1.3 %
        (3.5 W case).
      - Round 1's limit is now 120.
      - A concurrent run that computes the via-cell cache at the same time
        crashes on `via_cells/.../mesh.boundary`: start the second run once
        the first is past its board solve.
    - **The obstacles sweep on the user's setup** (`--setup user`; 2 W, Q1/Q2
      from STEP, the board's mask): the same picture at about two-thirds the
      size (obstacles +2.2 K at slow fans, +0.5 K at 2 m/s; LVEL − laminar
      −0.4 to −2.5 K).
    - **The MHz inverter sweep** (`--setup mhz`; 3 W, 11 obstacles, L5
      13.5 mm; the user's air mesh: near 0.5, parts 0.4, surface 0.2, far
      4 mm):
      - **Two air meshes:** the buoyant box is taller (57 mm above the
        board against 24), so buoyant and forced runs mesh separately
        (488 k nodes / 2.53 M tets against 476 k / 2.46 M). Probe the mesh
        the failing run used (its key is in the log).
      - **Cost here (CPU, 4 cores, 15 GB):** buoyant 58–161 min at 12 GB,
        one at a time; forced 38–51 min at 9.4 GB. Two forced runs at once
        were killed for memory. The user's Mac GPU: still-air LVEL in
        17 min at 6.9 GB.
      - **Forced LVEL at 2 m/s stalled at 3.3–3.6 %** on the user's Mac;
        local pseudo-time steps (`airbox.FLOW_CFL_LVEL`, CFL 5) settle it
        in 30 steps, the change falling every step. The control here (no
        pseudo-time, 60 steps allowed) tracked the Mac within 0.5 points per
        step, bottomed at 2.9 % (step 20) and grew to 5.2 % by step 39.
      - **Laminar at 0.1 m/s (buoyant) never settled:** the change 1.2–5.4 %
        per step for 6 rounds; Q2 71.06–71.31 °C. Laminar above still air
        was left out.
      - **The loop's 0.5 % heat mismatch can be out of reach** with
        buoyancy: at 0.5 m/s it stayed at 0.5–0.84 % with Q2 steady to
        0.05 K from round 5, and the run went to the 12-round cap
        (161 min).
      - **The quick method** reads 13.9 K cool in still air and has L3/L4
        (behind L5) cooler than L1/L2, the opposite of the simulation from
        0.5 m/s on.
      - **Keep the container alive:** a session left idle with no
        background task was reclaimed after the waiter ended, which killed
        the sweep. Keep a waiter (under 2 h, re-armed) running throughout.
    - **Runs alongside:** give each its own `--key`, and share one memory
      budget (`--slots <dir> --budget 13`; peaks: buoyant 6, forced 4.6,
      quick 1.5 GB). A free-memory check at launch let three runs overlap
      their peaks, and the kernel killed them. Killed cells run again.
    - **Two sweeps at once:** give each its own `--key`. Each run keeps its
      results in memory and saves the whole key, so two runs sharing a key
      overwrite each other's cells.
  - **The macOS peak memory** comes from getrusage (`/proc` is Linux only).
    A GPU solve that STAGNATED with a residual within `GPU_ACCEPT` is now
    accepted (an M6 retried twice per board solve).
- **Phase 2, the air box around a real board (`airbox/`, `python -m kitherm airflow`):**
  - The 4-layer buck DC-DC board: 576 k air tets in 71 s; Elmer flow 701 s at 1.3 GB (with other
    solves running).
  - `model.json` "outline" holds the board loops (largest = outer, the rest
    holes); with a region crop the region rectangle is appended last.
- **Surface cells (check H):** a Distance + Threshold field on the part faces,
  restricted to the air. Without `StopAtDistMax=1` the Threshold's SizeMax
  (the near size) applies to the whole air box: it meshed for many minutes
  toward millions of tets.
  - 0.2 mm on the part faces is the default: +22 % tets.
  - Refining the board around a part lowers the part's Tmax, while refining the
    part's faces raises it.
- **Boundary layers (check I), `gmsh.model.geo.extrudeBoundaryLayer`:**
  - Tets directly: "Unable to subdivide extruded mesh". Recombine (prisms plus
    some pyramids), then `mesh_io` splits them into tets (lowest-vertex rule,
    conforming).
  - It builds only thin (≤ about 0.12 mm in total). Thicker layers, and any
    layer meshed together with the solid volumes, fail with "PLC Error: a
    segment and a facet intersect".
  - Split, the flat cells give a 2 % mass error in FlowSolve: not used.
  - A Distance field on the discrete layer surfaces doesn't sample: measure from
    the solid's faces.
- **Phase 3:**
  - **Energy-conserving air (divergence form):** `fem.assemble_advection(conservative=True)`:
    - −(the convective element matrix)ᵀ plus the outflow face term
      ρcp∫N_iN_j(u·n) (exact for linear u·n);
    - solved for T − T_in, because it is not shift-invariant when div u ≠ 0;
    - the default in `solve_advection`.

    Heat into the air = heat out, to round-off.
  - **Board loop pitfall:** `elmer.solve` writes `boundary.npz` (surface ids),
    and `results.Case` prefers it over the mesh. After splitting boundary
    groups (tiles), rewrite it, or the new groups read as the old ones.
  - **Per-tile Robin:** `write_sif(tile_bcs={"tiles": {name: (h, T_ext, eps)},
    "replaced": [groups]})`. The parts carry `T_rad` (the radiation reference,
    also honoured in `results.analyse`).
  - **The air mesh key** is what the air sees (outline, thickness, part boxes),
    so the AN-1520 Ideal and modified-JEDEC boards share air meshes and flows.
  - **Timing (the 4-layer buck DC-DC board, 909 k board elements):** a round is about 23 s (SPARTA)
    plus about 1 s for the air.
- **Stalled solves:**
  - `elmer.run(..., stall_s=)` is a watchdog: it stops a run that prints
    nothing for that long and raises `elmer.Stalled`.
  - The airflow solves use it (`airflow.STALL_S` = 10 min); it is off for board
    solves (a big direct factorisation can be silent for minutes).
  - With it on, the run gets its own process group, so a wrapper script's
    children die too (they hold the output pipe). Without it the run stays in
    the job's group, which the UI's Stop kills.
  - What prompted it: FlowSolve's Newton ILU(1) on the 4-layer buck DC-DC board with surface cells
    ran 18 min with no output, where every Picard factorisation took 3 s. The
    air-box flows are now Picard-only (`newton_after=1000`).
- **Disk:** ASCII VTUs of 1 M-tet runs are 100–300 MB each. The 15 GB container
  allowance filled up mid-study ("No space left on device"); check H now
  deletes its case folders after saving the numbers.
- **Installing in this container:** `pip install scipy matplotlib sparta-solver`
  (SPARTA 0.3.9, CPU, no GPU here). Running a downloaded wheel through
  `sparta_loader` was blocked by the permission check; `pip install` with the
  user's go-ahead worked.

- **Phase 4, the UI:**
  - Settings live in `project["airflow"]`; `enabled` turns it on (old projects
    with an `airflow` dict but no `enabled` are now off and unchecked).
  - `api_run` with airflow on runs `["airflow-loop", "report"]`
    (`Job._run` alias `airflow-loop` -> `airflow <proj> --loop --case <case>`).
    `project.validate` refuses non-general studies, the adaptive mesh and a
    project with no convection boundary.
  - `/api/airbox` (GET with `project=`, or POST with the unsaved project) is
    cheap: `airbox.domain` on `model.json`, no meshing. `view3d.airBoxGroup`
    draws it in the mesh preview's frame; objects with `userData.noFit` are
    left out of zoom-to-fit (`boxOf`).
  - `run_board_loop` writes `<case>/airflow.json` (`airbox.case_summary`);
    `results.Case._airflow_faces` sums the "Airflow" tiles per face
    (`airbox.tile_group`: board top / bottom / edges, part REF), puts the
    effective h = conv / (A (T_mean - T_in)) on each tile (the Robin h_f
    is kept as `h_robin_W_m2K`), and merges the summary as `res["airflow"]`.
  - **Area mismatch (fixed here):** the board's faces under an air tile are
    larger than the tile (STEP shapes against the air's boxes, mask openings):
    The 4-layer buck DC-DC board top 1.08x, bottom 1.03x, parts up to 1.22x. With h_f per air-tile
    area applied to the board's area, the board gave the air 2.79 W while the
    air carried 2.58 W (the loop's mismatch, measured on air areas, read
    converged). Each board tile now gets h_f * A_air / A_board.
  - Heredoc patches with many backticks/`${}` once tripped the shell safety
    check; writing the patch to a .py file and running it avoids that.

- **Phase 4b, three methods (`airflow.method`):**
  - **Quick:** applied in `elmer.write_sif` (`airbox.quick_for` and
    `apply_quick`): a copy of the project whose convection boundaries all get
    h̄, so natural iterations, studies and adapt run unchanged.
    `case.json["forced_quick"]` → `res["airflow"]` with method "quick".
  - **Saved h:** `run_board_loop` saves `air/<key>/frozen_<case>.json` (the
    per-board-tile effective h). `airbox.run_frozen` solves the case once with
    its own boundaries, tiles it, then once with T_ext = T_in.
  - **Why saved h barely moves with power:** without buoyancy the air
    equation is linear, so q/ΔT per tile holds while the powers scale.
    Changing the power split moves the wakes' warm air a little: 0.2 K on
    The 4-layer buck DC-DC board for L4 off.
  - **`/api/airbox`:** the speed is computed even when another setting is
    invalid. A missing `frozen_case` once emptied the saved-h list.
  - **Tall check:** the 4-layer buck DC-DC board's L4 is 4.05 mm against δ 1.56 mm at x 12 mm,
    2 m/s. AN-1520's package is 1.25 mm against 2.5–3.9 mm.
  - **Coupling with quick h on the 4-layer buck DC-DC board:** the superposition check differed by
    0.42 K from the case. That was radiation (ε 0.9), which was not frozen
    in the unit solves then. It is now (see Coupling above).

- **Phase 4c, the air in the views:**
  - `api_run` stage "mesh" → `["build", "airflow-mesh"]` (`airflow
    --mesh-only`) when the simulation is on. "all" adds `airflow-mesh` only
    when `mesh_state()["air"]` says it is missing.
  - `airview.plane_slice` is vectorised: identical to the old loop, 3–8×
    faster (0.1–0.2 s on the 4-layer buck DC-DC board's 860 k air tets). The flow's velocity is
    cached as `velocity.npy` next to the flow (the ASCII VTU takes seconds to
    parse).
  - **The air's temperature dips below the inlet:** 2.5 K at worst, 0.6 % of
    the nodes by more than 0.5 K on the 4-layer buck DC-DC board. This is SUPG P1 at sharp layers,
    some at the box floor and near the outlet. The heat balance is exact.
    The view clips colours at the inlet and says so. A discontinuity-
    capturing term would be the fix, with the study re-run; follow-up.
  - **Air sections in the results frame:** (x − cx, z·zScale, y − cy) with
    the board's cx, cy (`resultsScene`). The Mesh step uses the preview
    frame (x, zv(z), −y). The air section has vertex alpha (itemSize 4):
    the air at the inlet temperature nearly see-through.

- **Phase 4d: slow fans and obstacles.**
  - **Low-speed sweep** (`low_speed.py`, the 4-layer buck DC-DC board, 2 → 0 m/s):
    - the forced-only airflow simulation and one textbook h reach the no-fan
      natural temperatures at about 0.5 m/s (Ri ≈ 0.2);
    - at 0 m/s they read 114–129 °C against 72–84 °C;
    - the 0 m/s "flow" is written without Elmer (`velocity.npy` zeros);
    - the loop's start h has a conduction floor k_air / 5 mm.
  - **The quick method is mixed** since 4d: `apply_quick` turns every
    convection boundary natural with `h_forced`, and `natural.mixed` blends
    (h_N³ + h_F³)^(1/3) in `bc_parts` and `_settle`.
    - The 4-layer buck DC-DC board at 2 m/s: Q2 66.08 °C; at 0 m/s it equals natural, 83.90 °C.
    - AN-1520: −0.4 … −3.3 % against measured (forced-only: −0.7 … +1.4 %).
  - **Slow-fan guard:** `richardson_est` (Ri at a 30 K rise) drives the
    card's warning above 0.2. Validate refuses the simulation / saved h at
    0 m/s.
  - **Obstacles** (`obstacle_boxes`): non-source footprints with a 3D model,
    taller than 2 mm.
    - **Height sources, the Board view's order (`app.js` `bodyOf`):**
      `parts_override.t` ("edited"), else parts.json (its box too), else the
      model's name (`CP_Elec_DxH`), else `server.part_height`. The last two
      are `server.estimate_height`, which the board API's footprint `height`
      also uses.
    - **The MHz inverter (`examples/mhz_inverter`):** the Board view showed
      L5 at 13.5 mm (embedded STEP), the Mesh air box at the 5 mm estimate.
      With the same parts.json both gave 13.5 in the container. The
      mismatches found in the code were: the air box ignored typed heights;
      the Board view ignored name heights (the 4-layer buck DC-DC board C1: estimate < 5 mm on
      the board, 10.5 in the air); and the Results air view cached its
      obstacles for the session. Results now take the solved mesh's
      obstacles (`air/<key>/meta.json`, `air_obstacles` in `/api/result`).
      Check with `/api/airbox` obstacles against `bodyOf` per ref in the
      page.
    - **Skipped:** parts without a 3D model, unless a height is typed;
      mounting holes had an estimated 1.55 mm.
    - **The container has no KiCad library models:** `pip install zstandard`
      reads the embedded `kicad-embed://` ones. C1 (CP_Elec_10x10.5) only
      by its name.
    - **Mesh:** obstacles get the near size. With the 0.2 mm surface cells
      the air went 0.86 → 2.3 M tets; with the near size 1.10 M.
      `mesh_key` has `obstacle_mesh: 2`, so the old recipe is not reused.
    - **The board under an obstacle:** board tiles there with no air tile are
      insulated (h 0, ε 0); partly covered tiles keep the area scaling.
    - **Flow time:** about 1–3 min per Picard iteration at 1.1 M tets (680 s,
      10 iterations on the 4-layer buck DC-DC board).
    - **Saved h with obstacles:** the loop's covered tiles go into
      `frozen_<case>.json` ("covered"). Working them out again from the saved
      h missed them (they have h 0 saved), and radiation came back on 19
      tiles: 0.1 K off the loop. Found by `local_check.py`.
- **Settings (⚙ under the steps; step 11 internally):** theme (localStorage
  `kt_theme`, set in `<head>` before paint; `:root[data-theme="dark"]`
  repeats the dark tokens of the `prefers-color-scheme` block, so keep the
  two in step), text size (`kt_ui_scale`), the experimental features
  (`settings.json` `features`, `elmer.features()`, `feat()` in app.js) and
  Tool locations.
  - The features are UI-only (the CLI is not gated). **Off is strictly
    off**, as the user chose:
    - the controls are hidden even when the open board uses them;
    - instead, `offInUse()` gives a notice (turn it on, or the board's fix
      button); `startJob` refuses mesh and run; `showProblems` and the save
      pill list it.
    - A fan with no `method` saved is "quick" while the simulation is off,
      and is written into the project; the server's default is still
      "simulation". (A first version showed in-use features tagged
      *experimental*; the user read that as "on".)
  - Before browser checks of the airflow simulation or buoyancy, turn them on
    (POST `/api/settings {"features": {...}}`) and restore settings.json
    afterwards.
  - *Save tool locations* writes every field: it is disabled until
    `loadEnv` has filled them. A save before that once blanked `elmer_bin`
    and `model_dirs`.
- **Phases 5 and 5b (particle animations of the air and of the heat flow)
  were removed on 2026-11-23:** they were confusing in use. The code is in #33
  and `a636536`. Don't add them back without the user asking; the static air
  sections (`airview.field_payload`, `/api/air3d` T / speed) and the h map
  stay.
- **Phase 6: buoyancy** (`airflow.buoyancy`; `airflow.write_buoyant_air_sif`,
  `airbox.run_board_loop`'s `air_solve_buoyant`).
  - **Each round:** Elmer FlowSolve + HeatSolver on the air (Boussinesq),
    the tiles held at the board's temperatures, a restart from the last
    round.
    - Tile heats from the energy-conserving own solve on that velocity.
    - Restarts make later rounds 3–4× cheaper.
  - **From rest, the steady iterations fail.**
    - The first flow solve has only viscosity against the buoyancy, with no
      inlet velocity anywhere.
    - BiCGStabl+ILU1 diverged (3 m/s) or stalled at 1000 iterations;
      UMFPACK ran out of memory even on the block.
    - **Use pseudo-time steps** (BDF1, 0.25 s, `airflow._pseudo_time`):
      about 4 iterations per flow solve, settled in 15–20 steps.
    - Below 0.3 m/s too: the 4-layer buck DC-DC board at 0.1 m/s diverged on the fourth steady
      pass.
  - **Never give still air an initial updraft.**
    - In a box open at the top and the bottom, with Boussinesq's pressure
      (no hydrostatic part), a uniform updraft costs nothing to keep.
    - 0.05 m/s stayed as a draft 8× the plume's flow and cooled the block
      5 K. Found by comparing volume flows through each face against the
      coupled run.
  - **A coupled still-air reference needs a power ramp** (10 / 30 / 100 %).
    Its first pass (air at rest) made the board hot enough by conduction to
    blow up the next flow solve.
  - **Results:**
    - the block within about 1 % of the rise of the coupled run at 0.5 /
      0.1 / 0 m/s;
    - The 4-layer buck DC-DC board the same as without buoyancy down to 0.25 m/s (flat board),
      still air Q2 99.7 against 126.9 °C without.
  - **Still air reads about 15 K above `natural.py`'s correlations** on
    The 4-layer buck DC-DC board. On the block, h came out 0.24–0.59× the correlations (1.18× on
    the bottom face), unchanged in a 2.5× larger box. The correlations read
    cool on small boards (Ra < 10⁴ on the up-facing faces).
  - **Against measurement, AN-1520 still air** (`an1520_airflow.py
    --buoyancy`): the buoyant simulation θJA +7.0 % (Ideal), −0.5 %
    (modified JEDEC); the tool's natural convection −11.4 / −9.1 %.
    - That −11 % is AN-1520's. Over 22 measured boards
      (`case_studies/natural_check`: AN-1520, LM1117, Nexperia) natural is
      +3.1 % on average, mean |error| 11.4 %; LM1117 +1 %, Nexperia +11 %.
    - The small faces' board h (`natural.small_faces: "board"`) was tried
      and is worse (+9.0 % / 14.9 %): small boards need the edges' and
      package's own high h. Off by default.
    - `natural_check.py`: 66 solves, about 1 h with `--jobs 3`. LM1117
      needs the TO-252-2 STEP: one file from the kicad-packages3D GitLab raw
      URL into a folder for `KICAD10_3DMODEL_DIR` (the KiCad image here has
      no 3D models).
    - Check K's "still air" rows (−6 %) are the AN-1520 study's fixed h per
      surface, not the tool's natural mode: don't quote them as "the
      correlations".
    - `still_air_methods.py` runs natural, quick at 0 m/s, saved h and a
      fixed h on the boards' existing meshes (minutes) next to the buoyant
      case. Quick at 0 m/s equals natural to the mK. Saved h reproduces the
      buoyant case within 0.13 K, energy −0.2 to −0.3 %.
    - 1.53 M air tets: round 1 about 100 min (24 pseudo-time steps), then
      25–35 min (8 steps); 4 rounds, 3.2–3.3 h a board; about 4 GB each.
    - The two boards ran side by side in separate `--work` folders (one
      `--boards` each); a run given both boards does them one after the
      other.
  - **A standing board (the 4-layer buck DC-DC board):** still air 5.5 K above the vertical
    correlations; 0.25 m/s blowing up, buoyancy takes 2.4 K off (0.1 K
    flat); blowing down it adds 5.6 K (Q2 96.4, above still air's 94.7).
    - The opposing run's first round took 60 min (3,610 s of flow), then
      14–16 min; 4 rounds. Allow 2 h, and check disk first: a failed run
      ran the container out of disk once (delete old `flow/*.result`).
    - 6 rounds instead of 3: the mismatch only halves per round with
      gravity along the flow.
    - Compare against the same box without buoyancy: `--no-buoyancy
      --margins 25,25` (the buoyant box's margins), else the box difference
      (0.65 K at 2 m/s flat) hides the buoyancy.
  - **Running several `buoyancy_check.py` speeds at once:** each needs its
    own project copy, and results.json rows merged at write time. An older
    run overwrote two rows; they were rebuilt from the case folders.
    - Rows are keyed by speed and inlet: a standing board runs 0.25 m/s up
      and down. Still air on a vertical board is forced to inlet −y whatever
      `--inlet` says.

## Via model validation (case_studies/via_validation)

- `cells.py` builds unit cells directly in Gmsh OCC and solves them with `elmer.run`:
  - a reference with the annular barrel and core
  - the pipeline's octagon rod with `via_k_eff`, on a fine mesh
  - the same rod at a 0.35 mm production mesh
- **Results:** through the board +0.7..+2.5 % (fine) / −0.2..−3.7 % (production). In-plane
  +0.1..+2 % / +0.8..+9.4 %. Reference converged to 0.08 % at 0.7× the element sizes.
- **Pitfall:** applying the flux across an open via hole puts heat into an air column, which
  read about 40 % hot. Cap z cells with a solder pad (50 µm, k 58).
- **Isothermal-plane closed form:** the barrel only conducts across the FR4 between the planes,
  not the full board thickness.
- **Published data:** TI SNVA183 and onsemi AND8432/AND8402 are simulations (AND8432 Eq. 1 is
  the parallel via block). TI SLMA002 doesn't say whether its data is measured. No measured,
  fully specified via test was found. www.ti.com and www.onsemi.com were added to the cloud
  environment's allowed hosts to read them.
- **Board level (`studies.py`):** re-runs the GN005 and ThinPAK boards with other via inputs.
  - GN005 with half plating (12.5 µm) gives R_PCB 0.87–0.88× GN005 with the same shape (it was
    0.48–0.56× at 25 µm).
  - ThinPAK: better vias fit the sparse variants but undershoot the dense ones, so no single via
    conductance fits all ten. Even copper-filled vias leave V1 at 12.3 against the measured 10.8.
  - Unit cells at those geometries: +1.0..+1.5 % (fine) / −0.4..−2.6 % (production).
  - Case names with dots become `_` in folders (`P.safe`), so use names like `plating_12p5um`.
- **No longer a standing rule:** `case_studies/via_validation` is a study like the others; it is no longer
  updated with every new study or via-model change (the rule was removed from `CLAUDE.md`).
