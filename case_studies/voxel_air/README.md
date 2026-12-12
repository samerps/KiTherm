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
| 2 m/s laminar | 75.9 ± 0.3 | swaying | 360 | 52 s | 75.7 ± 0.3 | 66 s | 74.4 / 398 s |
| 2 m/s LVEL | 72.4 | settled | 180 | 23 s | 72.5 | 31 s | 69.6 / 413 s |
| 2 m/s wake-only LVEL | 73.4 | settled | 360 | 38 s | 73.5 | 52 s | no result (stalls) |
| LVEL, obstacles | 72.5 ± 0.03 | swaying | 360 | 46 s | 72.6 | 60 s | – |
| laminar, obstacles | 73.8 ± 0.6 | swaying | 380 | 68 s | 73.5 ± 0.7 | 98 s | – |
| 0.3 m/s, buoyancy | 96.9 | settled | 380 | 63 s | 97.0 | 80 s | 93.9 / 415 s |
| still air | 106.2 | settled | 400 | 58 s | 106.3 | 75 s | 104.4 / 624 s |

Every part in every case is within 0.5 K of the study, and the energy
balance closes to 0.001 % or better. The app runs 20-30 % faster than the
study's PyTorch code on the same Mac.

**Stop rule.** In still air, Q2 was still creeping up by 0.01-0.03 K per
check (20 iterations) when the run was marked settled (4 checks within
0.1 K). Since then (`air.Settle`), *settled* also needs the trend over the
last checks to move the parts less than 0.1 K over the next 10 checks, and
a one-way creep never counts as *swaying*.

## Files

- `run_cases.py`: the cases; writes `results/<machine>/<case>.json`.
- `results/mac_m4/air_cases_20261212.json`: the M4 run (the per-case files
  with the iteration history stayed on the Mac).
- `slides.py`, `voxel_air_slides.pdf`: the deck; `app_*.png`: screenshots
  of the app (a cloud run on the CPU test backend, 3 mm air cells).
