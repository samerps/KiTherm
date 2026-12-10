# TO-220 standing upright: through-hole parts in KiTherm

Can KiTherm simulate a through-hole part, such as a TO-220 MOSFET standing up
with its tab in the air? Yes. This study runs a TO-220 standing on a small
board, from KiCad's own library footprint and 3D model. It changes how the
part is set up one step at a time, and checks the results against the
datasheet rating.

![The boards: pads only, a drain pour, and the drain pour with the edited model](boards.png)

*Left to right: pads only; a 20 × 12 mm drain pour on both sides; the drain
pour with the edited model (tab joined to the centre lead, leads trimmed).
KiCad 10 renders of the generated boards.*

## Setup

- **Board:** 50 × 50 mm, 1.6 mm FR4, two layers of 1 oz copper, solder mask,
  lying flat. Either the footprint's pads only (`to220_plain`), or a
  20 × 12 mm pour on the drain (centre pad) on both sides (`to220_pour`).
- **Part:** KiCad's `TO-220-3_Vertical` footprint and STEP model, embedded in
  the board. Copper comes from KiCad (`kicad-cli`, KiCad 10.0.8).
- **Heat:** 1 W, still air at 25 °C, natural convection and radiation
  (ε 0.9) on every surface. At 1 W the junction ends up near 100 °C. That is
  close to the conditions datasheets give for their θJA (Infineon: measured
  at Tj ≈ 90 °C).
- **Solver:** SPARTA (the tool's own assembly), 50–115 k elements. Halving
  every mesh size (238 k elements) moved θJA by 0.1 K/W.

How the part is set up, from the tool's default to the most realistic:

| Setup | What it is |
|---|---|
| one solid | the library model as it comes (body, tab and leads one solid): the default suggestion puts the heat in all of it, at the effective 20 W/mK |
| split | *Split by colour*: the metal (tab and leads, C194 lead frame) split off the body; the body makes the heat |
| die on the tab | split, plus *Die inside* on the tab (new here): a 4 × 4 × 0.25 mm silicon die on 25 µm of solder against the tab, inside 0.8 W/mK moulding |
| edited model | `tools/TO-220-3_Vertical_edited.step` (`tools/join_tab.py`): the tab joined to the centre lead, and the leads trimmed to 2 mm below the board |

In KiCad's model the centre lead stops 1.26 mm below the tab, with moulding
in between. In a real TO-220 they are one piece of copper (the drain). The
library leads also hang 8.15 mm below the board, where real boards trim them.

## Results

![θJA of each setup, with the datasheet rating](theta_ja.png)

| Board | Setup | θJA (K/W) | Heat from the part / board (W) |
|---|---|---|---|
| pads only | one solid (default suggestion) | 80.2 | 0.85 / 0.15 |
| pads only | split, body makes the heat | 74.8 | 0.82 / 0.18 |
| pads only | die on the tab | 92.2 | 0.88 / 0.12 |
| pads only | die on the tab, holes empty, no fillet | 92.3 | 0.88 / 0.12 |
| pads only | die on the tab, edited model | 86.9 | 0.84 / 0.16 |
| drain pour | die on the tab | 86.9 | 0.78 / 0.22 |
| drain pour | die on the tab, edited model | **60.8** | 0.54 / 0.46 |
| drain pour | as above, holes empty, no fillet | 61.1 | 0.54 / 0.46 |
| drain pour | as above, no fillet | 61.0 | 0.54 / 0.46 |

**Against the datasheet.** Datasheets of TO-220 MOSFETs rate θJA at 62 K/W
for the free-standing part, for example Infineon's
[IRFB7540](https://www.infineon.com/assets/row/public/documents/24/49/infineon-irfb7540pbf-datasheet-en.pdf)
(62 K/W maximum, "TO-220"). Other vendors give 62.5. That is a package
rating, and its test setup (board, leads, fixture) is not given. No fully
specified measurement of a TO-220 in still air was found, so this is a
plausibility check, not a validation.

- The most realistic setup, with the drain pour, reads **60.8 K/W, 2 % under
  the rating**.
- With pads only, the same part reads 87 K/W, 40 % above it. Almost all the
  heat then leaves through the package's own faces, about 550 mm² at about
  18 W/m²K (10.5 convection, 8 radiation), which is about 98 K/W on its
  own. A rating of 62 K/W needs more surface, or heat drawn off through the
  leads. A test fixture or socket holding long leads would do that.
- **Junction to tab:** the die is 0.7–0.85 K above the mean temperature of
  the tab and centre lead at 1 W. The datasheet's θJC is 0.95 K/W maximum.
  This is not a θJC test (that needs the tab held at a fixed temperature),
  but it is the right size.

![A cut through the centre lead: materials and temperature (pads only, library model)](section_plain_die.png)

*Pads only, library model: the die stands on the tab. The moulding between
the centre lead and the tab holds the heat in the package; the board stays
at 40–75 °C.*

![The same cut with the edited model on the drain pour](section_pour_edited_die.png)

*Drain pour, edited model: the tab and the centre lead are one piece of
copper, so the heat reaches the drain pour through the lead.*

## What it shows

1. **Through-hole parts work.** The leads pass through the plated holes and
   meet the copper on both sides. The board meshes and solves in under
   10 s here, and the heat balance closes to 0.00 %.
2. **The die on the tab matters.** Heat made in the whole body (one solid,
   or split) reads 12–17 K/W cooler than heat made in a die behind the
   moulding.
3. **The model matters more than the solver.** The library model's gap
   between the tab and the centre lead cuts the heat's path to the drain
   copper. On the pour board, joining them takes θJA from 86.9 to 60.8 K/W.
   With pads only it changes little (92.2 to 86.9 K/W), because there is no
   copper to draw the heat into.
4. **Solder in the hole and the fillet change little** (0.3 K/W, under
   0.5 %). The lead fills most of the hole, and the pad's plating already
   joins both sides. They are modelled by default because they cost almost
   nothing.

## Not modelled

- the heat drawn off by a test fixture, a socket or wires on the leads;
- a heatsink on the tab (a convection or fixed-temperature boundary on the
  part's faces would stand in for one, but its contact needs its own
  surface group);
- the tin plating of the tab and leads, whose emissivity is much lower than
  the 0.9 used everywhere here;
- the solder fillet on the part's own side.

## Files

| File | What |
|---|---|
| `make_boards.py` | generates the four boards and the nine projects |
| `study.py` | runs them one after the other into `study_results.json` (`--mesh-check`: half the mesh sizes) |
| `tools/join_tab.py` | makes the edited model from the library one |
| `tools/figures.py` | the chart and the sections |
| `slides.py` | the PDF slide deck, `to220_vertical_slides.pdf` |
| `tools/TO-220-3_Vertical.*` | KiCad library footprint and 3D model (KiCad 10.0.8; CC-BY-SA 4.0 with the KiCad libraries' exception) |

```bash
python case_studies/to220_vertical/tools/join_tab.py
python case_studies/to220_vertical/make_boards.py
KICAD_CLI=<kicad-cli> python case_studies/to220_vertical/study.py --mesh-check
python case_studies/to220_vertical/tools/figures.py
python case_studies/to220_vertical/slides.py
```
