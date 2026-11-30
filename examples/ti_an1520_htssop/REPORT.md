# An exposed-pad TSSOP on six measured boards: simulation against TI's AN-1520

## 1. Goal

TI's AN-1520 measures the junction-to-ambient thermal resistance θJA of one
part, the LM2652 buck regulator in a 28-lead exposed-pad TSSOP, on six test
boards. Only the board layout changes between them:
- how much copper is on the outer layers;
- the size of the "dog bone" ground around the package;
- solder resist;
- the number of layers.

The question: does kitherm reproduce the measured θJA, and the effect
of each layout change?

## 2. Reference

**AN-1520 (SNVA183B, Sept. 2006, rev. April 2013):**
- **Boards (Table 1, Figs. 1–2):**
  - 2.65 × 3.4 in, four layers of 2 / 1 / 1 / 2 oz copper; layer 2 is GND
    and layer 3 is VCC;
  - thermal vias of 0.2 mm under the exposed pad, and dog-bone vias of
    0.46 mm;
  - outside the dog bone, top and bottom are cross-hatched at 50 % copper.
- **Measurement (Table 2):** θJA from the body-diode V<sub>F</sub>, at
  0.5 / 1 / 1.5 / 2 W, in still air.
- **TI's own FEA (Table 4):** 1.84 W, board emissivity 0.5, package emissivity
  0.7.
- **Materials (§5):**

  | Material | k (W/m·K) |
  |---|---|
  | Die | 111 |
  | Die attach | 1.1 |
  | Mould | 0.92 |
  | Leadframe | 370 |
  | Copper | 377 |
  | FR4 | 0.35 |
  | Solder | 57.3 |

| Board | Layout | Measured θJA, 2 W |
|---|---|---|
| Ideal | copper maximised on all layers | 25.5 °C/W |
| Real#1 | dog bone 0.0663 in² top and bottom, hatch elsewhere | 27.7 |
| Real#2 | dog bone twice Real#1 | 26.3 |
| Real#3 | Real#2 plus solder resist | 25.0 |
| Modified JEDEC | no top or bottom copper but the pad landing | 30.3 |
| Old 2-layer | 1 / 1 oz, a 2 in square ground on the back | 43.4 |

**Not stated in the note:**
- the die size and the die-attach thickness;
- the number of pad vias and the dog-bone via layout;
- the hatch pitch, and whether the hatch is connected;
- the surface finish;
- the old 2-layer board's size and top copper.

## 3. Method

**Package** (`tools/make_package.py`).
- Built from KiCad's only 28-lead exposed-pad TSSOP STEP model
  (`HTSSOP-28-1EP_4.4x9.7mm_P0.65mm_EP3.4x9.5mm`), fetched as a single file
  from KiCad's GitLab. KiCad's matching footprint for the LM2652's pad
  (`EP2.85x5.4mm`) has no 3D model of its own.
- KiCad's model is one solid with no internals. It was:
  - cut into the mould and 28 leads;
  - given an exposed pad trimmed to the LM2652's 2.85 × 5.4 mm;
  - fitted with a leadframe paddle, a 25 µm die attach and a
    2.0 × 3.6 × 0.25 mm silicon die (the die size is assumed).
- It is used as the source's 3D part model, with the die as the only heat
  source.

![Package](package.png)

![Section](package_section.png)

**Boards** (`make_boards.py`). Each board places KiCad's footprint and the
package at its centre. Assumed where the note is silent:
- 15 pad vias (3 × 5);
- 6 dog-bone vias on Real#1 and 12 on Real#2, Real#3 and Ideal;
- the dog bone as tabs at the package ends;
- the hatch as a coarse 4 mm grid with the same 50 % copper. Sideways
  conduction depends only on the copper fraction, so it conducts like the
  fine hatch.

![Boards](boards.png)

![Detail](board_detail.png)

![Stack-up](stackup.png)

**Boundaries.** Two sets, both in still air at 25 °C, with 2 W in the die:

| | TI's settings | Base case |
|---|---|---|
| Convection | h 9.1 up / 4.5 down, plate correlation at an assumed 40 K rise | h 7.2 / 3.6, at the solved ~15 K board rise |
| Radiation, board | ε 0.5 everywhere (0.9 on Real#3) | copper 0.15, bare FR4 0.9, edges 0.9, Real#3 0.9 |
| Radiation, package | ε 0.7 | ε 0.7 |

![Boundaries](boundaries.png)

**Mesh and solve.**
- 575 k tetrahedra, 0.12 mm in the package.
- About 3 min and 1 GB per board; boundary-only cases reuse the mesh (about
  90 s).
- The energy balance is 2.000 W in every case.
- Halving the mesh changes θJA by +0.9 %.

![Mesh](mesh.png)

## 4. Results

**At TI's settings,** the copper-rich boards are about 20 % low. They also
sit below TI's own FEA, which is itself 7–17 % below the measurements. The
modified JEDEC board matches (+2 %).

![Comparison](cmp_base.png)

**Hunting the gap.** Each check was run one at a time:

| Check | Effect |
|---|---|
| Convection at the solved board rise | +1.3 °C/W on every board |
| Emissivity 0.15 everywhere | +2.2 °C/W on every board but Real#3 |
| Hatch floating (TI's "dummy region", Fig. 7(d)) | +0.5…0.8 °C/W |
| Per-surface emissivity | the only change that alters the difference between boards |

![Checks](checks_waterfall.png)

**What the outer copper is worth** is the difference between the modified
JEDEC and Ideal boards. With one emissivity for the whole board it stays near
10 °C/W, against 4.8 measured. With per-surface emissivity it is 5.2.

![Outer copper](ideal_minus_jedec.png)

**Final table** (θJA in °C/W):

| Board | Measured | TI FEA | Ours, TI's settings | Ours, base case | Base case, hatch floating |
|---|---|---|---|---|---|
| Ideal | 25.5 | 23.6 | 21.0 | **25.0 (−2 %)** | |
| Real#1 | 27.7 | 24.1 | 21.9 | 23.1 (−17 %) | 24.0 (−14 %) |
| Real#2 | 26.3 | 23.8 | 21.7 | 23.0 (−13 %) | 23.5 (−11 %) |
| Real#3 | 25.0 | 20.7 | 20.2 | 21.0 (−16 %) | 21.5 (−14 %) |
| Modified JEDEC | 30.3 | 26.1 | 30.8 | **30.1 (−0.5 %)** | |
| Old 2-layer | 43.4 | – | 51.5 | 53.2 (+23 %) | |

**Sensitivities** (Real#2):

| Change | Effect on θJA |
|---|---|
| Film die attach, k 0.36 | +4.05 °C/W |
| No board radiation | +3.49 |
| Emissivity 0.15 everywhere (against the base case) | +3.06 |
| Board emissivity 0.9 | −1.50 |
| Convection at 40 K instead of 15 K | −1.27 |
| Hatch floating | +0.53 |
| Halved mesh | +0.20 |

![Sensitivities](tornado.png)

**Power.** From 0.5 to 2 W, the measured θJA falls 4 % and the model's 1 %.
The model's h does not follow the board temperature; only radiation does.

![Power](power.png)

**Temperature.**

![Real#2](heat_real2.png)

![Ideal vs JEDEC](heat_ideal_vs_jedec.png)

![Package](heat_package.png)

## 5. Discussion

**Emissivity is per surface.** The modified JEDEC board is mostly bare FR4,
which radiates well (ε ≈ 0.9). The Ideal board is mostly bare copper or
HASL, which radiates poorly (ε ≈ 0.1–0.2). A single board emissivity of 0.5
makes the copper boards radiate too much and the JEDEC board too little, so
the outer copper looks twice as valuable as it is. With per-surface values,
both boards match within 2 %.

**The hatched boards are the open question.** Half their outer surface is
bare FR4 showing through the hatch, so the base case lets them radiate a
lot, and they read 11–17 % low. They match (−1…−5 %) only if the whole
surface radiates like copper (ε 0.15). Possibilities:
- a finish or residue on the laminate in the openings;
- a finer real hatch that shields the openings;
- the enclosure cutting radiation.

The note doesn't say.

**Real#3** measured only 5 % better than Real#2 with solder resist. The model
gives 8–10 %, and TI's own FEA 13 %. The resist may radiate less than 0.9, or
add thermal resistance over the copper.

**The old 2-layer board's** size and top copper are guesses, so its +19…+23 %
says little.

**The die attach** is the largest single unknown. A film attach adds 4 °C/W,
and the note gives no thickness.

## 6. Lessons learnt and suggestions for kitherm

**Lessons:**
- **Emissivity:** set it per surface, not per board.
- **Convection:** natural-convection h must follow the solved board
  temperature.
- **Package models:** KiCad's STEP models have no die. Some KiCad footprints
  also point to 3D models the library doesn't have.
- **Geometry checks:** geometry mistakes show in the trends. Real#2 first came
  out worse than Real#1, which exposed a keep-out error in the board
  generator.
- **The hatch:** a coarse grid with the same copper fraction is a good
  stand-in.
- **The reference's own FEA:** compare with it too. Part of a gap can be the
  measurement set-up, not the tool.
- **Diagnosing:** boundary-only checks reuse the mesh and cost about 90 s
  each.

**Suggestions:**
- **Boundaries:**
  - emissivity presets per surface type (copper/HASL, ENIG, bare FR4, solder
    mask);
  - natural-convection h iterated from the solved board temperature;
  - a report of the heat split per surface (convection against radiation).
- **Board:**
  - solder mask as a layer (thickness, k 0.3, ε 0.9) covering copper and
    laminate;
  - a hatch-zone option;
  - a preview of zones and keep-outs before meshing.
- **Parts:**
  - a "die inside" option for STEP models that have none;
  - a warning when a footprint's 3D model is missing from the library;
  - die-attach presets (solder, epoxy, film) with thickness.

## 7. How Claude did this study

1. **Read AN-1520** and, with the user, chose Table 2 (measured) and a package
   with a die. Fig. 13 was dropped when the user narrowed the study to the
   28-lead e-TSSOP.
2. **First attempt:** built its own layered package model. At the user's
   request, all of it was reverted and the study restarted on KiCad's own
   HTSSOP-28 STEP. Claude found the one 28-lead exposed-pad model in
   kicad-packages3D, downloaded only that file, trimmed the pad and added the
   die.
3. **Built the six boards** on KiCad's footprint and timed two of them first
   (about 3 min each).
4. **Caught a keep-out error:** Real#2 came out worse than Real#1, which
   pointed to a copper-free band that ran the length of the dog bone. Fixed
   and re-run.
5. **Diagnosed the gap.** The results were about 20 % low, so Claude:
   - ran sensitivities;
   - then the three checks the user asked for;
   - then per-surface emissivity, which explained the outer-copper value.

   Every case was recorded and pushed as it finished.
6. **Wrote it up:** the images, charts and slides.

**What a person should verify:**
- the LM2652 die size, the die attach and the number of pad vias;
- the surface finish of the hatched boards, and whether the hatch is
  connected;
- the old 2-layer board's size and copper.

## 8. Reproduce

The commands are in [README.md](README.md). All cases take about 1.5 h, one
at a time.
