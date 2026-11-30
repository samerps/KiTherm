# Via model validation

How accurate is kitherm's via model? The model: each via / plated hole
is a solid 8-sided prism of drill area, with conductivity
k_eff = (k_Cu·A_barrel + k_fill·A_core) / A_drill, fused with the copper
planes it crosses.

Here it is compared with a detailed plated barrel in unit cells solved with
Elmer, with the closed-form formulas used in app notes, and with what
published data could be found. Slides: [via_validation_slides.pdf](via_validation_slides.pdf).

## Result

Our model against the detailed barrel, across drill 0.2–0.6 mm, plating
15–35 µm, pitch 0.8–2.5 mm, 0.8 / 1.6 mm boards, 1 / 2 oz planes, open /
epoxy / copper fill, and 2 / 4 / 6 copper planes:

| | Fine mesh: 18–107 k tets per cell (modelling error) | Coarse mesh: 0.35 mm, 2–5 k tets per cell |
|---|---|---|
| Through the board (R of a via cell) | +0.7 … +2.5 % | −0.2 … −3.7 % |
| Sideways past a row of vias (in-plane conductance) | +0.1 … +2.0 % | +0.8 … +9.4 % |

At the five board studies' own via geometries: through the board +1.0 … +2.2 %
(fine) and −0.4 … −6.7 % (production); sideways +0.3 … +3.4 % and
+1.7 … +10.8 %. The largest production-mesh errors are at the EPC90153
in-pad vias (0.198 mm at 0.46 mm pitch, six thin planes).

The closed-form formulas, by comparison:
- **L / (k·A_barrel):** −0.3 … +17 % for open or epoxy-filled vias, too
  high at wide pitch. It ignores the fill.
- **Parallel "via block" conductivity (onsemi AND8432 Eq. 1):** 3–14 % low.

No change to the via model is needed. The fine-mesh error is the
constriction where heat enters the k_eff prism from the thin planes.

## Every case

`R` is the resistance of one via cell through the board, with 1 W into a
50 µm solder pad on top and the bottom at a fixed temperature. Errors are
against the reference.

| Case | R ref K/W | Ours, fine | Ours, coarse | Parallel formula | L/(k·A) | Via's share of the heat | In-plane, ours fine | In-plane, ours coarse |
|---|---|---|---|---|---|---|---|---|
| baseline | 182.6 | 185.0 (+1.3 %) | 180.4 (−1.2 %) | 173.4 | 186.1 | 97 % | +0.6 % | +5.2 % |
| drill 0.2 | 280.2 | 282.2 (+0.7 %) | 278.0 (−0.8 %) | 266.6 | 292.5 | 95 % | +0.3 % | +3.3 % |
| drill 0.45 | 119.7 | 121.7 (+1.7 %) | 119.4 (−0.2 %) | 114.1 | 120.4 | 98 % | +1.0 % | +7.6 % |
| drill 0.6 | 89.3 | 90.0 (+0.8 %) | 89.0 (−0.3 %) | 85.2 | 89.0 | 99 % | +2.0 % | +9.4 % |
| plating 15 µm | 282.9 | 286.8 (+1.4 %) | 280.4 (−0.9 %) | 273.1 | 299.3 | 95 % | +0.7 % | +5.2 % |
| plating 35 µm | 138.6 | 140.3 (+1.2 %) | 136.7 (−1.4 %) | 129.9 | 138.0 | 97 % | +0.4 % | +5.0 % |
| pitch 0.8 | 183.9 | 186.1 (+1.2 %) | 181.4 (−1.4 %) | 176.1 | 186.1 | 98 % | +0.9 % | +6.0 % |
| pitch 1.5 | 177.2 | 179.6 (+1.3 %) | 175.1 (−1.2 %) | 165.9 | 186.1 | 92 % | +0.3 % | +2.2 % |
| pitch 2.5 | 158.4 | 160.3 (+1.2 %) | 157.4 (−0.6 %) | 146.6 | 186.1 | 81 % | +0.1 % | +0.8 % |
| board 0.8 mm | 92.5 | 94.8 (+2.5 %) | 91.6 (−1.0 %) | 83.3 | 93.1 | 96 % | +0.6 % | +4.0 % |
| planes 70 µm | 173.5 | 175.8 (+1.3 %) | 172.0 (−0.9 %) | 165.7 | 186.1 | 97 % | +1.2 % | +3.6 % |
| fill epoxy (k 0.25) | 182.4 | 184.7 (+1.3 %) | 180.2 (−1.2 %) | 173.2 | 186.1 | 97 % | +0.6 % | +5.2 % |
| fill epoxy (k 3) | 179.8 | 182.1 (+1.3 %) | 177.6 (−1.2 %) | 170.6 | 186.1 | 97 % | +0.5 % | +5.2 % |
| fill copper | 63.5 | 63.1 (−0.7 %) | 61.2 (−3.7 %) | 54.9 | (no fill) | 99 % | +0.5 % | +4.4 % |
| 4 copper planes | 180.0 | 182.5 (+1.4 %) | 176.4 (−2.0 %) | 165.7 | 186.1 | 97 % | +0.6 % | +4.2 % |
| 6 copper planes | 177.4 | 180.0 (+1.5 %) | 172.1 (−3.0 %) | 158.0 | 186.1 | 97 % | +1.4 % | +5.3 % |

Baseline: 0.3 mm drill, 25 µm plating, 1.0 mm pitch, 1.6 mm FR4 (k 0.3),
35 µm planes, open hole.

![error through the board](err_through_plane.png)
![fill and planes](err_fill_planes.png)
![all cases against the formulas](R_all_cases.png)
![in-plane](err_in_plane.png)

## How it was done

- **Cells** (`cells.py`, built with Gmsh OCC directly, solved with the
  pipeline's Elmer runner):
  - **z cell:** one via of an infinite via field (p × p, adiabatic sides).
    1 W goes into a 50 µm solder pad (k 58) on top, with the bottom at a
    fixed temperature. R = (mean T on top − T bottom) / 1 W.
  - **x cell:** three vias in a 3p × p strip. The ends are held at T + 1 K
    and T. G = Q / 1 K.
- **Models:**
  - **Reference:** the annular barrel and the core (air, epoxy or copper),
    with the planes cut at the drill and fused with the barrel. The mesh is
    graded to plating / 2 at the barrel: 581 k tets for the baseline z cell.
  - **Ours, fine:** the 8-sided prism with the pipeline's own `via_k_eff`, on
    a similarly fine mesh.
  - **Ours, coarse:** the same prism at 0.35 mm elements (the 4-layer buck DC-DC board's size
    near heat sources).
- **Checks:**
  - **Reference mesh:** at 0.7× the element sizes (1.6 M tets) the
    baseline moves from 182.63 to 182.78 K/W (+0.08 %).
  - **Heat balance:** heat out equals heat in, every cell.
  - **Isothermal planes** (k_plane = 10⁶): the reference gives 174.7 K/W
    against the closed form 173.2 (+0.8 %). In the closed form, the via
    conducts across the FR4 only, in parallel with the FR4 beside it, plus
    the pad.
- **A pitfall:** a first version applied the 1 W across the open hole as
  well, and the hot air column made the top about 40 % hotter. Real vias
  sit under a soldered pad, hence the pad on every z cell.

## Board level: GN005, ThinPAK 8x8, AN50019, EPC90153 and AN-1520

Five board-level studies in this repo compare whole boards with a published
reference:
- [../gn005_gs66508p](../gn005_gs66508p): GaN Systems GN005, a simulation.
- [../infineon_thinpak8x8](../infineon_thinpak8x8): Infineon
  AN_201708_PL52_023, a measurement.
- [../nexperia_an50019](../nexperia_an50019): Nexperia AN50019, a
  measurement (LFPAK56, cold plate).
- [../../docs/epc2619_halfbridge](../../docs/epc2619_halfbridge): EPC, PCIM Asia 2024, a
  simulation (two EPC2619 on the EPC90153 board, still air). The EPC90153 boards
  are EPC's design files and are not in the repository, so `studies.py`
  keeps these rows as stored results and does not re-run them.
- [../ti_an1520_htssop](../ti_an1520_htssop): TI AN-1520, a measurement
  (LM2652 28-lead e-TSSOP on 4-layer buck DC-DC boards, still air).

`studies.py` solves their boards again with other via inputs: plating, and
copper fill. Only the material changes, so each board keeps one mesh.
`cells.py` adds unit cells at their exact via geometry. The baselines
reproduce the studies: ThinPAK V1 18.44 and V6 9.57 (study 18.4 / 9.6),
GN005 L1 5.52 and L8 2.71, AN50019 LFPAK56 2-layer 4.76 (study 4.75),
EPC90153 6-layer 43.16 and 4-layer 46.48 K/W (study 43.15 / 46.49), AN-1520
Real#2 21.72 and modified JEDEC 30.79 °C/W (study 21.73 / 30.79).

**Our prism at the studies' via geometry**, against the detailed barrel:

| Case | Through the board, fine | Coarse | Sideways, fine | Coarse |
|---|---|---|---|---|
| GN005: 0.64 mm pitch, 2 oz, 2 layers | +1.0 % | −0.9 % | +3.0 % | +8.7 % |
| GN005 with 12.5 µm plating | +1.5 % | −0.4 % | +2.9 % | +8.0 % |
| ThinPAK outer matrix: 1.5 mm, 1 oz, 4 layers | +1.4 % | −2.6 % | +0.3 % | +1.7 % |
| ThinPAK dense matrix: 0.75 mm, 1 oz, 4 layers | +1.2 % | −2.0 % | +1.1 % | +7.3 % |
| AN50019: 0.3 mm on 1.2 mm, 2 oz, 2 layers | +1.3 % | −0.8 % | +0.8 % | +2.5 % |
| AN50019: 0.3 mm on 1.2 mm, 2 oz, 4 layers | +2.0 % | −2.8 % | +0.9 % | +2.3 % |
| EPC90153 in-pad: 0.198 mm on 0.46 mm, 20 µm, epoxy fill, 6 × 2 oz | +2.2 % | −6.7 % | +3.4 % | +9.3 % |
| EPC90153 in-pad, 4 × 2 oz | +1.5 % | −3.3 % | +2.6 % | +10.8 % |
| AN-1520 pad vias: 0.2 mm on 0.95 mm, 25 µm, 4 layers | +1.3 % | −3.2 % | +0.5 % | +2.7 % |

![unit cells at the study geometry](study_cells.png)

**GN005 (simulated).** Our R_PCB is 0.48–0.56× GN005's with nominal vias.
Halving the plating to 12.5 µm gives a near-constant 0.87–0.88× and the same
shape: layout 1 / layout 8 is 2.40, against GN005's 2.37. GN005's
simulation behaves as if its vias conduct about half as well as a 25 µm
barrel. Our via simplification is within about 1 % there, so that factor is
in the reference's via modelling or its inputs, not ours.

| Layout (vias) | GN005 R_PCB | Ours, 25 µm | Ours, 12.5 µm |
|---|---|---|---|
| L1 (30) | 11.54 | 5.52 (0.48×) | 10.13 (0.88×) |
| L5 (116) | 5.13 | 2.80 (0.55×) | 4.49 (0.87×) |
| L8 (200) | 4.87 | 2.71 (0.56×) | 4.22 (0.87×) |

![GN005](study_gn005.png)

**ThinPAK 8x8 (measured).** With nominal empty vias, the dense 0.75 mm
variants are within or near the error bars, and the 1.5 mm ones read high.
Better vias (35 or 50 µm plating, copper fill) bring the sparse variants
down, but push the dense ones below the measurement. No single via
conductance fits all ten. Even copper-filled vias leave V1 at 12.3 against
the measured 10.8. The rest lies outside the vias: copper weight, inner
planes, the TIM. The ThinPAK study's 2 oz case moves V6 from 9.6 to 7.9.

| Variant | Measured | Empty, 25 µm | 35 µm | 50 µm | Copper-filled |
|---|---|---|---|---|---|
| V1 (15 @ 1.5) | 10.8 ± 1.4 | 18.44 | 16.29 | 14.60 | 12.32 |
| V3 (45 @ 1.5) | 6.9 ± 1.0 | 10.91 | 9.91 | 9.10 | 7.93 |
| V6 (120 @ 1.5) | 5.7 ± 1.5 | 9.57 | 8.81 | 8.16 | 7.20 |
| V7 (153 @ 0.75) | 7.4 ± 0.7 | 7.54 | 7.11 | 6.77 | 6.28 |
| V10 (435 @ 0.75) | 6.2 ± 0.3 | 6.81 | 6.43 | 6.12 | 5.67 |

Rth in K/W, package top to heatsink.

![ThinPAK](study_thinpak.png)

**AN50019 (measured).** LFPAK56 on 2- and 4-layer FR4, on the cold plate.
The note does not say whether its 1.2 mm via array continues under the drain
tab, so both layouts are solved. With vias under the tab the model is far
below the measurement, and better vias widen the gap. Without them it is
close for every via input: the gap is the layout under the package, not the
via model.

| Board | Measured | Empty, 25 µm | 35 µm | Copper-filled |
|---|---|---|---|---|
| 2-layer, vias under tab | 7.4 | 4.76 | 4.24 | 3.06 |
| 2-layer, none under tab | 7.4 | 7.65 | 7.32 | 6.52 |
| 4-layer, vias under tab | 5.6 | 3.95 | 3.54 | 2.62 |
| 4-layer, none under tab | 5.6 | 6.90 | 6.63 | 6.01 |

Rth(j-amb) in K/W.

![AN50019](study_an50019.png)

**EPC90153 (simulated).** Two EPC2619 at 1 W each, as built, in still air.
The in-pad vias are small (0.198 mm, 20 µm, type VII epoxy fill) and the
board has six (or four) 2 oz planes, so the via inputs hardly matter: 25 µm
plating −1 %, epoxy fill 0 %, copper fill −4 %. The gap to EPC's 30 K/W
(slide 8, vias in pad) is not in the vias; see the study's report.

| Stack-up | Empty, 20 µm | 25 µm | Epoxy fill | Copper fill |
|---|---|---|---|---|
| 6-layer (Gerbers) | 43.16 | 42.74 | 43.15 | 41.38 |
| 4-layer (slides) | 46.48 | 46.09 | 46.48 | 44.76 |

R_thJA of the hotter FET, K/W.

![EPC90153](study_epc2619.png)

**AN-1520 (measured).** The LM2652 on two of TI's test boards, 2 W, still
air, at the study's TI-FEA boundary settings. The 15 pad vias (0.2 mm) feed
the GND plane. A better via build lowers θJA by under 5 % on both boards. The
modified JEDEC board matches the measurement for any via build. Real#2's
~17 % gap at these settings comes from the boundary conditions (see the
study's report), not from the vias.

| Board | Measured | Empty, 25 µm | 35 µm | Copper-filled |
|---|---|---|---|---|
| Real#2 (dog bone + hatch) | 26.3 | 21.72 | 21.38 | 20.76 |
| Modified JEDEC (pad landing only) | 30.3 | 30.79 | 30.21 | 29.36 |

θJA in °C/W.

![AN-1520](study_an1520.png)

**What this means.** The via simplification is not what separates our
results from these references. The via *inputs* matter as much as the
model: plating 25 → 50 µm, or copper fill, changes Rth by 10–33 % on
the GN005, ThinPAK and AN50019 boards (but under 5 % on the EPC90153 and
AN-1520 boards, where the planes spread the heat). Use the fabricator's plating and fill (Materials & geometry ›
Via plating / Via fill), and sweep them when they are unknown (Solve ›
Parameter sweep).

## Experiment: k from a 2D axisymmetric cell

Instead of the area formula, each via type can be solved as a detailed 2D
r–z cell and the prism's conductivity calibrated to it (`axisym.py`, Elmer
`Axi Symmetric`; FEMM 5.0 was the first idea but is Windows-only and can't
be downloaded in the cloud container). Slides:
[axisym_slides.pdf](axisym_slides.pdf); figures in `axisym_figs/`.

- **Cell:** barrel and core, FR4 out to r_c = p/√π (the equal-area disc of
  the p × p cell), the planes cut at the drill and fused to the barrel, the
  50 µm solder pad on top; 1 W in, bottom at fixed T, outer radius
  adiabatic. An axisymmetric model holds only round shapes, so the prism
  is represented by a cylinder of the same area (0…r_o, conductivity k),
  solved for k by secant until R = R_ref: **k_cal**. It is then applied to
  the 8-sided prisms of the 3D cells and boards (checked with `--check3d`). A few seconds per via type.
- **Via types of a board** (`--project`): one per drill (vias and plated
  holes), the board's stack-up, the project's plating, fill and k, pitch =
  median nearest-neighbour spacing of that drill (capped at 3 mm).
- **Checks:** 2D vs the 3D detailed reference −0.06 … +0.62 % (all 20
  cells); L1 → L3 (8× the triangles) R +0.06 %, k_cal +0.11 %; heat out
  = 1 W.
- **In the tool:** `materials.via_k` = {drill mm: k} overrides k_area for
  that drill (not in the UI; absent = unchanged results).

| | k_area (today) | k_cal |
|---|---|---|
| k vs k_area | — | +1.1 … +4.1 % (copper fill −0.1 %) |
| 3D cell, through the board, fine mesh | +0.7 … +2.5 % | −0.3 … −1.2 % |
| 2 / 4 / 6 layers: k_cal vs k_area | — | +2.0 / +2.4 / +2.9 % |
| 2 / 4 / 6 layers: through, coarse | −1.2 / −2.0 / −3.0 % | −3.0 / −4.2 / −5.5 % |
| 3D cell, through the board, coarse mesh | −0.2 … −3.7 % | −1.8 … −5.5 % |
| 3D cell, in-plane, coarse mesh | +0.8 … +9.4 % | +0.8 … +10.1 % |

| Board | k_area | k_cal | Reference |
|---|---|---|---|
| ThinPAK V1 / V3 / V6 / V7 / V10, Rth | 18.44 / 10.91 / 9.58 / 7.54 / 6.81 | 18.24 / 10.81 / 9.51 / 7.50 / 6.78 | 10.8 / 6.9 / 5.7 / 7.4 / 6.2 |
| ThinPAK, copper-filled | 12.32 / 7.92 / 7.21 / 6.28 / 5.67 | unchanged (±0.03 %) | |
| GN005 L1 / L5 / L8, R_PCB | 5.50 / 2.80 / 2.71 | 5.42 / 2.77 / 2.68 | 11.54 / 5.13 / 4.87 |
| GN005, 12.5 µm plating | 10.09 / 4.49 / 4.22 | 9.89 / 4.42 / 4.16 | |

(Re-run with this container's Gmsh: the nominal cases reproduce the study
values above within 0.4 %.)

**Verdict for ordinary through vias:** the 2D cell is an accurate and
cheap reference, and it shows the area formula misses 1–4 % of entry
constriction. In the tool that is outweighed: coarse meshes err the
other way, and at board level k_cal moves results by ≤ 2 % while plating
and fill move them 10–80 %. k_area stays the default.

### Where the 2D cell pays off (follow-up tests)

Each against a 3D detailed reference (new cases in `cells.py`: `THIN`,
`MICRO`, `NONUNI`; vias described as axial segments, so tapers, blind spans,
partial fills, caps and back-drilled stubs are built in both the 2D and 3D
cells). The 2D cell stays within +0.05 … +1.7 % of the 3D reference in every
case (microvias: one 3D refinement step moved it by 0.5–0.9 %).

| Design | k_area prism vs 3D ref., fine / coarse | k_cal prism, fine / coarse | Use the 2D cell? |
|---|---|---|---|
| Finer mesh near ordinary vias (0.35 → 0.05 mm) | +0.2 … +2.1 % at 0.05 mm | −0.6 … −1.7 % at 0.05 mm | no (better only below ~drill/6, not always) |
| Thin boards, 0.4–0.8 mm | +1.3 … +4.9 % / −1.1 … −3.9 % | −0.7 … −2.0 % / −4.1 … −7.8 % | only with a fine mesh |
| Laser microvias (tapered; conformal, filled, stacked) | **−11 … −25 % / −16 … −30 %** | −0.7 … −1.8 % / −6.8 … −8.1 % | **yes** |
| Solder wicked into 30 / 60 / 100 % of an open via | +8 / +17 / +31 % | −0.6 % / −3.1 % | **yes** |
| Plating 15 µm over the middle half | −21 % | −0.5 % / −2.8 % | **yes** |
| Back-drilled 0.4 mm | −93 % (R is 14× higher) | −0.3 % / −1.2 % | **yes** |
| VIPPO (resin + 20 µm cap) | +0.9 % / −1.4 % | −1.9 % / −4.1 % | no |

Errors in R through the board; negative = the model conducts too well.
k_area uses what a user would enter (nominal plating, open or the resin
fill), so for the non-uniform vias the gap is an *input* the area formula
cannot hold, not a modelling error. ThinPAK V1 with 0.15 mm copper elements:
18.44 → 18.86 K/W (k_area), 18.66 (k_cal), 2.2× the elements.

**Via arrays as one block** (`geometry.via_mode = "blocks"`, experimental,
in `model.py` / `elmer.py`). Vias of the same drill and span closer than
1.5 × their median spacing form one volume (convex hull padded by half the
pitch) with an anisotropic conductivity: k_xy from a coated-cylinder
Maxwell-Garnett mix, k_z from the parallel mix (closed form) or calibrated
on the 2D cell (`materials.via_block_kz`, `studies.block_kz`).

| Board | Prisms | Blocks, closed form | Blocks, k_z from 2D cell | Elements, prisms → blocks |
|---|---|---|---|---|
| ThinPAK V1 / V3 / V6 | 18.44 / 10.91 / 9.58 | 17.59 / 10.52 / 9.31 | 18.53 / 10.95 / 9.63 | 182 / 230 / 349 k → 173 / 193 / 245 k |
| ThinPAK V7 / V10 | 7.54 / 6.81 | 7.56 / 6.92 | 7.68 / 7.03 | 332 / 657 k → 191 / 241 k |
| GN005 L1 / L5 / L8 | 5.50 / 2.80 / 2.71 | 5.40 / 2.86 / 2.75 | 5.55 / 2.82 / 2.73 | 262 / 334 / 393 k → 243 / 266 / 274 k |

With the 2D-cell k_z, blocks match the prisms within +0.4 … +0.9 % on six
of eight boards and +1.9 / +3.2 % on the dense ThinPAK V7 / V10, where
ThinPAK V10 runs in 18 s instead of 182 s. The closed form is −4.6 … +2.3 %.

**Overall:** keep k_area for ordinary through vias. The 2D cell is worth it
for microvias, for vias the area formula can't describe, and to calibrate
via blocks on large boards.

```bash
python case_studies/via_validation/axisym.py --work <dir in the repo>            # the cells.py cases
python case_studies/via_validation/axisym.py --work <dir> --check3d              # 3D cells with k_cal
python case_studies/via_validation/axisym.py --work <dir> --project <x.thermal.json>
python case_studies/via_validation/axisym.py --work <dir> --mesh-sweep           # 3D prism cells at 0.35 ... 0.05 mm
python case_studies/via_validation/studies.py --work <dir> --only nominal,axisym
python case_studies/via_validation/studies.py --work <dir> --only blocks,blocks_2d,fine_mesh,fine_mesh_axisym
python case_studies/via_validation/axisym_plots.py && python case_studies/via_validation/axisym_slides.py
python case_studies/via_validation/tool_check.py --work <dir>                     # the tool's cells vs the study
python case_studies/via_validation/studies.py --work <dir> --only tool_auto,tool_2d
```

### Now in the tool

The 2D cell is part of kitherm (`kitherm/via_cell.py`;
Vias step › 2D via cells; docs in `kitherm/README.md`):
- **Via model `auto` (default):** the area formula for ordinary through
  vias, the 2D cell for blind, buried and micro vias and for any via type
  with options set: bottom Ø (tapered microvia), solder fill, mid-barrel
  plating, back-drill. `area` and `2d` force one or the other.
- **Blocks:** "dense via arrays as one block each" (`geometry.via_mode`),
  with k_z from the 2D cell.
- **Cached** per via type in `thermal_sim/via_cells/`; listed in
  `results.json` and the report.

Checks:
- `tool_check.py`: the tool's cells against the study's (`tool_check.json`):
  k_cal within 0.05 % on through, 6-layer, thin, large-drill, solder,
  back-drill, thin-plating and conformal-microvia cells; the copper-filled
  microvia 0.24 % (the tool's mesh is slightly finer at the wall).
- `studies.py` cases `tool_auto` (equals `nominal` on every study board:
  through vias only) and `tool_2d` (equals `axisym`). ThinPAK V10 in block
  mode through the tool: 7.03 K/W (study `blocks_2d`: 7.03).
- **The 2D model on every study** (`tool_auto` against `tool_2d`, each board
  on its own mesh): ThinPAK and GN005 from the runs above, plus two sample
  boards each from AN50019, EPC90153 and AN-1520.

  | Study | Boards | auto | 2d | Change |
  |---|---|---|---|---|
  | ThinPAK (measured) | V1 / V3 / V6 / V7 / V10 | 18.44 / 10.91 / 9.58 / 7.54 / 6.81 | 18.23 / 10.81 / 9.51 / 7.50 / 6.78 | −1.1 … −0.4 % |
  | GN005 (R_PCB) | L1 / L5 / L8 | 5.50 / 2.80 / 2.71 | 5.42 / 2.77 / 2.68 | −1.4 … −1.1 % |
  | AN50019 (measured) | 2-layer / 4-layer | 4.75 / 3.95 | 4.72 / 3.90 | −0.8 / −1.2 % |
  | EPC90153 | 6-layer / 4-layer | 43.16 / 46.47 | 43.07 / 46.42 | −0.2 / −0.1 % |
  | AN-1520 (measured) | Real#2 / modified JEDEC | 21.74 / 30.82 | 21.72 / 30.79 | −0.1 / −0.1 % |

  K/W (°C/W for AN-1520). The 2D cell lowers Rth by 0.1–1.4 %, least where
  the planes and the air set the temperature. That is well inside the
  plating and fill uncertainty and changes no study's result or its gap to
  the reference, so `auto` stays the default for through vias.

  ![2D against auto](study_2d.png)
- `fixtures/make_hdi.py`: an HDI version of ThinPAK V7 (75 µm top prepreg,
  128 laser microvias F.Cu → In1.Cu between the through vias). Auto picks
  the 2D cell for the microvias only; with a 0.075 mm bottom Ø their k drops
  from 298 to 226 W/mK. On this board the through vias carry the heat, so
  the package rise moves by 0.05 %.

## Published data

No freely available source found gives *measured* via results with the full
geometry:

| Source | What it gives | Why it can't settle this |
|---|---|---|
| TI SNVA183 (exposed-pad layout) | θJA against via diameter and distribution | simulated, on a 4-layer JEDEC board |
| onsemi AND8432 / AND8402 | via effects | simulated, with the parallel via-block conductivity; that formula is tested above |
| TI SLMA002 (PowerPAD) | θ junction-to-board against the number of 0.33 mm, 1 oz vias, 2- and 4-layer | doesn't say whether measured; curves only |
| LM1117 datasheet ([../lm1117_to252](../lm1117_to252)) | measured θJA on 16 copper layouts | vias not shown |

The ThinPAK measurement (above) is the only measured via data; its board
build (stack-up, copper, plating, fill) isn't stated, so it tests the model
and those inputs together. A measurement with the full build, or a test
board of our own (a heater over via fields of different pitch, on a cold
plate), would separate them.

## Adding a study

This study is kept up to date as studies are added to `case_studies/` (the rule
is in the repo's `CLAUDE.md`). For each new study with vias:

1. **`studies.py`:** add an entry to `CASES`:
   - its folder and project-file pattern
   - the boards
   - the via-input cases (material values only; no dots in names)
   - a metric computed as the study does

   Run it, and check that the nominal case reproduces the study within 1 %.
2. **`cells.py`:** add its via geometry to `STUDY`, then run
   `cells.py --only <names>`.
3. **Charts and slides:** add them in `plots.py` / `slides.py`, then
   rebuild the PDF and check every page.
4. **Text:** update the tables above, `findings.json` (the conclusions) and
   the via note in `kitherm/README.md`.

## Running it

The board-level re-runs:

```bash
python case_studies/via_validation/studies.py --work /tmp/vias/studies
```

```bash
python case_studies/via_validation/cells.py --work /tmp/vias
```

That runs the sweep, about 1.5 h on 4 cores, and writes `cells_results.json`.
Then the charts:

```bash
python case_studies/via_validation/plots.py
```

And the slides (Chromium via Playwright, needs matplotlib):

```bash
python case_studies/via_validation/slides.py
```
