# Gmsh 5 nightly and multi-core meshing

**Deck:** [`gmsh5_nightly_slides.pdf`](gmsh5_nightly_slides.pdf).

**What it measures:**
1. Whether Gmsh's unreleased 5.0 (the nightly build that KiTherm can use under
   *Settings › Experimental › Gmsh nightly*) meshes KiTherm models faster than
   the released 4.15.2, and with the same results.
2. How many cores each stage of a KiTherm build keeps busy.

**Setup:**
- **Gmsh builds:** 4.15.2 (pip) and 5.0.0.dev20261201 (gmsh.info).
- **Machine:** one Linux cloud container, 4 cores, 15 GB.
- **Runs:** one per setting, one after the other. Repeating a setting
  differed by up to about 20 %. All numbers are in
  [`results.json`](results.json).

![LibreSolar BMS C1](board_iso.png)

## Boards

**[LibreSolar BMS C1](https://github.com/LibreSolar/bms-c1)** (open hardware,
CERN-OHL-W 2.0; its files are not in this repository):
- **Board:** 135 × 70 mm, 4 layers, 70 µm copper.
- **Simulated region:** the power stage, [84.37, 60.41, 142.53, 99.63] mm (the
  blue box below).
- **Heat sources:** eight TOLL MOSFETs Q2–Q9 at 1 W each, as `exposed_pad`
  boxes 10.375 × 9.9 × 0.9 mm with full contact.
- **Boundaries:** natural convection and radiation (ε 0.9).
- **Mesh sizes:** 0.1 mm near the MOSFETs, 0.5 mm in copper, 3 mm elsewhere.
- **Mesh:** 9.16 M tetrahedra.

**The 4-layer buck DC-DC board** ([`examples/buck_dcdc`](../../examples/buck_dcdc)),
as shipped: 2.0 M tetrahedra.

![The simulated region](board_top.png)

![The mesh in KiTherm's Mesh › 3D view](mesh_3d.png)

![Cut through Q2](mesh_section.png)

*Cut through Q2, height × 2: MOSFET body (orange), solder attach (grey),
copper (brown), laminate (green).*

## Results

### Gmsh 5 against 4.15.2, a fresh BMS C1 build

| Stage | Gmsh 4.15.2 | Gmsh 5 nightly |
|---|---|---|
| copper export (kicad-cli) | 114 s | 131 s |
| copper conversion | 676 s | 345 s |
| fragment | 643 s | 505 s |
| surface mesh | 80 s | 60 s |
| volume mesh (Delaunay) | 599 s | 227 s |
| **mesh, whole** | **2135 s** | **1300 s (−39 %)** |
| end to end, with the coupling study | 46 min | 34 min |

- **Temperatures:** every MOSFET's Tmax (102.22–103.62 °C) is the same to
  0.01 K.
- **Tets:** 9 158 921 and 9 159 649.
- **Memory:** mesh peak 6.5 GB in both.
- **The buck board gains nothing:** 289 s with Gmsh 4.15.2, 287 s with
  Gmsh 5, and every stage takes about the same time. The gain is
  board-dependent.

![Stage times](stages.png)

### Which stages use the cores

![Cores busy per stage](cores.png)

- **One core:**
  - the KiCad export;
  - OpenCASCADE's fragment, about half of a fresh build. Its parallel
    switch, `Geometry.OCCParallel`, measured no faster: 728 s against 727 s.
  - Gmsh's Delaunay volume mesher, in both versions.
- **All cores:** only the surface mesh, a few percent of a build. KiTherm
  gave Gmsh `min(8, cores)` threads in these runs; it now uses every core
  (*Settings › Tool locations › Meshing*).
- **Mac builds can use every core:**
  - the pip wheel of Gmsh 4.15.2 for Apple Silicon and the 5.0 nightly
    SDK both have LLVM's OpenMP built in;
  - Homebrew's Gmsh depends on libomp.

### Delaunay against HXT, from the cached geometry

![Volume mesh: Delaunay vs HXT](rebuild.png)

| BMS C1 | volume mesh | cores busy | mesh, whole | tets |
|---|---|---|---|---|
| Gmsh 4, Delaunay (KiTherm's default) | 485 s | 1.0 | 628 s | 9.16 M |
| Gmsh 4, HXT | 162 s | 2.4 | 282 s | 8.30 M |
| Gmsh 5, Delaunay | 145 s | 1.0 | 253 s | 9.16 M |
| Gmsh 5, HXT | 131 s | 2.5 | 222 s | 8.30 M |

- **Temperatures:** HXT is within 0.03 K of Delaunay on every MOSFET, and
  Gmsh 4 and 5 give the same HXT result.
- **The buck board is the other way round:** HXT took 146 s on 3 cores,
  Delaunay 90 s on 1. So KiTherm keeps Delaunay first.
- **Stability:** HXT crashed in about 2 of 5 full-board meshes with Gmsh
  4.15.2 in earlier tests (none here).

## Repeating it

```bash
# cores busy per stage of any build (Linux or macOS)
python case_studies/gmsh5_nightly/cpu_sample.py run -- kitherm build board.thermal.json
python case_studies/gmsh5_nightly/cpu_stages.py run
```

Settings for one run:
- `KT_ALGO3D=hxt`: HXT first.
- `KT_THREADS=N`: Gmsh's thread count.
- `KT_GMSH_NIGHTLY=1`: the Gmsh nightly.

```bash
# figures and deck
python case_studies/gmsh5_nightly/figures.py charts
python case_studies/gmsh5_nightly/figures.py board bms-c1.kicad_pcb --kicad-cli kicad-cli --models <3D model folder>
python case_studies/gmsh5_nightly/figures.py section <project>/thermal_sim
python case_studies/gmsh5_nightly/figures.py mesh3d <project>.thermal.json --port 8765   # KiTherm running
python case_studies/gmsh5_nightly/slides.py
```

**About the board renders:**
- They used KiCad's 3D library (gitlab.com/kicad/libraries/kicad-packages3D)
  and Espressif's ESP32 model.
- LibreSolar's manufacturer models (connectors, shunt, inductor) are not
  distributed, so those parts show as pads.
