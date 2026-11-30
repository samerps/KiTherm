# Thermal vias under a GaN transistor: reproducing GN005 Figure 6

## 1. Goal

GaN Systems' GN005 simulates a GS66508P on eight copper and via layouts (30 to
210 thermal vias), using ElectroFlo. Its Figure 6 shows the PCB thermal
resistance falling steeply up to about 120 vias and then flattening; that is the
basis for the note's recommended minimum layout (#5).

The question here: does kitherm (KiCad → Gmsh → Elmer) reproduce that
trend from the same inputs? Exact numbers are not the goal, because the note
does not give its full model.

## 2. Reference

GN005 rev 150318. The figures and tables used:
- **Section 3.1:** the setup.
- **Figure 4 (page 7):** the layouts.
- **Table 1 and Figure 6 (pages 8–9):** the results.
- **Figure 11 (page 15):** the footprint.

The modelled setup:
- **Board:** 2-layer 1.6 mm FR4, 2 oz copper; identical copper pads on both
  layers.
- **Vias:** 0.3 mm drill on a 0.64 mm grid, 25 µm plating, unfilled.
- **Load and heatsink:** 10 W; TIM 0.25 mm, k 3 W/m·K, onto a heatsink surface
  at 25 °C.
- **Metrics** (Eq. 2):
  - RθPCB = (T_max top copper − T_max bottom copper) / P
  - RθTIM: bottom copper to heatsink, per watt
  - RθJHS = RθJC (0.5 °C/W) + RθPCB + RθTIM

## 3. Method

**Reading Figure 4.** Figure 4 is vector graphics in the PDF.
`tools/extract_layouts.py` reads its paths:
- white circles are vias;
- magenta fills are copper;
- orange fills are pads;
- the red rectangle is the thermal-pad outline.

The scale comes from the via grid (0.64 mm). The drain bar then measures
9.94 mm against 10 mm in Figure 11, which checks it.

- **Counts:** layouts 1–3 match Table 1 exactly (30, 48, 70 vias).
- **From layout 4 on,** the drawing shows 6–10 fewer vias than the table: 90
  against 96, up to 200 against 210. Layout 4's copper holds exactly 15 × 6 =
  90 positions, so the drawing is simplified.
- **The model follows the drawing,** and the plot puts each curve at its own
  counts.

**Boards** (`make_boards.py`):

![The eight layouts](layouts.png)

- **Outline:** one 30 × 26 mm board for all layouts.
- **Footprint:** written from Figure 11 and Figure 4: drain and source bars
  10 × 1 mm, PCB thermal pad 7.5 × 2.2 mm, gate and source-sense pads.
- **Copper:** a filled zone, the same on both layers.
- **Vias:** KiCad vias at the drawn positions. The tool models each one as an
  8-sided prism with the barrel's copper area (k 398 × barrel area / drill
  area).

**Device.** No GS66508P datasheet was used. The die is a 0.3 mm box of
silicon-like material (k 150) over the 6.67 × 2.12 mm package thermal pad,
soldered (50 µm) to the PCB thermal pad, dissipating 10 W. RθPCB is defined on
copper temperatures, so the package interior hardly enters it.

**TIM and heatsink.**
- A heat transfer coefficient k/L = 12,000 W/m²K to 25 °C on the whole board
  bottom. That is the same as the TIM layer itself, since its lateral
  conduction is negligible at 0.25 mm.
- Every other surface is insulated, as in GN005.

**Cases.**
- Baseline for all 8 layouts.
- Solder-filled vias (k 58) for all 8; the note's measured board (A.3) had
  filled vias.
- All mesh sizes halved for layouts 1 and 8.
- Mesh sizes: fine 0.1, copper 0.3, max 2 mm (262–393 k tetrahedra).
- Solver: Elmer 9.0, a third-party Docker build.

## 4. Results

![R_PCB vs vias](rpcb_vs_vias.png)

| Layout | Vias drawn (table) | RθPCB ours | RθPCB GN005 | ratio | RθTIM ours | RθTIM GN005 | RθPCB filled vias |
|---|---|---|---|---|---|---|---|
| 1 | 30 (30) | 5.52 | 11.54 | 0.48 | 4.92 | 5.25 | 4.21 |
| 2 | 48 (48) | 3.86 | 7.97 | 0.48 | 3.50 | 3.98 | 3.00 |
| 3 | 70 (70) | 3.21 | 6.46 | 0.50 | 2.72 | 2.83 | 2.55 |
| 4 | 90 (96) | 3.00 | 5.65 | 0.53 | 2.35 | 2.13 | 2.41 |
| 5 | 116 (123) | 2.80 | 5.13 | 0.55 | 2.08 | 1.95 | 2.27 |
| 6 | 142 (150) | 2.76 | 5.05 | 0.55 | 2.02 | 1.92 | 2.24 |
| 7 | 170 (179) | 2.73 | 4.91 | 0.56 | 1.99 | 1.85 | 2.23 |
| 8 | 200 (210) | 2.71 | 4.87 | 0.56 | 1.97 | 1.80 | 2.21 |

All resistances are in °C/W.

- **Energy balance:** 10.000 W out through the TIM boundary in every case.
- **Mesh convergence:** halving all sizes leaves RθPCB unchanged to 0.01 °C/W
  on layouts 1 and 8, and moves RθTIM by +1.5…2.4 %.
- **Run time:** each case took 9–34 s; 54–83 s with the halved mesh.

**Copper as meshed and temperature (layouts 1, 5, 8).**

| Layout | Copper as meshed | Temperature |
|---|---|---|
| 1 | ![](copper_L1.png) | ![](heat_L1.png) |
| 5 | ![](copper_L5.png) | ![](heat_L5.png) |
| 8 | ![](copper_L8.png) | ![](heat_L8.png) |

The temperature panels show the top surface, the bottom surface and a section
through the die and the via rows. As in GN005 Figure 5, the die sits at the edge
of the copper towards the drain, so the vias far to the right and below carry
little heat.

## 5. Discussion

**The trend is reproduced.**
- RθPCB falls steeply from layout 1 to layout 5 and then flattens.
- By layout 5, 96.8 % of the total reduction has happened (GN005: 96.1 %),
  which supports the note's recommendation independently.
- The ratio of layout 1 to layout 8 is 2.04 (GN005: 2.37).
- RθTIM follows the note in shape, and in absolute value within −12…+10 %.

**RθPCB is about half of GN005's, by a near-constant factor (0.48–0.56).**
A hand check supports our value:
- One unfilled via (25 µm plating) conducts 398 W/m·K × 0.0216 mm² over
  1.6 mm, about 186 K/W.
- Layout 1's 30 vias in parallel give about 6.2 K/W in one dimension. We get
  5.5, slightly lower because the FR4 and the copper pad carry some heat in
  parallel.
- GN005's 11.5 implies vias conducting about half as well, or an extra series
  resistance.

Possible reasons, which the note does not let us settle:
1. ElectroFlo may model the barrel with a coarser or lower-conductivity
   equivalent.
2. "T_TOPMAX" may be taken somewhere else, such as the package side of the
   thermal pad.
3. The note's package model may add resistance between the die and the top
   copper that counts towards T_TOPMAX.

Because the factor is nearly constant, the conclusions about layouts are the
same.

**Filled vias.** Solder-filled vias lower RθPCB by 18–24 % and flatten the
curve a little sooner.

**Small differences in shape.**
- Our curve flattens slightly earlier, and its layout 1 / layout 8 ratio is
  lower (2.04 against 2.37).
- One possible reason: the drawn layouts 4–8 have 5–7 % fewer vias than the
  table.
- Another: a constant via resistance in our model makes the far vias matter
  slightly less.

## 6. How Claude did this study

1. **Caught up.** Merged the latest `main` (thermal-network and analysis
   features) into the branch first.
2. **Read the note.** Took the setup from the text (section 3.1, Eq. 2,
   Table 1) and confirmed that Figure 4 is vector graphics, not a bitmap.
3. **Extracted the layouts.** Wrote an extractor for vias, copper, pads and
   the thermal-pad outline.
   - Panel detection needed two fixes: drain and source bars were mis-paired
     across rows.
   - It found that the drawing shows fewer vias than Table 1 from layout 4 on.
     Claude checked layout 4 shape by shape (90 circles, a 15 × 6 grid) before
     deciding to model the drawing and report both counts.
4. **Generated the boards and projects.**
   - The user chose a die box on the thermal pad rather than waiting for a
     datasheet.
   - The user added solder-filled vias as an extra case.
5. **Ran 18 solves one at a time.** It then sanity-checked RθPCB against a
   one-dimensional via estimate, which explains the factor of two.
6. **Drew the images and wrote this report.**

**What a person should verify:**
- Open a board in KiCad 10: the via grid and copper should match Figure 4.
- The device model, if a GS66508P datasheet (package drawing or a thermal
  model) is available.
- How ElectroFlo models vias and where it takes T_TOPMAX. That would explain
  the constant factor.

## 7. Reproduce

The commands are in [README.md](README.md). All 18 solves take about 8 minutes.
