# Current in copper against measurements and IPC-2152

Does KiTherm get the temperature of copper that heats itself right? Three
checks: a **measured board** with a via in the middle of a track (Brooks and
Adam), the **IPC-2152 charts** for tracks on their own, and the **buck
example** at a rising output current, mesh against voxel.

- **Wide track (200mil), measured:** within 1K at the track and the via.
- **IPC-2152, 16 tracks:** within 0.8K up to a 30K rise, 2 to 4K above the
  charts' fit at 60K.
- **Narrow track (27mil), measured:** KiTherm reads the rise 17 to 25% high.
  The IPC-2152 fit reads this track 15 to 27% high too.
- **FR4's in-plane conductivity decides a lone narrow track.** Set it to 0.5
  to 0.7W/mK there: the default, 0.3W/mK, reads twice the measured rise.

![Top of the measured board: the 27mil track at 6.65A and the 200mil track at 8.55A, with the two places measured](via_maps.png)

*The measured board in KiTherm (mesh). The current enters at the left, on
top, and goes through the 10mil via to the bottom.*

## 1. The measured board

J. Adam and D. Brooks,
[TRM Case Study No. 2](https://www.adam-research.de/pdfs/TRM_CaseStudy2.pdf)
(2016), also in
[PCD&F, January 2016](https://www.pcdandf.com/pcdesign/index.php/magazine/10604-thermal-modeling-1602).

- **Board:** 165 × 53mm, 1.52mm FR4. Copper 2.1mil on top and 2.9mil at the
  bottom, as the authors measured it.
- **Tracks:** 27mil and 200mil wide, each with one 10mil via halfway.
- **Measured:** thermocouples on the via, and on the top track two thirds of
  the way to it. Still air at 25°C.
- **FR4:** 0.679W/mK along the board, 0.512W/mK through it, measured for the
  authors.
- **KiTherm:** natural convection and radiation (ε 0.9), via plating 35µm.

![Track and via temperatures: measured, the authors' simulation, KiTherm mesh and voxel](via_points.png)

| Track | Current | Place | Measured | TRM (authors) | KiTherm mesh | KiTherm voxel | Mesh − measured | Voxel − measured |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 27mil | 4.75A | track | 66.0°C | 72°C | 73.6°C | 76.4°C | +7.6K (+19%) | +10.4K (+25%) |
| 27mil | 4.75A | via | 64.5°C | 70°C | 71.6°C | 73.9°C | +7.1K (+18%) | +9.4K (+24%) |
| 27mil | 6.65A | track | 114.0°C | 118°C | 129.5°C | 136.4°C | +15.5K (+17%) | +22.4K (+25%) |
| 27mil | 6.65A | via | 109.0°C | 112°C | 124.6°C | 130.3°C | +15.6K (+19%) | +21.3K (+25%) |
| 200mil | 4.75A | track | 30.5°C | 30°C | 29.7°C | 29.9°C | −0.8K (−14%) | −0.6K (−10%) |
| 200mil | 4.75A | via | 31.5°C | 31°C | 31.0°C | 31.2°C | −0.5K (−8%) | −0.3K (−4%) |
| 200mil | 8.55A | track | 40.5°C | 40°C | 39.8°C | 40.4°C | −0.7K (−5%) | −0.1K (−0%) |
| 200mil | 8.55A | via | 44.5°C | 45°C | 44.1°C | 44.9°C | −0.4K (−2%) | +0.4K (+2%) |

*Percent of the measured rise above 25°C. Voxel cells 0.2mm.*

- **The via runs no hotter than its track** when the track is narrow, and a
  few kelvin hotter when it is wide: KiTherm shows both, as measured.
- **The narrow track reads hot.** What we can say about it:
  - The fit of the IPC-2152 charts gives 77°C and 127°C for this width,
    thickness and current: KiTherm agrees with the charts, and this
    measurement is cooler than both.
  - KiTherm uses one convection coefficient for the whole side of the board.
    A narrow hot track sheds heat better than the average; the authors point
    out the same effect in their simulation.
  - A small error in width or thickness counts for much here: the rise goes
    with about 1/(width × thickness).
- **Plating** of 25µm instead of 35µm: the vias run 0.7 to 5.5K hotter.
- **Bare copper** (ε 0.1 on the copper): 0.4 to 2.7K hotter.

### FR4's in-plane conductivity

Glass cloth conducts along the board, so FR4 is better in-plane than through.

| FR4 (in-plane / through) | 27mil, 4.75A | 27mil, 6.65A | 200mil, 4.75A | 200mil, 8.55A |
| --- | --- | --- | --- | --- |
| Measured, on the track | 66.0°C | 114.0°C | 30.5°C | 40.5°C |
| 0.679 / 0.512W/mK, as measured | 73.6°C | 129.5°C | 29.7°C | 39.8°C |
| 0.679 / 0.3W/mK | 77.5°C | 139.8°C | 29.8°C | 40.1°C |
| 0.3 / 0.3W/mK, KiTherm's default | 103.6°C | 203.1°C | 31.3°C | 44.6°C |

- A wide track or a plane barely notices: its heat goes straight through.
- A lone narrow track spreads its heat sideways through the laminate.
- Set it in *Materials & geometry*, *in-plane* (`materials.dielectric_k_inplane`).

## 2. IPC-2152 tracks

- **Board:** the IPC-TM-650
  [2.5.4.1A](https://www.electronics.org/sites/default/files/test_methods_docs/2.5.4.1a.pdf)
  test board the charts come from: 366 × 142mm, 1.78mm polyimide
  (0.543W/mK), hanging upright in still air.
- **Tracks:** 25, 50, 75 and 100mil, 305mm long, one with current at a time.
- **Rise:** the mean over the middle 152mm, as the method takes it.
- **Reference:** Brooks and Adam's
  [fit of the charts](https://mathscinotes.com/wp-content/uploads/2016/06/pcbtempr.pdf)
  (2015), ΔT = 215.3 · I² · W^−1.15 · Th^−1 (mil). The charts are not free to
  copy.

![Rise against current for 2oz and 3oz copper: the fit as lines, KiTherm as marks](ipc_tracks.png)

| Copper | Track | Fit 10K | Fit 30K | Fit 60K |
| --- | --- | --- | --- | --- |
| 2oz | 25mil | 2.27A: 10.0K (0.0K) | 3.93A: 30.4K (+0.4K) | 5.55A: 64.0K (+4.1K) |
| 2oz | 50mil | 3.38A: 10.1K (+0.1K) | 5.85A: 30.6K (+0.6K) | 8.27A: 64.0K (+4.0K) |
| 2oz | 75mil | 4.26A: 10.1K (+0.1K) | 7.39A: 30.4K (+0.3K) | 10.45A: 63.0K (+3.0K) |
| 2oz | 100mil | 5.03A: 10.0K (0.0K) | 8.72A: 29.9K (−0.1K) | 12.33A: 61.6K (+1.6K) |
| 3oz | 25mil | – | 4.81A: 30.5K (+0.5K) | – |
| 3oz | 50mil | – | 7.17A: 30.8K (+0.7K) | – |
| 3oz | 75mil | – | 9.05A: 30.5K (+0.5K) | – |
| 3oz | 100mil | – | 10.67A: 29.9K (0.0K) | – |

*KiTherm's rise (mesh) and its gap to the fit, at the current where the fit
gives 10, 30 and 60K.*

- **At 60K KiTherm is above the fit.** One reason: copper's resistance rises
  with temperature, which a pure I² does not follow.
- **Voxel method** (automatic cells, 0.5mm): 1.2K and 1.9K above the fit at 30K.

## 3. The buck example at a rising current

`examples/buck_dcdc` (4 layers, 2oz) in still air. The parts' losses stay as
they are (3.5W), so what changes is the copper's own heat. The input takes a
quarter of the output current, plus its ripple.

![What the copper's heat adds to each part, and the copper loss, from 0 to 30A](buck_current.png)

| Output | Copper loss (mesh / voxel) | Q2 | Q1 | L4 | U1 |
| --- | --- | --- | --- | --- | --- |
| 0A | 0 | 88.5°C / 90.4°C | 81.5°C / 82.1°C | 79.0°C / 79.9°C | 73.4°C / 74.9°C |
| 10A | 0.083W / 0.083W | +0.9K / +0.9K | +0.8K / +0.9K | +0.9K / +0.9K | +0.7K / +0.7K |
| 20A | 0.335W / 0.336W | +3.5K / +3.6K | +3.4K / +3.5K | +3.7K / +3.8K | +2.9K / +3.0K |
| 30A | 0.766W / 0.768W | +7.9K / +8.1K | +7.8K / +7.9K | +8.4K / +8.6K | +6.6K / +6.7K |

*First row: Tmax without current, mesh / voxel. Below: what the copper's heat
adds.*

- **The methods agree within 0.21K** on what the current adds, and within 0.4%
  on the loss.
- Their absolute temperatures differ by up to 2K at Q2, and nearly all of that
  is there without any current.
- **At 10A the copper adds under 1K; at 30A, 6.6 to 8.6K.** The loss goes with
  the square of the current.

## The mesh along tracks

![Cut through the 27mil track: a few large elements under it before, small ones along its edges now](mesh_cut.png)

The first runs of this study read lone narrow tracks too cool with the mesh
method. Most of the rise is in the laminate within a few track widths, and the
elements there were too large. KiTherm now makes them 0.2 × the track's width
along the edges of tracks with a current.

- **Exact case** (a 0.7mm track on a slab over a cold plate, a conformal
  map; `tests/test_copper_heat.py`): 40% low before, 12% now. Voxel cells of
  0.1mm: 4% low.
- **The measured board** (27mil, 4.75A): 67.8°C before, 73.6°C now, 74.3°C
  with elements half that size, 76.4°C with the voxel method (0.2mm cells).
- The old 67.8°C was closer to the 66°C measured, by two errors cancelling.

## Limits

- One measured board. Its narrow track is not explained to the last kelvin.
- The IPC-2152 boards are compared through a fit, not the charts themselves.
- The buck has no current measurement: that part compares the two methods.
- DC only: skin and proximity effects are left out.

## Run it

```bash
python case_studies/current_in_copper/make_boards.py
python case_studies/current_in_copper/study.py via       # 3min
python case_studies/current_in_copper/study.py ipc       # 5min
python case_studies/current_in_copper/study.py buck      # 25min, mesh
python case_studies/current_in_copper/study.py via --method voxel --only paper --mesh '{"cell": 0.2}' --tag _c02
python case_studies/current_in_copper/study.py via --only paper --mesh '{"track_edges": false}' --tag _before
python case_studies/current_in_copper/study.py via --only paper --extra '{"plating": 0.025}' --tag _plating25
python case_studies/current_in_copper/study.py via --only paper --extra '{"eps_cu": 0.1}' --tag _barecu
python case_studies/current_in_copper/study.py buck --method voxel
python case_studies/current_in_copper/tools/figures.py
python case_studies/current_in_copper/slides.py          # the deck
```

Every result is in `study_results.json`. The voxel runs here used the CPU
stand-in for the GPU (`KITHERM_VOXEL_BACKEND=shim`).
