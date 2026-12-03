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
