# Release notes

KiTherm's releases, newest first. Each release is a tag (`vX.Y.Z`) and a
[GitHub release](https://github.com/samerps/KiTherm/releases) with the wheel
and source archive attached. Install a release with
`uv tool install "kitherm @ https://github.com/samerps/KiTherm/releases/download/vX.Y.Z/kitherm-X.Y.Z-py3-none-any.whl"`.

KiTherm is in early development: results, project files and the command line
may still change between releases.

Documentation: <https://samerps.github.io/KiTherm/>. Videos: the
[quick start](https://youtu.be/mEjBIi8OUYw) and more in
[`docs/videos`](https://github.com/samerps/KiTherm/tree/main/docs/videos).

## Unreleased

### Fixed

- **Gmsh 5 works.** Gmsh 5.0 came out on 18 December 2026 and is what
  `brew install gmsh` and `pip install gmsh` now give; KiTherm refused it and
  said Gmsh was missing. It now takes Gmsh 4.11 to 5.x. `kitherm setup` still
  fetches 4.15.2. When KiTherm finds a Gmsh it can't use, `kitherm env` and
  the start page name it and say why.

## 0.5.0 (2027-01-02)

Current in copper: type the amps at a net's pads and KiTherm gives the
voltage drop, the current density and the loss on every layer and via, and
heats the board with it. SPARTA, the fast solver, now comes with KiTherm.

**Updating from 0.4.0:** *Settings › Updates* works for copies installed
from git. A 0.4.0 installed from its wheel says it can't update by itself;
run the install command at the end of these notes with `--force` after
`uv tool install` instead. Later updates are automatic for both. Your settings
and caches move to the new folder names at the first start (see *Changed*).

### New

- **Joule heating.** The thermal runs add the loss of the currents you give
  as heat where it arises, tracks, planes and via barrels, in the mesh and
  the voxel method. The copper's resistance follows its temperature, and a
  current with no steady temperature stops the run. Needs the SPARTA
  solver. The mesh is finer along the tracks of nets with a current, and the
  adaptive mesh follows the copper's temperature too
  ([#77](https://github.com/samerps/KiTherm/pull/77)).
- **Currents in the app.** Heat sources has a tab *Current in copper*: click
  the pads, type the amps, and *Check copper* shows the drop, loss and
  current density without a thermal run. Results show the current density and
  voltage of every copper layer, and tables of the nets and vias; the PDF
  report has them too ([#78](https://github.com/samerps/KiTherm/pull/78)).
- **Voltage drop and copper loss from the command line.** `kitherm current`
  takes the current at a net's pads (DC, and ripple in amps RMS beside it)
  and gives the net's voltage drop, resistance and loss, its current density
  and each via's current. It solves KiCad's exact copper on every layer in
  seconds, with no thermal mesh
  ([#76](https://github.com/samerps/KiTherm/pull/76)).
- **SPARTA comes with KiTherm.** The fast solver no longer needs a separate
  step: the first time KiTherm finds no SPARTA on the computer, it fetches
  the pinned wheel for it (0.3.9) from the KiTherm release's assets, else
  PyPI, checked against the sha256 KiTherm pins. A SPARTA you already have
  is still used first. Every release now carries SPARTA's wheels, its source
  and its licence and notices (SPARTA is AGPL-3.0-or-later, used
  unmodified; `kitherm/licenses/sparta/`). `KT_SPARTA_AUTOFETCH=0` turns
  the automatic fetch off ([#44](https://github.com/samerps/KiTherm/pull/44)).
- **FR4's in-plane conductivity** can differ from the one through the board
  (Materials & geometry, *in-plane*). Without it, results are as before
  ([#77](https://github.com/samerps/KiTherm/pull/77)).

### Changed

- **KiTherm needs Python 3.10 or newer.** Python 3.9 has been end-of-life
  since October 2025, and CI now tests 3.10 and 3.13. macOS's built-in
  `python3` (3.9.6, from the Command Line Tools) was never the one to use:
  KiTherm switches to Homebrew's Python when it has NumPy
  ([#67](https://github.com/samerps/KiTherm/pull/67)).
- **The old name `kicad_thermal` is gone.** The `kicad_thermal` package
  (`python -m kicad_thermal`, `from kicad_thermal import ...`) and the
  `kicad-thermal` command are removed: use `kitherm` (`python -m kitherm`,
  `from kitherm import ...`). KiTherm's folders take the new name too:
  `~/.config/kicad_thermal` becomes `~/.config/kitherm` and
  `~/.cache/kicad_thermal` becomes `~/.cache/kitherm`. The first start of
  this version moves them (settings, your SPARTA wheels, fetched Gmsh and
  SPARTA, caches), so nothing is set up or fetched again; an older KiTherm
  started afterwards no longer sees them
  ([#66](https://github.com/samerps/KiTherm/pull/66)).

### Faster

- **Installs and updates fetch the release's wheel (about 1 MB)**, not the
  git repository: `uv tool install "kitherm @ git+…@vX.Y.Z"` downloaded the
  whole history, over 100 MB, for a 1 MB package. *Update and restart*
  installs the new release's wheel; copies installed from git still update
  by themselves ([#67](https://github.com/samerps/KiTherm/pull/67)).

### Fixed

- A heat source's Width, Length and Thickness were missing from its card
  ([#78](https://github.com/samerps/KiTherm/pull/78)).
- Voxel grid step with the air simulated: the preview showed the board's
  grid (board and parts at the Grid step's cell size) instead of the grid
  the air run solves on. It now shows the air run's grid: the air box,
  the air cells, the parts in the air's way and the air cell sizes (which
  can be set here as on the Airflow card), with the box's size and the air
  cell count, and the box outlined in 3D
  ([#57](https://github.com/samerps/KiTherm/pull/57)).
- Voxel grid step: the board saved again in KiCad while the step is on
  show left the previous design on screen until a setting changed. The
  step now checks the board file (every 2 s while on show, and when the
  page gets the focus back) and makes the board and grid again; a plane
  asked for from an older grid is refused as stale rather than drawn on
  the wrong grid. Opening another project starts its grid view afresh
  ([#57](https://github.com/samerps/KiTherm/pull/57)).
- KiCad 9: copper from KiCad always failed (kicad-cli 9 has no
  `--no-extra-pad-thickness`, and its pads, always 5 um thicker, added
  copper planes), so KiTherm quietly used its built-in copper reader. And
  the nets of zones, vias and tracks in KiCad 9 files (net codes) were read
  as numbers, not names, so net selection missed them. Both fixed, checked
  with kicad-cli 9.0.9 ([#61](https://github.com/samerps/KiTherm/pull/61)).
- KiCad 10: a board with a track that has a solder-mask opening (an
  exposed track, saved as `(layers "F.Cu" "F.Mask")` rather than
  `(layer "F.Cu")`) failed to open with a `TypeError` in the board
  reader. Tracks and arcs now take their copper layer from either form
  ([#73](https://github.com/samerps/KiTherm/pull/73), thanks to
  [faabey33](https://github.com/faabey33)).

### Documentation

- **Case study: current in copper**, with a slide deck: a 200 mil track is
  within 1 K of a measured board's thermocouples, its 27 mil track reads 17
  to 25 % high, and tracks on their own are within 0.8 K of the IPC-2152
  charts' fit up to a 30 K rise (`case_studies/current_in_copper`)
  ([#79](https://github.com/samerps/KiTherm/pull/79)).
- **Two ways to solve: mesh or voxel.** The README says how the two
  methods differ and when to pick each, with a side-by-side picture of a
  MOSFET section on the mesh and on the voxel grid. The step pages on the
  documentation site now cover the voxel method, with new screenshots:
  *Board › Method*, step 7 (now *Mesh or voxel grid*: the automatic cell
  size, the grid planes, the air grid), the fan on a voxel project, the GPU
  and the grid check in *Solve*, and a voxel case in *Results*. The
  installation guide lists the Apple Silicon GPU
  ([#58](https://github.com/samerps/KiTherm/pull/58)).
- **Videos:** [the voxel-based solver](https://youtu.be/qjmqAy0KI-M)
  ([#60](https://github.com/samerps/KiTherm/pull/60)) and
  [the Joule heating solver](https://youtu.be/ZH0CrUTSxSM).

### Project

- **Weekly KiCad and Elmer tests.** A new workflow, *kicad-elmer*, runs
  the tests that need kicad-cli (KiCad 10) or Elmer every Monday,
  each in the tool's container image; the usual tests can run neither
  ([#61](https://github.com/samerps/KiTherm/pull/61)).
- **Faster and wider tests:** in parallel, with SPARTA and the optional
  packages installed, and new ones for the command line, the app's API,
  the adaptive mesh and the air; coverage went from 53 % to 73 %
  ([#63](https://github.com/samerps/KiTherm/pull/63),
  [#64](https://github.com/samerps/KiTherm/pull/64),
  [#65](https://github.com/samerps/KiTherm/pull/65)).
- **The largest files are split into packages** (`model`, `airbox`,
  `parts3d`, `server`) and the settings have their own module, with no
  change in what they do ([#62](https://github.com/samerps/KiTherm/pull/62),
  [#68](https://github.com/samerps/KiTherm/pull/68)).

## 0.4.0 (2026-12-13)

The voxel method: a second way to solve a project, on a grid on the GPU,
beside the Gmsh mesh method. You choose the method for each project.

### New

- **The voxel method**: a second way to solve a project, on a rectilinear
  grid on the GPU, alongside the Gmsh mesh. Pick *Board › Method › Voxel
  grid (GPU)*, or run `kitherm run ... --method voxel`. No
  mesh to build; results open in the usual Results step, plus `grid.vtr`
  for ParaView. The steps adapt to the method: step 7 becomes *Voxel grid*
  (cell sizes and an openEMS-style view of the grid: a z plane or a
  section with every cell's material and the cell faces, beside a 3D view
  showing where the planes are), and mesh-only settings are hidden. Every
  boundary condition, the solder mask and interface layers (grease, gap
  pad, contact) work as with the mesh; vias get the same conductivity.
  Apple Silicon Macs (Metal, nothing extra to install) for now. Existing
  projects stay on the mesh method
  ([#48](https://github.com/samerps/KiTherm/pull/48),
  [#50](https://github.com/samerps/KiTherm/pull/50),
  [#53](https://github.com/samerps/KiTherm/pull/53)).
- **Still air and fans with the voxel method**: board, parts and a box of
  air solved together on the GPU grid (steady flow, laminar or LVEL,
  buoyancy, the parts in the air's way); no air mesh, no board-air loop.
  Minutes a run; the Results step shows the usual air cards and sections
  ([#49](https://github.com/samerps/KiTherm/pull/49)).
- **Real part models and local refinement with the voxel method**: parts
  set up in the *Part models* step (STEP solids, die, die attach) go onto
  the voxel grid; where solids overlap the later one wins, as with the
  mesh. The *Voxel grid* step gains finer cells under the parts that follow
  their pads, graded outwards, and taller part cells (both off by default)
  ([#52](https://github.com/samerps/KiTherm/pull/52)).
- **Automatic voxel cell size**: a voxel project's in-plane cell size is
  now chosen from the board (`"cell_mm": "auto"`, the default; a number
  overrides it): the narrowest copper the heat must cross next to each heat
  source over 2.5 cells and each source's size over 16, kept within what
  the GPU can hold. The Voxel grid step shows the size, why and the cell
  budget, and **Check this cell size** solves at × 1.5 and × 0.75 and
  shows how far the finer grid moves each Tmax. CLI: `kitherm grid
  <project> [--check] [--json]`. Within 1.7 % of the finest grids on 12
  boards (`case_studies/voxel_autosize`)
  ([#54](https://github.com/samerps/KiTherm/pull/54)).
- **Studies and post-processing with the voxel method**: the coupling
  matrix and thermal network (the case made linear at its temperatures,
  then one GPU solve per heat source on the same grid; they give the case
  back exactly), the parameter sweep, line profiles, component
  temperatures, heat paths, the report and *Compare cases*, which can also
  set a voxel case beside a mesh case of the same board. A **grid check**
  takes the adaptive mesh's place: finer grids until every Tmax settles.
  The Blender export takes voxel cases too
  ([#51](https://github.com/samerps/KiTherm/pull/51)).
- **A logo**: a thermometer wired like a part on a board (pads, traces and
  vias), "Ki" in navy and "Therm" in the thermometer's orange. In the app's
  header and browser tab (the favicon the app was missing), the
  documentation site's header and tab, and the README; light and dark
  versions, the source and every size in `docs/logo/`
  ([#46](https://github.com/samerps/KiTherm/pull/46)).
- **Die inside, on a tab standing up** (Part models › Die inside › *Sits
  on*): for a TO-220 or TO-247 mounted upright, the die stands against the
  tab's face under the moulding, reaching into the body. Split the tab off
  the body by colour first ([#40](https://github.com/samerps/KiTherm/pull/40)).
- **Through-hole parts: solder in the holes and fillets.** A component's
  plated hole is filled with solder round its lead (Vias step, *Through-hole
  pad fill*, 58 W/mK for new projects; older projects keep it empty), and a
  STEP part's plated pads get a solder fillet on the far side (0.5 mm,
  `body_model.fillet`). Meshes are rebuilt (model version 20)
  ([#40](https://github.com/samerps/KiTherm/pull/40)).
- **Part models:** a distinct colour for each solid, and an explode that
  stacks the solids by height ([#43](https://github.com/samerps/KiTherm/pull/43)).
- **Case studies in the left column** (Help & reading): preview cards in
  topic groups, each with a link to its page on the documentation site;
  the steps no longer list decks ([#42](https://github.com/samerps/KiTherm/pull/42)).

### Fixed

- **Voxel method, in the app**: with Still air or Fan on, the Solve step's
  grid check row stays on show (greyed, the tick removable) instead of
  hiding while the run is refused for it; on a computer with no usable GPU
  the Solve step says so and *Run* is off; the GPU is named in *Board ›
  Method* and in the tool list, which dims Elmer, kicad-cli and SPARTA for
  a voxel project; *Export for Blender* no longer fails on a voxel case
  (the Coil EM file is written for mesh cases only); heat paths say why
  they don't run on an air case yet; the coupling card's time counts the
  unit solves; a stopped grid check keeps the passes it made; the air
  results chart how the parts settled (the numbers folded below); a JS
  error when switching to the cross-section; out-of-date notes on the air
  accuracy, the cropped region, the studies and the copper reader
  ([#53](https://github.com/samerps/KiTherm/pull/53)).
- **Mesh method with a fan over a cold plate:** a cold plate behind an
  interface layer or the solder mask was replaced by air on those faces;
  only true convection faces get the air now
  ([#50](https://github.com/samerps/KiTherm/pull/50)).
- **A die on a pad is centred on the part of the pad the body covers**: on a
  DPAK, whose tab reaches out of one side of the moulding, the die hung
  0.37 mm past the tab's inner edge. Offsets count from there; centred pads
  (QFN, HTSSOP) are unchanged ([#40](https://github.com/samerps/KiTherm/pull/40)).
- **A die on a tab stays inside the moulding**: on KiCad's TO-247 the default
  put it in the mounting hole, in air. It now slides along the tab to fit
  ([#40](https://github.com/samerps/KiTherm/pull/40)).
- **Gmsh crash on oval through-hole pads** (KiCad's TO-247): the solder on a
  through-hole pad's own side now stays 50 µm inside the pad, so no crescents
  of bare copper are left between its polygon and KiCad's arcs
  ([#40](https://github.com/samerps/KiTherm/pull/40)).
- **Vias under a cold plate or heatsink:** a via's land on F.Cu or B.Cu is
  kept even when it touches no other copper (only inner-layer lands are left
  out). Without it the via met the plate through its drill-sized end only; on
  the buck DC-DC example with a cold plate, Q2 read 2.1 K too hot. Meshes are
  rebuilt (model version 19) ([#37](https://github.com/samerps/KiTherm/pull/37)).
- **Via tenting is read from the board:** each via's own setting, else the
  board's. An untented via's land touches a cold plate directly (through any
  interface layers), not through the mask. Before, every via was tented
  ([#37](https://github.com/samerps/KiTherm/pull/37)).
- **Vias step:** the 2D-cell value beside the area formula follows a change
  of plating or fill at once ([#37](https://github.com/samerps/KiTherm/pull/37)).

### Documentation

- **The voxel method in one deck**: what it is, how it works (copper,
  vias, boundaries, multigrid on the GPU) and its results
  ([#55](https://github.com/samerps/KiTherm/pull/55)).
- **Case studies of the voxel method**, each with a slide deck: the GPU
  feasibility study ([#19](https://github.com/samerps/KiTherm/pull/19)),
  still air and fans ([#49](https://github.com/samerps/KiTherm/pull/49)),
  boundary conditions, solder mask and TIM against the mesh method
  ([#50](https://github.com/samerps/KiTherm/pull/50)), STEP parts and local
  refinement: power packages 1.2-3.2 % from the mesh method
  ([#52](https://github.com/samerps/KiTherm/pull/52)), and the studies on
  the grid ([#51](https://github.com/samerps/KiTherm/pull/51)).
- **The voxel method against 30 measured boards** (TI AN-1520 in still air
  and at 200/400 LFPM, the LM1117 datasheet's TO-252 layouts, Nexperia
  AN50019's LFPAK boards): it follows the mesh method within −3.8 to
  +5.2 %, and is within 4.8 % of measured with a fan. 16 min for all 30 on
  an Apple M4 ([#56](https://github.com/samerps/KiTherm/pull/56)).
- **Case studies:** a TO-220 standing upright (60.9 K/W against the
  datasheet's 62), and TO-247 and DPAK (38.4 K/W against a 40 K/W rating,
  48.5 K/W on a one square inch pad against 50 K/W)
  ([#40](https://github.com/samerps/KiTherm/pull/40)).
- **How via prisms are meshed**: a background page and a deck
  ([#39](https://github.com/samerps/KiTherm/pull/39)).
- **Documentation site:** a simpler site (one sidebar, a home page of
  picture cards) and a wider sidebar
  ([#35](https://github.com/samerps/KiTherm/pull/35),
  [#38](https://github.com/samerps/KiTherm/pull/38)).
- **Videos:** modelling vias ([#41](https://github.com/samerps/KiTherm/pull/41),
  <https://youtu.be/AF-ohvBx88g>) and a short voiceless step-by-step spot
  ([#47](https://github.com/samerps/KiTherm/pull/47)). Finished videos live
  on YouTube; the repository keeps only the scripts that make them
  ([#45](https://github.com/samerps/KiTherm/pull/45)).

### Project

- *Run workflow* on the release workflow tags `main` with the version in
  `kitherm/version.py` and publishes the release, so no tag push is needed
  ([#36](https://github.com/samerps/KiTherm/pull/36)).
- Every GitHub release ends with links to the documentation and the videos
  (`.github/release_footer.md`) ([#36](https://github.com/samerps/KiTherm/pull/36)).

## 0.3.0 (2026-12-10)

The first tagged release. It covers everything since the first public commit
(called 0.2.0, 30 November 2026), which had no tag.

### New

- **Updates:** KiTherm checks GitHub for a newer release (at most once a day;
  Settings › Updates turns it off), shows it in the top bar, and a
  `uv tool install` updates itself and restarts on the same board with one
  click. `kitherm update [--check]` does the same from the command line.
- **Command line for scripted runs:** heat sources by reference, Tmax limits
  with exit codes, `--json` and `--quiet`
  ([#31](https://github.com/samerps/KiTherm/pull/31)).
- **Heat-source body from the package outline** (fab layer), with an outline
  choice for each source ([#9](https://github.com/samerps/KiTherm/pull/9)).
- **Coupling matrix:** radiation linearised at the case's temperatures
  ([#8](https://github.com/samerps/KiTherm/pull/8)), and the matrix is
  factored once, with every source solved as a right-hand side
  ([#10](https://github.com/samerps/KiTherm/pull/10)).
- **Gmsh nightly (5.0)** as an experimental setting, and a Meshing settings card
  ([#12](https://github.com/samerps/KiTherm/pull/12)).
- **Memory:** a warning instead of a stop, a low-memory solver, and a *Memory and
  meshing* card in Settings ([#13](https://github.com/samerps/KiTherm/pull/13)).
- **Step 1:** a large file dialog with folder shortcuts
  ([#14](https://github.com/samerps/KiTherm/pull/14)).
- **Airflow:** the air mesh is in the Mesh step from the first build, and the
  obstacle list shows before a mesh exists
  ([#18](https://github.com/samerps/KiTherm/pull/18)).
- **New projects:** *Auto all sizes* mesh (per part) and 1 W heat sources by
  default ([#30](https://github.com/samerps/KiTherm/pull/30)).

### Faster

- **KiCad copper import without booleans:** the LibreSolar BMS C1 board went from
  about 1050 s to 35 s ([#7](https://github.com/samerps/KiTherm/pull/7)).
- **Fast box attach** on footprints with many overlapping pads
  ([#4](https://github.com/samerps/KiTherm/pull/4)).

### Fixed

- Region edges are moved off copper that would leave a sliver face
  ([#5](https://github.com/samerps/KiTherm/pull/5)).
- Hole loops of merged pad outlines are snapped onto the copper
  ([#6](https://github.com/samerps/KiTherm/pull/6)).
- Built-in solver: contact-strength Robin terms are lumped, which fixes a cold
  plate through the solder mask
  ([#23](https://github.com/samerps/KiTherm/pull/23)).
- Through-hole parts: non-plated holes have no solder or copper, and plated holes
  are joined to KiCad's bottom copper
  ([#33](https://github.com/samerps/KiTherm/pull/33)).

### Documentation

- A documentation site at <https://samerps.github.io/KiTherm/> (MkDocs Material),
  built from the repository's Markdown
  ([#27](https://github.com/samerps/KiTherm/pull/27)).
- Videos: the quick start, and heat sources, the die and 3D part models, with
  their tools and the house voice
  ([#25](https://github.com/samerps/KiTherm/pull/25),
  [#26](https://github.com/samerps/KiTherm/pull/26),
  [#32](https://github.com/samerps/KiTherm/pull/32)).
- README: examples and case studies, a feature gallery, KiTherm at a glance, an
  early-development notice, and a shorter front page
  ([#1](https://github.com/samerps/KiTherm/pull/1),
  [#2](https://github.com/samerps/KiTherm/pull/2),
  [#3](https://github.com/samerps/KiTherm/pull/3),
  [#15](https://github.com/samerps/KiTherm/pull/15),
  [#20](https://github.com/samerps/KiTherm/pull/20),
  [#21](https://github.com/samerps/KiTherm/pull/21),
  [#28](https://github.com/samerps/KiTherm/pull/28)).
- The h map: what contacts and grey faces mean on a cold plate
  ([#24](https://github.com/samerps/KiTherm/pull/24)).
- Case studies: the airflow stop criterion (1e-2 vs 1e-1)
  ([#16](https://github.com/samerps/KiTherm/pull/16)) and mesh speed
  feasibility ([#11](https://github.com/samerps/KiTherm/pull/11)).

### Project

- Tests and a package build run on every pull request, and pushing a `v*` tag
  builds the release and publishes it on GitHub.
- This file, and *Release notes* on the documentation site.
