# Log: automatic voxel cell size

Newest last. 13 Dec 2026.

- 07:57 Started (Sam approved: automatic in-plane size by default, manual override, GPU cell
  budget, a check of one size). Branch from the phases 4-5 branch with phase 7 merged in.
- 08:00 Split `raster.build` into `layout` (levels, outline, parts, grid lines) and the
  rasterising, so `grid_counter(cell_mm)` counts cells without rasterising. Checked identical
  grids and arrays against the old `build` on four set-ups (buck 1 mm, buck with local
  refinement, spokes 0.3 mm, QFN with local refinement).
- 08:05 `autosize.py` v1: copper bottleneck by morphological opening (SciPy EDT on a 20 µm
  raster), connected component of the heat pad, source size / 16, nice sizes, budget. First
  heat-pad rule (pads holding 70 % of the copper area) picked the QFN's signal pins; changed to
  pads with at least 25 % of the largest pad's area.
- 08:08 `make_boards.py`: `trace0`, `trace45` (0.25 mm track, straight and at 45°) and `spokes45`.
- 08:15-09:13 Mac M4 sweep, first part (98 runs; clone `~/kitherm-autosize`, existing venv,
  nothing installed). The remote session looked parked at 08:14 and was wrongly reported as not
  started and restarted; it had been running all along. Lesson: ask the session before assuming.
- 09:00 Feature search took 26 s on the buck board. Down to 1.3 s: search widths only up to
  2.5 × 0.5 mm, a width cap from the features already found, the raster cropped to the part's
  component and 2 mm margin.
- 09:20 Width bias: a 0.25 mm track measured 0.30 mm. Half-pixel disc steps (core where the
  distance ≥ ρ + 0.5 px) and the width read at (k − 0.25) px: within ±0.03 mm on 0.2 to 0.4 mm
  tracks at 0°, 30° and 45° (`tests/test_voxel_autosize.py`).
- 09:30 App: Voxel grid step with an *auto* tick box, the chosen size and why, a feature table,
  the GPU budget row and *Check this cell size*; server job `gridcheck`; CLI `kitherm grid
  [--check] [--json]`. Metal's `recommendedMaxWorkingSetSize` read for the budget.
- 09:45 Cloud CPU shim run of the five small boards at 0.5 to 0.15 mm: the same rises as the M4
  to the last digit printed (the shim and Metal solve the same equations).
- 10:00 First check used Richardson extrapolation from × 1.5, × 1, × 0.75. On the 45° spokes at
  0.2 mm it claimed +3.3 % where the finest grids say about 0.6 %: the rise jumps with the cell
  size (copper edges against cell faces), so three grids do not extrapolate. The check now
  reports the change to the × 0.75 grid, marked when it does not shrink from coarse to fine.
- 10:30 Sweep done: 108 runs, 12 boards, 66 min, no failures. Calibration: 2 cells across left
  +3.5 % on the 45° track; 2.5 cells, 16 per source and 8 % rounding slack put every board within
  1.7 % (fixed 0.2 mm: up to 4.8 %). M4 budget 19.1 M cells (60 % of 11.8 GB).
- 10:35 UI check on the cloud shim: 45° spokes at auto 0.15 mm, *Fine enough*, U1 75.54 / 71.87 /
  71.67 °C, −0.20 K (−0.4 % of the rise), 184 s, no console errors. Screenshot
  `img/app_grid_check.png`.
- 10:40 `analyse.py` → `results/summary.json`; deck `slides.py` (7 pages). Results folder named
  `apple_m4` and home paths stripped from the logs.
