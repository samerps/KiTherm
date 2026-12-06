# KiTherm

> [!WARNING]
> **Early development.** KiTherm is a work in progress and is not yet a
> replacement for professional thermal simulation tools. Its results are
> checked against published measurements and textbook solutions (see
> [Case studies](#case-studies)), but use it to explore and compare designs,
> and confirm anything critical by measurement or with an established tool.
>
> **Written by Claude.** All of the code, documentation and studies in this
> repository were written by Claude (Anthropic's AI model, through Claude
> Code), following the author's instructions, direction and review.

**KiTherm: 3D thermal simulation for KiCad boards.** It works out the
steady-state temperature of a board and its parts in 3D, set up step by step
in your browser. The geometry comes straight from the `.kicad_pcb`: every
copper layer, via and part. Gmsh builds the mesh, and the built-in solver
(SPARTA) solves it; Elmer FEM can be used instead.

<p align="center"><a href="https://youtu.be/mEjBIi8OUYw"><img src="docs/images/quickstart_video.jpg" width="70%" alt="KiTherm quick start video on YouTube"></a></p>
<p align="center"><b>▶ <a href="https://youtu.be/mEjBIi8OUYw">Quick start video</a></b> (2:50): your first thermal simulation, from a KiCad board to part temperatures.</p>

<p align="center"><img src="docs/images/kitherm_summary.png" alt="KiTherm at a glance: its main features"></p>

<p align="center"><img src="docs/images/buck_dcdc_board_temperature.png" alt="A buck DC-DC board as KiCad renders it, its temperature from KiTherm, and the two laid over each other"></p>
<p align="center"><b>From KiCad to temperature:</b> a buck DC-DC board, 3.5 W in still air (<a href="examples/buck_dcdc"><code>examples/buck_dcdc</code></a>).</p>

<p align="center"><img src="docs/images/mhz_inverter_mesh_air.png" alt="The board's mesh, and the air's mesh around it"></p>
<p align="center"><b>Airflow:</b> the board's mesh, and the air's mesh around it (<a href="examples/mhz_inverter"><code>examples/mhz_inverter</code></a>).</p>

<table>
<tr>
<td width="50%"><img src="docs/images/mhz_inverter_fan_air_temperature.png" alt="With a fan: the warm wake behind the parts"></td>
<td width="50%"><img src="docs/images/mhz_inverter_fan_air_speed.png" alt="With a fan: the air speed around the board"></td>
</tr>
<tr>
<td><b>With a fan:</b> the warm wake behind the parts.</td>
<td>The air speed: the slow wake behind the board and its tall parts.</td>
</tr>
<tr>
<td><img src="docs/images/mhz_inverter_still_air_temperature.png" alt="Still air: the warm air rising off the board"></td>
<td><img src="docs/images/mhz_inverter_still_air_speed.png" alt="Still air: the buoyant flow the heat drives"></td>
</tr>
<tr>
<td><b>Still air, with buoyancy:</b> the warm plume rising off the parts.</td>
<td>The flow that the heat drives, up to 0.1 m/s.</td>
</tr>
</table>

<p align="center"><img src="docs/images/step_model_ic.png" alt="An IC from its own STEP model with a die added, and the same view cut open after the solve"></p>
<p align="center"><img src="docs/images/bms_c1_coupling_board.png" alt="Coupling matrix of eight MOSFETs, beside a render of the board"></p>
<p align="center">Board: <a href="https://github.com/LibreSolar/bms-c1">LibreSolar BMS C1</a> (CERN-OHL-W 2.0).</p>

<p align="center"><img src="docs/images/measured_vs_kitherm.png" width="60%" alt="KiTherm against 22 measured still-air boards"></p>
<p align="center"><b>Checked against measurements:</b> θJA of 22 still-air boards (<a href="case_studies/natural_check"><code>case_studies/natural_check</code></a>).</p>

The wizard has eight steps:

1. **Board.** Opens the board, with per-layer copper views, a 3D view, and a
   component table. Part sizes can be read from the parts' 3D models.
2. **Heat sources.** Click the parts that dissipate power and enter their
   watts. Choose a type for each: bare die, SMD package, exposed pad, and so
   on.
3. **Part models.** For the parts that matter, use the real STEP model
   instead of a box, solid by solid: the winding of an inductor or the body
   of an IC makes the heat, while leads, terminals and cores only carry it.
   Each part sits on solder under its pads.
4. **Materials.** The stack-up and the conductivities of each layer.
5. **Boundary conditions.** Cold plate, convection with radiation (fixed or
   natural h), a heatsink, a heat flux, or air flowing around the board.
6. **Mesh.** Builds the mesh with Gmsh, with a preview of the result.
7. **Solve.** Runs the heat solver: the built-in one (SPARTA) by default, or
   Elmer.
8. **Results.** Per-part (and per-solid) temperatures and thermal
   resistances, the energy balance, temperature maps, sections, and a 3D
   temperature view.

## What it can do

**Boundary conditions.** Every surface is insulated unless a condition
claims it. Each condition applies to the surface groups you tick: top or
bottom copper and laminate, the board edges, and the parts' tops and sides.
- **Fixed temperature:** a cold plate under the board, or a heatsink on the
  parts. It can sit behind interface layers (TIM, gap pad, solder mask), as
  a series resistance.
- **Convection with radiation:** a fixed h, or natural convection. With
  natural convection, each surface gets its h from textbook correlations at
  its own solved temperature, for a horizontal or vertical board.
- **Heat flux** into a surface.
- **Airflow around the board:** a fan (air speed or CFM, from any side, in
  open air or a duct), or still air. Three ways to model it:
  - **Quick:** a textbook flat-plate h on every face, blended with natural
    convection; one solve.
  - **The airflow simulation:** the air around the board is solved (laminar
    or LVEL turbulence, with buoyancy for slow fans and still air). The
    board and the air are solved in turn until they agree. Tall parts in the
    air's way are obstacles that shelter their neighbours.
  - **Saved h:** the h a finished simulation found, reused in one solve.
- **Solder mask from the board:** masked and exposed copper get their own
  conductance and emissivity. One ambient temperature applies to every
  convection boundary.

**Solvers.**
- **SPARTA (built in, the default):** KiTherm's own finite-element assembly,
  solved with the [SPARTA](https://github.com/FennisRobert/SPARTA) sparse
  direct solver: on the CPU, or the GPU where SPARTA finds one. Without
  SPARTA it uses SciPy's direct solver. Checked against Elmer on the same
  meshes to a few mK.
- **[Elmer FEM](https://www.elmerfem.org) (optional):** the same case solved
  by ElmerSolver.
- **Airflow:** SPARTA's own flow solver by default, or Elmer FlowSolve.
- **Vias:** each via a solid 8-sided prism with its plating and fill. Thermal
  vias inside pads can use a k calibrated on a 2D axisymmetric cell of that
  via type, within 1.7 % of a detailed 3D barrel.
- **Mesh:** Gmsh, sized from the board automatically or per part, with finer
  cells at pad edges.

**Studies** (*Results › Analysis*). They reuse the mesh, because powers,
conductivities and boundaries never need a new one.
- **Coupling matrix:** one solve per heat source at 1 W gives a K/W matrix of
  self-heating and how much each part heats the others. Its what-if table
  then predicts every part's Tmax for any powers, instantly.
- **Thermal network:** a junction → case → solder → PCB → ambient resistance
  ladder for each source, built from the 3D solution, like a datasheet's.
- **Parameter sweep:** one setting over a list of values (a power, an h, a
  temperature, a conductivity, via plating or fill), with each part's Tmax
  plotted.
- **Post-processing:**
  - line profiles;
  - the temperature under every component, with a hot-part threshold;
  - compare two cases (a difference map);
  - heat paths through each layer (vias against resin);
  - a PDF report.
- **Export** to Blender (a GPU viewer of the mesh and temperatures) and
  ParaView (`.vtu`).

**Experimental** (off by default, under *Settings › Experimental features*):
the airflow simulation, buoyancy, via blocks, the adaptive mesh and the
Gmsh nightly (5.0, unreleased; meshed BMS C1 39 % faster). The user
guide's [steps](kitherm/README.md#the-steps) describe every option in
detail.

## Install

KiTherm installs in one line, and uses what is already on your computer:
- **It runs on a Python of yours**, and uses that Python's NumPy and SciPy.
- **It finds Gmsh and SPARTA** (the fast solver, AGPL-3.0) wherever they are
  installed.

Nothing gets installed twice.

1. **Install [uv](https://docs.astral.sh/uv/), once:**

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

   (or `brew install uv`; on Windows, see uv's page).

2. **Install KiTherm**, which is only KiTherm itself (about 2 MB):

   ```bash
   uv tool install "kitherm @ git+https://github.com/samerps/KiTherm"
   ```

3. **Make sure a Python of yours has NumPy and SciPy, and that Gmsh is installed:**

   | | NumPy and SciPy | Gmsh |
   |---|---|---|
   | macOS (Homebrew) | `brew install numpy scipy` | `brew install gmsh` |
   | Debian / Ubuntu | `sudo apt install python3-numpy python3-scipy` | `sudo apt install python3-gmsh` |
   | Windows (python.org) | `py -m pip install numpy scipy` | `py -m pip install gmsh` |

   **SPARTA:** `pip install sparta-solver` into any of your Pythons, or skip
   it. Without it the solver uses SciPy's slower direct solver.

4. **Check:**

   ```bash
   kitherm env
   ```

   It lists which Python KiTherm runs on and where each package came from.

**How KiTherm finds them:**
- **The Python:** KiTherm picks the `python3` on your PATH, or Homebrew's,
  that has NumPy and SciPy.
- **Gmsh and SPARTA:** it looks in Homebrew, apt, conda, the Gmsh SDK and
  every Python on your PATH.
- **Not found, or you want another one?** Point KiTherm at it in Settings ›
  Tool locations (Python, Gmsh, SPARTA), or with
  `kitherm setup --python /path/to/python3`. If no Python has NumPy, the
  start page lists the Pythons it found and has a field for the path.
- **No Gmsh or SPARTA at all?** `kitherm setup` downloads the official files
  from PyPI into KiTherm's own folder (`~/.cache/kicad_thermal/fetched/`),
  without installing anything into Python. The start page has a button for
  Gmsh, and Settings one for SPARTA.
- **Rather have uv bring everything** into KiTherm's own environment (NumPy,
  SciPy, Gmsh, SPARTA, matplotlib):
  `uv tool install "kitherm[all] @ git+https://github.com/samerps/KiTherm"`.

**Optional extras:**
- **Elmer FEM**, the other solver. The built-in solver is the default and
  needs no Elmer.
- **kicad-cli** (KiCad 9 or later), for KiCad's exact copper shapes.
- **The KiCad 3D model libraries**, for part sizes and STEP part models.
- **zstandard**, for 3D models embedded in a board file (built into Python
  3.14+).

The **[installation guide](kitherm/docs/INSTALL.md)** covers each of them on
macOS, Windows and Linux. It also opens from the app (*Installation guide*).

**Update:** `uv tool upgrade kitherm`. **Uninstall:** `uv tool uninstall kitherm`,
and delete `~/.cache/kicad_thermal/fetched/` if KiTherm fetched anything.

## Start

```bash
kitherm path/to/board.kicad_pcb
```

A browser tab opens at `http://127.0.0.1:8765/`. The project is saved next to
the board as `<board>.thermal.json`, and results go in `thermal_sim/` beside
it. Run `kitherm` with no board to choose one in the browser.

**From a clone (for development):**

```bash
git clone https://github.com/samerps/KiTherm
```

```bash
cd KiTherm
```

```bash
python3 -m kitherm
```

This uses that Python's NumPy and SciPy (with Homebrew: `brew install numpy
scipy`), and finds Gmsh and SPARTA as above.

## Examples

Two ready-to-run boards, each with its project:

| Example | What it shows |
|---|---|
| [`examples/buck_dcdc`](examples/buck_dcdc) | A 4-layer, 50 × 46 mm LM5146 synchronous buck converter, 3.5 W in four parts (U1, L4, Q1, Q2), natural convection and radiation in still air. Switch it to a fan in *Boundary conditions › Airflow*. |
| [`examples/mhz_inverter`](examples/mhz_inverter) | A 4-layer, 70 × 40 mm MHz inverter with a large ZVS inductor, in still air with buoyancy (the airflow simulation): the parts in the air's way shelter their neighbours. |

```bash
kitherm examples/buck_dcdc/buck_dcdc.thermal.json
```

## Case studies

The studies in [`case_studies/`](case_studies) check the tool against
published data. Each folder holds its boards (generated by `make_boards.py`
from the published dimensions), the projects, a README/REPORT and a slide
deck:

| Study | Reference |
|---|---|
| [`case_studies/lm1117_to252`](case_studies/lm1117_to252) | LM1117 TO-252 θJA against copper area (datasheet, measured) |
| [`case_studies/ti_an1520_htssop`](case_studies/ti_an1520_htssop) | TI AN-1520, exposed-pad TSSOP on six test boards (measured) |
| [`case_studies/nexperia_an50019`](case_studies/nexperia_an50019) | Nexperia AN50019, LFPAK33/56 on FR-4 and IMS (measured) |
| [`case_studies/infineon_thinpak8x8`](case_studies/infineon_thinpak8x8) | Infineon ThinPAK 8x8 thermal-via layouts (measured) |
| [`case_studies/gn005_gs66508p`](case_studies/gn005_gs66508p) | GaN Systems GN005 thermal vias (simulated by the vendor) |
| [`case_studies/via_validation`](case_studies/via_validation) | How accurate the via model is, from unit cells to the boards above |
| [`case_studies/natural_check`](case_studies/natural_check) | Natural convection against 22 measured still-air boards (AN-1520, LM1117, AN50019) |
| [`case_studies/airflow_verification`](case_studies/airflow_verification) | The board ↔ air loop for forced air: textbook plate, coupled runs, TI AN-1520 in a wind tunnel (measured); its real-board runs use the buck DC-DC example, kept as stored results |
| [`case_studies/analytic_verification`](case_studies/analytic_verification) | The heat solver against exact textbook solutions (slide deck) |

The examples and case studies live in the repository, not in the installed
tool: clone it (or download it as a ZIP from GitHub) to open them. Run one
from the command line:

```bash
kitherm run case_studies/lm1117_to252/lm1117_to252_L1.thermal.json
```

Every board opens in KiCad 10. Boards that use a 3D part model carry it
embedded in the `.kicad_pcb` (read with `zstandard`, see above).

The studies are independent comparisons against published data. They are
not affiliated with or endorsed by the companies whose documents they cite.

KiTherm is an independent project. It is not affiliated with or endorsed by
the KiCad project; KiCad is the name of the KiCad EDA project.

## Documentation

**The documentation site: <https://samerps.github.io/KiTherm/>** (also as
one PDF: [kitherm-docs.pdf](https://samerps.github.io/KiTherm/kitherm-docs.pdf)).
It is built from the files below and published on every merge to `main`;
how to write for it: [`manual/contributing/writing-docs.md`](manual/contributing/writing-docs.md).

- [`kitherm/README.md`](kitherm/README.md): the user guide.
  - [the steps](kitherm/README.md#the-steps), with every boundary
    condition, the airflow methods and the studies;
  - [the command line](kitherm/README.md#command-line);
  - [how the model is built](kitherm/README.md#the-model);
  - [real 3D part models](kitherm/README.md#real-3d-part-models);
  - [troubleshooting](kitherm/README.md#troubleshooting).
- [`.claude/skills/kitherm/SKILL.md`](.claude/skills/kitherm/SKILL.md):
  notes for Claude Code sessions on setting up, running and debugging cases,
  with the lessons learned along the way.
- [`.claude/skills/cloud-cad-tools/`](.claude/skills/cloud-cad-tools/SKILL.md):
  running Elmer and KiCad inside a Claude Code cloud container.
- [`docs/epc2619_halfbridge`](docs/epc2619_halfbridge): EPC2619 half-bridge
  against EPC's simulations (slide deck and results; EPC's board files are
  not included).

## Licence

KiTherm is free software under the **GNU General Public License v3.0 or
later**; see [`LICENSE`](LICENSE). It uses:

| Package | Licence | How |
|---|---|---|
| [Gmsh](https://gmsh.info) | GPL-2.0-or-later | the mesh; yours, or fetched from PyPI |
| [SPARTA](https://github.com/FennisRobert/SPARTA) (`sparta-solver`) | AGPL-3.0-or-later | the fast solver; yours, or fetched from PyPI (published by its author); not bundled |
| NumPy, SciPy, zstandard | BSD | from your Python |
| [three.js](https://threejs.org) | MIT | the 3D views; bundled (`kitherm/web/vendor`) |
| [Elmer FEM](https://www.elmerfem.org) (optional) | GPL | a separate program, if you install it |

Bundled third-party files (three.js, KiCad library 3D models) and the
published sources the examples are checked against: [`THIRD_PARTY.md`](THIRD_PARTY.md).

## Origin

This pipeline started as thermal scripts written for one power-electronics
board. It was then generalised to any KiCad board.
