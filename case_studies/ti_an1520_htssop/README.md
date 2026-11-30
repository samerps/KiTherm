# TI AN-1520: an exposed-pad TSSOP on six measured test boards

This example compares kitherm with TI's **measured** θJA of the LM2652
(28-lead exposed-pad TSSOP). The reference is AN-1520 (SNVA183B), "A Guide to
Board Layout for Best Thermal Resistance for Exposed Packages", Tables 1–4.

- **Package:** KiCad's own HTSSOP-28 STEP model with a die inside.
- **Boards:** the six test boards from the note:
  - four 4-layer layouts (Ideal, Real#1, Real#2, Real#3);
  - the modified JEDEC board;
  - the old 2-layer board.
- **Conditions:** 2 W, still air.

![θJA by board](cmp_base.png)

| Board | Measured | TI FEA (1.84 W) | Ours, TI's settings | Ours, base case | Base case, hatch floating |
|---|---|---|---|---|---|
| Ideal | 25.5 | 23.6 | 21.0 (−18 %) | **25.0 (−2 %)** | |
| Real#1 | 27.7 | 24.1 | 21.9 (−21 %) | 23.1 (−17 %) | 24.0 (−14 %) |
| Real#2 | 26.3 | 23.8 | 21.7 (−17 %) | 23.0 (−13 %) | 23.5 (−11 %) |
| Real#3 (solder resist) | 25.0 | 20.7 | 20.2 (−19 %) | 21.0 (−16 %) | 21.5 (−14 %) |
| Modified JEDEC | 30.3 | 26.1 | 30.8 (+2 %) | **30.1 (−0.5 %)** | |
| Old 2-layer | 43.4 | – | 51.5 (+19 %) | 53.2 (+23 %) | |

θJA in °C/W.

The two settings differ in their boundaries:
- **TI's settings** follow TI's FEA: board emissivity 0.5, with convection
  computed for an assumed 40 K board rise.
- **The base case** gives each surface its own emissivity (copper 0.15, bare
  FR4 0.9, solder resist 0.9, package 0.7), with convection at the solved
  board rise of about 15 K.

**Results:**
- **With TI's settings,** the copper-rich boards read about 20 % low, and the
  outer copper is worth about twice what was measured: Ideal − modified JEDEC
  comes out at 9.8 °C/W against 4.8 measured.
- **The checks** were each tried in turn:
  - convection from the actual board rise;
  - a lower emissivity;
  - a floating hatch.

  The first two shift every board by about the same amount (1–2 °C/W); the
  floating hatch adds only 0.5–0.8 °C/W.
- **Per-surface emissivity** fixes the outer-copper value: 5.2 against
  4.8 °C/W. It brings Ideal and modified JEDEC within 2 %.
- **Still open:** the cross-hatched boards (Real#1–#3) stay 11–17 % low.
  They match only if their whole surface radiates like copper. The old
  2-layer board's size and top copper aren't given.
- **Sensitivities:** the die attach is the dominant unknown (+4 °C/W for a
  film attach). The mesh ÷ 2 changes θJA by +0.9 %.
- **Vias:** the via build hardly matters here. 35 µm plating or copper-filled
  vias change θJA by −1.6…−4.6 %, and the via model is within +1.3 / −3.2 % of
  a detailed barrel at this geometry (see
  [../via_validation](../via_validation)).

The likely causes, and suggestions for the tool, are in
[REPORT.md](REPORT.md).

![The package: KiCad's HTSSOP-28 with a die inside](package.png)

Slides (16:9 PDF, 19 slides): [TI_AN1520_LM2652_slides.pdf](TI_AN1520_LM2652_slides.pdf).

## Files

| File | What it is |
|---|---|
| `tools/HTSSOP-28-1EP_4.4x9.7mm_P0.65mm_EP3.4x9.5mm.step` | KiCad's STEP model (kicad-packages3D, single file) |
| `tools/HTSSOP-28-1EP_4.4x9.7mm_P0.65mm_EP2.85x5.4mm.kicad_mod` | KiCad's footprint (kicad-footprints, single file); licence in `tools/KICAD_LIBRARY_LICENSE.md` |
| `tools/make_package.py` | Cuts KiCad's solid into mould and leads, trims the pad to 2.85 × 5.4 mm, and adds paddle, die attach and die. Writes `LM2652_HTSSOP28_die.step` and `package.json` |
| `make_boards.py` | The six boards and their projects, plus `<board>_float` variants (hatch not connected). Each board embeds `LM2652_HTSSOP28_die.step` as U1's 3D model (KiCad 10 embedded file), so the boards open in KiCad with the die model and the projects need no file path |
| `study.py` | All cases, one at a time: the six boards; Real#2 power and sensitivities; the checks (h, emissivity, floating hatch, per-surface emissivity). Writes `study_results.json` and `an1520_results.png` |
| `tools/render_results.py` | Package section, boards, dog-bone detail, stack-up, boundary schematic, mesh, temperature maps |
| `tools/plot_checks.py` | Comparison, checks, outer-copper benefit, sensitivity and power charts |
| `tools/render_package.py` | `package.png` |

## Reproduce

```bash
python case_studies/ti_an1520_htssop/tools/make_package.py
```

```bash
python case_studies/ti_an1520_htssop/make_boards.py
```

```bash
python case_studies/ti_an1520_htssop/make_boards.py real1_float real2_float real3_float
```

```bash
python case_studies/ti_an1520_htssop/study.py
```

```bash
python case_studies/ti_an1520_htssop/tools/render_results.py
```

```bash
python case_studies/ti_an1520_htssop/tools/plot_checks.py
```

- **Elmer:** if it is not on the PATH, set `ELMER_CMD`.
- **Re-collecting:** `study.py --collect` reuses solved cases.
- **Time:** each board takes about 3 minutes (575 k tetrahedra, 1 GB), and a
  boundary-only case about 90 s.
