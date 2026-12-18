# Voxel grid on the GPU: a feasibility study

> **Frozen archive (18 Dec 2026).** The voxel method now lives in `kitherm/voxel` (KiTherm 0.4.0), and `tests/` checks that code. This folder keeps the study as it was run, so its results stay reproducible: its `voxel/` package is not imported by `kitherm` or `tests`, and is not updated. Its own checks run by hand: `python -m pytest case_studies/voxel_gpu/test_study.py` (needs PyTorch, pyamg and a C++ compiler).

**Status:** results and recommendation in [`REPORT.md`](REPORT.md) §5–6 and the deck; open: the steady air solver code (built on the Mac), the air-case gap, CUDA timings. Log: [`LOG.md`](LOG.md).

**Question:** can a KiTherm project run on a rectilinear voxel grid instead of tetrahedra, and run fast on a GPU?
- The grid is uniform or graded in x-y. Its z planes follow the stack-up, so thin copper is one or two cells thick.
- No OCC fragment and no Gmsh mesh: the board is rasterized onto the grid directly.
- Conduction and air flow are solved in one conjugate domain: forced air, still air with buoyancy, laminar or LVEL.

**Targets:**
- Apple Metal first (Apple Silicon, float32);
- CUDA second (Google Colab T4, L4, A100);
- the CPU as the reference.

**Compared against:** KiTherm's own results on the same projects, the analytic series, and measured θJA.

## Steps

| Step | What | Status |
|---|---|---|
| M0 | Mac probe: what Metal and PyTorch MPS can do (`voxel_gpu_mac_probe.py`) | written and tested on the CPU; waiting for a Mac run |
| P0 | Fresh KiTherm baselines on buck (conduction, forced air, still air, built-in copper, finer mesh) | done (`results/kitherm_*.json`) |
| P1 | Conduction reference solver (NumPy, float64); analytic and via checks | done (analytic within 0.06 % on stack A; via k_eff column ±0.75 % in 12 of 16 cells) |
| P2 | Buck conduction; multigrid; Metal kernels; Mac runner (`voxel_gpu_mac.py`) | converged on the CPU (Q2 90.5 °C, KiTherm 88.6); waiting for a Mac run |
| F1–F3 | Air flow: projection solver, Metal kernels, LVEL, buoyancy, Mac runner (`voxel_gpu_mac_flow.py`) | written; check B at 0.5 mm 48.27 °C against KiTherm 46.2–46.8, neither grid-converged; 0.1 mm wall cells at 1 mm move it only −0.18 K (49.07 °C), so in-plane cells drive it; waiting for a Mac run |
| C1 | Colab notebook (`voxel_gpu_colab.ipynb`, from `make_notebook.py`) | written; waiting for a Colab run |
| R | Report ([`REPORT.md`](REPORT.md)), deck, recommendation | draft |

## Running the Mac probe

Create a virtual environment yourself; the script installs nothing.

```bash
python3 -m venv ~/voxel-venv
```

```bash
source ~/voxel-venv/bin/activate
```

```bash
pip install torch numpy mlx
```

```bash
python voxel_gpu_mac_probe.py
```

It runs in about 1–3 minutes. It prints a block between `=== VOXEL_GPU SUMMARY` lines and saves the same data as `voxel_gpu_probe_<time>.json`.

## Running the conduction and air-flow runs on the Mac

They need this branch's checkout, because they use KiTherm's board reader. Clone it into a new folder, so your own KiTherm copy is not touched. `GIT_LFS_SKIP_SMUDGE=1` skips the videos (Git LFS); without it, a Mac with no `git-lfs` stops the checkout before it writes the `kitherm` folder:

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone --branch claude/voxel-gpu --depth 1 https://github.com/samerps/KiTherm kitherm-voxel
```

```bash
cd kitherm-voxel/case_studies/voxel_gpu
```

```bash
pip install torch numpy scipy pyamg matplotlib
```

```bash
python voxel_gpu_mac.py
```

```bash
python voxel_gpu_mac_flow.py
```

The conduction run takes about 5–15 minutes; the air-flow run 15–40 minutes, or longer with `--full`. Each prints a Summary block to paste back.

## On Colab (CUDA)

Upload `voxel_gpu_colab.ipynb`, choose a GPU runtime, then **Run all**. It clones this branch, runs both sets of runs and prints one Summary block.

## Files

| File | What |
|---|---|
| `voxel/grid.py`, `raster.py` | the rectilinear grid; KiTherm project → per-cell conductivities (copper sub-row face conductances, vias, parts) |
| `voxel/fv.py`, `surfaces.py`, `drive.py` | finite volumes; KiTherm's surface groups and BCs (`elmer.bc_parts`); natural-h loop with radiation |
| `voxel/solve.py`, `mg.py`, `device.py` | pyamg / direct references; geometric multigrid; float32 GPU solve with float64 correction |
| `voxel/kernels.py`, `flow_kernels.py` | fused kernels (one source: MSL, CUDA via `cuda_host.py`, C++ via `msl_host.py`) |
| `voxel/flow.py`, `conjugate.py`, `airdomain.py`, `turb.py`, `drive_air.py` | air flow, conjugate energy, KiTherm's air box, LVEL, forced and buoyant drivers |
| `voxel/analytic.py`, `check_analytic.py`, `check_vias.py`, `check_b.py` | the verification rungs |
| `figures.py`, `slides.py` | figures and the deck |
