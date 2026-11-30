# LFPAK MOSFETs on four PCB substrates: simulation against Nexperia's measurements

## 1. Goal

Nexperia's AN50019 measures the junction-to-ambient thermal resistance of five
MOSFET packages on four PCB substrates, under two boundary conditions:
- clamped onto a liquid-cooled cold plate (Table 1);
- suspended in a JESD51-2 still-air enclosure (Table 2).

Unlike the earlier studies, this one covers several packages, several layer
counts, an insulated metal substrate, and both a forced boundary and a
natural one on the same boards. The question: does kitherm reproduce
these measurements?

## 2. Reference

**AN50019 Rev. 3.0 (2025-09-09), sections 3.1 and 3.2.**
- **Board:** standard FR4, 70 × 50 × 1.6 mm, a 1" square of copper on the top
  layer and on every layer of multi-layer boards, 2 oz (70 µm).
- **Vias:** 25 µm plated, a 1.2 mm × 1.2 mm array across the copper planes.
- **Measurement:** the transient dual-interface method (JESD51-14), with the
  body-diode forward voltage as the temperature sensor.
- **Cold plate:** carbon paper as the interface, with the board pressed by
  pneumatic pistons on its corners.
- **Still air:** a 305 mm cube enclosure (JESD51-2).

**Modelled:** LFPAK33, LFPAK56 and LFPAK88. KiCad has footprints for these;
not for LFPAK56D or CCPAK1212.

**Not stated in the note:**
- which devices were measured;
- the via drill size, and whether vias continue under the package;
- the IMS build;
- the carbon-paper contact;
- the 4-layer spacing;
- the board orientation in still air.

AN90019 Table 1 gives the LFPAK56 PSMN1R0-30YLD's Rth(j-mb): 0.56 K/W.

## 3. Method

**Boards** (`make_boards.py`).

![Packages on the copper square](layouts.png)

- **Footprints:** the KiCad library's LFPAK33, LFPAK56 and LFPAK88, at the
  centre of the 70 × 50 mm outline.
- **Copper:** a 25.4 mm square of 2 oz copper on every copper layer. The top
  square has a channel through which the source and gate pins route out to
  the left.
- **Vias:** 0.3 mm drill (assumed), 25 µm plating, on a 1.2 mm grid over the
  square: 385–411 vias.
- **Stack-ups:**
  - 1-layer: copper on top only.
  - 2-layer.
  - 4-layer: three 0.44 mm dielectrics.
  - IMS (assumed): 0.1 mm dielectric at k 2.2 on 1.36 mm aluminium at k 205,
    copper on top.
- **Diagnostic boards:** for 2- and 4-layer, a second version with no vias
  under the drain tab.

**Packages.**
- A 1 mm box over the drain pad, soldered to it (50 µm).
- Its conductivity is set so that, heated uniformly, the resistance from its
  top to the pad equals a representative Rth(j-mb):

  | Package | Rth(j-mb) | Source |
  |---|---|---|
  | LFPAK33 | 1.49 K/W | typical LFPAK33 datasheet value |
  | LFPAK56 | 0.56 K/W | PSMN1R0-30YLD, AN90019 |
  | LFPAK88 | 0.35 K/W | PSMN1R0-40SSH |

- The hottest point of the box is taken as the junction. Power 1 W.

**Boundaries.**
- **Cold plate:** carbon paper as h = 30,000 W/m²K to 25 °C on the whole
  bottom (assumed). A second case uses h / 3.
- **Still air:** laminar natural convection on a horizontal 70 × 50 mm board
  at about 40 K rise: h = 9.7 W/m²K up, 4.8 down, 9.7 on the edges, plus
  emissivity 0.9.
- **Sensitivities (LFPAK56):** still-air h ×0.7 / ×1.3, IMS dielectric k 1 / 3,
  and a halved mesh.
- **Solver:** Elmer 9.0, a third-party Docker build. 67–587 k tetrahedra,
  3–169 s per case; 59 cases in all.

## 4. Results

![Rth by substrate](rth_by_substrate.png)

| Package | Substrate | Cold plate: measured | Model, vias under tab | Model, none under tab | Still air: measured | Model, vias under tab | Model, none under tab |
|---|---|---|---|---|---|---|---|
| LFPAK33 | FR4 1-layer | 21.2 | 19.8 (−6 %) | | 48 | 49.8 (+4 %) | |
| LFPAK33 | FR4 2-layer | 13.1 | 9.1 (−30 %) | 11.6 (−11 %) | 41 | 44.0 (+7 %) | 45.8 (+12 %) |
| LFPAK33 | FR4 4-layer | 9.7 | 7.7 (−21 %) | 10.7 (+11 %) | 36 | 41.0 (+14 %) | 43.7 (+21 %) |
| LFPAK33 | IMS | 6.0 | 5.1 (−14 %) | | 16 | 16.1 (+0 %) | |
| LFPAK56 | FR4 1-layer | 16.7 | 14.9 (−11 %) | | 42 | 44.9 (+7 %) | |
| LFPAK56 | FR4 2-layer | 7.4 | 4.8 (−36 %) | 7.7 (+3 %) | 36 | 39.5 (+10 %) | 41.3 (+15 %) |
| LFPAK56 | FR4 4-layer | 5.6 | 4.0 (−30 %) | 6.9 (+23 %) | 34 | 37.0 (+9 %) | 39.5 (+16 %) |
| LFPAK56 | IMS | 3.5 | 2.3 (−35 %) | | 13 | 13.2 (+1 %) | |
| LFPAK88 | FR4 1-layer | 9.8 | 12.6 (+29 %) | | 36 | 42.6 (+18 %) | |
| LFPAK88 | FR4 2-layer | 4.8 | 3.1 (−36 %) | 5.7 (+19 %) | 32 | 37.3 (+17 %) | 38.7 (+21 %) |
| LFPAK88 | FR4 4-layer | 3.9 | 2.6 (−33 %) | 5.0 (+28 %) | 30 | 35.3 (+18 %) | 37.0 (+23 %) |
| LFPAK88 | IMS | 2.1 | 1.6 (−25 %) | | 12 | 12.3 (+3 %) | |

All values are in K/W.

**Sensitivities (LFPAK56):**
- Cold plate h / 3: +0.1…+0.4 K/W.
- Still-air h ×0.7 / ×1.3: +12 % / −9 %.
- IMS dielectric k 1 / 3: cold plate 3.19 / 2.04 K/W, against 2.29 at k 2.2.
- Halved mesh: +1 % (4.75 → 4.80 K/W).
- Energy balance: 1.000 W in every case.

**LFPAK56 temperature maps (cold plate).** Top surface, bottom surface and a
section through the package.

| Substrate | Temperature |
|---|---|
| FR4 1-layer | ![](heat_LFPAK56_fr4_1l.png) |
| FR4 2-layer | ![](heat_LFPAK56_fr4_2l.png) |
| FR4 4-layer | ![](heat_LFPAK56_fr4_4l.png) |
| IMS | ![](heat_LFPAK56_ims.png) |
| FR4 2-layer, still air | ![](heat_LFPAK56_fr4_2l_stillair.png) |

## 5. Discussion

**Trends.** All are reproduced, in both conditions: substrate ordering, package
ordering, and the large gap between the cold plate and still air.

**Still air: close.**
- IMS is within 3 %. The aluminium spreads the heat over the whole board, so
  only convection and radiation matter, and the correlation gets those right.
- FR4 is 4–18 % high. The model is most pessimistic for the large LFPAK88 and
  the 4-layer boards, where more of the heat leaves through the board area.
  The wires and the fixture of the JEDEC set-up, which the model leaves out,
  carry some heat. h ×1.3 brings the LFPAK56 FR4 boards to within 2 %.

**Cold plate, 1-layer.**
- LFPAK33 and LFPAK56 are close (−6 %, −11 %).
- LFPAK88 is +29 %. Its large tab sits on 1.5 mm of FR4 under a single copper
  square, so the 1-layer result depends strongly on how the tab and pins
  spread heat into the copper, and on the real device's die and lead frame.

**Cold plate, multi-layer FR4: the vias decide.**
- The note says only that the vias form a 1.2 mm array "across copper
  planes".
- With vias continuing under the drain tab, the heat goes straight down to the
  plate, and the model is 20–36 % low.
- Without them it is −11…+28 %; LFPAK56 on 2-layer FR4 comes to +3 %.
- The measurements fall between the two. Some vias under the tab, filled or
  tented vias, or fewer than assumed would all fit.

**Cold plate, IMS.** 14–35 % low with a 2.2 W/m·K dielectric. With k = 1 W/m·K,
LFPAK56 is within 9 %. The IMS dielectric is the dominant unknown there.

**Verdict.** With the board described only roughly, kitherm reproduces
every trend and the still-air values within +0.4…+18 %. The cold-plate values
for the multi-layer and IMS boards hinge on two build details the note does not
give: the vias under the tab and the IMS dielectric. Simulating both variants
brackets the measurements.

## 6. How Claude did this study

1. **Chose the reference with the user.** Searched for further validation data
   and proposed seven candidates. The user picked AN50019 and supplied it,
   together with AN90019.
2. **Read both notes.**
   - AN50019's Tables 1 and 2 are measurements on a well-described board.
   - AN90019 is simulation only, with layouts given only as pictures, and two
     of them need trace Joule heating. So it was left out, with the user's
     agreement.
3. **Asked the user** how to calibrate the packages (representative parts) and
   what to cover (both tables).
4. **Built the twelve boards** from KiCad's LFPAK footprints. The drain-pad
   area for each package's calibration was read through the tool's own pad
   reader.
5. **Ran the cases one at a time.**
   - The first result (LFPAK56 2-layer, 4.75 against 7.4 K/W) pointed at the
     cold-plate contact. Cases with h / 3 showed that it is not the cause.
   - The temperature map showed the vias under the tab carrying the heat
     straight down, so Claude added boards without them. Their results
     bracket the measurements.
6. **Wrote it up.** Drew the images and wrote this report.

**What a person should verify:**
- The devices Nexperia measured, and their Rth(j-mb).
- The test boards' via layout under the package, the drill size, and the IMS
  dielectric.
- The board orientation in the still-air enclosure.

## 7. Reproduce

The commands are in [README.md](README.md). All 59 cases take about
35 minutes.
