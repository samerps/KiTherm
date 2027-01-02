<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo/kitherm-logo-horizontal-dark.svg">
  <img src="docs/logo/kitherm-logo-horizontal.svg" alt="KiTherm" width="420" class="no-lightbox">
</picture>
</p>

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

**3D thermal simulation for KiCad boards**, set up step by step in your
browser.

**Documentation: <https://samerps.github.io/KiTherm/>**

<table>
<tr>
<td colspan="2"><a href="docs/summary/kitherm_summary.pdf"><img src="docs/images/kitherm_summary.png" width="100%" alt="KiTherm at a glance: its main features"></a></td>
</tr>
<tr>
<td colspan="2"><b>At a glance</b> (<a href="docs/summary/kitherm_summary.pdf">PDF</a>)</td>
</tr>
</table>

## What it can do

- **The whole board from KiCad:** every copper layer, trace, plane and via,
  the stack-up and the solder mask, straight from the `.kicad_pcb`.
- **3D parts:** simple boxes, or the parts' own STEP models with the die
  inside, each on solder under its pads.
- **Heat sources:** the watts of each part.
- **Boundary conditions:**
  - a cold plate or heatsink, behind a TIM, gap pad or solder mask;
  - convection with radiation, from a fixed h or natural convection;
  - a heat flux.
- **Airflow:** a fan (air speed or CFM, open air or a duct), or still air
  with buoyancy; a quick textbook h, or the air around the board simulated.
- **Two ways to solve** ([mesh or voxel](#two-ways-to-solve-mesh-or-voxel)):
  Gmsh meshes the board and SPARTA (CPU or GPU) or Elmer FEM solves it, on
  any computer; or the board goes on a voxel grid solved with Metal, CUDA
  or OpenCL, including CPU execution through an OpenCL runtime. The measured
  Apple Silicon examples run 7–17× faster than the mesh method.
- **Results:**
  - temperature and thermal resistance per part;
  - maps, cross-sections and a 3D view;
  - a coupling matrix, a thermal network and parameter sweeps;
  - a PDF report, and export to Blender and ParaView.
- **Checked** against published measurements and textbook solutions (see
  [Case studies](#case-studies)).

<table>
<tr>
<td width="50%"><a href="https://youtu.be/mEjBIi8OUYw"><img src="docs/images/quickstart_video.jpg" width="100%" alt="KiTherm quick start video on YouTube"></a></td>
<td width="50%"><img src="docs/images/readme/kicad_import.png" width="100%" alt="A buck DC-DC board with its temperature laid over the KiCad render"></td>
</tr>
<tr>
<td><b>▶ <a href="https://youtu.be/mEjBIi8OUYw">Quick start video</a></b> (2:50): your first thermal simulation</td>
<td><b>Import a KiCad PCB</b>: a buck DC-DC board, 3.5 W in still air (<a href="examples/buck_dcdc">example</a>)</td>
</tr>
<tr>
<td><img src="docs/images/readme/coupling.png" width="100%" alt="Coupling matrix of eight MOSFETs, beside a render of the board"></td>
<td><img src="docs/images/readme/mesh_air.png" width="100%" alt="The board's mesh, and the air's mesh around it"></td>
</tr>
<tr>
<td><b>Coupling matrix</b>: who heats whom, per watt. Board: <a href="https://github.com/LibreSolar/bms-c1">LibreSolar BMS C1</a> (CERN-OHL-W 2.0)</td>
<td><b>Board and air mesh</b> (<a href="examples/mhz_inverter">example</a>)</td>
</tr>
<tr>
<td><img src="docs/images/readme/fan.png" width="100%" alt="With a fan: the warm wake behind the parts"></td>
<td><img src="docs/images/readme/still_air.png" width="100%" alt="Still air: the warm air rising off the board"></td>
</tr>
<tr>
<td><b>Airflow</b>: a fan's warm wake behind the parts</td>
<td><b>Still air</b>, with buoyancy: the plume rising off the parts</td>
</tr>
<tr>
<td><img src="docs/images/readme/step_model.png" width="100%" alt="An IC from its own STEP model with a die added, and the same view cut open after the solve"></td>
<td><img src="docs/images/readme/measured.png" width="100%" alt="KiTherm against 22 measured still-air boards"></td>
</tr>
<tr>
<td><b>3D STEP part models</b>, die included, cut open after the solve</td>
<td><b>Checked</b> against 22 measured still-air boards (<a href="case_studies/natural_check">study</a>)</td>
</tr>
</table>

## Two ways to solve: mesh or voxel

Since 0.4.0 a project is solved one of two ways, picked under
*Board › Method*. Each project keeps its own method, and switching keeps
every setting: only a new run is needed.

![A power MOSFET on a 4-layer board, cut through: the mesh's triangles follow every edge, the voxel grid's equal cells take the material at their centre](docs/images/readme/mesh_vs_voxel_materials.webp)

![The same section solved: the mesh and the voxel grid give the same hot spot over the die](docs/images/readme/mesh_vs_voxel_temperature.webp)

| | Mesh | Voxel grid |
|---|---|---|
| How | Gmsh fills the board and parts with tetrahedra that follow every edge; SPARTA or Elmer solves | the board, vias and parts on a grid whose rows follow the stack-up; grid generation and setup on the CPU, solver iterations on the selected device |
| Runs on | any computer | Apple Silicon (Metal), NVIDIA (CUDA), or a CPU / supported GPU through OpenCL |
| Buck example, Apple M4, file to temperatures | 198 s (conduction) to 746 s (still air simulated) | 16 s to 80 s: **7–17× faster** |
| Cell or element size | *Auto all sizes*, or the adaptive mesh | automatic, from the narrowest copper next to each heat source; *Check this cell size* |
| Not yet | | the KiCad (kicad-cli) copper; with the air simulated, the coupling matrix, thermal network, sweep, grid check and heat paths |

Choose **Voxel Grid (Metal/CUDA)** for Metal or CUDA, or **Voxel Grid (OpenCL)**
for a CPU or AMD/Intel GPU. Both support board-only and simulated-airflow
solves. OpenCL's device selector lets you choose the CPU explicitly;
Automatic prefers a supported GPU (including NVIDIA), then a CPU. Performance
depends on the device and grid size; the timings above were measured on an
Apple M4. Use the mesh for features the voxel method doesn't yet support
(the last row), and as a second opinion on a design you are about to sign off.

CUDA needs the `voxel-cuda` extra and an NVIDIA driver. OpenCL needs the
`voxel-opencl` extra plus a CPU OpenCL runtime (such as PoCL) or a GPU
OpenCL driver. Install the extra into the Python environment that launches
KiTherm; see the [installation guide](kitherm/docs/INSTALL.md).

OpenCL has been tested on an AMD CPU with PoCL and an NVIDIA RTX 3070.
**AMD GPUs and Intel CPUs/GPUs still need testing on physical hardware.**

**How close are they?** On 30 boards with published measurements the voxel
grid reads within −3.8 to +5.2 % of the mesh, and with a fan within 4.8 %
of TI AN-1520's measurements. The known differences are listed in the
[voxel method deck](case_studies/voxel_method/voxel_method_slides.pdf) and
the [docs](https://samerps.github.io/KiTherm/reference/voxel-method/).

## Install

1. Install [uv](https://docs.astral.sh/uv/) (once):

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Install KiTherm:

   ```bash
   uv tool install "kitherm @ https://github.com/samerps/KiTherm/releases/download/v0.4.0/kitherm-0.4.0-py3-none-any.whl"
   ```

   That is the latest release, v0.4.0 ([release notes](CHANGELOG.md)). For
   the latest development version (it fetches the whole git history, over
   100 MB): `uv tool install "kitherm @ git+https://github.com/samerps/KiTherm"`.

3. Check what it found:

   ```bash
   kitherm env
   ```

KiTherm uses a Python of yours (3.10 or newer) with NumPy and SciPy, and
your Gmsh.
SPARTA, the fast solver, comes with KiTherm (fetched the first time it
starts, when your computer has none). Elmer is optional. The
[installation guide](kitherm/docs/INSTALL.md) covers macOS, Windows and
Linux.

## Start

```bash
kitherm path/to/board.kicad_pcb
```

A browser tab opens. The project is saved next to the board as
`<board>.thermal.json`, and the results go in `thermal_sim/` beside it.

## Videos

- [Quick start](https://youtu.be/mEjBIi8OUYw) (2:50): your first thermal
  simulation, on the buck DC-DC example.
- [Heat sources, the die and 3D part models](https://youtu.be/zeEdL-ep4wY)
  (2:56): parts from their STEP models, with a die inside a MOSFET.
- [Modelling vias](https://youtu.be/AF-ohvBx88g) (4:46): how vias are
  modelled, and plated, no vias and copper-filled vias compared.

## Examples

- [`examples/buck_dcdc`](examples/buck_dcdc): a 4-layer buck converter,
  3.5 W in still air.
- [`examples/mhz_inverter`](examples/mhz_inverter): a MHz inverter in still
  air with buoyancy, simulated with the air around it.

## Case studies

The studies in [`case_studies/`](case_studies) check KiTherm against
published measurements, vendor simulations and textbook solutions. Each has
a report and a slide deck. They are independent comparisons, not affiliated
with or endorsed by the companies whose documents they cite.

## Licence

GPL-3.0-or-later; see [`LICENSE`](LICENSE). KiTherm uses Gmsh (GPL),
SPARTA (AGPL-3.0-or-later, comes with KiTherm, unmodified; its source is
attached to every release) and three.js (MIT, bundled). See
[`THIRD_PARTY.md`](THIRD_PARTY.md) for the bundled files and the published
sources. KiTherm is not affiliated with or endorsed by the KiCad project.
