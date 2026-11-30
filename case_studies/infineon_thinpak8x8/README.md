# Infineon ThinPAK 8x8: Rth against via matrix (AN_201708_PL52_023, Figures 17 and 18)

This example compares kitherm with Infineon's **measurements** of the
IPL65R230C7 CoolMOS C7 (ThinPAK 8x8, PG-VSON-4-1) on ten thermal-via variants.
The source is section 5.1 of "Thermal performance of surface mount
semiconductor packages" (AN_201708_PL52_023, V1.0).

Infineon's measurement, per variant:
- The board sits on a heatsink over a Sil-Pad K-10.
- The device is powered through its body diode.
- Rth = (mould-compound top temperature from a thermal camera − heatsink
  temperature next to the device) / P.

![Rth per variant](rth_vs_variant.png)

| Variant | Outer matrix | Vias | Covered (mm²) | Measured | Empty vias | Filled vias | 2 oz Cu |
|---|---|---|---|---|---|---|---|
| 1 | 3×5 @1.5 | 15 | 31.7 | 10.8 ± 1.4 | 18.4 | 16.4 | 18.1 |
| 2 | 4×7 @1.5 | 28 | 61.3 | 10.7 ± 0.7 | 12.9 | 11.7 | |
| 3 | 5×9 @1.5 | 45 | 99.1 | 6.9 ± 1.0 | 10.9 | 9.9 | 9.8 |
| 4 | 6×11 @1.5 | 66 | 145.9 | 8.0 ± 1.0 | 10.1 | 9.3 | |
| 5 | 7×13 @1.5 | 91 | 201.7 | 6.3 ± 1.3 | 9.7 | 9.0 | |
| 6 | 8×15 @1.5 | 120 | 266.5 | 5.7 ± 1.5 | 9.6 | 8.8 | 7.9 |
| 7 | 9×17 @0.75 | 153 | 99.1 | 7.4 ± 0.7 | 7.5 | 7.1 | 6.8 |
| 8 | 11×21 @0.75 | 231 | 145.9 | 8.2 ± 1.5 | 7.1 | 6.7 | |
| 9 | 13×25 @0.75 | 325 | 201.7 | 6.4 ± 0.9 | 6.9 | 6.5 | |
| 10 | 15×29 @0.75 | 435 | 266.5 | 6.2 ± 0.3 | 6.8 | 6.5 | 5.7 |

Rth in K/W. Every variant also has the inner 3 × 5 matrix at 1.5 mm.

- **Reproduced:** the reduction from V1 to V6 is 48 % in the model and about
  48 % in the measurement.
- **Dense variants (V7–V10):** within or close to the measured error bars.
- **1.5 mm variants (V1–V6):** the model is 2–4 K/W above the measurement,
  and 7.6 K/W on V1.
- **Via density:** the model finds the dense matrices clearly better than the
  1.5 mm ones over the same area; the measurement does not.

The likely causes are in [REPORT.md](REPORT.md).

![The ten variants](layouts.png)

Slides (16:9 PDF, 12 slides): [ThinPAK8x8_Via_Study_slides.pdf](ThinPAK8x8_Via_Study_slides.pdf).

## Files

| File | What it is |
|---|---|
| `make_boards.py` | Writes `reference.json`, the ten `thinpak8x8_V<n>.kicad_pcb` boards and their `.thermal.json` projects (needs shapely) |
| `study.py` | Runs all cases one at a time: baseline, filled vias (V1–V10), 2 oz copper (V1, V3, V6, V7, V10), TIM h ×0.5 / ×2 (V1, V3, V6), halved mesh (V1, V6). Writes `study_results.json` and `rth_vs_variant.png` |
| `tools/render_results.py` | Draws `layouts.png`, `copper_V<n>.png` and `heat_V<n>.png` (V1, V3, V6) |

## Reproduce

```bash
python case_studies/infineon_thinpak8x8/make_boards.py
```

```bash
python case_studies/infineon_thinpak8x8/study.py
```

```bash
python case_studies/infineon_thinpak8x8/tools/render_results.py
```

- **Elmer:** if it is not on the PATH, set `ELMER_CMD`.
- **Re-collecting:** `study.py --collect` reuses cases that are already
  solved, without solving them again.
