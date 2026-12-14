# Docs to-do

What the documentation still needs. The rule for every item: **show, don't
tell**. A cropped screenshot with numbered marks, a result picture or a short
clip first, and only the words the picture can't carry. Screenshots are
retaken with `manual/tools/ui_shots.py` (see [Writing the docs](writing-docs.md#screenshots-of-the-app)).

Tick an item off in the PR that does it. When the list is empty, remove the
"under construction" bar (`manual/overrides/main.html`).

## Done

- [x] A simpler site, after the Blender and Altium manuals: one sidebar on
      the left, no top tabs or right-hand column, a white header, and a home
      page of picture cards; a wider sidebar with clear sections (style A).
- [x] Annotated screenshots for every step (Board to Results).
- [x] Boundary conditions: the fan card, *Settings › Experimental features*,
      the h map, *Where the heat leaves*, the air mesh and the air in
      Results › 3D (MHz inverter pictures).
- [x] Results: cross-section, h map and *Heat paths* screenshots.
- [x] Examples › MHz inverter: still air and fan, temperature and air speed,
      and its air mesh.
- [x] Reference › The model: the exploded stack-up.
- [x] Reference › Real 3D part models: U1's STEP model, inside and out.
- [x] Reference › Own solver: Elmer against our solver, field and section.
- [x] The voxel method on the step pages: *Board › Method*, the Voxel grid
      step (sizes, planes, section, air grid), the fan on a voxel project,
      *Solve* and a voxel case in *Results*; the README's *Two ways to
      solve*.

## To do

### Steps (the pages most people read)

- [ ] **Boundary conditions** is about 5,000 words on one page. Split it:
      the step itself (presets, surfaces, one picture per preset), then
      sub-pages for *Natural convection*, *Airflow around the board* and
      *Cold plate and heatsink*. Move the measured tables to the case studies
      they come from and link them.
- [ ] **Boundary conditions:** a screenshot of each preset filled in (cold
      plate under the board, heatsink on the components), with the surface
      diagram.
- [ ] **Mesh** (1,500 words): a picture of a mesh that is too coarse next to
      one that is right (section through Q2), and the log while it builds.
- [ ] **Solve:** the log during a run, with the natural-h iterations marked.
- [ ] **Results:** *Line profiles*, *Component temperatures* and *Compare
      cases* each get a screenshot; the PDF report gets a thumbnail of its
      first page.
- [ ] **Part models:** *Split by colour* before and after (one lead picked out).
- [ ] **Vias:** a picture of the three via models side by side (area formula,
      2D cell, dense array as one block).
- [ ] **Heat sources:** a bare die against a package source, in section.
- [ ] Put the finished videos (quick start, heat sources) at the top of the
      steps they cover, as MP4 with a poster frame (`manual/assets/media/`).

### Getting started

- [ ] **Installation** (2,100 words, no pictures): the tool check at the
      bottom left of the app (what ✓ and × mean), and *Settings › Tool
      locations* with the fields to fill marked. Fold the per-platform detail
      into tabs.
- [ ] **What you need:** one picture of the pipeline: KiCad board → Gmsh mesh
      → solver → temperatures.
- [ ] **Starting KiTherm:** the first screen after `kitherm`, with the file
      picker.

### Reference

- [ ] **Command line:** one short example run (`kitherm run --quiet`) with
      its output, and `--json` piped into a script.
- [ ] **Files:** a tree of a project folder (`thermal_sim/`, cases, mesh)
      drawn as a picture, not prose.
- [ ] **Troubleshooting:** each common message as it appears in the log,
      with the fix next to it.
- [ ] **Memory, Disk space:** the memory guard's warning and *Clean up…*.
- [ ] **Blender GPU viewer:** a rendered frame.

### Case studies and background

- [ ] Index pages with no picture: *attach pads check*, *coupling and
      radiation*, *natural check*. One headline figure each (from the deck).
- [ ] **Background › Videos:** a poster frame per video, linking to it.
- [ ] **Background › Summary:** the at-a-glance picture.

### Site

- [ ] A *Glossary* (h, θJA, Rth, tile, round, saved h) linked from the steps.
- [ ] Check the PDF of the whole manual after each batch of pictures (size,
      page breaks).
