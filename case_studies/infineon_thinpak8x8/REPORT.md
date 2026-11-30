# ThinPAK 8x8 on ten via matrices: simulation against Infineon's measurements

## 1. Goal

Infineon's application note AN_201708_PL52_023 measures how the thermal-via
matrix under and around an SMD power package changes its thermal resistance to
a heatsink. Section 5.1 covers the ThinPAK 8x8 (IPL65R230C7): Figure 16 shows
the boards, Table 3 the via matrices, and Figures 17 and 18 the results.

Unlike the GN005 study, the reference here is **measured**: about 120
measurements, with error bars of ±0.3 to ±1.5 K/W.

The question: does kitherm reproduce the measured trend, and roughly the
level, from the information in the note and the device datasheet?

## 2. Reference

**Set-up (section 4 of the note):**
- The board is clamped onto a heatsink over a Bergquist Sil-Pad K-10.
- The device is powered through its body diode; P = diode current × diode
  voltage.
- Rth = (T of the mould compound top, from a thermal camera − T of the heatsink
  next to the device) / P.
- Vias are 0.3 mm (section 5).

**Via variants (Table 3):**
- Every variant has an inner matrix of 3 × 5 vias at 1.5 mm.
- Outer matrix, V1–V6: 3×5, 4×7, 5×9, 6×11, 7×13, 8×15 at 1.5 mm.
- Outer matrix, V7–V10: 9×17, 11×21, 13×25, 15×29 at 0.75 mm, covering the
  same areas as V3–V6.
- Covered areas: 31.7 to 266.5 mm².

**Measured Rth (read from the bars of Figures 17 and 18):**

| Variant | V1 | V2 | V3 | V4 | V5 | V6 | V7 | V8 | V9 | V10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Rth (K/W) | 10.8 | 10.7 | 6.9 | 8.0 | 6.3 | 5.7 | 7.4 | 8.2 | 6.4 | 6.2 |

**Device (IPL65R230C7 datasheet, Rev. 2.1):**
- Footprint (Figure 1): drain land 7.20 × 4.75 mm; four 1 × 1 mm pin lands at
  2.00 mm pitch.
- Body 8 × 8 × 1 mm.
- R_thJC = 1.87 K/W (maximum).

**Not stated anywhere:**
- the board stack-up, outline and copper weight;
- the die size;
- the exact TIM contact;
- whether the vias under the drain land filled with solder.

## 3. Method

**Boards** (`make_boards.py`).

![The ten variants](layouts.png)

- **Stack-up:** 4 layers, 1.6 mm FR4, 1 oz copper (chosen with the user),
  on a 40 × 40 mm outline.
- **Vias:** 0.3 mm drill, 25 µm plating, generated from Table 3.
  - The inner 3 × 5 matrix is centred on the drain land.
  - The outer matrix is centred horizontally, with its bottom row on the
    inner block's bottom row, growing away from the pins as in Figure 16.
- **Copper:** the via box plus 0.65 mm on every side, on all four layers.
  This reproduces Table 3's covered areas to within 1–3 %.

**Package.**
- A heat source box over the drain land, 7.2 × 4.75 × 1 mm, soldered to the
  land (50 µm).
- Its conductivity, 7.8 W/m·K, is set so that, heated uniformly, the
  resistance from its top to the pad equals the datasheet's R_thJC of
  1.87 K/W.
- In a 1 mm package with the die on the drain pad, the top of the mould sits
  close to the junction temperature. So the simulated Rth uses the hottest
  point of the package top, like the camera.
- Power 1 W; the model is linear.

**TIM and air.**
- Sil-Pad K-10: Bergquist gives 0.41 °C·in²/W at 50 psi, which is
  h = 3,780 W/m²K to a 25 °C heatsink on the whole board bottom.
- The note's "2.01 K/W" matches the TO-220 test-fixture value, so it was not
  used as an area value.
- Still air (h 5 W/m²K, ε 0.9) elsewhere; it makes little difference.

**Cases.**
- Empty vias, for all ten variants.
- Solder-filled vias (k 58), for all ten.
- 2 oz copper, for V1, V3, V6, V7 and V10.
- TIM h × 0.5 and × 2, for V1, V3 and V6.
- All mesh sizes halved, for V1 and V6.
- Solver: Elmer 9.0, a third-party Docker build. 180–690 k tetrahedra per
  case; 10–209 s each.

## 4. Results

![Rth per variant](rth_vs_variant.png)

| Variant | Measured | Empty vias | Δ | Filled vias | 2 oz Cu | TIM h ×0.5 / ×2 |
|---|---|---|---|---|---|---|
| 1 | 10.8 ± 1.4 | 18.4 | +71 % | 16.4 | 18.1 | 23.3 / 15.8 |
| 2 | 10.7 ± 0.7 | 12.9 | +21 % | 11.7 | | |
| 3 | 6.9 ± 1.0 | 10.9 | +58 % | 9.9 | 9.8 | 13.0 / 9.8 |
| 4 | 8.0 ± 1.0 | 10.1 | +26 % | 9.3 | | |
| 5 | 6.3 ± 1.3 | 9.7 | +54 % | 9.0 | | |
| 6 | 5.7 ± 1.5 | 9.6 | +68 % | 8.8 | 7.9 | 10.6 / 9.0 |
| 7 | 7.4 ± 0.7 | 7.5 | +2 % | 7.1 | 6.8 | |
| 8 | 8.2 ± 1.5 | 7.1 | −14 % | 6.7 | | |
| 9 | 6.4 ± 0.9 | 6.9 | +8 % | 6.5 | | |
| 10 | 6.2 ± 0.3 | 6.8 | +10 % | 6.5 | 5.7 | |

All values are in K/W.

- **Energy balance:** 1.000 W in every case.
- **Mesh convergence:** halving every element size changes Rth by +2.1 %
  (V1) and +1.4 % (V6).

**Copper as meshed and temperature (V1, V3, V6).**

| Variant | Copper as meshed (F.Cu, In1.Cu) | Temperature |
|---|---|---|
| 1 | ![](copper_V1.png) | ![](heat_V1.png) |
| 3 | ![](copper_V3.png) | ![](heat_V3.png) |
| 6 | ![](copper_V6.png) | ![](heat_V6.png) |

## 5. Discussion

**What agrees.**
- **The reduction from V1 to V6:** 48 % in the model and about 48 % in the
  measurement.
- **The dense variants V7–V10:** within the measured error bars (V7, V9),
  or close to them (V8 −14 %, V10 +10 %).
- **Saturation:** both flatten out as the covered area grows beyond about
  150–200 mm².

**What does not agree.**
- On the 1.5 mm variants, and V1 above all, the model is 2–4 K/W too high
  (7.6 K/W on V1).
- The model also finds the dense 0.75 mm matrices clearly better than the
  1.5 mm ones over the same area: V7 7.5 against V3 10.9 K/W. The
  measurement finds them about equal (7.4 against 6.9).

**Why V1 is so far off.**
- V1 is via-limited. Its 15 unfilled 0.3 mm vias conduct about 186 K/W each
  in one dimension, about 12.4 K/W together, and R_thJC adds 1.87 K/W.
- The measured 10.8 K/W total is therefore below what 15 empty vias alone can
  carry. The real heat path under the package must have been much better than
  the nominal one:
  - Vias under the drain land fill with solder during reflow. The model gives
    16.4 K/W for this, so it helps, but not enough on its own.
  - The plating may be thicker, or the vias larger, than nominal.
  - The thermal camera may read the mould top below the junction.
- The 2 oz copper case barely changes V1 (18.1 K/W), which confirms that
  copper spreading is not its limit.

**Why the 1.5 mm variants differ in trend.**
- In the model, the sparse outer vias (one per 2.25 mm² on a 1 oz board) are
  a weak path, so packing more vias into the same area helps.
- The measurement shows no such benefit. That points to more lateral
  spreading or better vertical conduction in the real boards: thicker copper,
  full inner planes, or larger plating.
- The 2 oz copper case moves the model in that direction: V6 9.6 → 7.9 and
  V10 6.8 → 5.7. It does not close the gap.
- The measured scatter is large. V4 measures above V3 and V8 above V7, which
  no deterministic model can reproduce.

**Verdict.** kitherm reproduces the overall V1 → V6 reduction and the
level of the dense variants. With the board details missing from the note, it
cannot match the 1.5 mm variants. The largest unknowns, in order:
1. the vias' real thermal conductance (fill, plating, size);
2. the copper weight and inner planes;
3. the TIM contact (±25 % on V1 for h × 0.5 / × 2).

A test board with known build details would settle which of these it is.

## 6. How Claude did this study

1. **Caught up.** Checked that the branch already matched `main`.
2. **Read the note.** Most of the PDF's text cannot be extracted (font
   encoding), so Claude read the relevant pages visually: the set-up
   (section 4), Table 3, Figures 16–18 and the conclusions.
   - It found the results are measurements, not simulations.
   - It noted that the board stack-up is missing.
3. **Asked the user.** The user chose a 4-layer 1.6 mm board with 1 oz copper
   and all ten variants, and uploaded the device datasheet. Claude took the
   footprint and R_thJC from that datasheet.
4. **Built the boards from Table 3.** No figure extraction was needed. The
   generated covered areas were checked against Table 3 (1–3 %).
5. **Ran the cases one at a time.** After the first result (V1 18.4 against
   10.8 K/W), Claude checked it against a one-dimensional via estimate.
   It then added two diagnostic cases to look for the missing conductance:
   solder-filled vias for all variants, and 2 oz copper on five.
6. **Wrote it up.** Drew the images and wrote this report.

**What a person should verify:**
- The real build of Infineon's test boards: layer count, copper weight, via
  plating and fill.
- That the via matrices in Figure 16 sit as assumed (bottom rows level with
  the inner block, growing away from the pins).
- The bar values read from Figures 17 and 18 (±0.1 K/W).

## 7. Reproduce

The commands are in [README.md](README.md). All cases take about 35 minutes,
mostly V8–V10, whose dense via fields need finer meshes.
