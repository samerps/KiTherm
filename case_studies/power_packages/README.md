# TO-247 and DPAK: more power packages in KiTherm

Does the TO-220 check (`case_studies/to220_vertical`) carry over to other
power packages? This study runs two more of KiCad's own library parts the
same way: a **TO-247** standing upright (through-hole, die on the side of
the tab) and a **DPAK** (TO-252, surface mount, die lying on the tab). Both
work. Each needed one fix in the tool, found here, and the results land
close to the datasheet ratings once the board matches theirs.

![The boards: TO-247 on a drain pour, DPAK on its footprint only, DPAK on a one square inch pad](boards.png)

*Left to right: the TO-247 on a 24 × 14 mm drain pour; the DPAK on its
footprint only; the DPAK on a one square inch drain pad. KiCad 10 renders of
the generated boards.*

## Setup

- **Board:** 50 × 50 mm, 1.6 mm FR4, two layers of 1 oz copper, solder mask,
  lying flat (the same board as the TO-220 study).
  - TO-247: the footprint's pads only (`to247_plain`), or a 24 × 14 mm drain
    pour on both sides (`to247_pour`).
  - DPAK: the footprint only (`dpak_min`, the datasheets' "minimum pad"), or
    the drain tab's pad grown to 25.4 × 25.4 mm on top (`dpak_1in2`, the
    datasheets' "1 in² PCB").
- **Parts:** KiCad's `TO-247-3_Vertical` and `TO-252-2` footprints and STEP
  models (in `tools/`), embedded in the boards. Copper from `kicad-cli`
  (KiCad 10.0.8).
- **Heat:** 1 W, still air at 25 °C, natural convection and radiation
  (ε 0.9) on every surface.
- **Solver:** SPARTA, 90–200 k elements. Halving every mesh size moved θJA by
  0.02 K/W (TO-247, 454 k elements) and 0.9 K/W (DPAK, 340 k elements).

| Setup | TO-247 | DPAK |
|---|---|---|
| the tool's suggestion | the model is one solid: all of it makes the heat | the model's tab and leads are solids of their own: the body makes the heat, the metal is C194 |
| split | metal split off by colour (`d2d1c7`), the body makes the heat | (the same as the suggestion) |
| die | split + a 6 × 6 × 0.25 mm die on 25 µm of SnPb against the tab, *Sits on: the side of a tab* | a 3 × 3 × 0.25 mm die on 25 µm of SnPb on the tab, *Sits on: a pad* |
| edited model | `tools/TO-247-3_Vertical_edited.step` (`tools/join_tab.py`): the tab joined to the centre lead, leads trimmed to 2 mm below the board | |

KiCad's TO-247 model, like its TO-220, stops the centre lead 2.74 mm below the
tab, with moulding in between; in the real part they are one piece of copper.

## Results

![θJA of every setup, with the datasheet ratings](theta_ja.png)

| Setup | θJA (K/W) | Datasheet (max) |
|---|---|---|
| TO-247, pads only, suggestion | 44.6 | |
| TO-247, pads only, split | 41.2 | |
| TO-247, pads only, die | 53.3 | |
| TO-247, pads only, die, edited model | 50.6 | |
| TO-247, drain pour, die | 51.0 | |
| TO-247, drain pour, die, edited model | **38.4** | 40, free air (IRFP460A, IRFP4668) |
| DPAK, footprint only, suggestion | 106.1 | |
| DPAK, footprint only, die | **126.6** | 110 (IRLR024N) |
| DPAK, 1 in² pad, die | **48.5** | 50, "mounted on 1 in square PCB (FR-4)" (IRLR024N) |

- **TO-247** behaves like the TO-220: with KiCad's model as it is, the tab
  has no metal path to the board and θJA sits 27–33 % above the rating.
  Joined to the centre lead and on a drain pour it reads 38.4 K/W, 4 % under
  the 40 K/W rating (the TO-220 read 60.9 against 62).
- **DPAK on one square inch:** 48.5 K/W against 50, with the board carrying
  83 % of the heat. On its footprint alone it reads 127 K/W, 15 % over the
  110 K/W rating; that rating's board is not given, and at 1 W this case runs
  to 152 °C.
- **Die to tab:** 0.03–0.12 K at 1 W (TO-247 datasheets give θJC 0.29–0.45
  K/W, DPAK 3.3 K/W for a much smaller die than the 3 × 3 mm used here).
- The datasheets give no board or fixture for their θJA. Treat these as
  plausibility checks, not a validation.

![TO-247, drain pour, edited model: cut through the centre lead](section_to247_pour_edited_die.png)

![DPAK on one square inch: cut through the die along the board](section_dpak_1in2_die.png)

## What the study fixed in the tool

1. **A DPAK's die hung off its tab.** *Die inside* centred the die on the
   moulding, and a DPAK's tab reaches out of one side of it: the 3 × 3 mm die
   hung 0.37 mm past the tab's inner edge, into the moulding. A die sitting on
   a pad is now centred on the part of that pad the body covers (offsets count
   from there), and the placement says when the die still reaches past the
   pad's edge. Centred pads (QFN, HTSSOP) are unchanged.
2. **The TO-247 crashed Gmsh.** Its oval through-hole pads are true arcs in
   KiCad's copper, but the solder on them was a polygon: where the chords met
   the arc they left crescents of bare copper with zero-angle tips round the
   solder, and the multi-threaded surface mesher segfaulted on every run
   (single-threaded it meshed). The solder on a through-hole pad's own side
   now stays 50 µm inside the pad, like the fillet on the far side. The TO-220
   study moved by at most 0.11 K/W.
3. **The TO-247's die sat in its mounting hole.** The hole goes through the
   moulding in front of the tab, and the default die position (the middle of
   the tab's face) put the die's top in it, in air. A die on a tab is now
   checked against the moulding; without a user offset it slides down (or up)
   in 0.25 mm steps to the first place it fits, and says so. With an offset it
   stops with a message.

## Files

- `make_boards.py`: the boards and projects (`python
  case_studies/power_packages/make_boards.py`).
- `study.py`: runs every setup one at a time into `study_results.json`
  (`--mesh-check` adds the half-size meshes).
- `tools/figures.py`: the sections and the θJA chart. `slides.py`: the deck,
  `power_packages_slides.pdf`.
- `tools/join_tab.py`: the edited TO-247 model.
- `tools/`: KiCad library footprints and STEP models (KiCad libraries,
  CC-BY-SA 4.0 with the KiCad library exception).

Datasheets: Vishay IRFP460A (TO-247, RthJA 40 K/W max, RthJC 0.45);
Infineon IRFP4668PbF (TO-247, RθJA 40 max, RθJC 0.29); Infineon IRLR024N
(D-Pak, RθJA 110 max, 50 max on a 1" square FR-4 PCB, RθJC 3.3).
