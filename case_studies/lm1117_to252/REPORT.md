# How close is kitherm to a measurement? LM1117 TO-252 copper-area study

## 1. Goal

The goal is to check kitherm against a physical measurement where the
heat is known exactly. A linear regulator suits this well: it dissipates
P = (V_in − V_out) × I_out + V_in × I_q and nothing else. The test case is the
LM1117 in TO-252 (DPAK). The board copper area is varied and θJA is measured.

## 2. Reference data

- **Source:** LM1117/LM1117I datasheet, National Semiconductor, October 2002.
  - Table 1 (pages 11–12): θJA of SOT-223 and TO-252 on 16 copper layouts.
  - Figures 8 and 10: TO-252 on 2 oz copper, T_A = 25 °C, still air.
  - Figures 13 and 14 (pages 14–15): the test pattern, "in actual scale".
- **Layouts modelled (TO-252):**

  | Layout | Copper | Measured θJA |
  |---|---|---|
  | 1 | pads only, 0.0123 in² | 103 °C/W |
  | 3 | 0.3 in² on the device side | 60 °C/W |
  | 6 | 1.0 in² on the device side | 47 °C/W |
  | 9 | 0.6 in² on the far side | 63 °C/W |

- **Not stated in the datasheet:**
  - board thickness
  - solder mask
  - how the board was held, and the size of the still-air enclosure
  - whether the far-side copper has vias (none are drawn)
  - power level and wiring

  How each one was handled is in sections 3 and 5.
- **What the drawing shows:**
  - The panel is cut into 16 sites along dashed lines, and each site is a
    board of its own.
  - Figure 14 carries the device lands, so it is the "top side" of the table
    ("*Tab of device attached to topside copper").
  - The device-side drawings come out 6–23 % larger in area than the table, so
    each shape was scaled to the table area.

## 3. Method

**Boards.** All boards are generated with `make_boards.py`, from `reference.json`.

![The four boards](boards.svg)

- **Outline:** the site's cell from the panel.
- **Stack-up:** FR4 1.6 mm (assumed), k 0.3 W/mK; 2 oz copper on both sides.
- **Footprint:** KiCad library `Package_TO_SOT_SMD:TO-252-2`, with the tab
  centred on the drawn device land and the leads towards the land's notch
  (the cut centre lead).
- **Copper:** filled zones on the tab net, scaled about the tab centre to
  the table area.
- **Layout 1:** has no drawn copper, so it is the footprint's own pads.

**Source.**
- The KiCad `TO-252-2.step` model, with the moulded body making 1 W (k 20,
  effective) and the tab and leads as C194 lead frame (260 W/mK).
- 50 µm solder (k 58).
- At 1 W the temperature rise in K equals θJA in °C/W.
- The simulated value is the hottest point of the package. The datasheet
  measures the junction.

**Boundary conditions.**
- Still air at 25 °C.
- **Convection:** laminar natural convection on a small horizontal plate,
  h = 0.54 (up) / 0.27 (down) × k/L × Ra^¼. L is area / perimeter and ΔT
  is the measured rise. That gives h ≈ 16 / 8 (layout 1) to 11 / 5.6
  (layout 6) W/m²K; edges use the up-facing value.
- **Radiation:** emissivity 0.9.
- **Mesh:** fine 0.15 mm, copper 0.4 mm, max 2 mm.

**Solver.** Elmer 9.0, a third-party Docker build (caopensource/ca-elmerfem,
compiled 2025-07-12), run with chroot in the cloud container.

**Sensitivity cases.**
- h × 0.7 and × 1.3
- bare copper (emissivity 0.1 on the copper faces)
- all mesh sizes halved
- a 0.8 mm board

## 4. Results

![θJA vs copper area](theta_vs_area.png)

| Layout | Measured | Baseline | h × 0.7 | h × 1.3 | bare Cu ε 0.1 | mesh / 2 | 0.8 mm board |
|---|---|---|---|---|---|---|---|
| 1 | 103 | **116.3 (+12.9 %)** | 131.7 | 104.2 | 116.3 | 117.2 | 126.9 |
| 3 | 60 | **66.5 (+10.9 %)** | 75.4 | 59.7 | 70.0 | 67.3 | 72.4 |
| 6 | 47 | **40.5 (−13.8 %)** | 45.5 | 36.8 | 43.4 | 41.0 | 42.6 |
| 9 | 63 | **80.8 (+28.3 %)** | 89.4 | 74.1 | 84.7 | 81.7 | 71.3 |

All values are in °C/W.

- **Energy balance:** 1.000 W in and out in every case (error 0.01 %).
- **Mesh convergence:** halving every element size moves θJA by +0.5…1.2 %.
- **Effort:** 150–200 k tetrahedra per board. Each case took 17–25 s
  including meshing (54–80 s with the halved mesh), and used about 220 MB.

### What was simulated

Each layout has two images:
- the copper as it ended up in the mesh (each copper layer cut through its
  middle);
- the baseline temperature field at 1 W: top surface, bottom surface seen
  from below, and a section through the part (height × 2).

Each layout has its own colour scale. All images come from
`tools/render_results.py`.

| Layout | Copper as meshed | Temperature |
|---|---|---|
| 1 | ![](copper_L1.png) | ![](heat_L1.png) |
| 3 | ![](copper_L3.png) | ![](heat_L3.png) |
| 6 | ![](copper_L6.png) | ![](heat_L6.png) |
| 9 | ![](copper_L9.png) | ![](heat_L9.png) |

What the maps show:
- **Layout 1:** FR4 alone spreads the heat. The board falls from about 140 °C
  under the part to 30 °C at its ends.
- **Layout 6:** the copper wings sit 10–15 K below the tab, and the neck
  between them carries most of the copper's drop.
- **Layout 9:** the section shows most of the rise across the FR4 between
  the tab and the bottom square.

## 5. Discussion

**Device-side copper (layouts 1, 3, 6): within ±14 %, with the right trend.**
- The simulation spans 116 → 40 °C/W from pads only to 1 in². The
  measurement spans 103 → 47.
- The model reacts more strongly to copper area than the measurement does:
  too hot on the smallest board, too cool on the largest.

Likely causes, in order:
1. **The convection coefficient.** A single laminar correlation underrates
   small boards, where edges and the package itself dominate. It may overrate
   the large board. h × 1.3 on layout 1 and h × 0.7 on layout 6 both land
   within 3 % of the measurement. The datasheet does not describe the test
   enclosure or how the board was held.
2. **Heat leaving through the wiring.** The real test needs wires on VIN,
   VOUT and ADJ. They act as fins, matter most on the smallest board, and are
   not modelled.
3. **Junction against package hot spot.** The datasheet gives θJC = 10 °C/W
   for the TO-252. Spreading the heat through the whole moulded body
   underestimates the junction temperature somewhat, more where θJA is low.
4. **Emissivity of the copper.** Bare copper (ε 0.1) instead of masked adds
   5–7 % on layouts 3 and 6.

**Far-side copper (layout 9): +28 %.**
- The model sends the heat through 1.6 mm of FR4 to the bottom square,
  because no vias are drawn. That is the bottleneck.
- With a 0.8 mm board the error falls to +13 %.
- The test board was probably thinner, or had vias under the tab, or a
  laminate with a better through-thickness k. This point is the least
  certain to reproduce.

**Verdict.**
- For copper on the device side, kitherm predicts θJA within about
  ±14 % with h from a textbook correlation.
- The measurements lie at or near the edge of the ±30 % h band.
- Remaining differences are of the size the unknown test conditions explain.
- With h calibrated once for a given setup, the trend with copper area would
  be the main thing left to test.

## 6. How Claude did this study

1. **Choosing the reference.** Claude searched for regulator data with
   measured thermal results and proposed the LM1117 table (16 layouts, a
   drawn test pattern), the LM340 TO-263 curve, TI SLVAE85A and the JEDEC
   boards. The user chose the LM1117 TO-252 sweep and 4 representative
   layouts.
2. **Getting the datasheet.** ti.com and the mirrors tried were blocked
   from the cloud container. The user uploaded the PDF.
3. **Reading the datasheet.** The text gave the table and figure captions.
   The figures turned out to be 1-bit bitmaps at 758 ppi, not vector paths.
   `tools/extract_pattern.py` measures the column borders and dashed cut lines
   and decomposes each site's copper into rectangles. It found:
   - the drawings are only roughly to scale (areas differ from the table by
     up to 23 %);
   - Figure 14, labelled "bottom view", carries the device lands;
   - layout 3's shape is split by a drawn line, which was closed.
4. **Generating the boards.** `make_boards.py` writes KiCad 10 boards by hand.
   It uses the KiCad TO-252-2 footprint (fetched from KiCad's GitLab over git)
   and zones with their fill already in the file. The boards were drawn back
   from kitherm's own parser to check the placement.
5. **One tool change.** The top surface group was split into `top_cu` and
   `top_bare`, so bare copper can have its own emissivity.
   - Old projects read `top` as both.
   - Meshes are rebuilt, but cached geometry is reused.
   - It was checked on a crop of a larger 4-layer board.
6. **Solving.** Elmer was unpacked from Docker Hub. The 24 cases ran one at a
   time (`study.py`).
7. **Bugs found and fixed along the way:**
   - all four projects first shared one output folder, so each build
     overwrote the last mesh; they now have one folder each;
   - case names with dots were renamed by the tool, so the collector looked
     in the wrong place; fixed with `--collect` and safe names.
8. **Checks done:** `kitherm check` on every project, the energy
   balance of every case, mesh convergence, and the plot of the boards.

**What a person should verify:**
- Open one board in KiCad 10 and refill the zones; the shapes should not
  change.
- Check the reading of Figures 13 and 14, especially which side carries the
  device lands, and that layout 1 has no drawn copper.
- Check the assumed 1.6 mm board and whether the far-side layouts had vias.
- If possible, find AN-1028 (cited by the datasheet) for the test setup.

## 7. Reproduce

The commands are in [README.md](README.md). The full study, 24 solves, takes
about 12 minutes on a 4-core cloud machine.
