---
name: cloud-cad-tools
description: Get Elmer (ElmerSolver, ElmerGrid), KiCad 10 (kicad-cli) or Blender 5 running inside a Claude Code cloud session when apt, pip or conda can't provide them and PPAs/GitHub downloads are blocked, by unpacking Docker Hub images and running them with chroot. Also lists every issue hit while building board illustrations and Elmer thermal models (Gmsh slivers, Elmer heat source units, VTU in metres, KiCad 3D models, Blender headless, MkDocs site/PDF) with the fix for each. Use when an Elmer/KiCad/Blender command is missing or failing in a cloud container, or before setting up a thermal simulation or board render here. Cloud container only: never install into or change the user's own machine or their local Elmer.
---

# Running Elmer, KiCad 10 and Blender 5 in a cloud session

Cloud sessions run in a disposable Ubuntu container as root, behind a proxy.
Some sources work and some are blocked:

| Source | Status here | Notes |
|---|---|---|
| apt (archive.ubuntu.com) | works | Ubuntu 24.04 has KiCad **7** (can't open KiCad 10 files), Blender 4.0, Gmsh 4.12, ParaView 5.11; **no Elmer** |
| PyPI | works | `gmsh`, `bpy` (Blender as a Python module), mkdocs plugins, playwright |
| conda.anaconda.org (conda-forge) | works | FreeCAD, gmsh, paraview; **no Elmer, no KiCad** |
| Docker Hub registry (auth.docker.io, registry-1.docker.io) | works | the way to get Elmer and KiCad 10 |
| Launchpad PPAs, github.com releases, download.blender.org, flathub, micro.mamba.pm, downloads.kicad.org | blocked | |
| unpkg.com | blocked | matters for MkDocs offline search, see below |

Nothing here is ever installed on the user's computer. If the user has
their own Elmer, leave it alone: the cloud copy lives in `/opt/` of the
container and disappears with the session.

## Recipe: any Docker Hub image without Docker

No Docker daemon is needed. Download the image layers with the registry
API, unpack them into a folder, and run the binaries with `chroot`.

```bash
SK=.claude/skills/cloud-cad-tools

# Elmer 9.0 (~0.7 GB compressed, about 3 min)
python3 $SK/pull_image.py caopensource/ca-elmerfem latest /opt/elmerroot
$SK/run_in_root.sh /opt/elmerroot . ElmerSolver -v      # prints "ELMER SOLVER (v 9.0)"

# KiCad 10.0.8 with the 3D model library (~1.5 GB)
python3 $SK/pull_image.py kicad/kicad 10.0.8-amd64-full /opt/kicad10root
$SK/run_in_root.sh /opt/kicad10root . kicad-cli version  # prints 10.0.8
```

- `run_in_root.sh <rootfs> <dir-in-repo> <command...>` bind-mounts the
  repository at `/work` inside the rootfs and runs the command in
  `/work/<dir-in-repo>`. Several arguments are quoted one by one; a single
  argument is run as a shell command line.
- For this repo's thermal scripts:
  `export ELMER_CMD="$PWD/$SK/run_in_root.sh /opt/elmerroot"`. Then
  `python3 tools/thermal/run_case.py baseline` works unchanged.
- For KiCad with the board files' `${KICAD10_3DMODEL_DIR}` /
  `${KICAD9_3DMODEL_DIR}` variables:
  `run_in_root.sh /opt/kicad10root . "KICAD10_3DMODEL_DIR=/usr/share/kicad/3dmodels KICAD9_3DMODEL_DIR=/usr/share/kicad/3dmodels kicad-cli pcb export glb ..."`.
  Then `KICAD_CLI=...` for `tools/export_boards.sh`.
- Other Elmer images exist on Docker Hub (`lvarin/elmerfem`,
  `phystory/elmerfem`), but they are 2019 to 2022 builds. `caopensource/ca-elmerfem`
  (July 2025, Elmer 9.0, Ubuntu 22.04) worked. It is a third-party image,
  so say so when reporting results.
- To list the tags of an image: `curl -s "https://hub.docker.com/v2/repositories/<repo>/tags?page_size=20"`.
  To search: `https://hub.docker.com/v2/search/repositories/?query=elmerfem`.

## Blender 5 (no Docker needed)

```bash
# micromamba from conda-forge (micro.mamba.pm is blocked)
curl -sSLO https://conda.anaconda.org/conda-forge/linux-64/micromamba-2.10.0-0.tar.bz2
mkdir -p /opt/micromamba && tar -xjf micromamba-2.10.0-0.tar.bz2 -C /opt/micromamba bin/micromamba
MAMBA_ROOT_PREFIX=/opt/mamba /opt/micromamba/bin/micromamba create -y -p /opt/py311 -c conda-forge python=3.11
# bpy 5.0.x wheels exist only for CPython 3.11
pip download "bpy==5.0.*" --no-deps --python-version 3.11 --only-binary=:all: --platform manylinux_2_28_x86_64 -d /tmp/bpy
/opt/py311/bin/python -m pip install /tmp/bpy/bpy-5.0.*.whl numpy
apt-get install -y libegl1 libegl-mesa0 libgl1-mesa-dri libglx-mesa0 libxkbcommon0 libxi6 libsm6 libxxf86vm1 libxfixes3 libxrender1 libgl1
/opt/py311/bin/python -c "import bpy; print(bpy.app.version_string)"
```

Scripts written for `blender -b -P script.py -- args` also run as
`/opt/py311/bin/python script.py args` with the `bpy` module.

**Render defaults.** Cycles render defaults (unless the user asks otherwise): **64 samples**, adaptive sampling with a **noise threshold of 0.1**, **denoising on the GPU** (OpenImageDenoise, `denoising_use_gpu`), and **Persistent Data** on (`render.use_persistent_data`). `docs/videos/tools/blender_scene.py` and `render_all.py` set them. A full Blender
5.0.1 build also downloads from download.blender.org now, and `docs/videos/tools/render_colab.ipynb` renders on a Colab GPU.

## Issues encountered and how they were fixed

Each entry gives the symptom, the cause and the fix.

### Getting the tools

- **`apt-cache policy elmerfem-csc` gives nothing; conda-forge has no Elmer.**
  The Launchpad PPA and GitHub releases are blocked. Fix: use the Docker Hub
  image (recipe above).
- **apt's KiCad can't open the boards.** It is KiCad 7, and the files are
  KiCad 10 (`version 20260206`). Fix: use the `kicad/kicad:10.0.8-amd64-full`
  image.
- **`pip install bpy==5.0.1` says no matching version.** pip on the
  system Python 3.13 only lists bpy 5.1+. Fix: `pip download ... --python-version 3.11`
  plus a Python 3.11 from micromamba.
- **`curl https://micro.mamba.pm/...` gets a 403 from the proxy.** Fix: the
  `micromamba-*.tar.bz2` package from conda.anaconda.org has the binary
  in `bin/`.
- **`HTTP Error 429: Too Many Requests` from registry-1.docker.io.** This is
  Docker Hub's anonymous pull limit, which is shared by everyone behind the
  same egress IP. Fix: `pull_image.py` retries with back-off (30 s, 60 s, ...).
  If it keeps failing, wait and rerun; cached layers are reused.
- **A shell loop with `rm -rf "$d/${b#.wh.}"` to apply layer whiteouts
  was refused by the safety check** (an unresolved variable could expand
  to `/`). Fix: apply whiteouts in Python, with every path resolved and
  confined to the destination under `/opt/` (`pull_image.py`).

### Running inside the rootfs

- **`cd: can't cd to /work`, or ElmerSolver can't find the case, after
  some time.** Bind mounts and `/proc` vanish when the session's worker
  restarts. Fix: `run_in_root.sh` re-creates them on every call. Don't
  mount once by hand and rely on it.
- **`kicad-cli` received broken arguments** (paths and options merged).
  The first wrapper passed `$*` into `bash -c` unquoted. Fix: quote each
  argument with `printf %q`, as `run_in_root.sh` does.
- **Deleting a rootfs can delete the repository.** While the bind mount
  is active, `<rootfs>/work` *is* the repo, so `rm -rf <rootfs>` would wipe
  it. Always `umount <rootfs>/work <rootfs>/proc`, check that
  `mountpoint -q <rootfs>/work` is false and that `<rootfs>/work` is empty,
  and only then remove the folder.
- **Missing DNS inside the rootfs** if a tool needs the network. Fix:
  `pull_image.py` copies `/etc/resolv.conf` into it.

### KiCad 10 export (`kicad-cli pcb export glb/step`)

- **`Could not add 3D model for Q1 ... SOT-523.step` not found.** The
  KiCad 10 library has no SOT-523 model. Fix: draw stand-in boxes from
  the pad extents for any footprint whose model didn't load
  (`tools/blender_illustrations.stand_in_parts`).
- **`TSSOP-8_3x3mm_P0.65mm.wrl` not found**, even with `--subst-models`.
  The library ships only the `.step`, and substitution needs the `.wrl`
  file to exist. Fix: point `KICAD9_3DMODEL_DIR` at an overlay folder of
  symlinks to the real library, plus an empty `TSSOP-8_3x3mm_P0.65mm.wrl`
  next to a symlink to the `.step`.
- **GLB came in 1000x too big or too small in Blender.** The GLB unit and
  importer scaling vary. Fix: scale each imported board so its `_PCB`
  mesh width matches the KiCad outline width.
- Use `--user-origin <cx>x<cy>mm` (the board outline centre) so the
  three boards line up when stacked.

### Blender headless rendering

- **`Couldn't open libEGL.so.1`.** The bpy wheel needs system GL
  libraries. Fix: the `apt-get install` line in the Blender section.
- **`EGL Error (0x3009): EGL_BAD_MATCH` lines** are printed on every
  render. They are harmless; the render still saves.
- **Top-view render came out rotated 180 deg.** `to_track_quat('-Z','Y')`
  picks an arbitrary roll looking straight down. Fix: build the camera
  rotation from an explicit up vector (world Z, or Y for a top view).
- **Black background in Workbench renders.** Fix:
  `shading.background_type = "WORLD"` and a white `World.color`.
- **Boolean cut-away emptied or mangled component meshes.** KiCad's
  component meshes are not watertight. Fix: cut only the board meshes, and
  hide whole components whose placement centre is inside the cut.
- **Labels:** render in Blender, write the projected pixel positions of
  label anchors to JSON (`bpy_extras.object_utils.world_to_camera_view`),
  and draw the leader lines with matplotlib. This is crisper and easier to
  adjust than Blender text.

### Gmsh (Python API) thermal mesh from KiCad copper

- **`Could not fix wire in surface NNNN` at `occ.synchronize()`.** This
  came from fusing hundreds of 2D copper faces (zones, pads, tracks). Fix:
  extrude each shape to 3D first, then `occ.fuse` the volumes, which is
  much more robust.
- **`gmsh.model.mesh.optimize("Netgen")`: Netgen optimizer is not
  compiled.** The apt and pip Gmsh builds lack it. Fix: use
  `optimize("")` (the default tetrahedral optimiser) only.
- **Sliver and zero-volume tetrahedra at the board edge.** KiCad
  coordinates converted to a centred frame gave `-6.0000000001` against the
  FR4 box at `-6`, which left 0.5 µm slivers. Fix: round coordinates to a
  10 nm grid and snap points within 2 µm of the outline onto it
  (`tools/thermal/build_model.py: local()`).
- **Physical groups:** one volume group per material and one per die,
  plus boundary groups for the base. Pass `-names` to ElmerGrid so the
  names survive into Elmer.

### Elmer

- **`ElementMetric: Degenerate 3D element`, then `IterSolve: Numerical
  Error: System diverged` / NaN.** These are the slivers above. One bad
  element is enough to make BiCGStab diverge. Fix: the snapping. Also
  check element volumes from `mesh.elements` / `mesh.nodes` to find them.
- **Heat source units.** HeatSolver's `Heat Source` is per kg; it is
  multiplied by `Density`. Fix: `Heat Source = P / (rho * V)` with
  `Density` set on the material, and always check the energy balance.
- **Energy balance check:** `Calculate Loads = True` in the heat solver,
  plus SaveScalars `Operator = "boundary sum"` on `Temperature Loads`,
  with `Save Scalars = True` on the fixed-temperature BC. The value should
  equal minus the total power. It was 3.0000 W out for 3 W in.
- **VTU coordinates are in metres** when `Coordinate Scaling = 0.001`.
  Fix: multiply by 1000 when post-processing, or the plots come out empty.
- **Where the results go:** with `Mesh DB "." "<mesh dir>"`, the VTU is
  written into `<case dir>/<mesh dir name>/case_t0001.vtu`, not the case
  folder.
- **Stale results after a failed run:** `scalars.dat` from the previous
  successful run stays in place. Delete it before rerunning, and check
  the solver log for `ERROR` rather than trusting the file.
- **Boundary groups that overlap** (bottom copper vs whole bottom face)
  both exist in the mesh. Use exactly one of them per case.
- `ELMERSOLVER_STARTINFO` containing `case.sif` lets you call plain
  `ElmerSolver`.

### MkDocs docs (site and PDF)

This repository's site: `mkdocs.yml`, `manual/`, `.github/workflows/docs.yml`
(GitHub Pages; the repo is public now, so Pages works on the free plan).

- **Material for MkDocs is in maintenance until 5 May 2027**, and the build
  prints notices about it and about MkDocs 2 (silence them with
  `NO_MKDOCS_2_WARNING=1 DISABLE_MKDOCS_2_WARNING=true`). Its successor,
  Zensical, reads `mkdocs.yml` but runs no MkDocs plugins except its own
  rewrites (literate-nav and glightbox are among them; gen-files and
  print-site are not). Fix: `manual/gen_pages.py` is a plain script that
  writes git-ignored pages into `manual/`, not a gen-files plugin. Checked:
  `zensical build -f mkdocs.yml` (0.1.5) builds the same site, as fast as MkDocs (PDF
  aside). Pin the versions (`manual/requirements.txt`).
- **GitHub Markdown in Python-Markdown:** lists and tables right after a
  paragraph line (no blank line) don't render, and 2-space nested lists
  flatten. Fix: the generator adds the blank lines; `mdx_truly_sane_lists`
  (nested_indent 2) handles the nesting. GitHub alerts (`> [!WARNING]`)
  become admonitions in the generator.
- **The edit button of a generated page** points at a file that doesn't
  exist. Fix: front matter `edit_url` (the source file) and a template
  override, `manual/overrides/partials/actions.html`.
- **literate-nav's `SUMMARY.md` files get link-checked as pages** (strict
  build fails on `steps/`-style links). Fix: `SUMMARY.md` in `exclude_docs`;
  literate-nav still reads them.
- **Git LFS files aren't served by Pages,** an LFS checkout spends
  bandwidth quota, and a clone without git-lfs installed fails. Fix (Dec
  2026): no LFS at all; the long videos are on YouTube only, short docs
  clips are ordinary files.
- **GIF vs MP4:** a 6 s 640 px loop was 229 KB as H.264 MP4 and 3.3 MB as a
  480 px GIF. Use `<video autoplay loop muted playsinline>`.
- **Raw-HTML paths are relative to the page URL** (`page/` is a folder
  deeper than `page.md`), so `../../assets/` from `contributing/x.md`.
- **Python Playwright from pip can't find the preinstalled browser** (it
  wants its own build number). Fix: `executable_path="/opt/pw-browsers/chromium"`
  (`CHROMIUM_PATH` for `manual/tools/docs_pdf.py`); never `playwright install`.
- **The PDF of the whole site:** `mkdocs-print-site-plugin` (`/print_page/`)
  plus Playwright `page.pdf()`, in `manual/tools/docs_pdf.py`: 277 pages,
  ~37 MB, 12 s. The plugin prints its own page numbers: no Playwright footer.
- **Screenshots of the KiTherm UI** (`manual/tools/ui_shots.py`, into
  `docs/images/ui/`): the 3D views (three.js) need WebGL, which headless
  Chromium may lack. Fix: launch with `--use-gl=angle --use-angle=swiftshader
  --enable-unsafe-swiftshader`. They then draw, slowly: the painted mesh
  preview of 2.7 M tets needs about 40 s, the results 3D view about 20 s.
  The mesh preview's "painting" text never matched a wait; use a fixed wait.
  `:has-text()` works in Playwright selectors, not in `querySelector` (the
  marks are drawn with `querySelector`). Pillow here has no libimagequant:
  `quantize(256, method=MEDIANCUT)` without dither is clean for UI crops
  (400 KB → 40–130 KB); keep temperature maps lossless.
- **Palette-quantised PNGs show banding in colour-map plots.** Keep
  temperature maps lossless; quantise only renders and charts.

## Checks that caught problems early

- Energy balance (heat out = heat in) on every Elmer run.
- Mesh refinement: rebuild finer and confirm the peak changes by less than 5%.
- Superposition: single-heat-source runs summed reproduce the all-on run.
- A hand estimate (series resistances) of the same order.
- Open every rendered image and look at it before showing it to the user.
  The black background, rotated camera, empty plots (metres vs mm) and
  overlapping labels were all found that way.
