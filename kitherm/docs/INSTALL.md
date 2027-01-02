# Installation guide

KiTherm reads your `.kicad_pcb` file, builds a 3D mesh with **Gmsh**
and solves it with its built-in solver (**SciPy + SPARTA**), or with
**Elmer FEM** if you prefer. On an Apple Silicon Mac it can also put the
board on a voxel grid and solve it on the GPU (the voxel method), with
nothing more to install. Voxel board and airflow solves also support NVIDIA
GPUs through CUDA and CuPy, and CPUs or supported GPUs through OpenCL. You need:

| Tool | What for | Required |
|---|---|---|
| Python 3.10 or newer, yours | runs the tool and its web interface | yes |
| NumPy, in that Python | all the number crunching | yes |
| SciPy, in that Python | the built-in solver, the default | yes |
| Gmsh (its Python module) | geometry and meshing (found anywhere on the computer, else fetched by KiTherm) | yes |
| SPARTA (Python, AGPL-3.0) | makes the built-in solver fast; comes with KiTherm (found in any Python, else fetched by KiTherm by itself; without it, SciPy's direct solver) | comes with KiTherm |
| Elmer FEM (`ElmerSolver`) | the other solver (Solve step › Solver: Elmer) | optional |
| KiCad 3D model libraries | part sizes and STEP part models | recommended |
| zstandard (Python) | 3D models embedded in a board file (built into Python 3.14+; without it those parts keep their estimated size) | optional |
| Blender 5 | the GPU mesh viewer | optional |
| An Apple Silicon Mac (Metal, part of macOS) | voxel solves on the GPU, including board and air | optional, nothing to install |
| An NVIDIA GPU with a CUDA 13 compatible driver | voxel board and airflow solves through CuPy (install the `voxel-cuda` extra below) | optional |
| A CPU OpenCL runtime or GPU OpenCL driver | voxel board and airflow solves through PyOpenCL (install the `voxel-opencl` extra below) | optional |

Section 1 installs KiTherm, using what is already on your computer; the
later sections add the optional tools, and the last shows how to check that
everything is found.

**NVIDIA GPU (voxel board and airflow solves).** From a KiTherm source checkout,
first change to the folder that contains KiTherm's `pyproject.toml` (not the
folder containing your thermal project), then install the CUDA extra into the
Python environment you use to launch KiTherm. For example:

```powershell
Set-Location C:\GitHub\KiTherm
python -m pip install -e ".[voxel-cuda]"
```

Replace `C:\GitHub\KiTherm` with the location of your KiTherm checkout. You
can then launch KiTherm from any folder, including the folder containing your
board or thermal project.

The extra installs CuPy and its CUDA 13 runtime components. You still need a
working NVIDIA driver. Start KiTherm from that same environment; on Windows
and Linux it selects CUDA automatically when available. Choose *Board › Method
› Voxel Grid (Metal/CUDA)* for a CUDA solve. To check the device KiTherm sees,
run:

```powershell
python -c "from kitherm.voxel import gpu_info; print(gpu_info())"
```

The output should report `available: True`, your NVIDIA GPU name, and
`backend: cuda`.

**OpenCL (CPU or GPU, board and airflow solves).** From the source checkout's
folder containing `pyproject.toml`, install into the Python environment
that launches KiTherm:

```powershell
python -m pip install -e ".[voxel-opencl]"
```

The extra installs PyOpenCL, which also needs an OpenCL implementation for
the device. A GPU's OpenCL driver does not provide CPU execution: install
a CPU runtime such as PoCL to use the CPU. Restart KiTherm after installing
or changing the runtime; on Windows, open a new terminal if PATH or runtime
environment variables changed.

Choose *Board › Method › Voxel Grid (OpenCL)*, then select the CPU or GPU
in **OpenCL device**. Automatic prefers a supported GPU (including NVIDIA), then a CPU. An NVIDIA GPU can continue to use *Voxel Grid (Metal/CUDA)* with CUDA.
The Solve step displays the selected device. The `gpu_info()` command above
reports `opencl_available`, `opencl_devices` and the automatic device choice.
Grid generation and solver setup use the CPU for every backend; OpenCL
solver iterations run on the selected device.

If the `kitherm` launcher and `python -m kitherm` show different devices,
check *Settings › Tool locations* and `kitherm env`: they may be running
different Python installations. Installing an extra in one environment
does not install it in the other.

## 1. KiTherm

KiTherm is a small package with no dependencies of its own. It runs on a
Python of yours, uses that Python's NumPy and SciPy, and finds Gmsh and
SPARTA wherever they are installed, so nothing is installed twice.

**Install [uv](https://docs.astral.sh/uv/) once.** macOS and Linux:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Or `brew install uv` on macOS. Open a new terminal so that `uv` and the tools
it installs are on your PATH (`uv tool update-shell` adds them if not).

**Install KiTherm** (under 1 MB: the wheel attached to the release, KiTherm
only; no git needed):

```bash
uv tool install "kitherm @ https://github.com/samerps/KiTherm/releases/download/v0.4.0/kitherm-0.4.0-py3-none-any.whl"
```

**Your Python needs NumPy and SciPy, and Gmsh needs to be installed:**

| | NumPy and SciPy | Gmsh |
|---|---|---|
| macOS (Homebrew) | `brew install numpy scipy` (Homebrew's Python comes with them) | `brew install gmsh` |
| Debian / Ubuntu | `sudo apt install python3-numpy python3-scipy` | `sudo apt install python3-gmsh` |
| Windows ([python.org](https://www.python.org)) | `py -m pip install numpy scipy` | `py -m pip install gmsh` |
| conda | `conda install numpy scipy` | `conda install -c conda-forge gmsh python-gmsh` |

**SPARTA** is recommended. Install it with `pip install sparta-solver` into
any Python of yours (on Homebrew's Python pip refuses; use a downloaded
wheel, see SPARTA below), or let KiTherm fetch it.

Then check:

```bash
kitherm env
```

**How KiTherm finds them:**

- **The Python.** At start KiTherm switches by itself to the Python that has
  NumPy and SciPy, in this order:
  1. the Python you chose: *Settings › Tool locations › Python*,
     `kitherm setup --python /path/to/python3`, or the `KT_PYTHON` variable;
  2. the `python3`s on your PATH;
  3. Homebrew's.

  The terminal says which one it picked.
- **When no Python has NumPy,** the start page says what to install, lists the
  Pythons it found (*Use this Python*), and takes a path.
- **Gmsh and SPARTA** are looked for, in order:
  1. the folder set in *Settings › Tool locations*;
  2. Homebrew, apt, conda and the Gmsh SDK;
  3. the Python KiTherm runs on;
  4. every other Python on your PATH. Only `gmsh.py` or the `sparta` folder
     is linked, never that Python's other packages.

  Where each was found is remembered in `~/.cache/kitherm/found.json`;
  `kitherm setup` searches again.
- **SPARTA comes with KiTherm.** When none of the places above has it,
  KiTherm fetches the SPARTA that comes with it by itself, the first time it
  starts: the pinned wheel for your computer (SPARTA 0.3.9) from this
  KiTherm release's assets on GitHub, else from PyPI, checked against the
  sha256 KiTherm pins, and unpacked into `~/.cache/kitherm/fetched/`
  with SPARTA's licence and notices. Nothing is installed into Python. An
  update to a KiTherm that pins a newer SPARTA fetches that one the same
  way. `KT_SPARTA_AUTOFETCH=0` (or `"sparta_autofetch": false` in
  settings.json) turns this off.
- **Missing Gmsh?** `kitherm setup` downloads the pinned wheel from PyPI
  (Gmsh 4.15.2), checks its sha256, and unpacks it into
  `~/.cache/kitherm/fetched/` (and fetches SPARTA too, if it is still
  missing). The start page has a *Fetch Gmsh* button, and *Settings › Tool
  locations* a *Fetch SPARTA* one.
  - **Linux ARM:** there is no Gmsh download, so use `apt install
    python3-gmsh`.
  - **`KT_FIND_EXISTING=0`** uses only your settings, the Python KiTherm runs
    on, and the fetched copies.
- **Rather have uv bring everything?**
  `uv tool install "kitherm[all] @ https://github.com/samerps/KiTherm/releases/download/v0.4.0/kitherm-0.4.0-py3-none-any.whl"`
  puts NumPy, SciPy, zstandard, Gmsh, SPARTA and matplotlib into KiTherm's
  own environment, and KiTherm then runs there.

**Update:** KiTherm tells you in its top bar when a new release is out, and
*Settings › Updates › Update and restart* installs it (or `kitherm update`).
By hand: install the newer release over it, with its tag from the
[release notes](https://github.com/samerps/KiTherm/blob/main/CHANGELOG.md):
`uv tool install --force "kitherm @ https://github.com/samerps/KiTherm/releases/download/vX.Y.Z/kitherm-X.Y.Z-py3-none-any.whl"`
(add your extras, such as `[all]`). For the latest development version,
`uv tool install --force "kitherm @ git+https://github.com/samerps/KiTherm"`
(this one fetches the whole git history, over 100 MB). **Remove:** `uv tool uninstall kitherm`,
and delete `~/.cache/kitherm/fetched/`.

An installed copy has no `examples/`, `case_studies/` or slide decks of its own: the Case
Studies page lists the decks from the GitHub repository and opens them there
(online). Clone the repository for the example boards.

### From a clone (for development)

```bash
git clone https://github.com/samerps/KiTherm
```

```bash
cd KiTherm
```

```bash
python3 -m kitherm
```

This runs on that Python's NumPy and SciPy (Homebrew: `brew install numpy
scipy`; Linux: `sudo apt install python3-numpy python3-scipy`), and finds or
fetches Gmsh and SPARTA as above. That Python has to be 3.10 or newer: on a
Mac, Homebrew's `python3`, not macOS's own `/usr/bin/python3` (3.9). A clone
is about 120 MB (pictures and slide decks); the installed tool is under 1 MB.

**Which Python runs it:** the status box at the bottom left shows the
version, and *Settings › Tool locations* shows its path. Started with a
Python that has no NumPy or SciPy, the tool switches by itself to the Python
that has them (your choice first, then PATH, then Homebrew's), and says so in
the terminal. If NumPy, SciPy or Gmsh is still missing, a page (and the terminal) says which module is
missing for which Python and how to get it (for Gmsh: a button that fetches it).

## 2. Gmsh

KiTherm uses a Gmsh you already have:
- **Homebrew** (`brew install gmsh`, under `/opt/homebrew` or `/usr/local`);
- **apt** (`python3-gmsh`);
- **conda**;
- **the Gmsh SDK** in Program Files;
- **a `pip install gmsh`** in any Python on your PATH. Only its `gmsh.py` is
  linked into KiTherm's cache, never that Python's other packages.

Otherwise `kitherm setup` fetches Gmsh 4.15.2. Versions older than 4.11 are
passed over. `kitherm env` and Settings › Tool locations say which copy is
used and where it came from.

If Gmsh is somewhere else, set its Python folder in the app under
*Settings › Tool locations › Gmsh* (the folder containing `gmsh.py`).

## 3. Elmer FEM (optional)

The built-in solver (SPARTA, below) is the default and needs no Elmer.
To solve with Elmer instead (Solve step › Solver: Elmer), the tool needs
the command-line program `ElmerSolver` (ElmerGUI and
ElmerGrid are not needed: the tool converts the mesh itself). Version 9.0 or newer is recommended.

### Windows

Download the Windows installer (`.exe`, e.g.
`ElmerFEM-gui-mpi-Windows-AMD64-rel9.0.exe`) from the Elmer binaries page
(https://www.csc.fi/web/elmer/binaries) and run it with an administrator
account. Then either add its `bin` folder (for example
`C:\Program Files\Elmer 9.0-Release\bin`) to the PATH, or enter that folder
in the app under *Settings › Tool locations › Elmer* (the folder containing `ElmerSolver`).

### Ubuntu / Debian

CSC publishes Ubuntu packages in a PPA:

```bash
sudo apt-add-repository ppa:elmer-csc-ubuntu/elmer-csc-ppa
```

```bash
sudo apt-get update
```

```bash
sudo apt-get install elmerfem-csc
```

If apt reports a missing `libmumps` dependency, install `libmumps-dev`
first. The PPA packages can conflict with an `elmerfem` package from your
distribution's own repositories; remove that one first.

### macOS

There is no official Homebrew formula for Elmer. Build it from source with
CMake, following `macOS.md` in the Elmer repository
(https://github.com/ElmerCSC/elmerfem). In short: install the build tools
with Homebrew (`cmake`, `gcc` for gfortran, `open-mpi`, `openblas`), clone
the repository, configure with CMake into a build folder, then `make` and
`make install`. Afterwards point the app at the installed `bin` folder under *Settings › Tool locations › Elmer*, or put it on the PATH.

### Any system with Docker (not tested here)

Ready-made Linux images with Elmer exist on Docker Hub, for example
`caopensource/ca-elmerfem` (Elmer 9.0; a third-party image). The app can run
Elmer through a command prefix: under *Settings › Tool locations › Elmer*
(the command field), enter a script that runs its arguments inside the container. The
app calls it as `<script> <folder relative to $REPO> "<command line>"`
with the environment variable `REPO` set to a folder the case lies in. A
minimal script:

```bash
#!/bin/sh
exec docker run --rm -v "$REPO":/work -w "/work/$1" caopensource/ca-elmerfem bash -c "$2"
```

This route is the one used in Claude Code cloud sessions (with an unpacked
image instead of Docker), see `.claude/skills/cloud-cad-tools`.

### SPARTA (the default solver) and SciPy

The Solve step's **Solver** is *SPARTA* unless you pick Elmer: the tool's own finite-element
code builds the heat equation from the mesh, and [SPARTA](https://github.com/FennisRobert/SPARTA),
a sparse direct solver, solves it (no Elmer needed; validation in
`docs/own_solver/`). It needs SciPy. SPARTA comes with KiTherm; without it
SciPy's slower direct solver is used.

**SPARTA is free software under the GNU AGPL v3 or later** (KiTherm is
GPL-3.0-or-later), by Robert Fennis and Milan Rother, used unmodified. Its
licence and notices are in `kitherm/licenses/sparta/` and next to the fetched
copy; its source, `sparta_solver-0.3.9.tar.gz`, is attached to every KiTherm
release, and is also on PyPI and in SPARTA's repository at `v0.3.9`.

KiTherm uses a SPARTA you already have, either in the Python it runs on or
pip-installed in another Python on your PATH (abi3, so the Python version
doesn't matter). Otherwise it fetches the one that comes with it by itself
(from the KiTherm release, else PyPI); `kitherm setup`, or *Fetch SPARTA* in
Settings › Tool locations, does the same. The manual routes below still work
and come first.

SPARTA's downloads are Python wheels, the same files on its
[release page](https://github.com/FennisRobert/SPARTA/releases) and on PyPI,
one per platform, for any Python 3.9 or newer (so every Python KiTherm runs on); nothing to compile:

| Computer | Wheel (v0.3.9) |
|---|---|
| Mac, Apple Silicon | `sparta_solver-0.3.9-cp39-abi3-macosx_11_0_arm64.whl` |
| Mac, Intel | `sparta_solver-0.3.9-cp39-abi3-macosx_10_12_x86_64.whl` |
| Windows 64-bit | `sparta_solver-0.3.9-cp39-abi3-win_amd64.whl` |
| Linux x86_64 / ARM | `..._manylinux2014_x86_64....whl` / `..._manylinux2014_aarch64....whl` |

**Or use a downloaded wheel as it is (nothing is installed):**

1. SciPy for the Python the tool runs on. Homebrew: `brew install scipy`
   (like numpy); others: `python -m pip install scipy`.
2. Download the wheel for your computer from the release page.
3. In the app: Settings › Tool locations › **SPARTA**: the path of the
   `.whl` (or of a folder of wheels: the one for this computer, newest
   version, is picked). Save, restart the tool. Or put the wheel in
   `~/.config/kitherm/wheels/`, or set `KT_SPARTA_PATH`.

The tool unpacks the wheel once into `~/.cache/kitherm/wheels/` and
loads it from there (`sparta_loader.py`); Homebrew's Python is not touched,
so no `--break-system-packages`. A wheel for another platform is refused
with a clear message. To update, point it at the newer wheel.

Alternatively install it into the Python: `python -m pip install sparta-solver`
(on Homebrew's Python pip refuses without `--break-system-packages`; the
wheel path above avoids that).

**GPU (Apple Silicon: Metal).** In the Run step, *SPARTA on* = Auto uses the
GPU when SPARTA finds one: it factors in single precision and refines in
double precision; every GPU solve is checked and falls back to the CPU when
it falls short (the log says so). To compare the GPU with the CPU on your
computer:

```bash
python3 -m kitherm.fem_bench path/to/board.thermal.json --synthetic 0.5,1,2
```

It writes `fem_bench_<computer>.json` (time, memory, temperature difference
GPU vs CPU) in the current folder. Run it from the repository folder.

## 4. KiCad 3D model libraries

*Read sizes from 3D models* and the *Part models* step open the STEP files
your footprints refer to, such as
`${KICAD9_3DMODEL_DIR}/Package_SO.3dshapes/SOIC-8_3.9x4.9mm_P1.27mm.step`.
They are found automatically when KiCad and its 3D libraries are installed
in the usual place (the path variables are read from KiCad's own settings).

If your libraries are elsewhere, add one `NAME=/folder` line per path
variable under *Settings › Tool locations › 3D model folders*, for example:

```bash
KICAD9_3DMODEL_DIR=/Users/me/kicad/3dmodels
```

You only need the models of the parts you simulate; a single STEP file can
also be picked directly in the *Part models* step.

### kicad-cli (recommended)

The model takes the board's copper from KiCad itself (`kicad-cli pcb export
step`), which needs KiCad 9 or later. `kicad-cli` comes with KiCad and is
found in the usual places:

- macOS: `/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli`
- Windows: `C:\Program Files\KiCad\<version>\bin\kicad-cli.exe`
- Linux: `/usr/bin/kicad-cli` (or on the PATH)

Otherwise set its path under *Settings › Tool locations › kicad-cli*; the sidebar
shows the version found. Without it, the built-in copper reader is used and
the log says so.

## 5. Blender (optional)

The Blender GPU viewer needs Blender 5.0 or newer (blender.org). Install
`kitherm/blender` as an add-on (zip the folder, then *Preferences ›
Add-ons › Install from Disk*); see the README for details.

## 6. Check the installation

Start the app:

```bash
kitherm
```

The box at the bottom left shows Python, numpy, Gmsh and Elmer with a ✓
when found. *Settings › Tool locations* shows where each was found and lets you
set the locations by hand. From the command line:

```bash
kitherm env
```

lists every tool as found (`ok`), optional and missing (`--`) or needed and
missing (`NO`), with how to add each one, and the default solver
(`kitherm env --json` for the raw report).

```bash
kitherm version
```

## Memory

A typical board model (0.2–1 M tetrahedra) needs 0.5–1.5 GB of memory to
mesh and solve; a fine mesh of a large board (about 5 M tetrahedra) needs
3–4 GB. The app shows each run's memory while it runs. A memory guard stops
the run when the computer's memory use goes above 90 % (adjustable under
*Settings › Tool locations*). 8 GB of RAM is enough for most boards; 16 GB or
more for large ones.

Optional, for more accurate memory readings (and the per-job readout on
Windows):

```bash
python -m pip install psutil
```

## Troubleshooting

| Problem | What to do |
|---|---|
| *Python 3.9.6, numpy missing* (macOS) | The tool was started with macOS's built-in `/usr/bin/python3` (Python 3.9.6, older than the 3.10 KiTherm needs): `/usr/bin` came before `/opt/homebrew/bin` in PATH (a terminal opened before Homebrew's setup ran, e.g. an old VS Code terminal). The tool now switches to Homebrew's Python by itself when it has numpy. Check with `which -a python3`; open a new terminal, or start it with `/opt/homebrew/bin/python3 -m kitherm`. |
| *Gmsh not found* | Install Gmsh for the Python you start the tool with (section 1), or set the Gmsh folder in Tool locations. A Homebrew Gmsh is found under `/opt/homebrew` or `/usr/local`. |
| *Elmer not found* | Set the Elmer `bin` folder in Tool locations, or put `ElmerSolver` on the PATH and restart the app. |
| *CUDA GPU not available for a voxel solve* | Install KiTherm with `python -m pip install -e ".[voxel-cuda]"` in the same Python environment that starts KiTherm, then check `python -c "from kitherm.voxel import gpu_info; print(gpu_info())"`. Update the NVIDIA driver if CuPy reports that it cannot use the CUDA device. |
| Embedded 3D models are not read | Install `zstandard` (`python3 -m pip install zstandard`); without it those parts keep their estimated size. |
| A 3D model is not found | Check the path variable in Tool locations › 3D model folders, or pick the STEP file in the Part models step. |

More help, and how each step works, is in the README.

OpenCL Voxel (CPU or supported GPU, including NVIDIA): install `python -m pip install -e ".[voxel-opencl]"`,
then install a runtime for the target device. GPU OpenCL support comes from the
vendor's graphics driver; CPU execution requires a CPU OpenCL runtime that supports
your processor and OS. PyOpenCL alone does not provide a runtime. See
[PyOpenCL installation](https://documen.tician.de/pyopencl/misc.html) for runtime
options. Select **Voxel Grid (OpenCL)** under Board > Method and choose the device.
Use **Voxel Grid (Metal/CUDA)** for the existing NVIDIA CUDA path.
