# KiTherm videos: the plan

Tick a video when it's published, and add new ones as the tool grows.

**No mp4 in the repository:** finished videos go on YouTube; drafts and renders stay outside Git (`.gitignore` ignores every `*.mp4`). Commit the scripts, `story.py`, subtitles and pictures that make a video, and link the YouTube upload.

Every voiced video follows the house voice and pacing in [`voice.json`](voice.json) (see [`README.md`](README.md)). Voice samples are checked before a whole video is voiced.

There are three formats:
- **Spot:** under a minute, no voice (music and UI sounds), the app's own cards on a light canvas with serif captions ([`step_spot/STYLE.md`](step_spot/STYLE.md)). Rendered 16:9 for YouTube and 4:5 for LinkedIn and Instagram from one stage. For first contact: what KiTherm is, or one finding.
- **Short:** 1–2 min, one feature, starting from a saved setup so there's no waiting.
- **Walkthrough:** 3–5 min, a full case from the board to the results.

## Done

- [x] **KiTherm in under a minute** (spot, 0:55, 16:9 and 4:5): the board, the layers in 3D, heat sources, vias, cooling, the mesh and the solve, ending on the K/W table and the 3D temperature. The overview to show first: the YouTube channel trailer and the top of the docs home and README. YouTube: to upload · [`step_spot/`](step_spot/)
- [x] **KiTherm 0.4.0: introducing the voxel-based solver** (spot, 0:50, 16:9 and 4:5): mesh and voxel side by side on one section, the cell grid, the MOSFET section, the GPU solve (8.5 vs 8.1 K/W), 7 to 17× faster, 30 measured boards, the other 0.4.0 features. Release video for 0.4.0. [YouTube](https://youtu.be/qjmqAy0KI-M) · [`release_040/`](release_040/)

- [x] **Quick start** (2:50): the buck DC-DC board on a cold plate, with the basic minimum settings. [YouTube](https://youtu.be/mEjBIi8OUYw) · [`quickstart/`](quickstart/)
- [x] **Heat sources, the die and 3D part models** (2:56): the heat source card, then Q2 and L4 from their STEP models (split by colour, suggested roles, a die inside Q2), compared with the quick start's boxes. [YouTube](https://youtu.be/zeEdL-ep4wY) · [`heatsources/`](heatsources/)
- [x] **Modelling vias** (4:46): one solid prism per via and two ways to find its k (area formula, 2D cell, Auto), plating and fill, then plated, no vias and copper-filled compared, with a cross-section through Q2. [YouTube](https://youtu.be/AF-ohvBx88g) · [`vias/`](vias/)

## Next, in this order

1. [ ] **Natural convection, still air** (short, `buck_dcdc`)
   - Change the quick start's cold plate to natural convection with radiation, on a horizontal board.
   - The h map from the correlations, and Q2's still-air temperature.
2. [ ] **Heatsink on a part** (short, `buck_dcdc` or `mhz_inverter`)
   - A fixed-temperature heatsink on the part's top, behind a TIM or gap pad.
   - Compared with no heatsink.
3. [ ] **Geometry and stack-up** (short, `buck_dcdc`)
   - The stack-up from the board file, compared with edited thicknesses.
   - Layer materials and conductivities, and the copper features (pours, tracks, pads).
   - How the copper weight changes Tmax.
4. [ ] **Larger boards: chosen nets, power nets and cropping** (walkthrough)
   - Board: a larger public board (LibreSolar BMS C1, CERN-OHL-W 2.0) or `mhz_inverter`.
   - Model only the chosen nets or the power nets, then crop the board to a region around the hot parts.
   - Compare the mesh size, the run times and Tmax with the whole board and all nets.

## Later

- [ ] **Airflow, the quick way** (short, `mhz_inverter`): a fan with a flat-plate h and one solve, compared with still air.
- [ ] **Airflow, the airflow simulation** (walkthrough, `mhz_inverter`): the air mesh, the warm wake behind the parts, buoyancy in still air, and the saved h.
- [ ] **Coupling matrix and what-if table** (short): one solve per source, then any powers, instantly.
- [ ] **Parameter sweep** (short): one setting over a list of values, with each part's Tmax plotted.
- [ ] **Thermal network** (short): the junction → case → solder → PCB → ambient ladder for each source, like a datasheet's.
- [ ] **Results tour and the PDF report** (short):
  - line profiles and the temperature under each part;
  - comparing two cases (a difference map) and the heat paths;
  - the PDF report, and the ParaView and Blender export.
- [ ] **Validation against measurements** (narrated slides): [`natural_check`](../../case_studies/natural_check) and a datasheet case.

## Ideas

Add new video ideas here as the tool grows.

- [ ] **One-question spots** (4:5, 20–30 s, the spot style): one finding each, e.g. "Do thermal vias matter?" (the vias LinkedIn short redone in this style), copper weight, a heatsink, airflow. Each new short above can get one as its trailer.

## Documentation home

When KiTherm gets a documentation site (GitHub Pages or the wiki), the videos get a page there. This checklist then moves to that page, or is linked from it.
