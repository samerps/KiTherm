# Nexperia AN50019: LFPAK MOSFETs on four PCB substrates, cold plate and still air

This example compares kitherm with Nexperia's **measured**
Rth(j-amb) in AN50019 Rev. 3.0, "Thermal boundary condition study on MOSFET
packages and PCB substrates":
- **Packages:** LFPAK33, LFPAK56 and LFPAK88.
- **Substrates:** FR4 1-, 2- and 4-layer, and IMS.
- **Board:** 70 × 50 × 1.6 mm, a 1" square of 2 oz copper on every layer, and
  25 µm plated vias on a 1.2 mm array.
- **Boundaries:** clamped onto a liquid-cooled cold plate (Table 1), or in a
  JESD51-2 still-air enclosure (Table 2).

![Rth by substrate](rth_by_substrate.png)

| Package | Substrate | Cold plate: measured | Model (vias under tab / none) | Still air: measured | Model (vias under tab / none) |
|---|---|---|---|---|---|
| LFPAK33 | FR4 1-layer | 21.2 | 19.8 | 48 | 49.8 |
| LFPAK33 | FR4 2-layer | 13.1 | 9.1 / 11.6 | 41 | 44.0 / 45.8 |
| LFPAK33 | FR4 4-layer | 9.7 | 7.7 / 10.7 | 36 | 41.0 / 43.7 |
| LFPAK33 | IMS | 6.0 | 5.1 | 16 | 16.1 |
| LFPAK56 | FR4 1-layer | 16.7 | 14.9 | 42 | 44.9 |
| LFPAK56 | FR4 2-layer | 7.4 | 4.8 / 7.7 | 36 | 39.5 / 41.3 |
| LFPAK56 | FR4 4-layer | 5.6 | 4.0 / 6.9 | 34 | 37.0 / 39.5 |
| LFPAK56 | IMS | 3.5 | 2.3 | 13 | 13.2 |
| LFPAK88 | FR4 1-layer | 9.8 | 12.6 | 36 | 42.6 |
| LFPAK88 | FR4 2-layer | 4.8 | 3.1 / 5.7 | 32 | 37.3 / 38.7 |
| LFPAK88 | FR4 4-layer | 3.9 | 2.6 / 5.0 | 30 | 35.3 / 37.0 |
| LFPAK88 | IMS | 2.1 | 1.6 | 12 | 12.3 |

Rth(j-amb) in K/W; "none" is the board with no vias under the drain tab.

- **Ordering:** every trend is reproduced. Rth falls from 1-layer to 2-layer
  to 4-layer to IMS, and from LFPAK33 to LFPAK56 to LFPAK88, in both
  conditions.
- **Still air:** within +0.4…+18 % on all twelve boards, and within 3 % on
  IMS.
- **Cold plate, multi-layer boards:** the measurements lie between the two
  via layouts. With vias under the drain tab the model is 20–36 % low;
  without them it is −11…+28 %. The note does not say whether the array
  continues under the package.
- **Mesh:** halving every element size changes Rth by 1 %.

The likely causes are in [REPORT.md](REPORT.md).

![Packages on the copper square](layouts.png)

Slides (16:9 PDF, 12 slides): [Nexperia_AN50019_LFPAK_slides.pdf](Nexperia_AN50019_LFPAK_slides.pdf).

## Files

| File | What it is |
|---|---|
| `make_boards.py` | Writes `reference.json`, the twelve `an50019_<package>_<substrate>.kicad_pcb` boards and their projects, plus six `_tabfree` diagnostic boards (needs shapely) |
| `tools/LFPAK33/56/88.kicad_mod` | The KiCad library footprints (CC-BY-SA 4.0 with the KiCad library exception) |
| `study.py` | Runs every case one at a time: cold plate, cold plate with h / 3, still air; LFPAK56 sensitivities (still-air h ×0.7 / ×1.3, IMS dielectric k 1 / 3, halved mesh); the tab-free diagnostic. Writes `study_results.json` and `rth_by_substrate.png` |
| `tools/render_results.py` | Draws `layouts.png` and `heat_LFPAK56_<substrate>.png` |

## Reproduce

```bash
python case_studies/nexperia_an50019/make_boards.py
```

```bash
python case_studies/nexperia_an50019/study.py
```

```bash
python case_studies/nexperia_an50019/tools/render_results.py
```

- **Elmer:** if it is not on the PATH, set `ELMER_CMD`.
- **Re-collecting:** `study.py --collect` reuses cases that are already
  solved, without solving them again.
