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
