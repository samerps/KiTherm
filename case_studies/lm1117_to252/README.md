# LM1117 TO-252: θJA against copper area (validation)

kitherm compared with measured data. The reference is the LM1117
datasheet (National Semiconductor, October 2002). Its Table 1 lists θJA of the
TO-252 package on 16 copper layouts, measured in still air at 25 °C on 2 oz
copper. Figures 13 and 14 draw the test pattern "in actual scale". Four
layouts are modelled here:

| Layout | Copper | Board (mm) | Measured θJA | Simulated (baseline) | Error |
|---|---|---|---|---|---|
| 1 | pads only (0.0123 in²) | 28.3 × 13.2 | 103 °C/W | 116.3 | +12.9 % |
| 3 | 0.3 in² device side | 28.3 × 28.2 | 60 | 66.5 | +10.9 % |
| 6 | 1.0 in² device side | 34.2 × 41.2 | 47 | 40.5 | −13.8 % |
| 9 | 0.6 in² far side (no vias) | 36.9 × 25.3 | 63 | 80.8 | +28.3 % |

![θJA vs copper area](theta_vs_area.png)

![The four boards](boards.svg)

The study write-up is in [REPORT.md](REPORT.md).

## Files

| File | What it is |
|---|---|
| `reference.json` | Table 1 (all 16 layouts) and the test-pattern copper as rectangles, extracted from the datasheet figures |
| `tools/extract_pattern.py` | Makes `reference.json` from the datasheet PDF (`pdfimages`, numpy, pillow, scipy) |
| `tools/TO-252-2.kicad_mod` | The KiCad library footprint (CC-BY-SA 4.0 with the KiCad library exception) |
| `tools/TO-252-2.step` | The KiCad library 3D model (same licence), embedded in every board: the boards open in KiCad 10 with their model and need no library path |
| `make_boards.py` | Writes the four `.kicad_pcb` boards and their `.thermal.json` projects (needs shapely) |
| `study.py` | Runs baseline + 5 sensitivity cases per layout, one at a time; writes `study_results.json` and `theta_vs_area.png` |
| `tools/render_boards.py` | Draws `boards.svg` from the boards as kitherm reads them |
| `tools/render_results.py` | After the study: `copper_L<n>.png` (copper as meshed) and `heat_L<n>.png` (temperature maps and a section) |

## Reproduce

```bash
python case_studies/lm1117_to252/tools/extract_pattern.py LM1117.pdf
```

```bash
python case_studies/lm1117_to252/make_boards.py
```

```bash
python case_studies/lm1117_to252/study.py
```

```bash
python case_studies/lm1117_to252/tools/render_results.py
```

- **3D model:** `make_boards.py` reads the TO-252-2 STEP model through
  `${KICAD10_3DMODEL_DIR}`, which KiCad 10 sets. Without it, use `--no-step`
  for a box source.
- **Elmer:** if it is not on the PATH, set `ELMER_CMD`.
- **Re-collecting:** `study.py --collect` collects the cases that are already
  solved, without solving them again.
