# KiTherm

Steady-state 3D thermal simulation of any KiCad board, set up step by step in
the browser. The geometry is read straight from the `.kicad_pcb`. Gmsh builds
the mesh, and the built-in solver (SPARTA) solves it; Elmer FEM can be used
instead.

It grew out of thermal scripts that were tied to one board. This tool works
on any board.

## What you need

Install with [uv](https://docs.astral.sh/uv/). It's one line, and only KiTherm
itself (under 1 MB, the release's wheel):

```bash
uv tool install "kitherm @ https://github.com/samerps/KiTherm/releases/download/v0.4.0/kitherm-0.4.0-py3-none-any.whl"
```

KiTherm runs on a Python of yours, which needs NumPy and SciPy (macOS:
`brew install numpy scipy`), and finds Gmsh and SPARTA wherever they are
installed (macOS: `brew install gmsh`). Nothing is installed twice.

- **Not found?** Point KiTherm at it in *Settings › Tool locations*, or run
  `kitherm setup --python /path/to/python3`.
- **No Gmsh or SPARTA at all?** `kitherm setup` fetches them into its own
  folder.
- **Rather have uv bring everything?** Use `kitherm[all]`.

`kitherm env` lists what was found and from where; the installation guide
has the details.

| Tool | Used for | Where it comes from |
|---|---|---|
| Python 3.10+ | the UI and the pipeline | yours: the `python3` on PATH (or Homebrew's) that has NumPy and SciPy, or the one set in *Settings › Tool locations › Python* |
| NumPy, SciPy | the number crunching, the built-in solver | that Python's |
| zstandard (optional) | 3D models embedded in a board file | that Python's (built into Python 3.14+) |
| Gmsh | meshing | yours (Homebrew, apt, conda, the Gmsh SDK, any Python), else fetched by KiTherm (`kitherm setup`) |
| SPARTA (AGPL-3.0) | the fast sparse solver behind the default solver | yours (any Python), else fetched by KiTherm; without it, SciPy's direct solver |
| Elmer FEM (`ElmerSolver`), optional | the other solver (Solve › Solver › Elmer) | <https://www.elmerfem.org> (packages for Windows and Ubuntu; build from source on macOS) |
| An Apple Silicon Mac (optional) | voxel board and airflow solves (*Board › Method › Voxel grid*) | Metal is part of macOS: nothing to install |
| An NVIDIA GPU (optional) | voxel board and airflow solves | install the `voxel-cuda` extra from a source checkout |
| A CPU or AMD/Intel GPU with OpenCL (optional) | voxel board and airflow solves | install `voxel-opencl` and a runtime for the device; select it in Board › Method |
| KiCad 9+ `kicad-cli` (recommended) | exports the board's copper for the model: faster and with KiCad's exact shapes | comes with KiCad; found in the standard install folders or set under *Settings › Tool locations*. Without it the built-in copper reader is used |

Steps 1 to 4 of the UI use only the Python standard library, so you can set
up a project before the rest is installed. The sidebar shows which tools were
found. The installation guide (`kitherm/docs/INSTALL.md`, also in the app)
has the details for each system.

## Start

```bash
kitherm
```

To open a board straight away:

```bash
kitherm path/to/board.kicad_pcb
```

From a clone of the repository, `python3 -m kitherm` does the same. It uses
that Python's NumPy and SciPy, and finds or fetches Gmsh and SPARTA.

![The step list down the left of the page: Board to Results, then Help & reading and Settings](../docs/images/ui/steps_nav.png)

A browser tab opens at `http://127.0.0.1:8765/`. The server listens on your
own machine only.

The steps run down the left of the page, in the order below; click one to
open it.

The page uses the full window width, and its text and controls grow with the
window: about 14 px text at 1440 px wide, 18 px at 2560.

**Explanations behind ⓘ.** Each setting's long explanation, and each box's
longer notes, open from a small ⓘ beside the setting's name or the box's
title. They open in a popover, which Escape or a click elsewhere closes.
Short hints and live status lines stay in view. *Show explanations*
(Settings › Appearance, or ⓘ in the top bar) shows them all in place
instead. It is remembered in that browser.

Under the steps, **Help & reading** opens the *Documentation* (this manual,
online), *Case studies* (with its topics listed under it) and the
*Installation guide*, each in a new tab.

**Settings** (the ⚙ entry below them, open with or without a board) is
for the whole app, not one board:
- **Appearance:**
  - *Theme*: System (follows the computer), Light or Dark;
  - *Text size*: 90–150 %, making everything larger or smaller;
  - *Explanations*: show every step's explanations in place (off: behind ⓘ);
  - *Zoom with the wheel*: the 2D and 3D views zoom with Ctrl (⌘) + scroll,
    or a trackpad pinch, so a plain wheel over a view scrolls the page. A
    plain wheel over a view says so for a moment, and each view notes it in
    a corner. *Plain wheel* brings back zooming without Ctrl.
  All four are remembered in that browser.
- **Updates:** KiTherm asks GitHub for its latest release at most once a
  day; a newer one shows in the top bar (*v0.4.0 available*). Here are its
  release notes and, for a `uv tool install`, *Update and restart*: KiTherm
  saves the project, closes, installs the release's wheel with uv (under
  1 MB; keeping your extras, such as `[all]`) and starts again on the same board, and the page
  reloads (about 10 s plus the download). A git clone or a pip install gets
  the command to run instead. *Check for new releases* turns the check off
  (or `KT_NO_UPDATE_CHECK=1`); *Check now* asks at once. The log of the last
  update is `~/.cache/kitherm/update.log`.
- **Experimental features,** off by default and hidden from the steps:
  - *Airflow simulation and saved h* (Boundary conditions › Airflow):
    without it, Airflow › Fan offers the quick method only;
  - *Buoyancy* (Airflow › Still air, or Fan › Airflow simulation; needs the
    one above): still air and slow fans, hours a run;
  - *Adaptive mesh* (Solve): re-meshes where the estimated error is largest,
    pass by pass;
  - *Dense via arrays as one block* (Vias).
  - *Gmsh nightly (5.0, unreleased)* (Mesh): meshes with Gmsh's nightly
    development build instead of the released 4.x. See
    [Gmsh nightly](#gmsh-nightly-experimental) below.

  **Off means off.** A board that uses a feature that is off shows a notice
  instead of its controls, with two choices: *Turn it on in Settings*, or
  change the board (*Switch this board to the quick method*, *Run this
  board without buoyancy*, *Run this board without the adaptive mesh*,
  *Switch to the usual via model*). Until then
  Mesh and Run stop with that message, and the save pill counts it as an
  issue. A fan ticked with no method saved (boards from before Settings) is
  the quick method while the simulation is off. The command line and
  scripts are not gated. The switches are saved under `features` in
  `~/.config/kitherm/settings.json`.
- **Memory and meshing** (saved as soon as you change them):
  - the memory guard: the limit, and above it *stop the run* or *warn and
    keep going* (see [Memory](#memory));
  - the own solver: *Direct* or *Low memory*;
  - the volume mesher tried first (Delaunay or HXT) and Gmsh's threads
    (default: every core; see [Gmsh nightly](#gmsh-nightly-experimental) for
    the timings).
- **Tool locations:** Elmer, Gmsh, kicad-cli, SPARTA and the 3D model
  folders, saved in the same file with *Save tool locations*. *Save* is
  enabled once the current values have loaded, so it can't blank them.

## The steps

1. **Board.** Pick a `.kicad_pcb` file (or a `.thermal.json` project).
   *Browse…* opens a file dialog with shortcuts to the current folder, Home,
   Desktop, Documents, Downloads, KiCad's projects and demos folders and
   KiTherm's examples (those that exist on this computer), an *Up* button, a
   path box (Enter goes there) and the boards and projects of the folder with
   their size and date; it reopens in the last folder browsed. A *Copper layers* view shows each
   layer on its own (or all layers together). The stack-up table gives each
   layer's zone fill and its track and pad counts. A *3D* view shows the
   board with components as boxes; it has an *explode layers* slider and a
   thickness exaggeration control. A *Components* table lists every part
   with its body width, length and height.

   ![Step 1: the path box, Browse… (1) and Open (2), with cards summing up the board below](../docs/images/ui/board_open.png)

   *Browse… (1) picks the file, Open (2) loads the path in the box; the cards below sum up the board.*

   ![The Board step's 3D view of the buck DC-DC example, components as boxes](../docs/images/ui/board_3d.png)

   *The 3D view (marked) of the buck DC-DC example; the heat sources are the orange boxes.*

   **Method.** The *Method* card, under the board's cards, picks how the
   project is solved: **Gmsh mesh** (any computer) or **Voxel grid (GPU)**
   (an Apple Silicon Mac; on the buck example 7–17× faster from file to
   temperatures). Each project keeps its own method (`"method"` in the
   project file; new and older projects start on the mesh), and switching
   keeps every setting. With the voxel grid, step 7 becomes *Voxel grid*,
   the settings that only mean something for a mesh are hidden, and Still
   air and Fan always simulate the air. [Voxel method](#voxel-method) has
   the details, and
   [Two ways to solve](../README.md#two-ways-to-solve-mesh-or-voxel) says
   which to pick.

   ![The Method card: Gmsh mesh or Voxel grid (GPU) (1), the GPU it runs on (marked) and the link to the Voxel grid step](../docs/images/ui/board_method.png)

   *Pick the method (1). With the voxel grid the card names the GPU it runs on (marked) and links to the Voxel grid step; on a computer with no usable GPU it says so, and Run stays off.*

   - **Thickness overrides:** any stack-up layer's thickness can be
     overridden for the model (the board file is not changed), with quick
     choices of 0.5, 1, 2 or 3 oz for copper, per layer or for all copper
     layers, and of common prepreg and core thicknesses (75 µm to 1.5 mm)
     for each dielectric layer. Changing the copper alone leaves the
     dielectrics as they are, so the board gets thinner or thicker;
     *Keep the board thickness* then scales every dielectric by the same
     factor so the total matches the board file again, as a fabricator
     would (the 4-layer buck DC-DC board at 1 oz: prepregs 152 → 170 µm, core 965 → 1075 µm).
     *All as in the board file* clears every override. The override is part of the mesh fingerprint and is applied
     everywhere: model, KiCad copper (extruded to the overridden thickness),
     3D part placement, previews and Auto mesh sizes.

     **Study, the 4-layer buck DC-DC board at 1 oz instead of 2 oz** (all four copper layers
     35 µm instead of 71; board 1.410 mm instead of 1.554; the same mesh
     settings 0.35 / 0.35 / 0.5 / 2.3; KiCad copper; 25 °C cold plate,
     4 × 0.5 W):

     | | 2 oz | 1 oz | 1 oz, copper 0.35 mm |
     |---|---|---|---|
     | Elements | 746 k | 723 k | 1.12 M |
     | Copper elements | 313 k | 297 k | 502 k |
     | Copper element quality, median | 0.26 | 0.13 | 0.17 |
     | Copper elements below quality 0.1 | 1,574 | 17,300 | 5,275 |
     | Solver | CG, 19 s | direct, 35 s | direct, 111 s, 2.4 GB |
     | U1 rise | 6.09 K | 7.32 K (+20 %) | 7.36 K |
     | L4 rise | 8.31 K | 9.57 K (+15 %) | 9.60 K |
     | Q1 rise | 4.22 K | 4.65 K (+10 %) | 4.66 K |
     | Q2 rise | 4.96 K | 5.41 K (+9 %) | 5.43 K |

     - **The mesh barely grows:** each copper layer is one element thick
       either way. Its elements get twice as flat, which halves their
       quality and stalls the iterative solver. The direct solver is now
       chosen first when the copper size is more than 10 × the thinnest
       copper (here 0.5 mm on 35 µm), which made the 1 oz solve 36 s
       instead of 165 s.
     - **The finer copper size** changed the rises by at most 0.04 K, so
       0.5 mm is fine for 1 oz too.
     - **Physically,** halving the copper weakens the spreading of heat
       away from the parts. That hits the small controller U1 and the
       inductor L4 hardest. The FETs Q1 and Q2 sit on via arrays straight
       down to the cold plate and rise by about 10 %.
   - **Sizes start as estimates:** the package outline on the fab layer
     (F.Fab / B.Fab), else the courtyard, plus a typical height, or the
     height in the 3D model's name when it has one (`CP_Elec_10x10.5`:
     10.5 mm). A fab layer holding only a pin-1 mark or a fragment is not
     taken as the package.
   - **Read sizes from 3D models** opens the STEP/WRL models the footprints
     refer to and measures each body. It runs only when you press the
     button, and caches each model, so a second read is quick.
   - **Editing:** type a height to override any part.
   - **New heat sources** take their body size from this table.
   - **Model search order:** `${VAR}` paths are resolved from the
     environment, then KiCad's own path variables (`kicad_common.json`),
     then the *3D model folders* setting (Settings › Tool locations), then
     the standard KiCad library folders.
   - **Embedded models:** models embedded in the board file need the
     `zstandard` package (a required dependency on Python 3.10–3.13; built
     into Python 3.14). Without it, those parts keep their estimated size. The stack-up (copper and dielectric
   thicknesses), outline, zones, pads, tracks and vias are read from it. A
   project file `<board>.thermal.json` is saved next to the board and updated
   as you go.
2. **Heat sources.** A 3D view shows each heat source at its simulated size,
   coloured by type, on its attach layer. Click a part there, or on the 2D
   board, to add or remove it. *Use 3D-model sizes* copies the measured body
   sizes into existing heat sources. You can also type references such
   as `Q*` or `U1,U2`. Set each one's power in W (a new heat source
   starts at 1 W).

   ![Step 2: the board with the heat sources filled, and the reference box (1) with its Add button](../docs/images/ui/sources_pick.png)

   *Click a part on the board, or type references in the box (1) and click Add (marked). Filled parts are heat sources.*

   ![A heat source's card: Q2, its body box and its power in W (2)](../docs/images/ui/sources_card.png)

   *Each heat source has a card: its type, body, attach and power in W (2).*

   Each source becomes a block
   (the part body) on its side of the board, with the power spread evenly
   through its volume. For each block:
   - **Type:** bare die, SMD package, exposed-pad package, chip resistor or
     custom. Each type fills in the defaults below.
   - **Body size:** defaults to the package outline on the footprint's fab
     layer, else the courtyard (which adds the placement margin: a TOLL
     MOSFET's courtyard is 13.8 x 10.6 mm, its package 10.375 x 9.9 mm).
     Each heat source's card picks its own box next to *Use the 3D model…*:
     *package outline (fab)* or *courtyard*, each with its size; a width or
     length you type makes it *own size*. *New bodies* (next to the
     heat-source list) is the default for sources you add from now on, saved
     in the project as `body_outline` (`"fab"` or `"courtyard"`); switching
     it offers to resize the sources still at the other outline's size
     (sizes you typed or took from a 3D model stay).
     Edit it to match the real part. Sources already in a project keep
     their size. With *pads* contact, pads outside the body (a package's
     leads) still get their attach, and the build log notes them.
   - **Body conductivity:** pick a material or type a value.
   - **Attach layer:** die attach, solder or thermal interface material,
     given as a thickness and conductivity.
   - **Contact:** *whole body* means the attach covers the full body outline;
     *pads only* means the solder sits only on the footprint's pads, which
     suits packaged parts.

   *Use the 3D model…* on a card builds that part from its STEP model
   instead (next step).

   **Current in copper** (the second tab): heat made by the current in
   tracks, planes and vias.

   ![Heat sources, the tab Current in copper (1): the VOUT card with its two pads and amps (2), and the Check copper button (3); the pads show their amps on the board](../docs/images/ui/sources_current.png)

   *Open the tab (1), click pads on the board and type their amps (2), then press Check copper (3). The buck DC-DC board at 30A.*

   - **Set a current:** click a pad on the board, or pick a net under *Add a
     net…*. Type the amps going *into the copper* at one pad; the last pad
     *takes the rest*. Pads on other layers show after picking the layer.
   - **Ripple:** *+ Add ripple* gives the net a second list, in amps RMS.
   - **Each net's card** shows its voltage drop and loss; untick it to leave
     that current out.
   - **Check copper** works out the drop, current density and loss of every
     net without a thermal run, with all copper at the temperature you type
     (40 seconds for the four nets here). *Current density* and *Voltage* above the board then show each
     layer.
   - **The thermal run** adds these losses as heat, at the copper's own
     temperature. It needs the SPARTA solver.

   How the losses are worked out, and what they leave out: *Current in
   copper* under [Command line](#command-line).
3. **Part models.** For the parts that matter, use the real STEP model
   instead of a box, solid by solid (see [Real 3D part models](#real-3d-part-models)).
   Pick a part on the left and choose *3D model*. Its solids are listed and
   shown on their own, each in its own colour (the table's swatches show
   the same colours) or with the model's colours. The
   explode slider lifts them apart as a stack, ordered by height (lead
   frame, attach, die, then the moulding on top), and *On the board* shows
   the part in place. For each solid, choose:
   - **Role:** *makes heat* (give it watts), *carries heat* (leads,
     terminals, core, moulding) or *left out*
   - **Material**, or type a conductivity

   ![Step 3: U1 switched to its 3D model (1), its solids listed with role and material, and the part shown on its own](../docs/images/ui/parts_model.png)

   *U1 with 3D model chosen (1): its solids on the left, with role and material; the part on its own on the right.*

   Roles and materials are suggested, with the reason shown, from:
   - **the part family**, from its footprint, model file, value and
     reference: IC package, power discrete, resistor, ceramic or
     electrolytic capacitor, inductor
   - **the solids' names**, e.g. body, frame, lead, pad, die, wire, core,
     ball, marking
   - **their colours**: black is moulding; grey, silver, copper/orange and
     gold are metal
   - **their geometry**: the largest solid is the body; small solids that
     reach the solder are leads and terminals; tiny solids on top are
     markings

   For example, an IC's body makes the heat (effective k 20) and its leads
   and lead frame are copper alloy.
   - **IC pins are not pure copper.** Pins and exposed pads are the
     package's lead frame, normally copper alloy C194 (260 W/mK). Others
     in the list are C7025 (172) and high-conductivity C151 (350).
   - **Alloy 42:** older or high-reliability SOIC / TSOP / QFP parts may
     use this iron-nickel alloy, at only 13 W/mK. Check the datasheet:
     their pins carry 20× less heat.
   - **Plating doesn't matter thermally:** tin or NiPdAu is a few µm.
   - **The material lists are grouped:** semiconductors, metals, lead
     frames & pins, solders & attach, package & passive bodies, board. A moulded inductor (IHLP) body makes
   the heat (effective k 5) with copper terminals. A resistor body is
   alumina, a ceramic capacitor body is ceramic.

   *Apply suggestions* resets the table. The part's total power is the sum
   over its heat-making solids; a solid that starts making heat gets the
   part's power, shared by volume.
   - **Several solids at once:** similar solids (same name stem, colour,
     role and material, e.g. the 21 lead-frame pieces of a QFN) show as one
     row, "FRAME ×21", that edits them all; ▸ lists them one by one.
   - **Selection:** tick rows (shift-click for a range, or the header box
     for all) to get a bulk bar for role, material, k and W (shared by
     volume). *Select similar* adds solids with the same stem or colour.
   - **Copy to same model:** copies the whole setup to the other heat
     sources that use the same 3D model (e.g. Q1 to Q2). *Split by colour* separates the
   leads of KiCad library models, which are one solid with coloured faces.
   Also set the solder thickness and conductivity, optionally the element
   size in the part, and how large a gap over a pad the solder may fill.
   Pads the solder cannot reach (typically an exposed pad under a model
   without one) are listed with their gap. Then go to the next part with *Next part ▸*.
4. **Materials and geometry.** A 3D stack-up block labels every layer with
   its thickness, material and conductivity, and updates as you edit them.

   ![The 3D stack-up block of the buck DC-DC board, each layer labelled with its thickness, material and conductivity](../docs/images/ui/materials_stack.png)

   *The stack-up block of the buck DC-DC board, with the via types listed under it.*

   - Conductivity of copper and of each dielectric layer. FR4 carries heat
     better along the board than through it (about 0.5 to 0.9 against
     0.3W/mK, from the glass weave). KiTherm uses one value for both unless
     you type the second one, *in-plane*
     (`materials.dielectric_k_inplane` in the project file). Do type it, 0.5
     to 0.7W/mK, when a lone narrow track carries a current: with 0.3 its
     rise reads up to twice too high
     ([case_studies/current_in_copper](../case_studies/current_in_copper)).
   - Which copper features to include (zones, tracks), and whether
     to read custom pad shapes.
     - **Custom pads** (common in imported footprints, e.g. an SO-8FL drain
       pad with extensions) are a tiny anchor plus drawn shapes.
     - **On (default):** their shapes are read:
       - polygons, rectangles and circles, filled
       - lines, arcs and curves, at their width
       - the outline width of closed shapes is ignored

       They count everywhere: the copper, the solder under 3D part models,
       "pads only" attach layers, the pad contact check and the board views.
     - **Off:** only the anchor counts.
     - **Mesh:** boards with custom pads re-mesh once when the option is
       on; other boards keep their meshes.
   - An optional rectangular region to crop large boards to.
     - **Heat sources wholly outside it** are left out: not meshed, and
       their heat is not in the model or the energy balance. The region box
       lists them, their cards in step 2 say "outside region", and the
       results carry a note (`left_out` in model.json and results.json).
     - **A heat source across its edge** keeps only its part inside. If that
       part is a 3D-model solid cut off from everything that leads to the
       board (an inductor whose terminals fall outside), its heat has
       nowhere to go: the mesh stops with a message saying so. Widen the
       region (*Fit around heat sources*), or move it past the part.
5. **Vias.** Every via, and every plated hole in a footprint (exposed-pad
   vias, connector pins, plated mounting holes), becomes a solid 8-sided
   prism through the layers it connects.

   ![The via model choice: Auto (recommended), Area formula or 2D cell](../docs/images/ui/vias_model.png)

   *The via model: Auto, the area formula, or a 2D cell per via type.*

   - Model vias on or off, the via plating thickness and the fill.
   - *Through-hole pad fill*: a component's plated hole is soldered round
     its lead, so it gets its own fill (SAC305, 58 W/mK, for new projects;
     0 = empty, which is what projects made before it get). Its prisms are
     the groups `via_pth_*`.
   - *How vias are modelled*: the k_eff formula with this board's numbers
     and a table of every hole the model builds, grouped by drill, span and
     what it is (board vias, vias in a footprint, plated pins, mounting
     holes). Holes left out (vias off, nets not modelled, outside the
     region) are counted, with the reason.
   - *2D via cells*: the via model (auto / area / 2d), block mode and
     per-type options (see the via model below).
   - The view on the right shows each via type cut open as built, or every
     modelled hole on the board, coloured by kind.
6. **Boundary conditions.** Every surface is insulated unless a boundary
   condition claims it. There are three types:
   - fixed temperature, optionally behind **interface layers** (see below)
   - convection to an ambient temperature, optionally with radiation
     (emissivity)
   - a heat flux into the board
   
   Each condition is applied to the surface groups you tick:

   | Surface | What it is |
   |---|---|
   | `bottom_cu` | copper faces on the bottom of the board |
   | `bottom_bare` | bottom laminate between the copper, and bottom copper walls |
   | `top_cu` | top copper (faces of copper on the top of the board) |
   | `top_bare` | top laminate between the copper, and top copper walls |
   | `edges` | board edges, cut-outs, and the cut faces of a cropped region |
   | `sources_top` / `src_<REF>_top` | the far face of the part bodies (where a heatsink sits); for a 3D part model, its flat faces at the very top |
   | `sources_sides` / `src_<REF>_sides` | the other exposed faces of the bodies (all solids of a 3D part model) and attach layers |

   Older projects had one `top` group; it is read as `top_cu` + `top_bare`.
   Split, bare copper can get its own (low) emissivity.

   Presets: cold plate under the board, still air (natural convection plus
   radiation), and heatsink on the components.

   ![Step 6: the presets (1), the natural convection condition with its ticked surfaces, Add boundary condition (2), and the surface diagram](../docs/images/ui/bc_presets.png)

   *A preset (1) fills in the conditions; Add boundary condition (2) adds your own. The diagram on the right shows which surfaces each group covers.*

   **One ambient temperature.** *Ambient air* (`ambient_C`) is the only
   air temperature: every convection boundary uses it, for convection and
   radiation, and its card shows the value (no separate entry). Rises are
   reported above the coolest fixed temperature, else above the ambient.
   Fixed-temperature boundaries (cold plate, heatsink) keep their own
   temperature. Older projects' per-boundary convection temperatures are
   dropped on load, so the ambient applies. A sweep can vary *Ambient (air)
   temperature*.

   **Natural convection** (`h_mode: "natural"` on a convection boundary;
   `geometry.orientation`: `"horizontal"` or `"vertical"`). Instead of a
   fixed h, every surface group gets h from a textbook correlation at its
   own solved mean temperature rise, air properties at the film
   temperature:

   | Surface | Horizontal board | Vertical board |
   |---|---|---|
   | `top_*` | up-facing plate, Nu = 0.54 Ra^¼ (0.15 Ra^⅓ above 10⁷), L = A/P | vertical, L = board height |
   | `bottom_*` | down-facing plate, Nu = 0.27 Ra^¼, L = A/P | vertical, L = board height |
   | `edges` | vertical, L = board thickness | vertical, L = board thickness |
   | `src_<REF>_top` | up-facing, L = body A/P | vertical, L = body length |
   | `src_<REF>_sides` | vertical, L = body height | vertical, L = body length |

   Vertical surfaces use Churchill–Chu. The solve starts from h at 20 K,
   then updates each h from the solved temperatures and solves again until
   every h moves by under 1 % (at most 6 solves; usually 2–3). The log lists
   each surface's rise and h; `case.json` keeps the final values.
   Superposition studies (coupling matrix, thermal network) keep each
   surface's h at the case's values, so they are linearised at its
   temperatures, as with radiation. A parameter sweep updates h for every
   value.

   Checks against the LM1117 study (box part, ε 0.9, its h set by hand from
   the measured junction rise):

   | Layout | θJA, study's fixed h | θJA, natural h | measured |
   |---|---|---|---|
   | 1 (pads only) | 110.2 K/W | 99.0 K/W | 103 |
   | 6 (1 in²) | 39.83 K/W | 38.86 K/W | 47 |

   The hand values took h at the junction rise; per surface, the board
   faces sit 16–35 K above the air and small vertical faces (edges, part
   sides) get 23–27 W/m²K.

   **Against 22 measured still-air boards** (`case_studies/natural_check`;
   AN-1520, LM1117, Nexperia AN50019):
   - **The numbers:** natural is within +3.1 % on average, mean |error|
     11.4 %. The studies' hand-set h gets 11.1 %.
     - By set: AN-1520 −10.6 %, LM1117 +1.0 %, Nexperia +10.6 %.
     - The spread from board to board (−21 to +17 %) comes mostly from the
       board model, not the air.
   - **Giving the board's edges and the parts' faces the board's h**
     (`"natural": {"small_faces": "board"}`) is worse: +9.0 % / 14.9 %. The
     small faces' own high h is what matches the small boards (LM1117 L1
     +0.7 %).
   - **The airflow simulation with buoyancy** (Boundary conditions › Forced
     air at 0 m/s, hours a run) read +7.0 / −0.5 % on AN-1520's Ideal and
     modified JEDEC, where natural read −11.4 / −9.1 %. The other boards
     haven't been run.
   - `case_studies/airflow_verification/README.md`, "Still air: every method
     side by side", has all of the still-air methods.

   The 4-layer buck DC-DC board in still air (3.5 W, horizontal, ε 0.9), rise of each part:

   | h | U1 | L4 | Q1 | Q2 | radiation |
   |---|---|---|---|---|---|
   | fixed 10 W/m²K | 48.5 K | 54.4 K | 53.3 K | 61.3 K | 40 % |
   | natural | 45.7 K | 50.6 K | 49.9 K | 57.5 K | 38 % |
   | natural, board's solder mask (HASL ε 0.1 on exposed copper) | 46.4 K | 51.2 K | 50.5 K | 58.2 K | 36 % |

   It took 3 solves (about 2.3 min each on this 772 k-tet board, with
   radiation). The board faces get 10 / 5 W/m²K up / down at about 35 K;
   the sides of the small parts (about 1 mm tall) get 40–44 W/m²K, where
   the vertical-plate correlation is at the edge of its range.

   **A part's top** (`src_<REF>_top`, up-facing, L = body A/P) is every flat
   face of it that looks away from the board (`model._faces_away`: the
   face's normal and an inside / outside test on the part). It used to be
   only the face whose bounding box sat exactly at the part's far end;
   STEP models pad bounding boxes by their tolerance, so the TDSON-8 parts
   of the 4-layer buck DC-DC board had no top and their tops took the sides' vertical h (40
   W/m²K instead of 18–19). With the fix their rises go up 1.5–1.9 % (Q2
   82.8 → 83.9 °C in still air).

   **h map** (Results, next to 3D): every surface coloured by the h it got,
   grey where no convection boundary acts; hover for the value. The
   natural-convection deck has the same map for the 4-layer buck DC-DC board (5 W/m²K under the
   board to 44 on the 1 mm sides of U1), and the boundary card links to it.

   ![The h map of the buck DC-DC board in still air, seen from above: about 5–10 W/m²K on the board faces, up to 44 on the small parts' sides](../docs/natural_convection/hmap_top.png)

   **Where the heat leaves** (Results, and the PDF report): every
   convection boundary is split into convection and radiation, in total and
   per surface group (area, mean temperature, h, ε). On LM1117 layout 6,
   radiation carries about 40 % of the heat.

   ![Where the heat leaves: each boundary split into convection and radiation, and per surface group its area, temperature, h and ε](../docs/natural_convection/results_table.png)

   **Airflow around the board** (Boundary conditions › *Airflow around the
   board*: *Off · Still air · Fan*). The quick method is always there. The
   airflow simulation, saved h and buoyancy are experimental: turn them on
   in *Settings › Experimental features*. With the voxel method (*Board ›
   Method*) there is nothing to turn on: Still air and Fan always simulate
   the air, on the GPU and on the same grid as the board, in about a
   minute (see [Voxel method](#voxel-method)); the quick and saved-h
   methods belong to the mesh method.

   ![Airflow around the board in a voxel project: Fan (1), with the inlet side, the speed, the walls, buoyancy and the turbulence model, and no method to pick](../docs/images/ui/bc_fan_voxel.png)

   *A fan in a voxel project (1): the same settings as the mesh method's airflow simulation, with no method to pick. The air cells are under Advanced, and on the Voxel grid step.*
   - **Off:** the convection boundaries use their own h (fixed, or the
     natural-convection correlations).
   - **Still air:** the still air around the board is simulated, rising as
     it warms. This is the airflow simulation with buoyancy at 0 m/s, with no
     inlet or speed to set. It needs the airflow simulation and buoyancy, and
     a run takes hours. The project file stores it as before (`airflow`:
     enabled, `method: simulation`, `buoyancy: true`, `speed_m_s: 0`).
   - **Fan:** air blown across the board. Set:
     - the side the air comes in from (as seen in the board view);
     - the air speed in m/s, or a fan's flow rate in CFM over the box's
       inlet face;
     - open air or a duct;
     - under *Advanced*, the box margins, the air mesh sizes and the tile
       size (Still air has the same *Advanced*).

   ![Airflow around the board: Fan (1), the method (2) and the air speed (3)](../docs/images/ui/bc_fan.png)

   *A fan: pick Fan (1), the method (2; the quick one is always there) and the speed (3). The line below gives the h the fan adds.*

   ![Settings › Experimental features: Airflow simulation and saved h, Buoyancy, Adaptive mesh, Gmsh nightly, Dense via arrays](../docs/images/ui/settings_experimental.png)

   *The airflow simulation, saved h and buoyancy are switched on here, in Settings.*

   ![A fan at 2 m/s on the MHz inverter example with the airflow simulation: the air comes in from the left and slows in the wake of the tall parts](../docs/images/mhz_inverter_fan_air_speed.png)

   **Three methods** (`airflow.method`):
   - **Quick: forced + natural** (`quick`): every convection face gets the
     laminar flat plate's h over the board's length along the flow,
     h_F = 0.664 Re^½ Pr^⅓ k / L, blended with that face's natural convection
     at its own temperature: h = (h_N³ + h_F³)^(1/3) (Churchill–Usagi;
     `natural.mixed`).
     - It is the fan's h at a fast fan, and natural convection as the fan
       stops (equal at 0 m/s).
     - It is a normal solve with the natural-h iteration, so every study and
       the adaptive mesh work.
     - **On TI AN-1520:** −0.4 to −3.3 % against the measured θJA along the
       long side. The forced-only h was −0.7 to +1.4 %; the added natural part
       costs up to 2 points at 200 LFPM.
     - **Behind tall parts it reads cool:** the 4-layer buck DC-DC board's parts came out 4–6 K
       cooler than with the simulation at 2 m/s.
   - **Airflow simulation** (`simulation`, the default): the board ↔ air loop
     below. Use it for boards with tall parts.
   - **Saved h** (`frozen`, `frozen_case`): each tile keeps the h a finished
     simulation case found (saved as `air/<key>/frozen_<case>.json`), with the
     air at the inlet temperature. It is one board solve, for re-solves while
     powers or materials change. On the 4-layer buck DC-DC board it stays within 0.2 K of a full
     loop when all powers go to 0.5× or 2×, when Q2's power doubles, and when
     L4 is switched off. It is refused once the box or speed changes.

   **Slow fans** (study: `case_studies/airflow_verification`, *Slowing the fan*).
   The airflow simulation and the quick h are forced convection only.
   - **Buoyancy takes over:** below about 0.5 m/s on the 4-layer buck DC-DC board (Richardson
     number Gr/Re² above about 0.2), buoyancy carries the heat, and both read
     hotter than natural convection with no fan. At 0 m/s they read 114–129 °C
     against 72–84 °C.
   - **The mixed blend** per surface, h = (h_N³ + h_F³)^(1/3) (`natural.mixed`,
     `h_forced` on a natural-convection boundary), tends to natural convection
     and equals it at 0 m/s.
   - **What the tool does:**
     - the quick method is this blend;
     - the airflow simulation and saved h warn when Ri, at a 30 K rise, is
       above 0.2 (on the card), or at the case's own rise (on the results).
       The warning offers *Include buoyancy*;
     - without buoyancy, both are refused at 0 m/s.

   **Buoyancy** (`airflow.buoyancy`, the card's *include buoyancy*; phase 6).
   The airflow simulation with the warm air rising.
   - **Each round:** Elmer solves the air's flow and temperature together
     (Boussinesq), with the tiles held at the board's temperatures and a
     restart from the last round. The tile heats come from the
     energy-conserving air solve on that flow, as without buoyancy.
   - **Gravity** comes from the board's orientation (Board step): down
     through a flat board, along the height of a standing one.
   - **The box** gets more room above for the plume (0.8 × the board, 0.4 ×
     below; both sides 0.5 × for a vertical board).
   - **Still air (0 m/s):** every far face is open, held at the ambient
     temperature except the top, where the warm air leaves.
   - **Below 0.3 m/s,** still air included, the air is solved in pseudo-time
     steps (24, then 8 per round). The steady iterations diverged or stalled
     from rest, and at 0.1 m/s on the 4-layer buck DC-DC board.
   - **With a fan:** the inlet, outlet and walls are as without buoyancy.
   - **The flow is the case's own** (`<case>/flow/`). The air sections use
     it.
   - **Saved h from a buoyant case** is allowed, with a note: its flow
     belonged to those powers.
   - **Checked on the study's block** (check L): within about 1 % of the rise
     of one coupled buoyant run at 0.5 and 0.1 m/s and in still air.
   - **Cost:** several times longer than without buoyancy (the 4-layer buck DC-DC board at 2 m/s:
     33 min against 10). A round takes 4–5 min on the block's 0.3 M air tets
     after the first; on the 4-layer buck DC-DC board's 0.9 M, about 2 min per pseudo-time step.
     - **With our flow solver (SPARTA):** about 27 s per pseudo-time step
       on the 4-layer buck DC-DC board's 1.13 M air tets (two runs sharing 4 cores). Round 1 in
       still air takes 45–52 steps (22–25 min); the later rounds take 1–3.
     - **The air's temperature** (the buoyancy, solved every step) keeps its
       geometry and sparse pattern for the round (`fem.AdvectionStepper`):
       round 1 is 12–14 % faster than before, with the same temperatures
       (laminar and LVEL, still air).
   - **The 4-layer buck DC-DC board (Q2 °C):**

     | | 2 m/s | 0.5 | 0.25 | 0.1 | 0 m/s |
     |---|---|---|---|---|---|
     | with buoyancy | 72.1 | 85.1 | 91.2 | 96.4 | 99.7 |
     | without | 71.1 | 84.6 | 91.1 | 99.2 | 126.9 |

     - Down to 0.25 m/s buoyancy changes almost nothing on a flat board
       (+0.3 K at 2 m/s on the same box).
     - In still air it takes 27 K off.
     - A round takes 3–12 min after the first (25–45 min); 30–70 min a case.
   - **The 4-layer buck DC-DC board standing (Q2 °C):**

     | | 0.25 m/s up | 0.25 m/s down | 0 m/s |
     |---|---|---|---|
     | with buoyancy | 86.9 | 96.4 | 94.7 |
     | without (same box) | 89.2 | 90.9 | – |
     | natural convection (vertical) | | | 89.2 |

     - Blowing up, buoyancy helps the fan: 2.4 K off at 0.25 m/s, where a
       flat board changed 0.1 K.
     - Blowing down, it fights the fan: 5.6 K on, hotter than still air.
       On a standing board, a slow fan should blow up.
     - Still air reads 5.5 K above the vertical correlations (15.8 K on a
       flat board). The simulation puts the standing board 5 K cooler than
       the flat one; the correlations put it 5 K hotter.
     - 4–6 rounds instead of 3, 80–110 min a case.
   - **Still air against natural convection:**
     - The 4-layer buck DC-DC board reads about 15 K above the tool's natural-convection model
       (Q2 99.7 against 83.9 °C).
     - On the block, the simulated h came out 0.24–0.59× the correlations
       on the top, block and edges (1.18× on the bottom), the same in a 2.5×
       larger box.
     - So the correlations read cool on small boards. The slow-fan gap of
       the airflow simulation without buoyancy was mostly that.
     - **Against measurement (TI AN-1520, 67 × 86 mm):** still air with
       buoyancy reads θJA +7.0 % (Ideal) and −0.5 % (modified JEDEC); the
       natural convection −11.4 / −9.1 % there (+3 % on average over 22
       measured boards, `case_studies/natural_check`; a fixed h worked out at the right
       rise −6 %). The measurement sides with the simulation, the
       correlations on the cool side as on the 4-layer buck DC-DC board. 3.3 h a board (1.5 M
       air tets); saved h from it then reproduces it in one solve.
     - **All the still-air methods side by side:**
       `case_studies/airflow_verification/README.md`, "Still air: every method
       side by side".

   **Parts in the air's way (obstacles):** with the airflow simulation, parts
   that make no heat but stand taller than 2 mm block the air.
   - **Which parts:** footprints with a 3D model, not heat sources (tall
     capacitors, connectors). They become solid, no-slip boxes in the air,
     with no heat. The board under them gets no air, which errs pessimistic.
   - **Heights:** the Board step's, in the same order: a height typed in
     the parts table, else the 3D model (Board step › *Read sizes from 3D
     models*, with its footprint box), else the model's name
     (`CP_Elec_10x10.5`), else an estimate. So the air box and the Board
     view always show the same height. A changed height changes the air
     mesh's key, and the Mesh step asks for a rebuild. Hover an obstacle in
     the Mesh step's 3D view to see its height and where it came from. The
     Results air sections draw the obstacles the air was solved with.
   - **The card** lists them (height, where it came from) with a checkbox
     each and the minimum height. The Mesh step's 3D view and the Results
     air sections draw them in grey.
   - **On the 4-layer buck DC-DC board at 2 m/s:** J1/J2 (9 mm), C1 (10.5 mm), L2, and L1/L3
     underneath. U1's h doubles and Q2's rises by half as the connectors
     steer the air, but the parts' Tmax moves ≤ 0.22 K (they cool mostly
     through the board).
   - **Cost:** the air mesh 1.10 M tets against 0.86 M.

   **The tall-part check** (`airbox.tall_parts`) tells which method suits a
   board. A heat source is tall when it rises above the board's slow
   near-wall air, δ = 5 x / √Re_x at its upstream face. The parts behind it,
   in its wake, then get far less cooling than one h assumes. The card warns
   in the quick method and lists the parts in the wake: the 4-layer buck DC-DC board flags L4
   (4.05 mm against δ 1.56 mm), with U1, Q1 and Q2 behind it; AN-1520 flags
   nothing. Heat sources and the parts in the air's way (obstacles) are
   checked.

   The air enters at the Ambient temperature. It replaces the convection on
   every face the air reaches; radiation stays, to the ambient. The card
   shows the box size and flow.

   The card lists the parts in the air's way, with their heights, as soon as
   the airflow simulation is chosen, before the board has a mesh.

   **Mesh step:** with the airflow simulation on, *Build mesh (board + air
   box)* builds the board's mesh and then the air's in one job, the first
   build included (the `airflow-mesh` stage; it is cached by the board's
   outline, the parts' boxes and the airflow settings). The pill
   says when the air box still needs its mesh. The 3D view draws the box,
   the inlet face and the flow direction (*air box* checkbox). The *air mesh*
   checkbox shows the air's own mesh:
   - the box walls (grey);
   - the faces the air shares with the board (teal) and the parts (orange);
   - a cut through the volume, which follows the section control.

   ![The air mesh of the MHz inverter example: the box walls, the inlet arrows, and the faces shared with the board (teal) and the parts (orange)](../docs/images/mhz_inverter_mesh_air.png)

   Run then only solves: the flow (once per box and speed, cached) and the
   loop. *Run with airflow
   simulation* runs the loop (the `airflow-loop` job stage, then the report),
   with Stop and the memory guard. *Run with saved h* uses the
   `airflow-frozen` stage. Both work with the general study only, not with
   the adaptive mesh or the other studies; `validate` says so. The quick
   method has no such limit. A cold plate
   on another face keeps its fixed temperature.

   Results show a *Forced air* card:
   - rounds, and whether it converged;
   - the heat into the air and by radiation;
   - the outlet air's mean rise;
   - a table per round (Tmax, heat mismatch);
   - a table per face (board top / bottom / edges, each part), with its
     heat, h and mean temperature.

   *Where the heat leaves* sums the tiles per face too. The h map shows each
   tile's h (its heat into the air over its area and its temperature above
   the inlet air).

   **The air in Results › 3D** (airflow simulation and saved h; the case
   keeps the air's temperature, `air_field.npz`):
   - **On by default:** a result with the air opens Results in 3D with the
     section along the flow showing. Likewise, after meshing with an air box,
     the Mesh preview opens in 3D with the air mesh ticked. Once you pick
     another view, it stays for the session.
   - **Air** shows a section of the air with the board: along the flow
     through a part (the hottest by default), across the flow, or a level
     some mm above the board;
   - **colour:** the air's temperature, on the board's scale or its own, or
     the air's speed; the air at the inlet temperature is nearly
     see-through, so the warm plume behind each part stands out;
   - **arrows:** the air's direction in the section; hover for values.
   - **Limit:** the stabilised linear air solve dips below the inlet
     temperature in thin layers (on the 4-layer buck DC-DC board, 0.6 % of the air by more than
     0.5 K, 2.5 K at worst). The heat balance is exact. The colours start at
     the inlet and the note says so. `kitherm/airview.py` makes the
     sections (`/api/air3d`).

   ![Results › 3D with the air: a section of the still air above the MHz inverter example, coloured by its temperature, with the board on its own scale](../docs/images/mhz_inverter_still_air_temperature.png)

   **Particle animations** (phases 5 and 5b) were removed on 2026-11-23:
   they were confusing in use. The sections above and the h map show the
   same air and heat. `case_studies/airflow_verification/README.md` says how to
   bring them back.

   The method (`kitherm/airflow.py`, `airbox/`; plan in
   `kitherm/docs/AIRFLOW_PLAN.md`, study in
   `case_studies/airflow_verification`, deck *Cooling a board with a fan*):
   - **Coupling:** the detailed board and a simple air model (a box minus the
     board slab and the part boxes) meet through 3 mm tiles.
   - **The airflow:** laminar, solved once and cached in `thermal_sim/air/`;
     with buoyancy, solved every round with the air's temperature (above).
     Two solvers (Settings › Experimental › *Airflow solver*; settings.json
     `flow_engine`, a project's `airflow.flow_engine` wins), each with its
     own cache:
     - **Elmer FlowSolve:** the reference.
     - **SPARTA:** `flow.py`, Elmer's equations with our own assembly and an
       iterative solver preconditioned by SPARTA; no Elmer needed for the
       air.
       - The 4-layer buck DC-DC board at 2 m/s: 327–392 s against Elmer's 504 s; the parts within
         0.16 K of the loop on Elmer's flow; 3.3 GB.
       - It uses Apple's GPU when SPARTA has one.
       - With buoyancy (still air, slow fans): the 4-layer buck DC-DC board in still air within
         0.12 K of Elmer's buoyant loop, the flow 27 min against 66.
   - **A flow that does not settle stops the run** with no results (the
     Run step shows the message), for both solvers and buoyant rounds. An
     unsettled flow put the 4-layer buck DC-DC board's parts 2–3 K cool.
   - **Tall parts that shed eddies** (the 4-layer buck DC-DC board with its obstacles) have no
     laminar steady flow, so such a run stops with the message (after about
     12 steps).
     - With the SPARTA solver, Forced air › *Turbulence: LVEL*
       settles such flows: an eddy viscosity from the wall distance and speed,
       as electronics-cooling codes use; the air's conductivity rises with it.
     - It reads cool: TI AN-1520's measured θJA with a fan −5 %, the 4-layer buck DC-DC board
       without obstacles 4 K below laminar.
     - Forced LVEL takes local pseudo-time steps (dt per node = CFL·h/|u|,
       CFL 5; `KT_FLOW_CFL_LVEL=0` turns them off). Without them the MHz
       inverter at 2 m/s (L5 13.5 mm tall) stalled at a 3.3 % change and
       stopped; with them it settled in 30 steps
       (`examples/mhz_inverter/README.md`).
     - Laminar in weak forced air past a tall part may have no steady flow
       either (the MHz inverter at 0.1 m/s with buoyancy): use LVEL there.
     - Results › Forced air says which model ran.
     - `airflow.turbulence`: `auto` (laminar, the default), `lvel`,
       `lvel-wake` (experimental).
     - `case_studies/airflow_verification/README.md` › *The flow without Elmer*
       has the checks.
   - **Each round** solves the air temperature (our own finite-element
     code, energy-conserving, with SPARTA's unsymmetric LU or SciPy) and the
     board (Elmer or SPARTA). They exchange one temperature and one heat per tile
     until they agree (heat mismatch < 0.5 %, Tmax steady to 0.5 % of the
     rise; 3–7 rounds).
   - **Tile areas:** the board's faces under a tile are larger than the
     air's tile (real part shapes against boxes), so each board tile's h is
     scaled by A_air / A_board. The board then gives the air exactly the heat
     the air carries.
   - **Checks:** on the study's block it matches one coupled air + board run
     within about 1 % of the rise, whatever h it starts from. The air mesh at
     the surfaces limits the accuracy more (about 3–7 % of the rise).
     Leaving out buoyancy costs nothing above 0.5 m/s and 4 % at 0.1 m/s
     (horizontal board).
   - **Results:** the 4-layer buck DC-DC board at 2 m/s: 4 rounds of about 21 s (SPARTA), part rises 22–27 % below still air. Against TI AN-1520's measured θJA
     at 200 / 400 LFPM: within 1.1 % on both of TI's boards (air along the board's long side). One
     textbook flat-plate h on every face does as well there (within 1.4 %);
     giving the package its own h reads 2–8 % low. AN-1520 is the
     correlation's own case (a flat board, one low package). On the 4-layer buck DC-DC board, with
     a tall inductor upstream, one textbook h makes the parts 3–4 K cooler
     than the loop (8–13 % of the rise), and the parts' own h 9–15 K.

   Testing it on your own machine: `docs/airflow/TESTING.md`
   (`case_studies/airflow_verification/local_check.py` runs every method on a
   project and prints PASS / FAIL).

   Command line: `python -m kitherm airflow <project> --loop [--case
   NAME]` runs the same loop, and `--frozen --case NAME` the saved h. The quick
   method runs with `run` / `solve` like any case. `--mesh-only` builds the air mesh, and `--case`
   alone runs the one-way air check on a solved case. The settings are
   `project["airflow"]` (`enabled`, `inlet`, `speed_m_s` or `cfm`, `walls`,
   `margins`, `mesh`, `tile_mm`). The case also gets `airflow.json` (the loop
   summary) and `air/<key>/loop_<case>.json` (per tile).

   **Case studies.** The slide decks (PDF) that explain the
   physics and check the tool against published data are listed in
   `docs/decks.json` and open from the left column (*Case studies*,
   `decks.html`): a card per deck with a preview picture, one line, and
   links to its page in the documentation (when it has one) and to the
   slides, grouped by topic (Overview, Vias, Packages, Cooling, Solver and
   mesh). The server serves only the PDFs and previews listed there
   (`/decks/<id>.pdf`, `/decks/<id>.jpg`). A new deck needs an entry with
   its kind, group, blurb, summary, source and steps, and a preview
   (`python manual/tools/deck_thumbs.py`).

   **Interface layers** (fixed temperature only; `interface`: a list of
   `{name, t (mm), k (W/mK)}`, plus an optional contact conductance
   `contact_h` in W/m²K). These are the layers between the board and the
   plate or heatsink: solder mask, thermal grease, a gap pad, Kapton... A
   thin layer that stores and spreads no heat is exactly a heat-transfer
   coefficient, so the condition is solved as h = 1 / R″ to that temperature,
   R″ = Σ t/k (+ 1/contact_h). No layer is meshed and the mesh doesn't change.
   Presets: solder mask 20 µm, k 0.25 (R″ 80 mm²K/W); grease 50 µm, k 3;
   gap pad 0.5 mm, k 3; phase-change pad; graphite sheet; Kapton; an air gap.
   Without layers the board is clamped at the temperature, an ideal contact
   that reads cool: real boards have solder mask, and usually a TIM, in
   between. Rises are still reported above that temperature.
   The heatsink preset puts thermal grease under the heatsink. The
   cold-plate preset clamps the board directly: in a real design the copper
   under a plate is usually exposed (no mask), with mask elsewhere.

   A uniform layer here covers the whole surface. That is right for a TIM,
   but for solder mask it is the worst case, a board pressed mask-down on
   the plate. On the 4-layer buck DC-DC board (cold plate under the whole bottom, 3.5 W), the
   rise of each part above the plate:

   | Between board and plate | R″ mm²K/W | U1 | L4 | Q1 | Q2 |
   |---|---|---|---|---|---|
   | nothing (ideal clamp) | 0 | 6.57 K | 11.53 K | 8.12 K | 14.21 K |
   | solder mask 20 µm, k 0.25 | 80 | +13 % | +26 % | +37 % | +30 % |
   | mask + grease 50 µm, k 3 | 97 | +15 % | +28 % | +39 % | +32 % |
   | mask + gap pad 0.5 mm, k 3 | 247 | +23 % | +37 % | +54 % | +41 % |

   The mask matters far more than its thickness suggests: the heat comes
   down the vias and leaves right under each part, where the flux into the
   plate is about 40 kW/m², so 80 mm²K/W costs about 3 K there. That is
   why exposing the copper under a plate pays.

   **Solder mask and finish** (`geometry.solder_mask`: `"board"` or
   `"none"`; `materials.finish`, `finish_emissivity`, `mask_k`). With
   `"board"` (the default for new projects; older projects read `"none"`),
   the mask is read from the board file:
   - **Openings:** every pad on F.Mask / B.Mask, grown by its solder-mask
     margin, and every filled shape or zone drawn on a mask layer (how
     exposed copper for a heatsink is made), and every via that is not
     tented: its land, grown by the pad-to-mask clearance, on each outer
     side it reaches. A via's own `(tenting (front ..) (back ..))` wins,
     then the board's (Board Setup), then KiCad 8's *vias on mask* plot
     setting; with none, vias are tented. Under a cold plate an untented
     via's land touches the plate directly (through the interface layers
     only, if any); a tented one also through the mask.
   - **The split:** at solve time, each board-face triangle of `top_cu`,
     `top_bare`, `bottom_cu` and `bottom_bare` whose centre lies in an
     opening moves to `<group>_open`. The mesh is not rebuilt; opening edges
     are as sharp as the elements there.
   - **Convection and radiation:** masked faces keep the boundary's
     emissivity (mask ≈ 0.9) and add the mask's t/k in series with 1/h
     (negligible at h ≈ 10). Exposed copper radiates with the finish's ε:
     bare copper / OSP and HASL 0.10, immersion tin 0.07, ENIG and immersion
     silver 0.05, or a custom value.
   - **Cold plate / heatsink:** exposed faces touch it as set (directly or
     through the interface layers). Masked faces touch it through the mask
     as well, or not at all (`masked: "none"` on the boundary, insulated).
   - **Heat flux:** unchanged.
   - **Forced air:** every method takes the mask too.
     - **Quick:** as convection above.
     - **Airflow simulation** (with or without buoyancy): each board tile
       under the mask gets its t/k in series with the air's h, and the air
       is handed the mask's outer-face temperature, so the heat balance
       stays exact.
     - **Saved h:** keeps the air's own h (the mask taken out) and puts
       the mask of the case it solves back in series.
     - On the 4-layer buck DC-DC board at 2 m/s the mask adds 0.2–0.3 K to each part (quick
       and simulation alike; `case_studies/airflow_verification/mask_check.py`).
   - The mask thickness comes from the stack-up (20 µm if it has none), and
     the boundary's results list the heat through its masked and exposed
     parts.

   Checks:
   - **The 4-layer buck DC-DC board, cold plate under the bottom** (bottom openings: its pads,
     9 % of the bottom copper faces): rises above the plate, against the
     ideal clamp (6.57 / 11.53 / 8.12 / 14.21 K for U1 / L4 / Q1 / Q2):

     | Board mask | U1 | L4 | Q1 | Q2 |
     |---|---|---|---|---|
     | masked areas touch the plate through the mask | +8 % | +19 % | +26 % | +22 % |
     | masked areas don't touch the plate | +48 % | +51 % | +67 % | +57 % |
     | (uniform mask everywhere, for comparison) | +13 % | +26 % | +37 % | +30 % |

   - **LM1117 L6, still air** (1 in² device-side copper, masked; only the
     pads are open, under the part): θJA 39.83 → 39.84 K/W with the board's
     mask, against 42.69 K/W if all copper were bare (ε 0.1). Radiation
     only changes where copper is exposed.
7. **Mesh or voxel grid.** With the mesh method this step is *Build the
   mesh*; with the voxel method (*Board › Method*) it is *Voxel grid*,
   which comes first below.

   **Voxel grid.** There is nothing to build: the grid is made with every
   solve, in about a second. The step holds the cell sizes and shows the
   grid as the solver will see it.

   ![The Voxel grid step: the automatic cell size (1) and why, How it is chosen (2), the grid's size and the GPU, and Check this cell size (3)](../docs/images/ui/voxel_sizes.png)

   *The cell size is automatic (1): here 0.2 mm, from U1, the smallest heat source. How it is chosen (2) lists what each part asks for; the right-hand box gives the cell count against the GPU's budget, the memory and the GPU. Check this cell size (3) solves the case on coarser and finer cells and tells how far the answer still moves.*

   - **The automatic cell size** comes from the board: the narrowest copper
     the heat must pass through next to each heat source (a track, thermal
     relief spokes, a neck) over 2.5 cells, and each source's smaller side
     over 16 cells, rounded to a common size within 0.05–0.5 mm, then grown
     if the grid would not fit the GPU. Untick *auto* to type a size.
   - **The other sizes:** the largest dielectric cell (0.2 mm), the cell
     height in the parts (0.1 mm), and two that refine the grid locally,
     off by default (cells under the parts, tallest part cells).
   - **Check this cell size** solves the case on cells × 1.5, × 1 and
     × 0.75; within about 1 % of the rise is fine.

   ![The grid on the F.Cu copper layer round Q2 and U1, seen from above, beside the board in 3D with the three planes](../docs/images/ui/voxel_planes.png)

   *One plane of the grid at a time (1): a z plane from above, or a section at y or x. The slider (2) moves it, go to (3) jumps to a copper layer or a part. Each cell is painted with what fills it; the 3D view shows where the planes are.*

   ![A section at y through Q2: the part, its solder, the copper layers and the vias down to the bottom, one row of cells per copper layer](../docs/images/ui/voxel_section.png)

   *A section at y through Q2, stretched in height: one row of cells per copper layer, the dielectric split into rows of at most 0.2 mm, the vias as columns.*

   With the air simulated (*Boundary conditions › Airflow*: Still air or
   Fan), the grid is the air run's: the box of air round the board (light
   blue), the parts in the air's way (grey), and the air cells' own sizes
   in place of the ones above.

   ![The Voxel grid step with a fan: a section at y through Q2 in the air run's grid, and the air box round the board in 3D](../docs/images/ui/voxel_air.png)

   *With a fan on: the air cells (light blue) round the board and its parts, 0.8 mm near the board and growing away from it. In 3D, the box of air and the tall parts in the air's way (grey).*

   The [Voxel method](#voxel-method) reference has every setting.

   **Mesh.** Set the element sizes, then build the mesh. The log streams
   into the page.

   ![Step 7: the element sizes, Auto all sizes (1) and Build mesh (2)](../docs/images/ui/mesh_sizes.png)

   *Auto all sizes (1) fills in every size, Build mesh (2) builds the mesh.*

   | Size | Where it applies | Auto value |
   |---|---|---|
   | Heat-source sizes | *auto, per part* (what *Auto all sizes* picks) or *one size for all parts* | per part |
   | In heat sources | inside the box heat-source bodies and their attach / solder layers (3D part models have their own size, set in Part models) | a quarter of the thinnest body's thickness, or its width / 8 |
   | Near heat sources | on the board next to the heat sources, growing to max further away | the smallest source's width / 10, at most the copper size |
   | In copper | copper layers and vias, near the heat sources | board (or region) diagonal / 100, 0.08–0.5 mm |
   | Copper far from sources | copper beyond the grading distance | 2 × the copper size, at most 15 × the thinnest copper layer and max |
   | Copper grading | copper keeps its size within the first distance from the heat sources and reaches the far size at the second | diagonal / 15 and diagonal / 3, at most 3 and 15 mm |
   | Elsewhere (max) | everything else | diagonal / 30, 0.3–3 mm |

   - **New projects** start with what *Auto all sizes* picks, per part
     (`project.default_project` uses `project.auto_mesh`). Before, a new
     project had one size for all parts, with *near heat sources* at
     diagonal / 300 (at most 0.1 mm) around every part. That was much finer
     than a 5–10 mm part needs.
   - **Auto:** each size has an *auto* button, plus *Auto all sizes*; the
     reason for each value is shown under the table.
   - **Pad edges** (`model._pad_edge_fields`): along the edges of the outer
     copper under and next to each heat source, a quarter of that part's near
     size, growing back over a few near sizes. The copper under a part is
     nearly isothermal, and the laminate elements sharing nodes with its edge
     carried that temperature one element past the pad, so the board under a
     small part on its own copper read cool. Analytic verification study
     (`case_studies/analytic_verification`: 50 × 50 mm FR-4, bottom at 25 °C),
     laminate top face under the source:

     | Case | Before | Pad edges | Elements |
     |---|---|---|---|
     | 2 / 5 / 10 mm strip on a 35 µm copper pad (vs 2D finite volume) | −6.4 / −6.4 / −3.8 % | −4.6 / −3.2 / −1.8 % | ≈ 1.4–1.9 × |
     | 2 / 5 / 10 mm square on a copper pad (vs ≈ the perfect-pad bound − 1.5 %) | −10.7 / −12.0 / −7.2 % | −5.0 / −5.1 / −3.0 % | ≈ 2 × |
     | 2 / 5 / 10 mm square, uniform flux (vs the exact series) | −3.9 / −4.4 / −1.9 % | −2.5 / −1.8 / −0.8 % | ≈ 2 × |

     On the 4-layer buck DC-DC board (whole board, per-part sizes) it adds 27 % elements (567 k →
     720 k) at the same run time and raises the rises by 0.6–2.7 %. A tenth
     of the near size (`mesh.pad_edge_frac` 0.1) gained another 0.4–1 % for
     30–70 % more elements; `mesh.pad_edges: false` turns it off. What is
     left is the usual first-order error of linear elements near the heat
     source's edge: halving every size takes it down further.
   - **Per part** (`mesh.per_part`, `project.part_sizes`): every heat source
     gets its own sizes, listed in a table under the sizes:
     - **near** (on the board next to it): its smaller side / 10, within
       0.02 mm and max; its solder / attach layer takes it too, no coarser
       than the copper (the copper keeps its own size anyway);
     - **inside a box body:** a quarter of its thickness or its smaller side
       / 8, or its own *Element size* (step 2 card, `source.mesh_size`);
     - **inside a 3D model:** each solid's own size (its part's size / 40 or
       its thickness), no finer than half the part's near size, or the Part
       models element size.

     With one size for all, the thinnest box part set *in heat sources* and
     the smallest part set *near heat sources* for every part, and *in heat
     sources* was also the minimum inside the 3D models: on the 4-layer buck DC-DC board, *Auto
     all sizes* gave 1 mm (from the 4 mm tall L4 box) inside U1, a 0.9 mm
     tall QFN. The 4-layer buck DC-DC board, whole board, rises above 25 °C against a mesh with
     every part's inside size halved (799 k elements):

     | Sizes | Elements | U1 | L4 | Q1 | Q2 |
     |---|---|---|---|---|---|
     | one size (Auto all before) | 561 k | −2.7 % | −1.6 % | −2.5 % | −3.4 % |
     | per part | 567 k | −0.5 % | −1.5 % | −1.1 % | −1.4 % |

     About the same number of elements (meshing 9 % slower: 911 against
     832 s for mesh and solve), with the error inside the parts halved or
     better.
   - **Copper grading:** copper far from the heat sources carries almost no
     temperature change, yet with one size everywhere it held 45 % of the
     elements on the 4-layer buck DC-DC board. Graded to 1 mm it gave 691 k instead
     of 848 k elements, with every source within 0.01 K. Coarser copper
     makes flat elements in the thin layers (2 mm triangles on 71 µm
     copper), which the iterative solvers cannot converge on; hence the
     cap at 15 × the copper thickness. Left empty, copper has one size, as
     before.
   - **Build times on the 4-layer buck DC-DC board** (893 k elements, 4 STEP parts):
     a first build takes about 11 min here, nearly all of it merging the
     807 solids. After that, any change of element sizes builds and solves
     in under 2 min: geometry 5 s, surface mesh 30 s, volume mesh 69 s,
     solve 23 s (it was 943 s for every build). Every source within 0.02 K.
   - **Via lands that touch nothing are left out.** A via passing through
     a plane's clearance hole on some layer has a copper ring (land) there
     that connects to nothing; it carries no heat and can be fabricated
     without it. On the 4-layer buck DC-DC board, 263 such rings were each a separate solid
     pierced by the via, and they took 445 s of the 727 s merge. Leaving
     them out halved the merge (336 s) and moved each Tmax by 0.02–0.08 K,
     towards the adaptive-converged values. Only inner-layer lands are left
     out: on F.Cu and B.Cu the land is the via's face to a cold plate, a
     heatsink or the air. Dropped there too (before MODEL_VERSION 19), a via
     touched a cold plate only through its drill-sized end, and on the buck
     board under a cold plate Q2 read 2.1 K too hot. `KT_KEEP_ISOLATED_LANDS=1`
     keeps the inner ones as well.
   - **Re-meshing is quick:** the merged geometry is cached in
     `thermal_sim/geometry.brep` (with `geometry.json`). A build that
     changes only element sizes reads it back instead of rebuilding and
     merging the board, which is most of a build's time: on the 4-layer buck DC-DC board the
     geometry took 600 s and the cached read 5 s. Changing anything else
     (board, sources, 3D models, region, layers) rebuilds it.
   - **Stop meshing:** kills Gmsh at once; the Solve step's *Stop* does
     the same for ElmerSolver. Each job runs in its own process group, so
     nothing is left running.
   - **"In heat sources" left empty:** as before, the bodies get the near
     size at their surfaces and grow coarser inside.
   - **Mesh preview:** paints the mesh into images on the server, so the browser never holds the
   mesh itself:
   - top and bottom views
   - each copper layer, as a horizontal cut through the middle of that layer
   - a vertical section through any heat source, which shows how many
     elements sit across each thin layer
   - **3D (painted):** the whole mesh in 3D, like the Blender viewer.
     Every body (laminate, copper, vias, solder, heat sources and 3D part
     solids) is drawn as its outer faces and the faces it shares with other
     bodies, with the mesh edges on top. Controls:
     - thickness exaggeration and explode
     - a section plane along x or y
     - per-kind checkboxes and the opacity slider
     - hover a body to see its name

     The server sends only these shells, cached: 1.6 M triangles (44 MB)
     for a 4.3 M-element board. Above 3 M triangles the inner laminate
     faces are left out.

   Vias are ringed in magenta (in a section, marked where they cross the
   plane); untick *show vias* to hide them. Each image takes a few seconds
   even for millions of elements, and is cached. *Export for Blender*
   writes the mesh for the Blender GPU viewer (see below).

   ![The Mesh preview in 3D (painted): the buck DC-DC board's 2.7 million tetrahedra drawn as shells with their mesh edges](../docs/images/ui/mesh_preview.png)

   *The 3D (painted) view (marked): the buck DC-DC mesh, 2.7 million tetrahedra.*

8. **Solve.** Choose **What to run**, give the case a name and click *Run*.
   The mesh is built first if it is out of date. The options are:
   - **General solve:** the case with every heat source at its power. The
     optional adaptive mesh is here.
   - **Coupling matrix:** the case, then one solve per heat source at 1 W
     with the others off.
   - **Thermal network:** the case, then the same per-source solves, which
     give a resistance ladder per source and the coupling matrix as well.
   - **Parameter sweep:** the case, then one solve per value of one setting
     (choose the setting and 1–40 values here).

   ![Step 8: What to run (1), the case name (2) and Run (3)](../docs/images/ui/solve_run.png)

   *What to run (1), the case name (2), then Run (3).*

   The choice is saved in the project (`solver.study`), and the Run line
   shows how many solves it takes. When the run ends, the page opens the
   results, with that study's view open. If Elmer isn't on the PATH, set
   its `bin` folder under *Elmer location*. *Clean up…* frees disk space
   (see below).

   With the voxel method the Solver row names the GPU, the **grid check**
   takes the adaptive mesh's place, and Run says *Run on the GPU*. On a
   computer with no usable GPU, Run is off and the step says why. Every
   study runs on the grid; with the air simulated, only the general solve
   does for now.

   ![Step 8 with the voxel method: the GPU (1), the grid check (2) and Run on the GPU (3)](../docs/images/ui/solve_voxel.png)

   *The voxel solver on the GPU (1); the grid check (2) solves again on cells × 0.71 until each source's Tmax moves by less than 0.5 % of its rise; Run on the GPU (3).*
9. **Results.** For each source: maximum temperature, rise above the
   reference temperature, and thermal resistance. For a 3D part model, each
   kept solid also gets its own row with its power and its maximum and mean
   temperature. Also shown:
   - the heat leaving through each boundary condition, and the energy
     balance
   - a 3D view of the whole outer surface coloured by temperature, with a
     hover readout (sent as binary data; about 13 MB for a 4-million-element
     model) and a vertical colour bar on the right of the view. The bar has
     the exact min and max at its ends, a pointer at the hovered value, W/m²K
     on the h map, and it stays in the expanded view. An air section on its
     own scale (its temperature or speed) gets a second bar beside it.
   - top and bottom temperature maps
   - vertical cross-sections through any source
   - the path of the `.vtu` file, for ParaView

   ![Step 9: the case (1), the summary cards, the heat sources table, the heat leaving through each boundary, and the top temperature map with its views (2)](../docs/images/ui/results_top.png)

   *Pick the case (1); the views (2) switch between the top and bottom maps, cross-sections, 3D and the h map. The buck DC-DC board in still air: Q2 reaches 88.6 °C.*

   ![The 3D temperature view of the buck DC-DC board, with its colour bar](../docs/images/ui/results_3d.png)

   *The 3D view, with the colour bar on the right.*

   ![Results, Cross-section (1) through Q2 (2), along x (3): the heat spreading from Q2 down its vias into the board](../docs/images/ui/results_section.png)

   *A cross-section: pick the view (1), the source to cut through (2) and the direction (3). The vias under Q2 show as warm columns.*

   **A case with currents** also has *Current density* and *Voltage*, one
   copper layer at a time.

   ![Results, Current density (1) on In2.Cu (2): the current crowds near J2, where VOUT leaves the board](../docs/images/ui/results_current.png)

   *Pick what to show (1) and the copper layer (2). Hover for the value at a point. The buck DC-DC board at 30A: VOUT crowds towards J2.*

   - **The scale stops** below the highest values, which sit at sharp corners
     and pad edges; the line under it gives the real maximum.
   - **Voltage** is for one net, as millivolts below its highest pad.

   ![The tables of a case with currents: loss, voltage drop, resistance, density and temperature of each net, and the busiest vias](../docs/images/ui/results_copper.png)

   *Click a net to see its voltage, or a via to find it on the board. Density is the value 99.9% of the net's copper stays below.*

   A voxel case opens in the same step, with the same cards and views. The
   cross-section draws one rectangle per cell, with no smoothing, and the
   case folder holds `grid.vtr` for ParaView in place of the `.vtu`.

   ![The same cross-section through Q2 on a voxel case: one rectangle per cell, the vias under Q2 as warm columns](../docs/images/ui/results_voxel_section.png)

   *The buck board on the voxel grid (automatic 0.2 mm cells, 3.15 M cells): Q2 reaches 90.3 °C, against 88.6 °C with the mesh.*

   ![Results, h map: every surface coloured by the h it got; the small parts' sides get the most](../docs/images/ui/results_hmap.png)

   *The h map: what each surface's convection got, here natural convection in still air (5 W/m²K under the board, 44 on U1's sides).*

   The colour scale follows the data, or untick *auto range* and type a
   min and max: values outside are clamped, the legend shows ◂ ▸ and the
   3D colour bar ▲ ▼. The
   range is remembered per case, and *Export for Blender* includes this
   case's temperatures.

   **Analysis** (below the results) has two groups:
   - **Study results:** the coupling matrix, thermal network and parameter
     sweep of this case, when they were run from the Solve step. These are
     for viewing only, with *Run again in the Solve step ›*. The what-if
     table and *Predict from the coupling matrix* still work here, because
     they need no solve.
   - **Post-processing:** line profiles, component temperatures, compare
     cases, heat paths and the report. Each one runs only when you click
     its *Run* button.

   ![Analysis › Heat paths (1): the heat going down through each dielectric layer, by vias or resin, and where it leaves the board](../docs/images/ui/results_heatpaths.png)

   *Heat paths on the buck DC-DC board: through the top dielectric almost all the heat goes down the vias (orange), lower down more through the resin (blue); the table lists where it leaves.*

   Results are kept with the case, and are marked when the case has been
   solved again since. The studies' solves reuse the mesh, because powers,
   conductivities and boundaries never need a new one.
   - **Coupling matrix:** one solve per heat source at 1 W, with the others
     off. It gives a K/W matrix: the diagonal is self heating, and the rest
     is how much each part heats the others. A *what-if* table recomputes
     every source's Tmax instantly for any powers, by superposition.
     Conduction and a fixed h are linear. Natural convection and radiation
     are not, so the unit solves are linearised at the case's temperatures:
     - every natural-convection surface keeps the h it had in the case;
     - radiation becomes a frozen h on every face,
       h_rad = εσ(T² + T_a²)(T + T_a), with T the case's temperature there
       (SPARTA: at each face Gauss point; Elmer: one Picard step restarted
       from the case's field, per node).

     The unit solves are then exactly linear. At the case's own powers the
     matrix reproduces the case: within 0.0001 K with SPARTA and 0.003 K
     with Elmer on the radiation check board
     (`case_studies/coupling_radiation`). At other powers h would change,
     so the what-if is approximate there. Before the linearisation, each
     unit solve radiated at its own, much cooler temperatures and the
     what-if overstated the rises. On the LibreSolar BMS C1 power stage
     (eight TOLL MOSFETs at 1 W, natural convection, ε 0.9; the README's
     picture) it read 110.9–112.3 °C against the solve's 102.2–103.6 °C
     (8.7 K too high); it now matches it to 0.0001 K. On the check board
     the error was 2.3 K.

     With the built-in solver, these unit solves share one matrix, so it is
     factored once: the case with no power and every source at 1 W are
     then back-substitutions on that factor (Elmer solves each in turn). On
     the 4-layer buck DC-DC board (4 sources, natural convection and
     radiation) the coupling took 53 s instead of 120 s and the thermal
     network 91 s instead of 161 s, with the same matrix to 4e-8 K/W.
     `KT_CPL_BATCH=0` goes back to one solve per source.

     Earlier, on the 4-layer buck DC-DC board, 4 solves took 111 s:
     - at the case's own powers it reproduced the solved Tmax within
       0.006 K
     - with Q2 at 0.5 W it gave the same Tmax as a separate solve
     - Q1's rise is 68 % from its neighbours
   - **Thermal network:** a junction-to-ambient resistance ladder for each
     heat source, in the style of a datasheet application note, built from
     the 3D solution. Each source is solved on its own at 1 W (with one
     source, the case itself is scaled, with no extra solve), and those
     same solves also give the coupling matrix. The elements are:
     - **junction → case:** the junction is the hottest point of the
       heat-making solid(s), and the case is the bottom of the part where it
       meets the solder
     - **solder / attach**
     - **PCB:** to where the heat leaves the board
     - **board surface → ambient**, or → cold plate. A fixed temperature is
       an ideal cold plate, so this term is 0.
     - **the part's own surface → air:** a parallel path, shown when it
       carries more than 0.5 % of the heat

     Temperatures on each interface are flux-weighted means. The heat into
     the board is the part's power less what leaves its own surfaces (the
     face gradients alone summed to only 81–95 %). The series terms add up
     exactly to (Tj − Ta) / heat into the board. The diagram shows the
     ladder next to a sketch of the stack, with each node's temperature in
     the case and per W alone, plus the heating from the other sources.
     The network ends at the model's boundary: TIM and heat sinks are not
     modelled. Measured results, in K/W:
     - **The 4-layer buck DC-DC board, cold plate:**

       | Source | Rth ja | j → case | solder | PCB |
       |---|---|---|---|---|
       | U1 | 11.47 | 2.37 | 0.22 | 8.89 |
       | L4 | 13.77 | 7.23 | 0.24 | 6.30 |
       | Q1 | 5.13 | 1.10 | 0.09 | 3.94 |
       | Q2 | 6.26 | 1.40 | 0.06 | 4.81 |

       Rth ja equals the coupling matrix diagonal.
   - **Line profiles:** click two points on the Top / Bottom map or on a
     cross-section. The temperature along the line is plotted, with several
     lines allowed and CSV export.
   - **Component temperatures:** the board temperature under every footprint,
     sortable, with a threshold that flags hot parts. Click a row to outline
     the part on the map. It also shows a histogram of board area by
     temperature, and the area above the threshold. Heat sources use their
     modelled body. Other parts aren't modelled, so their value is the board
     under them.
   - **Compare cases:** another solved case against this one. It shows each
     source's Tmax, a bar chart, and the difference on the map, with a
     blue–grey–red scale centred on 0. When the meshes differ, the other
     case is interpolated.
   - **Parameter sweep:** one setting over a list of values, one solve each,
     with Tmax of every source plotted against it. Settings available:
     - a source's power
     - a boundary's h, temperature or heat flux
     - the conductivity of copper, a dielectric layer (or all of them), or a
       part body or attach layer
     - via plating thickness and fill

     Settings that change the mesh are not offered. With a coupling result,
     a power sweep can be *predicted instantly* instead (it agreed with the
     solved sweep within 0.01 K).
   - **Heat paths:** the heat flowing down through each dielectric layer,
     split into vias / plated holes, resin and part bodies, and where it
     leaves. Each layer's value is the average over 10 planes through it.
     On the 4-layer buck DC-DC board it matched the 3.5 W crossing within 0.05 %, and the vias
     carried 80 %.
   - **Report:** PNG plots and `report.pdf` in
     `thermal_sim/<case>/report/`. They cover the summary, both maps, and
     every analysis above that was run. This needs matplotlib, which is
     optional: install KiTherm with `kitherm[all]` (uv), or
     `python -m pip install matplotlib`.

You can save several cases from the same mesh, for example with different
powers, conductivities or boundary conditions. The mesh is rebuilt only when
the geometry changes (board, sources' sizes, region, copper features or mesh
sizes; for a 3D part model: its file, the split, which solids are left out,
the solder thickness and its element size). Powers, conductivities and
materials never need a new mesh.

## Command line

Everything the UI does can also be scripted. Run each command from the folder
that contains `kitherm/`.

Show the version, build number and build date (also shown at the top of the
app, and at the start of every mesh and solve log):

```bash
python -m kitherm version
```

Is there a newer release (exit code 1 if so), and install it (a
`uv tool install` updates itself; otherwise the command to run is shown):

```bash
kitherm update --check
kitherm update
```

Write a default project file next to the board:

```bash
python -m kitherm init board.kicad_pcb
```

Validate a project:

```bash
python -m kitherm check board.thermal.json
```

Build the Gmsh model and mesh:

```bash
python -m kitherm build board.thermal.json
```

Convert the mesh to Elmer's format (built in, `mesh_io.py`; ElmerGrid only
with the setting `"mesh_converter": "elmergrid"`) and run ElmerSolver for one
case:

```bash
python -m kitherm solve board.thermal.json --case baseline
```

Print the results and write `results.json`:

```bash
python -m kitherm report board.thermal.json --case baseline
```

Do all three (building the mesh only if needed):

```bash
python -m kitherm run board.thermal.json --case baseline
```

**Heat sources from the command line** (`kitherm/cli_tools.py`). This does
the same as *add by reference* in step 2. References can be:
- comma- or space-separated (`U1,U2`);
- wildcards (`Q*`, `R1?`);
- ranges (`Q1-Q8` or `Q1-8`).

`add` starts each source at 1 W unless you give `--power`. The type comes
from the footprint unless you give `--type` (`smd_package`, `bare_die`, …),
and the body from the outline or the 3D-model sizes. A reference that
matches nothing is reported, and the command exits with 1 if nothing
changed:

```bash
python -m kitherm sources board.thermal.json add Q1-Q8 --power 0.5
```

```bash
python -m kitherm sources board.thermal.json set "Q*" --power 0.8
```

```bash
python -m kitherm sources board.thermal.json remove Q7,Q8
```

```bash
python -m kitherm sources board.thermal.json list
```

**Current in copper**: the voltage drop and copper loss of a net, from the
current you give its pads (`kitherm/current/`). It needs no heat sources and
no thermal mesh, and takes seconds. `kitherm run` adds the losses to the
thermal model as heat (below).

- `set` gives a net its current in amps: positive where it flows into the
  copper, negative where it leaves. One pad can take the `rest`.
- A pad is `REFERENCE.NUMBER`; a reference alone (`Q2`) is all of its pads on
  that net.
- `--ripple` sets the net's ripple in amps RMS, beside its DC. Give them
  separately: one RMS figure for both is wrong when they enter at different
  pads. Their losses add.
- With no word after the project, it solves. `--temp` is the copper's
  temperature (20°C by default), `--size` the largest triangle (0.5mm),
  `--json` prints the result as JSON, with every via. `--save` keeps the
  pictures of the current density and voltage for the app, as its *Check
  copper* does.

```bash
python -m kitherm current board.thermal.json set VOUT L4.2=10 J2.2=rest
```

```bash
python -m kitherm current board.thermal.json set VIN C17.1=4.3 Q1.5=rest --ripple
```

```bash
python -m kitherm current board.thermal.json --temp 60
```

```bash
python -m kitherm current board.thermal.json list
```

```bash
python -m kitherm current board.thermal.json remove VIN
```

How the losses are worked out:

- Each copper layer is a flat sheet of triangles with KiCad's exact outlines
  (or the built-in reader's, as for the mesh). Vias and plated holes join the
  layers through their plating (`via_plating`).
- A soldered pad is one voltage. The first pad listed is 0V.
- Checked against exact formulas (tracks at any angle within 0.1%, two round
  pads on a plane within 0.5%), and on the buck example against a full 3D
  Elmer solve of KiCad's STEP copper: VOUT 372µΩ against 370µΩ, SW 82.4µΩ
  against 81.7µΩ.

With currents set, `kitherm run` heats the copper too, in the mesh and the
voxel method:

- Every triangle of the electrical mesh and every via barrel puts its loss
  into the board where it is.
- Copper's resistance rises 0.39% per K, so KiTherm solves the temperatures
  and the loss in turn until less than 0.3% of the loss still changes
  (usually 2 to 4 solves).
- **No steady state:** when a watt of loss heats the copper enough to add
  more than another watt, the run stops, says so and leaves no results.
- The copper loss counts in the power in, and the notes with the results
  give it per net. `kitherm run --json` has it as `copper_loss_W`, and each
  net and via under `copper`; `results.json` has the tables of
  `kitherm current` there. The PDF report gets a page with the current
  density of each layer and one with the tables.
- With the airflow simulation, the loss follows the temperatures from round
  to round. The coupling matrix, the thermal network and what-if keep the
  loss the case was solved with.
- Copper outside the simulated region adds no heat; the notes say how much.
- It needs the SPARTA solver. With Elmer chosen, the run stops and says so.
- Checked on a copper strip on a cold plate against the exact answer: both
  methods within 1.5% of the temperature rise.
- **A lone narrow track** is the hard case: most of its rise is in the
  laminate within a few track widths. The mesh method makes elements of 0.2×
  the track's width along the edges of tracks with a current (the nets
  decide, not the amps; `mesh.track_edges: false` turns it off). A bare 0.7mm
  track on a cold plate then reads 12% low against the exact answer (40%
  without), and the voxel method 4% low with 0.1mm cells. Tracks inside a
  copper area are not affected. Prefer the voxel method when a lone track
  is what you are after.
- Checked against a measured board and the IPC-2152 charts
  ([case_studies/current_in_copper](../case_studies/current_in_copper)): a
  200mil track within 1K of the thermocouples, a 27mil track 17 to 25% of the
  rise high, and sixteen IPC-2152 tracks within 0.8K of the charts' fit up to
  a 30K rise (2 to 4K above it at 60K).
- On the buck example at 30A (still air) the copper loss is 0.77W and adds
  6.6 to 8.6K at the parts. The mesh and the voxel method (0.4mm cells) agree
  on that added rise within 0.25K, and on the loss within 0.5%.

What is not in the losses:

- Skin and proximity effects, so ripple loss reads low where
  copper is thicker than the skin depth (92µm at 500kHz) or the current
  crowds towards its return path.
- Solder and leads in plated holes, except at a pad with a current.
- Finished copper and plating can be thinner than nominal, and the resistance
  follows them directly.

**Pass/fail against temperature limits**, for scripts and agents. `--limit`
gives each source a Tmax limit in °C; for each source, the first pattern
that matches applies, and the flag can be repeated.

| Exit code | Meaning |
|---|---|
| 0 | every limited source is within its limit |
| 3 | a source is over its limit |
| 2 | a limit names no heat source, or is not written `REF=TEMPERATURE` |
| 1 | any other error, such as a case that hasn't been solved |

- **`--json`:** prints the report as JSON on stdout (sources with Tmax,
  rise, Rth, limit, margin and `ok`), and sends the log to stderr.
- **`--quiet` (`-q`):** keeps only warnings, errors and the mesh and energy
  summaries. It works for `build`, `solve` and `run` too. The browser's log
  is unchanged.

```bash
python -m kitherm run board.thermal.json --quiet --json --limit "Q*=125,U1=100"
```

Adaptive mesh: a coarse mesh first, then up to N passes that re-mesh where
the estimated error is largest and solve again, until the temperatures
settle (see *Adaptive mesh* under *The model*):

```bash
python -m kitherm adapt board.thermal.json --case baseline --passes 3
```

Analyses of a solved case (the same as Results > Analysis):

```bash
python -m kitherm coupling board.thermal.json --case baseline
```

```bash
python -m kitherm network board.thermal.json --case baseline
```

```bash
python -m kitherm sweep board.thermal.json --case baseline --param power:Q2 --values 0,1,2,3
```

Without `--param` / `--values`, `sweep` uses the sweep set up in the Solve step.

```bash
python -m kitherm sweep board.thermal.json --param list
```

```bash
python -m kitherm report-pdf board.thermal.json --case baseline
```

Free disk space (safe items only; `--all` deletes the whole `thermal_sim/`):

```bash
python -m kitherm clean board.thermal.json
```

Export the mesh and a case's temperatures for Blender:

```bash
python -m kitherm blender-export board.thermal.json --case baseline
```

Show which tools are found:

```bash
kitherm env
```

Output goes in `thermal_sim/` next to the project file:
- `model.msh`, `model.json`: the mesh, plus group names, volumes and surface
  areas
- `elmer_mesh/`: `model.msh` in Elmer's format (`mesh_io.py`)
- `current/`: KiCad's copper of each net with a current (STEP), and the last
  *Check copper* (`check.json`, `check.npz`)
- `<case>/`: one folder per case, with `case.sif`, `solver.log`,
  `scalars.dat`, `results.json` and `mesh/case_t0001.vtu`; with currents,
  also `copper_fields.npz` (current density and voltage of each layer)

## The model

![The buck DC-DC board's layers pulled apart in the Board step's 3D view: F.Cu, In1.Cu, In2.Cu and B.Cu with the dielectrics between them, vias running through](../docs/images/pcb_stackup_exploded.png)

- **Dielectrics.** One slab per dielectric layer, cut to the board outline
  (cut-outs included). Inner copper layers sit inside the dielectric below
  them, so resin fills the gaps between inner copper. An inner copper layer
  keeps its thickness in the stack even where (or if) it has no copper: the
  dielectric below fills it, so an empty In1.Cu adds its 35 µm to that
  dielectric (worth knowing for a hand calculation). Gaps in the outer copper
  layers are left empty, except under a box heat source's attach: where no
  copper lies under it, the attach reaches down to the laminate (otherwise it
  would float on the empty gap).
- **Checks.** A box heat source that touches nothing leading to the board
  stops the build. After a solve, a field that cannot be right (temperatures
  not finite or below every boundary temperature, a rise over 10 000 K, an
  energy balance off by more than 5 %) stops the run: `results.json` is
  written with the reasons in `problems` and a NOT PHYSICAL note. Source and
  solid mean temperatures (`T_mean_C`) are volume-weighted.
- **Copper.** Every layer's zones, filled copper graphics, pads, tracks and via
  lands, extruded to the layer thickness. Two sources (Materials & geometry
  step, *Copper from*):
  - **KiCad (default):** `kicad-cli pcb export step` (KiCad 9 or later)
    writes the copper fused per net; each layer is the set of faces in its
    bottom plane, rebuilt and extruded here. KiCad drills its copper at
    every via; those holes are filled, so the vias are modelled as below.
    The export is cached in `thermal_sim/copper_kicad.step` and redone only
    when the board or kicad-cli changes.
  - **Built-in reader:** the board file's polygons, unioned per layer.
    Used automatically when kicad-cli is missing or fails, with the reason
    in the log.

  The 4-layer buck DC-DC board (fresh build, same machine):

  | Stage | Built-in reader | KiCad |
  |---|---|---|
  | Copper | 80 s | 31 s (13 s when the export is cached) |
  | Merge (fragment) | 336 s | 231 s |
  | Mesh build in all | 554 s | 384 s |

  - **Copper nets** (same step): model all nets (default), all nets of the
    heat sources, only their power nets (the nets of each source's large
    pads: exposed pads, tabs, terminals), or a custom selection. The table
    lists every net with its zone area per layer, tracks, vias, pads and
    the heat sources touching it; ticking a net makes the selection custom,
    and hovering a row outlines the net on the board. Dropped nets are
    grey on the board and in the 3D views. Their copper and vias are left
    out of the model: with KiCad's copper, through `--net-filter` (a
    comma-separated list).

    The 4-layer buck DC-DC board, KiCad copper:

    | Nets | Kept | Build | Elements | U1 | L4 | Q1 | Q2 |
    |---|---|---|---|---|---|---|---|
    | all (26) | 100 % | 361 s | 746 k | 31.08 | 33.31 | 29.22 | 29.96 |
    | of the heat sources (18) | 92 % of the zone area | 299 s | 675 k | 31.22 | 33.31 | 29.22 | 29.96 |
    | power nets (4: GND, SW, VIN, VOUT) | 91 % | 242 s | 660 k | **32.90** | 33.35 | 29.31 | 30.04 |

    Power nets leave out the signal pins of ICs, which carry real heat: the
    0.5 W controller U1 came out 1.8 K hotter.

  Every source's Tmax was within 0.04 K of the built-in copper's, and the
  per-layer copper volumes within 0.1 % (B.Cu 1.4 %).
- **Vias and plated holes.** Each is a solid 8-sided prism with the same
  cross-section area as the drill. Flat sides mesh cleanly where a via
  crosses thin copper layers; a true cylinder does not.
  Its conductivity is set so it carries the same heat as the plated barrel:
  k_cu × barrel area / drill area, plus the fill if any. This is a standard
  simplification that avoids meshing the thin barrel. Blind and buried vias
  span only their own layers.

  Each prism is meshed as a volume of its own, conformal with the laminate
  and copper around it (where it crosses a copper layer, that slice is
  copper). It takes the copper mesh size, finer near heat sources: on the
  buck DC-DC example a 0.3 mm via has about 160 tets (about 1,200 under
  Q2), and the vias hold 3.4 % of the mesh
  ([how via prisms are meshed](../docs/via_mesh)).

  ![Vertical cut through the mesh under Q2 on the buck DC-DC board: the via prisms (red) between the copper layers (orange) in the FR4 (olive)](../docs/via_mesh/section_q2.png)

  **Validated** against a detailed plated barrel in unit cells
  ([case_studies/via_validation](../case_studies/via_validation)). Through the
  board it is within +0.7 … +2.5 % on a fine mesh, and −0.2 … −3.7 % at
  the coarse mesh (0.35 mm, ~3 k tets per via cell). That holds across drill 0.2–0.6 mm, plating
  15–35 µm, pitch 0.8–2.5 mm, open, epoxy and copper fill, and 2, 4 or 6
  planes. Sideways past a row of vias: +0.1 … +2 % on a fine mesh, and
  up to +9 % on the coarse mesh. Both app-note formulas are further off:
  L / (k·A_barrel) by up to +17 %, and the parallel via-block conductivity
  by −3 … −14 %.
  At the five board studies' own via geometries it is within +1.0 … +2.2 %
  (fine) and down to −6.7 % at production sizes, the worst at the EPC90153
  board's small, dense in-pad vias.
  At board level, the via study also re-runs the GN005, ThinPAK 8x8,
  AN50019, EPC90153 and AN-1520 examples. Their gaps to their references come from
  the via inputs (plating, fill), where the vias sit (AN50019: under the
  tab or not) and the rest of the board, not from this simplification.
  Plating 25 → 50 µm, or copper fill, changes Rth by 10–33 % there, so use
  the fabricator's values.

  **Via model (Vias step › 2D via cells; `materials.via_model`).**
  Each via type (drill × span × plating × fill × stack-up × pitch) can
  instead be solved as a detailed 2D axisymmetric cell (`via_cell.py`):
  barrel, core, the planes it crosses and the solder pad, in Elmer's
  axisymmetric heat solver. The prisms of that type then get the
  conductivity that gives the same cell resistance (k_cal).
  - `auto` (default): the area formula for ordinary through vias, and the
    2D cell for blind, buried and micro vias and for any type with options
    set. Through-only boards give exactly the results they gave before.
  - `area`: the area formula everywhere. `2d`: the 2D cell for every type.
  - Per-type options (`materials.via_types`, keyed `"<drill>"` for through
    vias and `"<drill>@<z0>-<z1>"` otherwise, as the via table shows):
    `taper_bottom` (mm, the far-end diameter of a laser microvia),
    `solder_fill` (0–1, the entry-side fraction filled with solder),
    `plating_mid` (mm over the middle half of the barrel) and `backdrill`
    / `backdrill_d` (mm, the stub drilled out from the far end). They can be
    swept (Solve › Parameter sweep).
  - An explicit `materials.via_k` ({drill mm: k}) wins over both.
  - Each cell takes 5–15 s and is cached in `thermal_sim/via_cells/` (keyed
    on all its inputs), so re-solves and sweeps reuse it; `python -m
    kitherm vias project.thermal.json [--all]` or *Compute 2D cells*
    fills the cache ahead of the solve. The via types, the model each got
    and its k are listed in `results.json` (`vias`) and the PDF report.

  Validated in [case_studies/via_validation](../case_studies/via_validation): the
  2D cell is within 1.7 % of a 3D detailed barrel on 36 via types, and the
  tool's cells reproduce the study's within 0.25 % (`tool_check.py`). For
  ordinary through vias it is 1–4 % above the area formula with no net gain
  on coarse meshes: `2d` moves Rth by −0.1 … −1.4 % on 14 boards from the
  five validation studies, hence `auto`. It matters for
  laser microvias (the area formula is 11–30 % too conductive; set the
  bottom Ø) and for wicked, thinned or back-drilled vias (8–93 % off).

  **Via arrays as blocks (`geometry.via_mode = "blocks"`; the "dense via
  arrays as one block each" box).** Vias of the same drill and span, ≥ 4
  closer than 1.5 × their median spacing, become one block each (the convex
  hull of the vias, padded by half the pitch) with an anisotropic
  conductivity: in-plane from a coated-cylinder mix, through the board from
  the 2D cell (unless the via model is `area`: then the parallel mix, or
  `materials.via_block_kz`). It rebuilds the mesh. On ThinPAK V10 (435 vias)
  it cut the mesh from 657 k to 241 k elements and the run from 182 s to
  18 s, within 3.2 % of the per-via prisms.
- **Heat sources.** A block per source, with uniform volumetric heating
  (P / V).
- **Solver engine** (Solve step › Solver, project `solver.engine`). A project
  that names none uses SPARTA when SciPy is installed, else Elmer when it is
  found (`elmer.default_engine`); the setting `solver_engine` and
  `KT_SOLVER` override it. The airflow follows the same rule
  (`airbox.default_flow_engine`: SPARTA, Settings › Airflow solver).
  - **SPARTA** (the default; project `solver.engine: "own"`). SPARTA is a sparse direct solver: it only solves the
    equations, K T = f. **The rest is our own code:** `fem.py` and
    `mesh_io.py` read the Gmsh mesh, build the finite-element system from it
    (linear tetrahedra, every boundary type, radiation by Newton, the
    natural-convection loop, solder mask, the 2D via cells), hand the
    matrix to SPARTA, and write the result in Elmer's file layout, so
    Results reads it unchanged (the table in `docs/OWN_SOLVER.md`). Needs
    SciPy for the Python, and SPARTA's
    downloaded wheel set in Tool locations (unpacked and loaded, nothing
    installed; or `pip install sparta-solver`). Without SPARTA, SciPy's
    direct solver. No Elmer needed. Checked against
    Elmer on 24 boundary-condition cases on two boards (within 5e-6 K to
    5 mK), 9 via types (to 5e-7) and one board with every feature (4.5e-5 K),
    4–40× faster: `docs/own_solver/` (log, deck) and
    `kitherm/docs/OWN_SOLVER.md`. SPARTA is AGPL-3.0.
  - **Elmer** (optional; `solver.engine: "elmer"`): ElmerSolver's
    `HeatSolver`, described below.
  - *SPARTA on*: Auto (GPU when available) / GPU / CPU (project
    `solver.sparta_backend`). The GPU (Metal on Apple Silicon) factors in
    single precision and refines in double; every GPU solve is checked
    (refinement status, residual ≤ 1e-8) and falls back to the CPU. The CPU
    path is the one validated against Elmer. `python -m kitherm.fem_bench`
    compares them on your computer.
  - Command line: `KT_SOLVER=own` overrides the project, `KT_SPARTA_BACKEND`
    the backend.
- **Solver.** Elmer's `HeatSolver` in steady state. The solve runs in kelvin
  and results are reported in °C. Radiation makes the problem nonlinear;
  up to 30 iterations are used. The heat equation gives a symmetric
  system, so the linear solver is conjugate gradients (CG) with an ILU2
  preconditioner. On the 4-layer buck DC-DC board it took 271 iterations and 26 s,
  where BiCGStab took 974 and 76 s, and it converges on meshes where
  BiCGStab stalls. If it doesn't converge within 3000 iterations, these are
  tried in turn:
  - a direct solver: MUMPS when the Elmer
    build has it (`ElmerSolver -v` prints "MUMPS library linked in.";
    checked once and remembered), else UMFPACK. On TI AN-1520 (115 k nodes)
    MUMPS took 24 s and 864 MB, UMFPACK 67 s and 1.5 GB, same temperatures
    (1e-5 K). If MUMPS fails for any reason, UMFPACK is tried next. Setting
    `"direct_solver"`: `"auto"` (default), `"mumps"` or `"umfpack"`.
    Mesh size: MUMPS takes meshes whose estimate (10 kB per node) fits in
    60 % of the memory available at the start of the solve, at most 1 M nodes
    (about 1 M on a 16 GB machine, 500 k with 8 GB free). Measured on TI
    AN-1520: 864 MB at 115 k nodes, 1.6 GB at 210 k, 3.4 GB at 410 k,
    6.5 GB at 771 k (24 s to 291 s). UMFPACK stays at 300 k nodes: 1.5 GB at
    115 k, 2.7 GB at 210 k, and it fails at 410 k ("umf4num: -1", the
    limit of its 32-bit interface, with memory free).
  - BiCGStab with ILU2 (it has never converged where CG did not, so it
    comes after the direct solver)
  - BiCGStab with Elmer's multigrid preconditioner

  When the heat leaves only by convection or flux, multigrid comes first,
  because ILU stalls on those nearly floating problems.
- **Adaptive mesh** (Solve step, experimental: turn it on in *Settings ›
  Experimental features*; or the `adapt` command). Pass 0 meshes at
  twice the board sizes (3D parts keep theirs) and solves. Each pass after
  that:
  1. estimates the error in every element: the heat flux is constant in
     each element and jumps between them, and the estimate is how far it
     is from a smoothed flux (Zienkiewicz–Zhu, smoothed per body because
     the flux is only continuous across a material boundary in its normal
     direction)
  2. puts the elements where the error is: new sizes from the estimate,
     with about 1.8 × the elements, at most twice as fine and three times
     as coarse as before
  3. re-meshes the cached geometry with those sizes and solves again

  It stops when, for two passes in a row, every source's Tmax and its
  coolest point where it meets the board (source and attach / solder) move
  by less than 0.5 % of its rise (or 0.05 K); or, from the third refinement
  on, when this change is within that and the change still to come,
  predicted from the last two (d·r/(1−r), r = ratio of the last two
  changes), is too. (Before, one small Tmax change and a prediction after two
  passes stopped it: on the analytic study's pad cases it reported
  convergence with the board under the source still 3–12 % low. The board
  under a small part converges more slowly than the part's Tmax; the
  pad-edge sizes above take most of that error out of every pass.) That usually saves the last and largest pass:
  on the boards measured the prediction was 0.018–0.039 K, and the pass it
  saved moved Tmax 0.008–0.013 K. The passes, their element counts, times
  and temperatures are in the results and in `adapt.json`.
  - **The adapted mesh is kept.** Later runs with the same geometry, parts
    and mesh settings only solve on it, whatever the powers, conductivities
    and boundaries (*Adapt again* in the Run step, or `--again`, starts
    over). A run that stopped before converging carries on from its last
    mesh when more passes are allowed.
  - **Solver:** refinement passes let copper elements grow to 15 × the
    copper thickness, which stalls CG; the direct solver goes first on them
    (up to 300 k nodes). Before this, CG failed on every pass of the 4-layer buck DC-DC board and
    lost about 2–4 min each before UMFPACK solved in 28–208 s.
  - **Cost:** the first adaptive run takes several times as long as one
    mesh + solve. It buys accuracy, not speed. The time pays back on later
    runs, which reuse the mesh.
  - **4-layer buck DC-DC board** (geometry cached; uniform 0.35 / 0.5 / 2.3 mm):

    | | Uniform | Adaptive pass 1 | Adaptive pass 2 (stops) |
    |---|---|---|---|
    | Elements | 746 k | 701 k | 1.04 M |
    | U1 | 31.09 °C | 31.21 °C | 31.24 °C |
    | L4 | 33.31 °C | 33.46 °C | 33.54 °C |
    | Q1 | 29.22 °C | 29.27 °C | 29.29 °C |
    | Q2 | 29.96 °C | 30.06 °C | 30.10 °C |

    Times: uniform 94 s (mesh 71 s, solve 23 s). Adaptive 424 s (pass 0:
    59 + 12 s; pass 1: 104 + 30 s; pass 2: 134 + 57 s); before the solver
    order and the predicted stop it was 1391 s with a third pass (1.42 M
    elements, which moved Tmax 0.013 K). A later run on the adapted mesh:
    61 s. The uniform mesh reads up to 3 % of the rise low (L4 0.23 K);
    one refinement pass, with fewer elements than the uniform mesh, is
    already within 0.1 K of the converged values: `--passes 1` (about
    3.5 min) is a quick option when that is close enough, though with only
    one change there is no convergence check.
  - **Error estimate:** it stays near 14 %. That measure is dominated by
    the sharp corners of the heat sources, where the flux is singular, and
    it barely moves Tmax. That is why the passes share out an element
    budget instead of chasing an error target.
- **Heat balance.** Heat leaving each boundary condition is calculated
  separately for each type:
  - convection: from h(T − T_amb) + εσ(T⁴ − T_amb⁴) on its faces
  - heat flux: from q·A
  - fixed temperature: Elmer's own reaction heat, which is exact. With
    several fixed boundaries, each gets the reaction heat of its own nodes
    (a node they share is split between them). If two fixed boundaries at
    different temperatures touch, heat runs straight from one to the other
    along the shared edge, and the results say so.

  The total is compared with the power put in, as a check; it should be
  within a fraction of a percent. (Earlier versions estimated the
  fixed-temperature heat from the temperature gradient of the element
  behind each face. On coarse meshes that is far off, e.g. +8.9 % on a full
  board where Elmer's own balance was 0.02 %; it is still reported as
  `energy_error_grad_pct` in results.json.)

Not modelled: solder mask, silkscreen, components that aren't heat sources,
air flow (use a convection coefficient instead), contact resistances other
than the attach layer, and anything time-dependent.

## Gmsh nightly (experimental)

*Settings › Experimental › Gmsh nightly*, or `kitherm setup --gmsh-nightly`.
KiTherm downloads this computer's nightly SDK from gmsh.info (Linux x86-64,
macOS Intel and Apple Silicon, Windows), checks it against the published
SHA-256 and keeps one copy in its tools folder. **Update** (or the same
command again) replaces it; nothing is downloaded when gmsh.info still has
the same build. While the switch is on:

- the mesh is made with the nightly, and Gmsh 5.x is accepted;
- meshes made with it carry their own fingerprint, so switching back to the
  released Gmsh rebuilds instead of reusing them;
- the build log names the Gmsh that meshed and notes when the nightly is not
  fetched (another Gmsh is used) or is more than 14 days old.

Set `KT_GMSH_NIGHTLY=0` (or `1`) to override the setting for one run.

**Already have Gmsh 4.x?** Keep it. The nightly goes into KiTherm's own
folder, beside your Gmsh, and is used only while the switch is on; switch it
off and KiTherm goes back to your 4.x. There are two ways to get Gmsh 5:

1. **Fetch** (above): ticking the switch fetches it when there is no copy
   yet. Easiest, and **Update** keeps it current.
2. **Your own Gmsh 5,** e.g. Gmsh's development wheel in a folder of its own
   (not over your 4.x):

   ```bash
   pip install --pre --no-deps --target ~/gmsh5 -i https://gmsh.info/python-packages-dev-nox gmsh
   ```

   then point *Settings › Tool locations › Gmsh* (or `GMSH_PYTHON`) at
   `~/gmsh5`. Any Gmsh 5 KiTherm can find works: Tool locations,
   `GMSH_PYTHON`, Homebrew / conda / SDK folders, or a pip install in a
   Python.

With the switch on, KiTherm uses the fetched nightly first; if none is
fetched, a Gmsh 5 of your own wherever it finds one (even when a 4.x comes
first in the [usual order](#what-you-need)); then the usual order. With the switch
off, a Gmsh 5 is passed over (*Tool locations* says why). *Tool locations ›
Gmsh* shows the copy the server loaded and, when the switch or a fetch
changed it, the one the next build will use.

Measured on LibreSolar BMS C1 (the power-stage region, 8 MOSFETs, 9.16 M
tetrahedra, the same project and machine, one run after the other):

| stage | Gmsh 4.15.2 | 5.0.0.dev20261201 |
|---|---|---|
| copper from KiCad, all layers (after the export) | 676 s | 345 s |
| fragment | 643 s | 505 s |
| surface mesh | 80 s | 60 s |
| volume mesh | 599 s | 227 s |
| **mesh total** | **2135 s** | **1300 s** (−39 %) |
| tetrahedra | 9 158 921 | 9 159 649 |
| Tmax per MOSFET | 102.22–103.62 °C | the same to 0.01 K |
| end to end (build + coupling solves) | 46 min | 34 min |

**Not every board gains.** The 4-layer buck DC-DC board (2.0 M tets) took
289 s with 4.15.2 and 287 s with the nightly, stage for stage the same.

**Cores.** Most of a build runs on one core, in both versions: the KiCad
export, OpenCASCADE's fragment and Gmsh's Delaunay volume mesher. Only the
surface mesh uses all of them.
Gmsh's HXT volume mesher (`KT_ALGO3D=hxt`) uses several: on BMS C1 it took
162 s on 2.4 of 4 cores against Delaunay's 485 s with 4.15.2 (131 s against
145 s with the nightly), temperatures within 0.03 K; on the buck board it was
slower (146 s against 90 s). The case study
[`case_studies/gmsh5_nightly`](../case_studies/gmsh5_nightly/README.md) has
the deck, the numbers and a script that measures the cores per stage on your
computer.

**Settings › Memory and meshing** picks the volume mesher tried first,
*Delaunay* (the default) or *HXT* (the other one is the fallback either way),
and Gmsh's threads (empty: every core; this was capped at 8 before). For one
run, `KT_ALGO3D=hxt|delaunay` and `KT_THREADS=N` override them. The build log
says which: `volume mesher: HXT (Delaunay if it fails), Gmsh threads 12`.

The nightly changes every night and may break a build; if it does, switch
it off and report the build log.

## Voxel method

*Board › Method › Voxel grid (GPU)* (since 0.4.0 no longer behind
*Settings › Experimental*). A project can be solved two ways:

- **Gmsh mesh** (the default): Gmsh meshes the board and the parts, Elmer
  or SPARTA solves. Every feature, on any computer.
- **Voxel grid (GPU)**: the board, vias and parts on a rectilinear grid
  whose layers follow the stack-up, solved on the GPU. There is no mesh to
  build: on an Apple M4 the 4-layer buck DC-DC board solves in about 16 s
  against about 200 s with the mesh (the case study
  `case_studies/voxel_gpu` has the comparison).

Each project keeps its own method (`"method": "voxel"` in the project
file); switching keeps every setting and needs only a new run. Existing
projects stay on the mesh method.

![A power MOSFET on a 4-layer board, cut through: the mesh's triangles follow every edge, the voxel grid's equal cells take the material at their centre](../docs/images/readme/mesh_vs_voxel_materials.webp)

The step pages show it in the app: *Board › Method*, the **Voxel grid**
step (step 7), the GPU and the grid check in *Solve*, and a voxel case in
*Results*. The deck `case_studies/voxel_method` has how it works and every
check, in 18 pages.

For a voxel project the steps adapt: step 7 *Mesh* becomes **Voxel
grid**, and the settings that only mean something for a mesh are hidden
(element sizes, a part's element size, the solver engine and its
tolerance, the adaptive mesh, dense via arrays as blocks); the features the
voxel method has no answer for yet are replaced by a note (the KiCad
copper export).

**Voxel grid** (step 7) holds the grid's settings (`"voxel"` in the
project file): the **cell size** in the board's plane (`cell_mm`,
automatic by default), the largest **dielectric cell** height (`dz_dielectric_mm`, 0.2 mm), and
the cell height **inside the parts** (`dz_part_mm`, 0.1 mm). Two more
refine the grid locally, off by default: **cells under the parts**
(`cell_part_mm`): finer lines under each heat source and 1 mm round it
(`margin_mm`), its pads' edges on grid lines, growing by 1.25 a cell
(`grading`) to the cell size; and the **tallest part cells**
(`dz_part_max_mm`): part cells that grow upwards from the board instead of
keeping one height. Local refinement pays for one small part on a large
board; with several parts the long thin cells it makes between them slow
the solve, so one uniform size stays the default (`case_studies/voxel_parts`).

The **automatic cell size** (`"cell_mm": "auto"`, the *auto* tick box;
a number overrides it) comes from the board: the narrowest copper the
heat must pass through next to each heat source, on its pads' layer and
within 2 mm (a track, the spokes of a thermal relief, a neck) over 2.5
cells, and each source's smaller side over 16 cells. The smallest is
rounded down to a common size within 0.05 to 0.5 mm, then grown until the
grid fits 60 % of the GPU's working set at 400 bytes a cell (19.1 M cells
on a 16 GB Apple M4; `voxel.max_cells` in millions sets it by hand). The
step shows the size, why, the cell count against the budget and every
feature found (*How it is chosen*); `kitherm grid <project>` prints the
same. On 12 boards it lands within 1.7 % of the finest grids, where a
fixed 0.2 mm was off by up to 4.8 % on thin tracks
(`case_studies/voxel_autosize`). **Check this cell size** solves the case
again with cells × 1.5 and × 0.75 and shows how far the finer grid moves
each source's Tmax (about the error left; fine within 1 % of the rise);
the run keeps the answer at the chosen size (`kitherm grid <project>
--check`). The answer jumps a little with the cell size, as copper edges
fall on one side of a cell face or the other, so the check reports the
change rather than extrapolating.
It shows the grid's size, its memory, the GPU, the
via conductivities, and the grid itself, like openEMS shows its mesh:
one plane at a time (buttons switch between a z plane seen from above and
the sections at y and at x), each cell painted with what fills it
(laminate, copper, via, solder, part) and the cell faces drawn over it,
beside an isometric 3D view of the board that shows where the three
planes are. The slider moves the plane on show, *go to* jumps to a copper
layer or a part, a click on the plane moves the other two planes there,
and a click on a plane in 3D shows it. Zoom as in the other viewers
(Ctrl/⌘ + scroll, or pinch; Settings › Appearance), drag to pan. The grid is made the same way the solve makes it
(about a second for the buck board at 0.2 mm), so what you see is what is
solved. With the air simulated (*Boundary conditions › Airflow*) that is
the air run's grid: the air box round the board (light blue cells), the
parts in the air's way (blocked, slate grey) and the air cells' own sizes
(*Air cells near the board* and *in the parts*, also on the Airflow
card), which take the place of the sizes above; the step then also gives
the air box's size and the air cells' count, and the 3D view outlines the
box. Saved again in KiCad while the step is on show, the board and its
grid are made again within a couple of seconds.

**Parts from their STEP models** (*Part models* step) go onto the grid
too, with the same roles, materials, die and die attach. Each solid is cut
at every cell's mid-height and sampled on 4 × 4 sub-cells; where solids
overlap the later one wins, as the mesh method's fragments do (KiCad's
DPAK draws the moulding over the tab), with the die attach and die last.
A cell takes the material that fills most of it, and a cell shared by two
materials conducts like the copper layers' mixed cells (in series along
the heat's path, in parallel across it). The die's heat goes to the cells
it fills, by share. Where no copper lies under a part, its attach or
solder fills the copper layer's height down to the laminate, as the mesh
method's attach volume does. On the package studies (TO-247, DPAK,
TO-220) the voxel grid reads 1.6–3.2 % above the mesh method (1.2–2.1 % with
local refinement), and on the
buck board with Q1, Q2, U1 and L4 as STEP parts 1.8–2.8 %.

Vias get the same conductivity as with the mesh method: `materials.via_k`
for a drill first, the solder (`pth_fill_k`) in components' plated holes,
the 2D via cell where the via model asks for one, else the area formula.
On the grid a via fills its share of each cell it crosses (the laminate
the rest).

What it needs and what it does not do yet:

- **A supported compute device:** Apple Silicon (Metal), NVIDIA (CUDA,
  `voxel-cuda` extra), or a CPU/AMD/Intel GPU through OpenCL (`voxel-opencl`
  extra plus a runtime for that device). In *Board › Method*, **Voxel Grid
  (Metal/CUDA)** uses Metal or CUDA; **Voxel Grid (OpenCL)** provides a device
  selector. CPU execution requires a CPU OpenCL runtime. The Solve step
  names the selected device and explains missing dependencies.
  Automatic OpenCL selection prefers a supported GPU (including NVIDIA),
  then a CPU; select the CPU explicitly to test it. Grid generation and
  solver setup run on the CPU, and solver iterations run on the selected
  device. Board-only and simulated-airflow solves use the same backends.
  See [installation](docs/INSTALL.md) and the [OpenCL details](voxel/README.md#opencl-cpu-and-gpu-backend),
  including the hardware tested so far.
  OpenCL has been tested on an AMD CPU with PoCL and an NVIDIA RTX 3070;
  **AMD GPUs and Intel CPUs/GPUs still need testing on physical hardware.**
- **Not yet:** the KiCad export of the copper (kicad-cli; copper is read by
  KiTherm's own board reader, and the results say so when kicad-cli is
  there), and with the air simulated: the coupling matrix, thermal network
  and sweep (only the general solve runs), the grid check, and heat paths.
  A project that asks for one of them is stopped with a message (the
  method never simplifies a project quietly).
- **Results** open in the same Results step: the cards and tables, the top
  and bottom maps, the cross-section (one rectangle per cell, no
  interpolation) and the 3D view. The case folder also holds `grid.vtr`, a
  rectilinear VTK file for ParaView.
- **Studies** (Solve step, *What to run*): the coupling matrix and the
  thermal network make the case linear at its own temperatures (natural h
  and radiation frozen there, as the mesh method does), then solve once
  with no power and once per heat source at 1 W on the same grid and the
  same GPU set-up; superposed at the case's powers they give the case back
  to within the solver's tolerance. The network takes the heat between the
  part, its solder and the board from the exact heat across each cell face
  (finite volumes are conservative face by face). A parameter sweep solves
  the case once per value.
- **Post-processing** (Results › Analysis): line profiles, component
  temperatures, heat paths (the heat down through each dielectric layer,
  vias against resin; not on air cases yet), the report, and *Compare cases*, which also compares
  a voxel case with a mesh case of the same board (the other case probed
  just inside each face of this one).
- **Grid check** (Solve step, the voxel counterpart of the adaptive mesh):
  solves on the project's grid, then again with every cell size × 0.71
  (about 2.8 × the cells a pass), until every source's Tmax moves by less
  than 0.5 % of its rise (the adaptive mesh's rule). The case keeps the
  finest grid, and the Results step lists its cell sizes; studies run
  afterwards use that grid. Its history is kept with the case after every
  pass, so a check that is stopped still shows the passes it made. Not with
  the air simulated yet: with Still air or Fan on, the row stays on show
  greyed (untick it there to run with the air).
- **Blender export**: the grid as tetrahedra (five per cell), node
  temperatures from the cells around each node, the case's own surface
  groups; the viewer's sections and layer cuts work as with a mesh. Up to
  3 M cells. (The Coil EM viewer's file is written for mesh cases only.)

**Still air and fans** (*Boundary conditions › Airflow*): the board, its
parts and a box of air around them are one grid, and the air's flow and
the temperatures are solved on the GPU together. There is no air mesh and
no board ↔ air loop: the heat goes from each surface cell into the air
cell next to it, in place of the convection boundaries' h (their
emissivity and solder mask still apply). The card has the same settings as
the mesh method's airflow simulation (inlet side, speed or CFM, open air or
a duct, buoyancy, laminar / LVEL / wake-only LVEL, the parts in the air's
way, the box margins), plus the air cells (`"voxel"`: `air_cell_mm` 0.8 mm
near the board, growing to 4 mm; `air_dz_part_mm` 0.5 mm) and the
iteration limits. The quick and saved-h methods belong to the mesh method:
a voxel project always simulates the air. The flow is iterated, and every
20 iterations the temperatures are solved on it, until the parts'
temperatures settle (4 checks within 0.1 K). Past tall parts a laminar flow
may keep shedding eddies: the run then reports each part's mean with the
range seen (*± K* in the sources table); LVEL settles it but reads cool.
Fixed-temperature and heat-flux boundaries keep their faces, through their
interface layers and the mask: the air doesn't touch them, as with the mesh
method. On the 4-layer buck DC-DC board, an Apple M4 took about 30–80 s per
case at 0.8 mm air cells; against the mesh method's airflow simulation Q2
read −0.7 to +1.1 K and U1 −0.8 to +1.4 K, but Q1 and L4 read 1.0–2.9 K
cooler, which is not explained yet (the caveats are listed in
`kitherm/voxel/README.md`). The Results step shows the same air cards and
air sections as the mesh method, and the h view per cell face.

From the command line: `kitherm run project.thermal.json --method voxel`
(or set `"method"` in the project). `kitherm build` has nothing to do for
a voxel project.

## Real 3D part models

A heat source is a box unless it is set up in the *Part models* step. Then it
is built from the footprint's STEP model (`parts3d/`).

![U1 of the buck DC-DC example: its STEP model split into solids with a die added (left), and the same view cut open after the solve, with the heat flowing from the die (right)](../docs/images/step_model_ic.png)

**Where the model comes from:**
1. a STEP file you type in the step (any path)
2. the footprint's model path; for a `.wrl` path, the `.step` file next to it
3. a model embedded in the board file (read with `zstandard`, or Python
   3.14's built-in zstd)

A VRML-only model has no solids: pick a STEP file, or keep the box.

**Solids.** Each solid of the STEP file is one row, named from the STEP
assembly labels and coloured from the STEP colours.
- A FreeCAD inductor model, for example, gives "17 Turn Wire",
  "T94 Toroid", "Top Cap" and "Bottom Plate".
- KiCad's library models are usually *one* solid with coloured faces: a dark
  body and silver leads. *Split by colour* boxes each connected patch of a
  colour (one lead) and cuts it off, so the leads become a row of their own.
  The split is saved and redone at every mesh.
- **Placement** follows KiCad: the model's scale, rotation and offset, then
  the footprint's rotation and position. The part is flipped through the
  board for the bottom side.

**Contact.** The part sits on solder under the footprint's pads, lifted by
the solder thickness (default 50 µm SAC305). The solder rises one more
thickness, wetting the bottom of the leads like a fillet: a round wire or a
curved lead only touches a flat pad along a line, which would conduct no
heat. Where solder and model overlap, the model wins. Under a lead with a
flat underside resting on the solder (QFN pins, exposed pads, most
gull-wing feet) the solder only reaches that underside: the whole face is
in contact already, and a fillet next to a QFN pin's rounded end cannot be
meshed.

**Pads without contact.** The step checks every pad: a vertical probe finds
the lowest kept solid above it, and compares that gap with the solder's
reach (twice its thickness). Pads the solder cannot reach are listed with
their gap.

The usual case is an **exposed (thermal) pad under a model that has none**.
For example, a part may have an exposed-pad footprint
(`TSSOP-8_1EP_…`) but points to the plain `TSSOP-8_3x3mm_P0.65mm` model.
That model's body stands 0.10 mm off the board, so with the 50 µm lift it
sits 0.15 mm above the copper, out of the solder's 0.10 mm reach.

There are two fixes:
- **Pick a STEP model with the exposed pad** in the *STEP file* field, and
  split it by colour so the pad becomes metal. For this package, KiCad's
  `MSOP-8-1EP_3x3mm_P0.65mm_EP1.68x1.88mm.step` fits; KiCad has no
  "TSSOP-8-1EP" model.
- **Fill gaps over pads up to … mm** (default 0.2 mm, 0 = off): on a pad
  the fillet does not reach, the solder rises to meet the model above it,
  plus one solder thickness of overlap. With a model that has no exposed
  pad, that joins the pad to the body: an approximation of the real pad.

**Die inside.** KiCad's STEP models have no die, so by default the whole
package body makes the heat with an effective k (20 W/mK). *Die inside*
(Part models, under Contact and mesh) adds one:
- a silicon block on a die attach, both cut out of the solid they sit in
  (default: the largest, the package body), which becomes moulding
  (0.8 W/mK); the die takes the body's heat;
- **where:** on the top of the solid under the die centre that ends below the
  body's mid-height (the exposed pad or paddle, e.g. after *Split by
  colour*), else 0.1 mm above the body's bottom (or a height you set);
  centred on the part of that pad the body covers (a DPAK's tab reaches out
  of one side of the moulding), else on the body, with an optional offset
  from there; the placement says if the die reaches past the pad's edge;
- **size:** width, length and thickness from the datasheet when it gives
  them; the default (45 % × 40 % of the body, 0.25 mm thick) is an estimate;
- **die attach:** 25 µm by default, material from *Solders, attach &
  interface* (silver epoxy 11, standard die-attach epoxy 1.1, die-attach film
  0.3, solder, silver sinter).
- **on a tab standing up** (*Sits on: the side of a tab standing up*, for a
  TO-220 or TO-247 mounted upright): the die stands against the face of a
  metal solid that the body covers, with the attach against that face and
  the die reaching into the moulding. Split the tab off the body first
  (*Split by colour*); the largest such face is used. The width runs along
  the tab, the length up it and the thickness into the moulding; the default
  is 60 % × 50 % of the covered face, 0.25 mm thick. The die must lie inside
  the moulding: KiCad's TO-247 has its mounting hole through the moulding in
  front of the tab, so without an offset the die slides down (or up) the face
  to the first place it fits, and says so; with an offset it stops with a
  message. Checked on KiCad's TO-220-3_Vertical
  ([case_studies/to220_vertical](../case_studies/to220_vertical)) and
  TO-247-3_Vertical, and the pad placement on TO-252-2 (DPAK)
  ([case_studies/power_packages](../case_studies/power_packages)).

The die and its attach are the rows *die (added)* and *die attach (added)*
in the Solids table (material, k, power, like any solid). They are stored
with the colour split (`body_model.split["die"]` = {host, w, l, t,
attach_t, on, z, dx, dy}, mm, model coordinates), so they are rebuilt at
every mesh and change the mesh when they change. On TI AN-1520's ideal
board, KiCad's HTSSOP-28 model split by colour plus the study's die
(2.0 × 3.6 × 0.25 mm, attach 25 µm at 1.1 W/mK) gives θJA 21.2 K/W
against 21.0 K/W (+1.1 %) for the study's hand-built package (its pad is
2.85 × 5.4 mm, KiCad's 3.4 × 9.5 mm; measured 25.5).

**Through-hole parts.** Their leads go through the plated holes; where a
lead and a hole overlap, the lead takes the space, and the rest of the hole
is the plating plus solder (*Through-hole pad fill*, Vias step). On the far
side, each plated pad gets a solder fillet: a cone from a circle inside the
pad to the drill's radius, 0.5 mm high by default (`body_model.fillet`, mm,
0 = none). On the part's own side the solder stays 50 µm inside each plated
pad. Leads in KiCad's library models are not trimmed (a TO-220's hang
8 mm below the board) and the tab of KiCad's TO-220 and TO-247 is not joined
to its centre lead; both matter, see
[case_studies/to220_vertical](../case_studies/to220_vertical) and
[case_studies/power_packages](../case_studies/power_packages).

**Heat.** Each heat-making solid gets its own power as a uniform source over
the solid's meshed volume, so Elmer integrates exactly the watts you set.

**Messy CAD.** Vendor models are drawn to look right, not to be meshed. The
tool checks each part before merging it with the board, and reports what it
does in the mesh log and as suggestions in the step:
- **Solids touching along curved faces** (a wire wound tightly on a core)
  cannot be merged by the CAD booleans, which destroy one of the two. A
  line contact carries no heat anyway, so the solid of the pair that makes
  no heat is left out.
- **Solids that touch nothing leading to the board** (an air gap, or only
  line contacts) cannot take part in the heat flow, and are left out. A
  heat-making solid in that state is kept, with a warning: its heat can only
  leave through a convection boundary on the part (`sources_sides`).
- **Faces with poles** (spline caps, zero-length edges) are kept clear of
  the solder. Once cut, Gmsh cannot mesh them.
- **A safety check:** if a solid still loses volume when merged with the
  board, or a face cannot be meshed, the build stops and names the solid.

**Materials.** KiCad library models have no die or leadframe inside. Making
the whole moulded body generate heat with pure mould compound (0.8 W/mK) is
far too pessimistic: about 153 °C instead of 50 °C for a TSSOP-8 at 0.5 W.
Use *IC package body (effective)*, 20 W/mK, which is the default suggestion.
For inductors, the winding makes the copper loss. Give the core its core
loss if it stays in the model.

**Element size.** The default is the part's size / 40, but no larger than
each solid's thickness (2 × volume / area: a wire's radius, a plate's
thickness). Curved faces are refined by curvature, with half the smallest
part size as the floor.

## Memory

Large meshes need a lot of memory. A computer that runs out starts swapping
and can freeze, so the app watches every mesh and solve it starts:
- **Live readout:** while a job runs, the line above the log shows the
  job's memory (all its processes, e.g. Gmsh or ElmerSolver), its peak, and
  how much of the computer's memory is in use.
- **Memory guard:** when the computer's memory in use goes above a limit
  (default **90 %** of the total), the guard either **stops the run** (the
  default) or, with *Above it: warn and keep going*, writes one warning in
  the log, turns the memory line red and lets the run finish. The computer
  then swaps to disk and slows down (a Mac compresses memory first); on Linux
  without swap the system may still end the job. Change the limit, or set 0
  to switch the guard off, under *Settings › Memory and meshing*.
  Saved as `memory_limit_pct` and `memory_guard_action` (`stop` / `warn`) in
  `~/.config/kitherm/settings.json`; `KT_MEMORY_GUARD=warn` for one run.
- **Own solver memory** (*Settings › Memory and meshing › Own solver*): *Direct*
  factors the system with SPARTA (fast; about 5 GB for 1.5 M nodes). *Low
  memory* solves it by conjugate gradients instead, with the same
  temperatures, a quarter to a tenth of the memory and several times the
  time. It uses [pyamg](https://pypi.org/project/pyamg/) when that is
  installed (`pip install pyamg`, about 1.5x faster) and needs nothing extra
  otherwise. Saved as `solver_memory` (`direct` / `lowmem`); `KT_LINEAR` for
  one run. Elmer already solves iteratively, and the air solves of the
  airflow simulation stay direct.
- **Peaks recorded:** every build and solve records its real peak memory
  (`peak_mem` in `model.json` and `case.json`, also printed in the log).

The guard watches jobs started from the app. Command-line runs are not
watched.

Measured peaks, for a feel:

| Model | Meshing | Solving |
|---|---|---|
| 0.34 M tetrahedra (0.07 M nodes) | 0.4 GB | 0.3 GB |
| 0.75 M tetrahedra (0.15 M nodes) | 0.7 GB | 0.6 GB |
| 4.9 M tetrahedra (0.96 M nodes) | 3.3 GB | about 3 GB |

To use less, raise the element sizes (copper and max first), crop the
region, leave out tracks, or pick *Low memory* for the own solver.

Low memory against direct on LibreSolar BMS C1 (1.5 M nodes, one linear
solve, 4-core Linux):

| Own solver | Time | Peak memory |
|---|---|---|
| Direct (SPARTA) | 31 s | 5.4 GB |
| Low memory, with pyamg | 241 s | 1.3 GB |
| Low memory, without pyamg | 352 s | 0.39 GB |

All three gave the same temperatures (within 2e-10 K).

The optional `psutil` package gives more accurate readings, and is needed
for the per-job readout on Windows. Without it, the readings come from the
operating system directly.

## Disk space and clean-up

A solved 4-million-element model takes about 0.8 GB:
- the Gmsh mesh (`model.msh`)
- the Elmer-format mesh (`elmer_mesh/`)
- one result field (VTU) per case

Each case's Elmer mesh is hard-linked to the shared one rather than
copied, so extra cases add little more than their result field.

*Clean up…* (steps 7 and 8) lists what can go, with sizes, and pre-ticks
the safe items. Everything can be made again by meshing or solving. The
small result files are always kept, so the tables stay. Only files inside
the project's `thermal_sim/` folder are ever deleted.

## Blender GPU viewer

`kitherm/blender/` is a Blender 5.0+ add-on that draws the mesh and
the temperatures in the 3D viewport with the GPU. It is adapted from the
mesh view of the Wireless Power Coil EM project. Nothing is added to the
.blend file.

1. Export the mesh: *Export for Blender* in step 7 (Mesh) or 9 (Results), or
   `python -m kitherm blender-export project.thermal.json --case NAME`.
   This writes `thermal_sim/blender/view.npz`.
2. Open it in Blender in one of two ways:
   - **As an add-on:** zip the `kitherm/blender` folder, then
     Preferences › Add-ons › Install from Disk.
   - **Directly:** `blender --python kitherm/blender/__init__.py -- thermal_sim/blender/view.npz`
   The export also writes `coilsim_view.npz` in a generic
   `coilsim-view/1` format (SI units, linear tetrahedra, temperature per
   node) for other mesh viewers; `export_coilsim` in `blender_export.py`
   documents its contents.
3. Use the 3D view sidebar (N), tab **Thermal**:
   - colour by material or temperature, with an automatic or manual range
   - thickness exaggeration
   - surfaces, mesh edges and vias
   - a horizontal cut through any stack-up layer
   - a movable *Thermal Clip* section plane, recomputed live as you drag it
   - opacity and line width

## Troubleshooting

- **"Gmsh is not installed".** KiTherm looks for Gmsh in your setting,
  Homebrew, apt, conda, the Gmsh SDK, the Python it runs on and the other
  Pythons on your PATH (`fetch.py`).
  - Simplest fix: `kitherm setup`. It fetches Gmsh 4.15.2 into
    `~/.cache/kitherm/fetched/`; the start page has a button that does
    the same.
  - With `brew install gmsh`, its `gmsh.py` is found automatically in
    `$(brew --prefix gmsh)/lib`. A Gmsh elsewhere: enter the folder that
    holds `gmsh.py` in *Tool locations*, or set `GMSH_PYTHON`.
  - `kitherm setup` searches again after you install one (where it was found
    is remembered in `~/.cache/kitherm/found.json`).
  - The Homebrew library must match the Python's architecture (arm64 vs
    x86_64).
- **"Gmsh could not mesh the volume".** Usually caused by near-touching
  copper features.
  - The log names the location of any coincident faces.
  - Crop the `region` to the area of interest, try without tracks, or use a
    coarser copper size.
  - Set `KT_DEBUG=1` to get diagnostic files in `thermal_sim/`.
- **"Degenerate 3D element" in the Elmer log.** A flat, zero-volume
  tetrahedron. The mesher re-meshes the volume a different way to remove
  them, and any that remain are reported
  as a warning, not a failure, since they carry no heat. If one persists,
  check the energy balance or change a mesh size slightly and rebuild.
- **The build crashes with "malloc(): …" or "corrupted size" (exit code
  134 / -6) while meshing the volume.** Gmsh's HXT volume mesher corrupted
  its memory in about 2 of 5 runs on the 4-layer buck DC-DC board (Gmsh 4.15.2), even
  single-threaded. The Delaunay mesher is now used first: it meshed the
  same board in 69 s against HXT's 182 s on 4 threads, and HXT is only the
  fallback. If Gmsh still crashes, the UI and the adaptive passes retry
  once with the other mesher, single-threaded; the geometry cache makes the
  retry start meshing within seconds. On the command line, run it again
  (`KT_ALGO3D=hxt` prefers HXT, `KT_THREADS=1` turns threads off).
- **The build crashes (exit code -11) while removing degenerate
  tetrahedra.** This is a native crash inside Gmsh. Older versions of the
  tool called the Netgen optimizer, which crashes with some Gmsh builds;
  update the tool. Set `KT_NETGEN=1` only if your Gmsh's Netgen is known to
  work.
- **Slow builds on large boards.** Crop to a region. Every log line carries
  the elapsed time, so you can see which stage is slow.
- **"The mesh is out of date".** Something that changes the geometry was
  edited after meshing; build the mesh again. Updated versions of the tool
  also rebuild old meshes automatically.

## Files

| File | Purpose |
|---|---|
| `kicad.py` | `.kicad_pcb` reader (stack-up, outline, footprints, pads, zones, tracks, vias); no dependencies |
| `project.py` | Project file format, defaults, material and part presets, validation |
| `model/` | Gmsh geometry, surface groups and mesh: `build()` in `builder.py`, one module per stage (`frame`, `construct`, `surfaces`, `sizes`, `meshing`) and the pieces they build with (`copper`, `kicad_copper`, `vias`, `pads`, `solder`, `parts`, `checks`, `cache`, `keys`) |
| `airbox/` | Forced and still air on the mesh method: settings (`config`), the air box and its mesh (`box`, `airmesh`, `obstacles`, `tiles`), the flow solve (`airsolve`), the quick, one-way and frozen methods (`quick`, `oneway`, `frozen`) and the board <-> air loop (`loop`, `casemesh`) |
| `via_cell.py` | 2D axisymmetric via cells: per-via-type conductivity (via model auto / 2d), block k_z, cache |
| `current/` | Current in the copper: the project's currents (`spec`), one net's copper (`copper`), the electrical solve (`sheet`), the tables of `kitherm current` (`run`), the loss as heat in the thermal runs (`heat`), the pictures per layer and Check copper (`view`) |
| `elmer.py` | Elmer case writer, Elmer discovery and runner |
| `settings.py` | Your settings (`~/.config/kitherm/settings.json`) and the experimental-feature switches; standard library only |
| `adapt.py` | Adaptive mesh: error estimate, sizes for the next pass, pass loop |
| `results.py` | VTU reader, per-source results, heat balance, maps and sections |
| `analysis.py` | Results step > Analysis: coupling matrix and what-if, sweep, profiles, component temperatures, comparison, heat paths |
| `report.py` | PNG plots and report.pdf of a case and its analyses (matplotlib, optional) |
| `models3d.py` | Component body sizes from the 3D models (path variables, STEP via Gmsh, WRL, optional embedded models, cache) |
| `parts3d/` | STEP part models: finding the file (`find`), solids and colour split (`shapes`), the die (`die`), contact checks (`touching`), suggestions (`suggestions`), viewer tessellation (`analyse`, cached in `~/.cache/kitherm/parts`), placement (`place`), a project's parts (`board`) |
| `preview.py` | Mesh preview images painted with numpy (PNG via zlib): top, bottom, each layer, sections, via overlay |
| `cleanup.py` | Lists and deletes large simulation files (only inside `thermal_sim/`) |
| `blender_export.py` | Writes `view.npz` (mesh, bodies, layers, vias, temperatures) for the Blender viewer |
| `blender/` | Blender 5+ add-on: `view_core.py` (numpy, testable without Blender) and `__init__.py` (GPU drawing, panel) |
| `gmsh_loader.py` | Finds the Gmsh Python API (pip, Homebrew, SDK, or a configured folder) |
| `server/` | Local web server (`handler`, endpoints in `api_app`, `api_run`, `api_views`) and background job runner (`jobs`) |
| `web/` | The UI (plain HTML/JS/CSS, no build step); `web/view3d.js` holds the 3D views, built on three.js 0.160.1 (MIT), which is kept in `web/vendor/` so the UI works offline |
| `__main__.py` | Command line |
