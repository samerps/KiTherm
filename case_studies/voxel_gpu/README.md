# Voxel grid on the GPU: a feasibility study

**Status:** in progress. Log: [`LOG.md`](LOG.md).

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
| M0 | Mac probe: what Metal and PyTorch MPS can do (`voxel_gpu_mac_probe.py`) | written; waiting for a Mac run |
| P0 | Fresh KiTherm baselines on buck (conduction, forced air, still air) | to do |
| P1 | Conduction reference solver (NumPy, float64); analytic and via checks | to do |
| P2 | Buck conduction; multigrid; Metal kernels; Mac runner | to do |
| F1–F3 | Air flow: projection solver, Metal kernels, buck forced and still air, LVEL | to do |
| C1 | Colab notebook (CUDA) | to do |
| R | Report, deck, recommendation | to do |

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
