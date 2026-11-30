# GN005: GS66508P, PCB thermal resistance against number of thermal vias

This example reproduces Figure 6 of GaN Systems' application note GN005, "PCB
Thermal Design Guide for GaN Enhancement Mode Power Transistors" (rev 150318).
The setup:
- a GS66508P (GaNPX, bottom thermal pad) dissipating 10 W;
- a 2-layer 1.6 mm FR4 board with 2 oz copper;
- 0.3 mm thermal vias on a 0.64 mm grid, 25 µm plating;
- a 0.25 mm TIM (k 3 W/m·K) onto a 25 °C heatsink;
- eight copper and via layouts (Figure 4).

The goal is the trend, not the exact numbers.

![R_PCB vs vias](rpcb_vs_vias.png)

| Layout | Vias drawn (table) | R_PCB kitherm | R_PCB GN005 | R_TIM kitherm | R_TIM GN005 | R_PCB, filled vias |
|---|---|---|---|---|---|---|
| 1 | 30 (30) | 5.52 | 11.54 | 4.92 | 5.25 | 4.21 |
| 2 | 48 (48) | 3.86 | 7.97 | 3.50 | 3.98 | 3.00 |
| 3 | 70 (70) | 3.21 | 6.46 | 2.72 | 2.83 | 2.55 |
| 4 | 90 (96) | 3.00 | 5.65 | 2.35 | 2.13 | 2.41 |
| 5 | 116 (123) | 2.80 | 5.13 | 2.08 | 1.95 | 2.27 |
| 6 | 142 (150) | 2.76 | 5.05 | 2.02 | 1.92 | 2.24 |
| 7 | 170 (179) | 2.73 | 4.91 | 1.99 | 1.85 | 2.23 |
| 8 | 200 (210) | 2.71 | 4.87 | 1.97 | 1.80 | 2.21 |

All resistances are in °C/W.

- **Trend reproduced:** RθPCB falls steeply to layout 5 and then flattens.
  - By layout 5, 96.8 % of the drop from layout 1 to 8 has happened (GN005:
    96.1 %).
  - The ratio of layout 1 to layout 8 is 2.04 (GN005: 2.37).
- **RθTIM:** agrees in absolute value within −12…+10 %.
- **RθPCB:** comes out at 0.48–0.56 × GN005 throughout, a near-constant factor
  discussed in [REPORT.md](REPORT.md).

![The eight layouts](layouts.png)

Slides (16:9 PDF, 12 slides): [GN005_Thermal_Vias_slides.pdf](GN005_Thermal_Vias_slides.pdf).

## Files

| File | What it is |
|---|---|
| `tools/extract_layouts.py` | Reads Figure 4 from the PDF's vector paths into `reference.json`: vias, copper, pads and thermal pad in mm, scaled by the 0.64 mm via grid; plus Table 1 |
| `make_boards.py` | Writes the eight `gn005_L<n>.kicad_pcb` boards and their `.thermal.json` projects (needs shapely) |
| `study.py` | Runs baseline + filled vias for all 8 layouts, and a halved mesh for layouts 1 and 8, one at a time; writes `study_results.json` and `rpcb_vs_vias.png` |
| `tools/render_results.py` | Draws `layouts.png`, `copper_L<n>.png` and `heat_L<n>.png` (layouts 1, 5, 8) |

## Reproduce

```bash
python case_studies/gn005_gs66508p/tools/extract_layouts.py GN005.pdf
```

```bash
python case_studies/gn005_gs66508p/make_boards.py
```

```bash
python case_studies/gn005_gs66508p/study.py
```

```bash
python case_studies/gn005_gs66508p/tools/render_results.py
```

- **Elmer:** if it is not on the PATH, set `ELMER_CMD`.
- **Re-collecting:** `study.py --collect` reuses cases that are already
  solved, without solving them again.
