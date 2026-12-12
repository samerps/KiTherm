#!/usr/bin/env python3
"""Voxel GPU study, step P2: buck DC-DC conduction on the voxel grid, on Apple Metal.

Runs from a checkout of the KiTherm branch `claude/voxel-gpu`. Clone it into a
new folder so your own KiTherm copy is not touched:

    GIT_LFS_SKIP_SMUDGE=1 git clone --branch claude/voxel-gpu --depth 1 https://github.com/samerps/KiTherm kitherm-voxel
    cd kitherm-voxel/case_studies/voxel_gpu
    python3 -m venv ~/voxel-venv && source ~/voxel-venv/bin/activate     # skip if you made it for the probe
    pip install torch numpy scipy matplotlib
    python voxel_gpu_mac.py                      # about 5-15 minutes

Then paste back the block between the "=== VOXEL_GPU SUMMARY" lines (it is
also saved as voxel_gpu_mac_<time>.json next to this script).

For each in-plane cell size (default 0.4, 0.2, 0.1 and 0.05 mm) it:
- rasterises examples/buck_dcdc (KiTherm's own board reader) and times it;
- solves the full case (natural convection per surface group, radiation,
  solder mask, KiTherm's rules) with float32 multigrid-CG on the GPU and
  float64 correction on the CPU, using the fused Metal kernels after they
  pass a self-test against their eager torch twins (else the twins);
- repeats the solve with the eager torch twins on MPS and with torch on
  the CPU at the smaller sizes, for comparison;
- reports per-source Tmax, energy balance, times and memory.
Options: --h 0.4,0.2 --backends metal,mps,cpu --cpu-max-h 0.2
"""
import argparse, json, os, platform, resource, sys, time, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# the KiTherm checkout this script sits in (it holds the kitherm package)
REPO = next((p for p in HERE.parents if (p / "kitherm" / "__init__.py").is_file()), HERE.parents[1])
sys.path.insert(0, str(REPO))

import numpy as np
import torch

SUMMARY, NOTES = {}, []


def _msg(e, n=200):
    return (str(e).splitlines() or [""])[0][:n]


def rss_gb():
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(r / (2**30 if sys.platform == "darwin" else 2**20), 2)


GPU = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else None)


def make_solver(backend, kernels, stats):
    """backend: "metal"/"fused" (fused kernels on the GPU), "mps"/"eager" (eager twins on the GPU), "cpu"."""
    from voxel.device import solve_refined
    dev = "cpu" if backend == "cpu" else GPU

    def solver(op, b, x0, tol):
        x, info = solve_refined(op, b, dev, x0=x0, tol=tol, inner_tol=1e-4, pre=2, post=2,
                                kernels=kernels if backend in ("metal", "fused") else None)
        stats.append({k: info[k] for k in ("outer", "inner_iters", "setup_s", "device_solve_s", "total_s")})
        return x, info
    return solver


def run_case(proj, h, backend, kernels):
    from voxel import drive
    stats = []
    t0 = time.perf_counter()
    res, r, theta = drive.solve_project(proj, h=h * 1e-3, solver=make_solver(backend, kernels, stats), tol=1e-8,
                                        log=lambda *a: None)
    out = dict(h_mm=h, backend=backend, cells=res["cells"], active=res["active"], grid=res["grid"],
               sources={k: round(v["T_max_C"], 3) for k, v in res["sources"].items()},
               energy_err=res["energy"]["error"], linear_solves=res["linear_solves"],
               natural_solves=len(res["natural"]) or 1,
               raster_s=round(res["timing"]["raster"], 2), surfaces_s=round(res["timing"]["surfaces"], 2),
               assemble_s=round(res["timing"]["assemble"], 2), solve_s=round(res["timing"]["solve"], 2),
               device_solve_s=round(sum(s["device_solve_s"] for s in stats), 2),
               mg_setup_s=round(sum(s["setup_s"] for s in stats), 2),
               inner_iters=int(sum(s["inner_iters"] for s in stats)),
               total_s=round(time.perf_counter() - t0, 2), rss_gb=rss_gb())
    if backend != "cpu" and GPU == "mps":
        out["mps_driver_gb"] = round(torch.mps.driver_allocated_memory() / 2**30, 2)
    elif backend != "cpu" and GPU == "cuda":
        out["cuda_peak_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
        torch.cuda.reset_peak_memory_stats()
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--h", default="0.4,0.2,0.1,0.05", help="in-plane cell sizes, mm")
    ap.add_argument("--backends", default="metal,mps,cpu")
    ap.add_argument("--cpu-max-h", type=float, default=0.2, help="smallest h for the mps-eager and cpu runs")
    ap.add_argument("--project", default=str(REPO / "examples/buck_dcdc/buck_dcdc.thermal.json"))
    a = ap.parse_args()
    hs = [float(v) for v in a.h.split(",") if v.strip()]
    backends = [v.strip() for v in a.backends.split(",") if v.strip()]
    FUSED, EAGER = {"metal", "fused"}, {"mps", "eager"}       # the notebook says fused / eager
    mps = GPU is not None
    if not mps:
        NOTES.append("no GPU (MPS or CUDA): only the cpu backend runs")
        backends = [b for b in backends if b == "cpu"]
    SUMMARY["machine"] = dict(python=platform.python_version(), os=platform.platform(), torch=torch.__version__,
                              numpy=np.__version__, gpu=GPU, cpu_count=os.cpu_count(),
                              gpu_name=torch.cuda.get_device_name(0) if GPU == "cuda" else None)
    t_start = time.time()
    try:
        from kitherm import project as P
        proj = P.load(a.project)
        kernels = None
        if FUSED & set(backends):
            try:
                from voxel.kernels import MetalKernels
                from voxel import raster, surfaces as SU
                from voxel.fv import assemble
                from voxel.device import TorchGMG
                kernels = MetalKernels(GPU)
                r = raster.build(proj, h=0.8e-3)
                g = SU.classify(r)
                op, b, _ = assemble(r.model, [(f, "conv", {"h": 10.0, "theta": 0.0}) for f in g.values()])
                st = kernels.self_test(TorchGMG(op, GPU))
                SUMMARY["metal_self_test"] = st
                if max(st.values()) > 1e-4:
                    NOTES.append(f"Metal kernels failed the self-test {st}: using the eager twins")
                    backends = [("eager" if b == "fused" else "mps") if b in FUSED else b for b in backends]
                    kernels = None
            except Exception as e:
                NOTES.append(f"Metal kernels unavailable ({type(e).__name__}: {_msg(e)}): using the eager twins")
                NOTES.append(traceback.format_exc(limit=3))
                backends = [("eager" if b == "fused" else "mps") if b in FUSED else b for b in backends]
                kernels = None
        runs = []
        SUMMARY["runs"] = runs
        for h in hs:
            for be in dict.fromkeys(backends):
                if (be in EAGER or be == "cpu") and h < a.cpu_max_h - 1e-9 and FUSED & set(backends):
                    continue
                print(f"h {h} mm, backend {be} ...", flush=True)
                try:
                    runs.append(run_case(proj, h, be, kernels))
                    print("  ", json.dumps(runs[-1]), flush=True)
                except Exception as e:
                    runs.append(dict(h_mm=h, backend=be, error=f"{type(e).__name__}: {_msg(e)}"))
                    NOTES.append(traceback.format_exc(limit=3))
                if be != "cpu" and GPU == "mps":
                    torch.mps.empty_cache()
                elif be != "cpu" and GPU == "cuda":
                    torch.cuda.empty_cache()
    except Exception as e:
        SUMMARY["error"] = f"{type(e).__name__}: {_msg(e)}"
        NOTES.append(traceback.format_exc(limit=4))
    finally:
        SUMMARY["notes"] = NOTES
        SUMMARY["wall_s"] = round(time.time() - t_start, 1)
        blob = json.dumps(SUMMARY, separators=(",", ":"), default=str)
        print("\n=== VOXEL_GPU SUMMARY v1 (mac conduction P2) ===")
        print(blob)
        print("=== END VOXEL_GPU SUMMARY ===", flush=True)
        try:
            path = HERE / f"voxel_gpu_mac_{time.strftime('%Y%m%d_%H%M%S')}.json"
            path.write_text(blob)
            print(f"(also saved to {path})")
        except Exception:
            pass


if __name__ == "__main__":
    main()
