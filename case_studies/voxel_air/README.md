# Still air and fans with the voxel method

Phase 6 of the voxel plan: the app's voxel method simulates the air. Board,
parts and a box of air are one grid; the air's flow (steady SIMPLEC,
laminar / LVEL / wake-only LVEL, buoyancy, the parts in the air's way) and
the temperatures are solved together on the GPU, with Metal kernels
(`kitherm/voxel/air.py`, `flowsolve.py`, `energy.py`, `msl_flow.py`). It is
the feasibility study's solver (`case_studies/voxel_gpu`, REPORT 5.4),
ported from PyTorch; how it works and its caveats are in
`kitherm/voxel/README.md` (*Air flow*).

**Deck:** `voxel_air_slides.pdf` (`python case_studies/voxel_air/slides.py`).

## Cases

`run_cases.py` runs the study's seven air cases on the 4-layer buck DC-DC
board (`examples/buck_dcdc`, 3.5 W) through the app's code path
(`kitherm.voxel.solve.run`), one after the other:

    python case_studies/voxel_air/run_cases.py --solver metal --cell 0.8

On an Apple M4 (Mac mini, 10-core GPU), 0.8 mm air cells, 12 Dec 2026
(`results/mac_m4/air_cases_20261212.json`):

| Case | Q2 °C | Stopped | Iterations | Time | Study Q2 | Study time | Mesh method Q2 / time + 122 s mesh |
|---|---|---|---|---|---|---|---|
| 2 m/s laminar | 75.6 ± 0.3 | swaying | 360 | 51 s | 75.7 ± 0.3 | 66 s | 74.4 / 398 s |
| 2 m/s LVEL | 72.4 | settled | 180 | 23 s | 72.5 | 31 s | 69.6 / 413 s |
| 2 m/s wake-only LVEL | 73.4 | settled | 360 | 38 s | 73.5 | 52 s | no result (stalls) |
| LVEL, obstacles | 72.5 ± 0.03 | swaying | 360 | 46 s | 72.6 | 60 s | – |
| laminar, obstacles | 73.4 ± 0.6 | swaying | 380 | 68 s | 73.5 ± 0.7 | 98 s | – |
| 0.3 m/s, buoyancy | 96.9 | settled | 380 | 63 s | 97.0 | 80 s | 93.9 / 415 s |
| still air | 106.25 | settled | 460 | 64 s | 106.3 | 75 s | 104.4 / 624 s |

Every part in every case is within 0.3 K of the study (Q2 within 0.12 K), and the energy
balance closes to 0.001 % or better. The app runs 20-30 % faster than the
study's PyTorch code on the same Mac.

Swaying runs give each part's mean over the last 8 checks ± half the range
seen.

**Two fixes from these runs** (the table has the runs after them):

- *Stop rule.* In still air, Q2 was still creeping up by 0.01-0.03 K per
  check (20 iterations) when the first run was marked settled at 400
  iterations (106.21 °C; 4 checks within 0.1 K). *Settled* now also needs
  the trend over the last checks to move the parts less than 0.1 K over
  the next 10 checks, and a one-way creep never counts as *swaying*: the
  run goes on to 460 iterations (64 s) and stops with Q2 flat at
  106.25 °C.
- *Swaying means.* The first runs reported a swaying part's last check
  with the mean's band (laminar 2 m/s: 75.91 ± 0.32, mean 75.58; with
  obstacles 73.81 ± 0.64, mean 73.40). `results()` now reports the mean
  (`T_max_C`; the last check in `T_max_last_C`).
- Still open: laminar with obstacles may have stopped on a slow swing (Q2
  rose for 6 checks, then dipped once; the last two 8-check means were
  0.18 K apart); a longer run would show whether 73.4 holds.

## Grid and box checks

`results/mac_m4/checks_20261212.json` (same Mac):

| Check | Q2 | Q1 | L4 | U1 | Time |
|---|---|---|---|---|---|
| LVEL, 0.4 mm air cells (1.41 M cells) | −0.34 | −0.10 | −0.51 | −0.23 K | 104 s |
| Still air, 0.4 mm air cells (1.71 M) | +0.13 | +0.35 | +0.10 | +0.14 K | 275 s |
| Still air, box about twice as far out on every side | 0.00 | −0.01 | −0.01 | −0.01 K | 237 s |

Changes from the 0.8 mm runs. Halving the air cells in the board's plane
moves the parts by at most 0.5 K; the still-air box's open sides (a still
room outside) do not reach the parts. `--cell 0.4` refines x and y only (z
keeps its layers, the far cells stay about 4 mm), so this is an in-plane
check, not a full grid study.

## Files

- `run_cases.py`: the cases; writes `results/<machine>/<case>.json`.
- `results/mac_m4/air_cases_20261212.json`: the M4 run (the per-case files
  with the iteration history stayed on the Mac).
- `slides.py`, `voxel_air_slides.pdf`: the deck; `app_*.png`: screenshots
  of the app (a cloud run on the CPU test backend, 3 mm air cells).
