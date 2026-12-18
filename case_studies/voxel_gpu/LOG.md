# Voxel GPU study: session log

Newest entries are at the bottom. Times are UTC.

## 2026-12-02: plan

**Question:** can a rectilinear voxel grid skip KiTherm's slow CPU steps and run the rest on a GPU?
- The skipped steps are the OCC fragment (about 144 s on buck), the Gmsh volume mesh (88–103 s) and the Gmsh air mesh (71–161 s).
- The grid's z planes follow the stack-up.
- On the GPU it would rasterize, assemble and solve conduction and air flow in one conjugate domain.

**Read first:** KiTherm's board reader (`kicad.py`), the project schema (`project.py`), the via model (`model.via_k_eff`, `via_cell`), the BC grouping (`elmer.bc_parts`, `natural`, `mask`), airflow (`airbox`, `airflow`, `flow`), and the validation data in `case_studies/*`.

**Backend survey:**

| Backend | Status | Verdict |
|---|---|---|
| NVIDIA Warp | CPU only on macOS | no Metal path |
| CuPy | CUDA only | no Metal path |
| JAX | jax-metal is unmaintained | no Metal path |
| Taichi | upstream has not released since 2024 | rejected |
| wgpu | no float64, about 2k lines of shaders | rejected |
| MLX | Metal-native, float64 on CPU only | fallback host |
| PyTorch | covers CUDA, MPS and CPU | chosen |

**User decisions:**
- **Framework:** PyTorch plus fused kernels. On Metal the kernels are MSL via `torch.mps.compile_shader`; on CUDA, CuPy or Triton later.
- **GPU priority:** Apple Metal first, Colab CUDA second. The Mac has 16–24 GB of unified memory.
- **Scope:** conduction plus airflow (forced, still air with buoyancy, laminar + LVEL + wake-only LVEL).
- **Order:** a Mac probe first, then conduction, then flow, then Colab.
- **Buck reference:** a fresh KiTherm run on current main. The older numbers disagree (see the table below) and are only noted.

| Buck source | Q2 °C | L4 °C |
|---|---|---|
| README | 88.6 | 79.1 |
| `mesh_speed` | 93.50 | 88.16 |

| Buck airflow source | Q2 °C |
|---|---|
| `airflow_verification` | 71.1 |
| `flow_tolerance` deck, forced | 78.06 |
| `flow_tolerance` deck, still air | 109.27 |

**Reconstructed from the analytic deck:** the series stacks are A = 1.6 mm FR-4 (k 0.3) and B = 1.4 mm FR-4 / 70 µm Cu / 0.2 mm FR-4. The off-centre source is at (15, 15) mm, edge (5, 25), corner (5, 5).

## 2026-12-03: M0, the Mac probe

`voxel_gpu_mac_probe.py` installs nothing. It measures:
- MPS bandwidth and the cost of one small op;
- eager torch stencil, Thomas and dot;
- the same three as Metal kernels via `compile_shader`, checked against eager;
- how `compile_shader` takes `threads=`, `group_size=` and scalars;
- whether `math_mode(safe)` compiles;
- `torch.compile` on MPS;
- MLX `metal_kernel`, if MLX is installed.

**Container dry run (CPU, 4 cores), eager paths only:**
- copy 42 GB/s;
- stencil 1.5 ms per 1 M cells;
- Thomas 7.3 ms per 1 M cells;
- `torch.compile` stencil 1.3 ms per 0.5 M cells (20 s to compile).

The Metal code cannot run here, so it was reviewed separately.

## 2026-12-03: KiTherm baselines, conduction core, multigrid, Metal kernels, flow core

**KiTherm baselines** (main c555d0b, 4-core container, SPARTA on the CPU, run one at a time):
- **Buck conduction, KiCad copper:** Q2 88.63, Q1 81.51, L4 79.09, U1 73.33 °C.
  - 2.69 M tets, 471 s wall, 3.8 GB peak.
  - Stages: copper export 12 s, fragment 123 s, geometry ready at 150 s, surface mesh 56 s, volume mesh to 322 s (mesh done at 331 s), then 3 natural-convection solves of about 30 s each.
  - It matches the example's README. The `mesh_speed` "uniform" numbers (Q2 93.5) are a different mesh.
- **Buck forced air, 2 m/s laminar, obstacles off:** Q2 74.46, Q1 67.15, L4 64.30, U1 59.41 °C.
  - 1056 s in all: air mesh 113 s (858 k tets); flow 494 s for 19 Picard iterations; 3 loop rounds.
  - This differs from the flow-tolerance deck (78.06 / 71.12 / 72.58 / 61.31); noted only.
  - With the default obstacles on, the laminar flow did not settle: KiTherm's documented `FlowNotSettled`.

**Voxel conduction (NumPy float64 reference):**
- Rasterizing buck takes 0.7–0.9 s at 0.2 mm (1.25 M cells, 0.67 M active), using KiTherm's own reader.
- Surface groups and boundary settings come from `elmer.bc_parts`: mask split, finish emissivity, natural groups.
  - Surface areas match KiTherm's within 1–2 %, once the copper wall area is added (≈170 mm²).
- Radiation by Newton cut the linear solves from 22 to 12 per case.
- Energy balance: 1e-10.

**Buck, frozen KiTherm h (tier T1):**

| Cell size | Q2 °C | Q1 °C | L4 °C | U1 °C |
|---|---|---|---|---|
| 0.4 mm | 93.1 | — | — | — |
| 0.2 mm | 92.4 | — | — | — |
| 0.2 mm, with copper walls | 91.33 | 81.99 | 79.91 | 75.17 |

Against KiTherm, the walled 0.2 mm run is +2.7 K on Q2, +0.5 on Q1, +0.8 on L4 and +1.8 on U1. The refinement study and the built-in-copper KiTherm baseline are queued.

**Multigrid:**
- x-y semicoarsening, aggregation-Galerkin coarse operators with the x-y faces scaled by 0.5, zebra z-line Gauss-Seidel.
- As a CG preconditioner it needs 46 iterations to 1e-5, which is 1e-4 K on buck at 0.4 mm. AMG (pyamg) needs 59 to 1e-10.
- float32 on the device with float64 correction on the host: 3 outer passes, 105 inner iterations, 9e-9 K from float64.

**Metal kernels** (`apply7`, `zline_color`, `restrict2`, `prolong_add`) and the probe's kernels were compiled from the same MSL source as C++ (`voxel/msl_host.py`). They match their eager twins exactly.

**Air flow (PyTorch):**
- Staggered grid, QUICK advection, wall shear, incremental pressure projection, implicit z diffusion.
- The channel flow reaches the exact discrete steady parabola. Implicit z gives 4.3× fewer steps.

**Coupled air and solid:**
- One grid, a solder mask in series on the masked board faces, radiation from the solid faces.
- pyamg's AIR solver handles the advection-diffusion energy in 17 iterations and 2.4 s, against 100 s for a direct solve.
- The buck air box matches KiTherm's (x −75…125, y ±46, z −10…21.6 mm): 1.4 M cells at 0.4 mm.
- Forced and still-air drivers run end to end, and the energy balance closes within 0.2 %.
- Eager torch on the CPU takes about 1.5 s per flow step at 125 k cells, so real resolutions need the GPU kernels.

## 2026-12-03 (later): sweeps

The study queue hit the container's background time limit during check B at 0.5 mm. Everything before it had finished; check B 0.5 mm was queued again after the via and z-refinement runs, one heavy job at a time.

**Analytic, stack B** (buried 70 µm plane), three grids:
- Finest-grid error +0.02 … +0.45 %. The exception is the 2 mm square, at +1.34 %.
- The three-grid order is 0.7–0.9, with error ratios rising (6.99 → 3.46 → 1.34 % on the 2 mm square). The grids are still pre-asymptotic: steep gradients cross the 0.2 mm FR-4 above the plane, so Richardson over-corrects and is not used for stack B.
- Run: 1524 s, 5.5 GB peak.

**Buck refinement, tier T1** (KiTherm's h frozen), z grid fixed:

| h | Q2 | Q1 | L4 | U1 | time |
|---|---|---|---|---|---|
| 0.4 | 90.58 | 81.32 | 79.47 | 74.94 | 9 s |
| 0.2 | 90.56 | 81.41 | 79.34 | 74.39 | 47 s |
| 0.1 | 90.72 | 81.53 | 79.50 | 74.50 | 288 s |

Tier T2 (the voxel solver's own h loop) is within 0.05 K of T1 at every h.

**Diagnosis of the Q2 offset** (+2.1 K against KiTherm's 88.63):
- Same in both models:
  - copper area per layer, within 2.5 %;
  - the via set (289 holes, same drills and spans);
  - the attach area (23.1 mm²);
  - the body-to-attach drop (1.1 K) and the attach-to-copper drop (< 0.1 K).
- Different: in the voxel run every layer under Q2 is about 2 K hotter (F.Cu 89.4 against KiTherm's 87.5, the bottom dielectric 86.4 against 84.8). The board-average surface temperatures still agree.
- So the difference is spreading resistance in the board around Q2.
- Part of it is KiTherm's own mesh error. Linear tets are too stiff: they read low, as the analytic deck shows, and the 0.75× mesh moved Q2 up 0.23 K. Extrapolating KiTherm's two meshes puts Q2 at 89.2 (order 2) to 89.6 °C (order 1).
- The z-refinement runs test the voxel side.

**Check B:**
- 2 mm: 50.45 °C; 1 mm: 49.25 °C (KiTherm coupled 46.16, extrapolated about 47.8).
- First-order extrapolation from these two gives about 48.0.
- The CPU costs 0.23 and 0.63 s per step; 2000 steps to settle.

## 2026-12-03 (later): via sweep, buck z refinement, 0.05 mm

- **Via sweep, 16 cases** (`results/vias.json`, 420 s, 0.9 GB):
  - k_eff column at 0.05 mm: within ±0.75 % in 12 of 16 cases.
  - The four outside: inner planes 2 and 4 (−2.0 and −3.8 %, falling slowly), drill 0.6 (−1.5 %) and fill copper (+1.1 %).
  - Resolved barrel at 10 µm: within +1 % in 12 of 16. It drifts up with refinement; where it reads +1 … +2 %, it agrees with KiTherm's fine tets, so the reference is probably about 1 % low there.
- **Buck T1, z refined** (2 cells per copper layer, dielectric cells halved):
  - 0.2 mm: Q2 90.44 °C (1.9 M cells, 224 s).
  - 0.1 mm: Q2 90.48 °C (10.8 M cells, 1111 s, 7.4 GB).
  - With x-y and z refined together, Q2 moves +0.03 K. Best estimate about 90.5 °C, uncertain by a few tenths of a kelvin (two grids, one z level).
- **Buck T1, 0.05 mm with z fixed:** Q2 90.88 °C (19.5 M cells, GMG float64, 4040 s, 5.7 GB). x-y-only refinement drifts +0.16 K per halving because the z cells stay coarse.
- **Model gap on Q2:** +1.8 K over KiTherm's default mesh. U1 +1.1 K; Q1 and L4 within 0.3 K.
  - Against KiTherm's two-mesh extrapolation the gap is 0.2–1.3 K. The range depends on the size ratio: the nominal 4/3, or 1.16 from the tet count.
  - Vias are unlikely to be the cause (the buck-like via cells read too conductive), but this has not been measured directly.
- **Review pass** (two reviewer agents, numbers and claims) applied to REPORT §4.2–4.3 and the slides:
  - convergence restated as a best estimate;
  - the extrapolation ratio made explicit;
  - the via explanations softened: the solid-plane treatment is shared by both voxel via models, and the barrel is not converged;
  - four time roundings fixed.
- **Check B at 0.5 mm** (325 k cells) started at 05:10, alone.

## 2026-12-03 (evening): check B at 0.5 mm, CPU tests, review fixes

- **Check B at 0.5 mm:** 48.27 °C (325 k cells, 3500 steps, 9401 s; 2.6 s per flow step, 2.7 s with the energy solves; 27 Poisson iterations per step; 1.1 GB).
  - Tmax overshot to 48.35 °C at step 1500, then settled from below.
  - The sequence 50.45 → 49.25 → 48.27 °C falls 1.21 then 0.98 K. The first-order estimate of 48.0 °C from the two coarser grids is withdrawn.
- **`tests/test_voxel_gpu.py`** (CPU, about 75 s): the analytic series against the deck, the exact 1D case, two source cases on both stacks, the via k_eff column, and every MSL kernel (as C++) against its eager twin, on even and odd multigrid levels.
- **Bug fixed in `voxel_gpu_mac_flow.py`:** the kernel self-test grid is 10 cells wide, below the multigrid's 12-cell floor, so `TorchGMG` built one level and `self_test` raised IndexError. It now passes `min_xy=4`. Found by the new test before any Mac run.
- **Review pass** (three reviewer agents: numbers, physics, code). Applied:
  - **Check B grids are not a systematic refinement.** I had written that the wall z cell stays 0.4 mm. In fact the board-top air cell is the block layer's z cell (1 / 1 / 0.5 mm); the air cells under the board and on the block top are 0.49 mm on all three grids; y over the block is 2.5 / 1 / 0.5 mm; the z grid is the same at 2 and 1 mm. No order or extrapolation is given.
  - **`--dz-wall` reached only the block top and the board underside.** A run started with it was stopped after about 25 minutes. The option now also grades the block layer from dz_wall at the board top and the block top, and the result records the actual first air cells (`wall_cells_mm`). The default grids are unchanged. The corrected run (1 mm, 0.1 mm air cells on every z face, 212 k cells) was started alone.
  - **The KiTherm reference:** its 47.8 °C fit is not a firm reference (KiTherm check H). Its finer meshes read 46.67 (uniform) and 46.78 °C (0.12 mm cells on the block's faces), and they rise with face refinement while the voxel falls. The report now gives the bracket of about 46.8–48.3 °C instead of a 2 % gap.
  - **Bug fixed in `voxel_gpu_mac.py` (Colab):** the notebook asks for backends `fused,eager,cpu`, but the script built the fused kernels only for `metal`. On Colab the "fused" runs would have used the eager path, and the eager and CPU runs would have gone down to 0.05 mm. The aliases are now accepted everywhere.
  - Smaller fixes: per-step cost with and without the energy solve, energy balance in W, the far-field cells (4 mm in x-y, about 2.6 mm in z), the boundary-layer estimate (about a third of the layer, a flat-plate estimate), the exact-1D test tolerance.

## 2026-12-11: picked up again, check B wall-cell run, CPU timings

- The 3 Dec session lost the `--dz-wall 0.1` run to a container restart (it had reached step 2000). Main merged into the branch (conflicts in `kitherm/build.json` and `docs/decks.json`; both deck entries kept).
- **Check B, 1 mm with 0.1 mm air cells on every z face:** 49.07 °C (212 k cells, settled at 1500 steps, 3803 s, 2.5 s per step, 43 Poisson iterations per step; outlet 0.5 W). Plain 1 mm read 49.25 °C, so the z wall cells account for only 0.18 K. The fall to 48.27 °C at 0.5 mm comes mostly from the in-plane cells. Next useful run: 0.5 mm with `--dz-wall 0.1` (about 0.7 M cells, roughly 8 h on the CPU), left for a GPU.
- REPORT §5.1: container CPU timings for buck conduction (0.31–19.5 M cells) and check B.
- Mac and Colab run guide sent to Sam; §5.2 and §6 wait on those numbers.

## 2026-12-12: first Mac runs (Apple M4, 10 GPU cores, 16 GB, macOS 27.2, PyTorch 2.15)

- **Probe (M0):** passed. Metal kernels via `torch.mps.compile_shader` work and match to 2e-7. The fused 7-point stencil reaches 46–78 GB/s (eager PyTorch only 13–15 GB/s); triad 93 GB/s; kernel launch 1.6 µs against 3.1–3.5 µs per eager op; a host sync costs about 160 µs. MLX 0.32.5 works too, at about the same speed as the Metal kernels.
- **Flow runner:** the kernel self-test passed, but every run failed with `RuntimeError: Undefined type Double`: float64 NumPy arrays were sent to MPS with `torch.as_tensor(..., dtype=float32, device="mps")`. Fixed with `voxel/tdev.py` (cast in NumPy, then move) at every host-to-device copy.
- The buck section then failed with `No module named 'kitherm'`. The runners now find the checkout by walking up to the folder that holds `kitherm/__init__.py`.
- The `kitherm` import error was the clone, not the path: the Mac has no `git-lfs`, so the checkout stopped at the LFS videos before writing `kitherm/`. Clone commands (README, `voxel_gpu_mac.py`, the notebook) now set `GIT_LFS_SKIP_SMUDGE=1`.
- Second float64 error on MPS: device-to-host copies cast on the device (`.to("cpu", torch.float64)`). Now `.to("cpu").to(torch.float64)` (`voxel/device.py` twice, `voxel/flow.py`). Quick check at 0.8 mm on the M4: GPU and CPU agree to 3 decimals (Q2 90.296 °C), 1.8 s with the Metal kernels against 4.5 s on the CPU.
- **Mac runs, all results** (`results/mac_m4/`): conduction 0.4–0.05 mm on Metal (5.0 / 15.9 / 121 / 802 s; Q2 90.59 / 90.59 / 90.75 / 90.91 °C), MPS eager and M4 CPU at 0.4 and 0.2 mm (agree to 3 decimals). Same-Mac KiTherm build 202 / 195 s (≈122 s geometry and mesh), solve only 67 s, Q2 88.65 °C. Air flow: channel 34 s; check B 49.21 (1 mm) and 48.33 °C (0.5 mm, 658 s vs 9401 s on the container CPU); buck 2 m/s laminar not settled after 3 flow-throughs (Q2 77.8), LVEL wake 74.9 and LVEL 73.9 °C (settled); still air swung 102.5–103.9 °C (Q2) and was stopped after window 10.
- `run_forced(max_ft=...)` and a `settled` flag (the Mac session's cap, ported); the Mac runner caps the buck cases at 3 flow-throughs.
- **KiTherm air flow on the same Mac** (`results/mac_m4/kitherm_air_20261212.json`): laminar 2 m/s 398 s (+122 s mesh), Q2 74.4; still air 624 s, Q2 104.4 (both match the cloud runs within 0.05 K); LVEL 413 s, Q2 69.6 (voxel 73.9); LVEL wake: KiTherm's flow stalled at 1.9 % against its 1 % limit and wrote no result. KiTherm beats the voxel solver on every air case it finishes (1.4×, 1.8×, ≥ 4×): steady flow solve against time marching.
- **Steady air solver** (built and run on the Mac, code not yet committed): buck 0.8 mm laminar 73 s, LVEL 32 s, LVEL wake 57 s, still air 87 s, 0.3 m/s with buoyancy 83 s (KiTherm 398 / 413 / – / 624 / 415 s plus 122 s mesh). Obstacles (KiTherm's boxes) and buoyancy added; numbers in `results/mac_m4/steady_20261212.json`, REPORT §5.4.
- **Q2 gap** (container, buck with no tracks/zones/vias): KiTherm uniform 298.08, adaptive converged 299.97; voxel 305.54 (0.2 mm), 304.33 (0.05 mm board cells). Attach areas, materials and surface heat losses match. Remaining 1.6 % of the rise is grid spread in both codes. REPORT §5.5, `results/q2gap_nocu.json`, `fig_q2gap.png`.
- **Deck:** new slides for the same-Mac comparison, the steady solver, obstacles and buoyancy, the Q2 gap, caveats and the recommendation (REPORT §6).

## 2026-12-18: frozen archive

- The voxel method lives in `kitherm/voxel` now. `tests/test_voxel_gpu.py` runs the study's conduction checks (analytic series, exact 1D case, small source, via k_eff column, MG-CG with inactive cells, a turned STEP part) on `kitherm.voxel` instead of this folder's `voxel/`. Two expected differences in the part check: kitherm mixes the conductivities of edge cells and puts heat on the die's share of each cell.
- This folder's own checks moved to `test_study.py` (by hand; PyTorch, pyamg, a C++ compiler): the same conduction checks on the study's code, the MSL kernels against their torch twins, `op7`, `steady`, the study's `native`, and `kitherm.voxel`'s flow kernels against `voxel.steady` (moved from `tests/test_voxel_air.py`). All 10 pass (container CPU, PyTorch 2.16).
- `voxel/` is no longer changed. Nothing in `kitherm` or `tests` imports it.

