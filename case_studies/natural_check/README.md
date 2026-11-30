# Natural convection against 22 measured still-air boards

`natural_check.py` checks the tool's natural-convection h (`h_mode:
"natural"`) against every still-air measurement in the repo. Each board
runs three cases on one mesh (only the boundaries change); emissivities are
the example's own:

| Case | What |
|---|---|
| fixed | the example's own still-air boundaries: the h each study set by hand from a plate correlation at one temperature rise |
| nat_own | natural from the solved temperature, every face with its own orientation and length (the edges' thickness, the body's size): the default |
| nat_board | the same, but the board's edges and the parts' faces take the board top's h (`natural.small_faces: "board"`) |

The boards are:
- TI AN-1520: six boards at 2 W;
- the LM1117 datasheet: four TO-252 layouts at 1 W;
- Nexperia AN50019: twelve LFPAK boards, in a JESD51-2 enclosure.

θ is the source's `rth_K_per_W`, as each study reports it.

**Why the check:** on AN-1520's Ideal and modified JEDEC boards, natural
read 9–11 % low. Its small faces get much more than the board: the edges
25 and the package 14–32 W/m²K, against 7 on the board top. The buoyant
airflow simulation gives them 14 and 2–5. So `nat_board` tests whether the
small faces should simply share the board's h.

## Results

| Set | Board | Measured | Fixed h | Natural (own) | Natural (board) |
|---|---|---|---|---|---|
| AN-1520 | Ideal | 25.5 | 24.98 (−2.0 %) | 22.50 (−11.8 %) | 23.90 (−6.3 %) |
| AN-1520 | Real#1 | 27.7 | 23.11 (−16.6 %) | 21.78 (−21.4 %) | 22.83 (−17.6 %) |
| AN-1520 | Real#2 | 26.3 | 23.01 (−12.5 %) | 21.68 (−17.5 %) | 22.73 (−13.6 %) |
| AN-1520 | Real#3 | 25.0 | 21.08 (−15.7 %) | 20.24 (−19.0 %) | 21.04 (−15.8 %) |
| AN-1520 | modified JEDEC | 30.3 | 30.12 (−0.6 %) | 28.66 (−5.4 %) | 29.96 (−1.1 %) |
| AN-1520 | old 2-layer | 43.4 | 53.28 (+22.8 %) | 48.52 (+11.8 %) | 52.08 (+20.0 %) |
| LM1117 | L1 (pads only) | 103 | 116.38 (+13.0 %) | 103.67 (+0.7 %) | 118.65 (+15.2 %) |
| LM1117 | L3 | 60 | 66.50 (+10.8 %) | 61.88 (+3.1 %) | 68.02 (+13.4 %) |
| LM1117 | L6 | 47 | 40.50 (−13.8 %) | 39.48 (−16.0 %) | 42.10 (−10.4 %) |
| LM1117 | L9 | 63 | 80.88 (+28.4 %) | 73.17 (+16.1 %) | 82.21 (+30.5 %) |
| Nexperia | LFPAK33 FR4 1L | 48 | 49.80 (+3.8 %) | 50.74 (+5.7 %) | 51.78 (+7.9 %) |
| Nexperia | LFPAK33 FR4 2L | 41 | 44.06 (+7.5 %) | 44.70 (+9.0 %) | 45.50 (+11.0 %) |
| Nexperia | LFPAK33 FR4 4L | 36 | 41.07 (+14.1 %) | 41.88 (+16.3 %) | 42.57 (+18.2 %) |
| Nexperia | LFPAK33 IMS | 16 | 16.07 (+0.4 %) | 16.79 (+4.9 %) | 17.62 (+10.1 %) |
| Nexperia | LFPAK56 FR4 1L | 42 | 44.96 (+7.0 %) | 45.25 (+7.7 %) | 46.94 (+11.8 %) |
| Nexperia | LFPAK56 FR4 2L | 36 | 39.48 (+9.7 %) | 39.68 (+10.2 %) | 40.96 (+13.8 %) |
| Nexperia | LFPAK56 FR4 4L | 34 | 37.07 (+9.0 %) | 37.47 (+10.2 %) | 38.61 (+13.6 %) |
| Nexperia | LFPAK56 IMS | 13 | 13.18 (+1.4 %) | 13.86 (+6.6 %) | 14.73 (+13.3 %) |
| Nexperia | LFPAK88 FR4 1L | 36 | 42.59 (+18.3 %) | 42.00 (+16.7 %) | 44.53 (+23.7 %) |
| Nexperia | LFPAK88 FR4 2L | 32 | 37.33 (+16.7 %) | 36.88 (+15.3 %) | 38.83 (+21.3 %) |
| Nexperia | LFPAK88 FR4 4L | 30 | 35.32 (+17.7 %) | 35.13 (+17.1 %) | 36.91 (+23.0 %) |
| Nexperia | LFPAK88 IMS | 12 | 12.34 (+2.8 %) | 12.93 (+7.8 %) | 13.89 (+15.7 %) |

θ in °C/W (K/W). Energy balance within 0.05 % in every run.

**Mean error / mean |error|:**

| Set | Fixed h | Natural (own) | Natural (board) |
|---|---|---|---|
| AN-1520 (6) | −4.1 % / 11.7 % | −10.6 % / 14.5 % | −5.7 % / 12.4 % |
| LM1117 (4) | +9.6 % / 16.5 % | +1.0 % / 9.0 % | +12.2 % / 17.4 % |
| Nexperia (12) | +9.0 % / 9.0 % | +10.6 % / 10.6 % | +15.3 % / 15.3 % |
| **All 22** | **+5.6 % / 11.1 %** | **+3.1 % / 11.4 %** | **+9.0 % / 14.9 %** |

## Chart

`parity_plot.py` draws KiTherm against the measurements (natural convection,
the faces' own lengths) for the README: `docs/images/measured_vs_kitherm.png`.

![KiTherm against the measured boards](../../docs/images/measured_vs_kitherm.png)

## What it says

- **The default stays.** Natural with the faces' own lengths is as close
  as the studies' hand-set h (mean |error| 11.4 against 11.1 %). It has the
  smallest bias of the three (+3.1 %), and it needs no h typed in.
- **The board's h on the small faces is worse** (+9.0 % / 14.9 %).
  - It helps only where the model already reads cool (AN-1520's copper-rich
    boards, LM1117 L6).
  - On the small boards the edges and the package carry a real share of
    the heat, and their own high h is what matches: LM1117 L1 +0.7 %
    against +15.2 %.
  - It stays available (`"natural": {"small_faces": "board"}` in the
    project), off by default.
- **"Natural reads 9–11 % cool" was AN-1520 only.**
  - On LM1117 natural is the closest (+1.0 % mean).
  - On Nexperia every method reads 8–15 % hot, with the hand-set h as
    well. So that is not the air: the JESD51-2 enclosure, the parts'
    models or the board's copper.
  - The spread from board to board (−21 to +17 %) is bigger than any
    difference between the convection rules: the board model sets most of
    it.
- **The buoyant airflow simulation** was run on AN-1520's Ideal and
  modified JEDEC only (3 h each, `case_studies/airflow_verification`, check K):
  +7.0 / −0.5 % at 1 W, against natural's −11.4 / −9.1 %. It hasn't run on
  the other 20 boards.

## Running it

```bash
KICAD10_3DMODEL_DIR=<KiCad 3D models> python case_studies/natural_check/natural_check.py --work <scratch folder>
```

- **3D models:** LM1117 needs KiCad's `Package_TO_SOT_SMD.3dshapes/TO-252-2.step`
  under `KICAD10_3DMODEL_DIR`.
- **Time:** 66 solves, about 1 h with `--jobs 3`.
- **Results:** `results.json`, rows and the summary. `--sets an1520,lm1117,nexperia`
  picks the sets.
