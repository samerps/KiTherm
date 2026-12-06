# KiTherm videos: the plan

Tick a video when it's published, and add new ones as the tool grows.

Every video follows the house voice and pacing in [`voice.json`](voice.json) (see [`README.md`](README.md)). Voice samples are checked before a whole video is voiced.

There are two formats:
- **Short:** 1–2 min, one feature, starting from a saved setup so there's no waiting.
- **Walkthrough:** 3–5 min, a full case from the board to the results.

## Done

- [x] **Quick start** (2:50): the buck DC-DC board on a cold plate, with the basic minimum settings. [YouTube](https://youtu.be/mEjBIi8OUYw) · [`quickstart/`](quickstart/)

## Next, in this order

1. [ ] **Heat sources, the die and 3D part models** (walkthrough, `buck_dcdc`: Q2 and L4)
   - The heat source card: the source types (bare die, SMD package, exposed pad), the die size, and the die-attach and solder layers. How Tmax changes from package to die.
   - Step 3, Part models: load the real STEP model, then choose which solids make heat (the winding, the IC body) and which only carry it.
   - The solder under the pads, and per-solid temperatures in the results.
2. [ ] **Vias and thermal vias** (short, `buck_dcdc`)
   - *Auto* mode, the plating and fill, and thermal vias in pads with the calibrated k.
   - A cross-section through a via field.
3. [ ] **Natural convection, still air** (short, `buck_dcdc`)
   - Change the quick start's cold plate to natural convection with radiation, on a horizontal board.
   - The h map from the correlations, and Q2's still-air temperature.
4. [ ] **Heatsink on a part** (short, `buck_dcdc` or `mhz_inverter`)
   - A fixed-temperature heatsink on the part's top, behind a TIM or gap pad.
   - Compared with no heatsink.
5. [ ] **Geometry and stack-up** (short, `buck_dcdc`)
   - The stack-up from the board file, compared with edited thicknesses.
   - Layer materials and conductivities, and the copper features (pours, tracks, pads).
   - How the copper weight changes Tmax.
6. [ ] **Larger boards: chosen nets, power nets and cropping** (walkthrough)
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

## Documentation home

When KiTherm gets a documentation site (GitHub Pages or the wiki), the videos get a page there. This checklist then moves to that page, or is linked from it.
