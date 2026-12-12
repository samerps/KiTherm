#!/usr/bin/env python3
"""Voxel GPU study, step F2: air flow (forced and still air) on Apple Metal.

Runs from a checkout of the KiTherm branch `claude/voxel-gpu` (see
voxel_gpu_mac.py for the clone). In your own virtual environment:

    pip install torch numpy scipy pyamg
    python voxel_gpu_mac_flow.py                 # quick set, about 15-40 minutes
    python voxel_gpu_mac_flow.py --full          # adds the finer grids (longer)

Paste back the block between the "=== VOXEL_GPU SUMMARY" lines (also saved as
voxel_gpu_mac_flow_<time>.json next to this script). Nothing is installed by
the script.

What runs (all float32 on the GPU; the energy equation is solved on the CPU with
pyamg, as the flow's coupling to it is the steady energy solve):
1. self-tests: every fused flow kernel and multigrid kernel against its eager
   torch twin on the GPU (they fall back to the twins if one fails);
2. a channel flow (the exact parabola), for a speed baseline;
3. KiTherm's airflow check B (1 W block on a board in a 2 m/s duct; KiTherm's
   coupled reference 46.16 C) at 1.0 and 0.5 mm cells;
4. examples/buck_dcdc in forced air (2 m/s, laminar, obstacles off; KiTherm:
   Q2 74.46, Q1 67.15, L4 64.30, U1 59.41 C) at 0.8 mm (and 0.4 mm with --full);
5. the same board with LVEL and wake-only LVEL turbulence at 0.8 mm (KiTherm: LVEL
   reads cool, wake-only LVEL less so);
6. the same board in still air with buoyancy at 0.8 mm (KiTherm's buoyant loop:
   Q2 104.44, Q1 97.11, L4 95.23, U1 87.90 C).
Each part reports cells, time steps, ms per step, pressure iterations per step,
energy-solve time and the temperatures.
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


def self_tests(dev):
    """Flow kernels vs eager twins; multigrid kernels vs twins. -> (ok, results)."""
    from voxel import grid as G
    from voxel.flow import MAC, FlowBC
    from voxel.flow_kernels import FlowKernels
    from voxel.kernels import MetalKernels
    from voxel.device import TorchGMG
    out = {}
    g = G.Grid(G.graded(0, 12e-3, 4e-3, 8e-3, 0.5e-3, 1.2, 2e-3), G.uniform(0, 6e-3, 0.6e-3),
               G.graded(0, 5e-3, 1e-3, 2e-3, 0.1e-3, 1.3, 1e-3))
    F = np.ones(g.shape, bool); nz, ny, nx = g.shape
    F[2:5, 3:6, nx // 2 - 2:nx // 2 + 2] = False
    kinds = {"-x": "inlet", "+x": "outlet", "-y": "slip", "+y": "wall", "-z": "slip", "+z": "open"}
    m = MAC(g, F, FlowBC(kinds, U=1.3), 1.6e-5, device=dev, dtype=torch.float32, implicit_z=True)
    gen = torch.Generator().manual_seed(0)
    for a in (m.u, m.v, m.w):
        a.copy_(torch.randn(a.shape, generator=gen).to(dev))
    m._apply_velocity_bc()
    du, dv, dw = m.rhs(None)
    K = FlowKernels(m, device=dev)
    ku, kv, kw = K.rhs(m.u, m.v, m.w)
    for name, a, b, ax in (("mom_u", ku, du, 2), ("mom_v", kv, dv, 1), ("mom_w", kw, dw, 0)):
        op = (m._solidmask(ax) > 0.5).to(b.dtype)
        b = b * op
        out[name] = float((a - b).abs().max() / (b.abs().max() + 1e-30))
    for comp, arr in (("u", m.u), ("v", m.v), ("w", m.w)):
        q = arr.clone()
        m._zsolve(arr, comp, 1e-3)
        K.zsolve(q, comp, 1e-3)
        out[f"zsolve_{comp}"] = float((q - arr).abs().max() / (arr.abs().max() + 1e-30))
    mk = MetalKernels(dev)
    out.update(mk.self_test(TorchGMG(m.pop, dev, min_xy=4)))  # the 10-cell-wide test grid needs a lower floor for 2 levels
    ok = max(out.values()) < 1e-4
    return ok, out


def channel(dev, kernels, poisson):
    from voxel import grid as G
    from voxel.drive_air import make_flow
    g = G.Grid(G.uniform(0, 40e-3, 0.25e-3), G.uniform(0, 4e-3, 0.2e-3), G.uniform(0, 2e-3, 0.1e-3))
    dom = dict(grid=g, fluid=np.ones(g.shape, bool), U=0.1,
               kinds={"-x": "inlet", "+x": "outlet", "-z": "wall", "+z": "wall", "-y": "slip", "+y": "slip"})
    m, ps, st = make_flow(dom, dev, torch.float32, kernels, poisson)
    t, n = 0.0, 0
    if dev == "mps":
        torch.mps.synchronize()
    elif dev == "cuda":
        torch.cuda.synchronize()
    t0 = time.perf_counter()
    while t < 0.5:
        dt = m.max_dt(); m.step(dt, ps); t += dt; n += 1
    if dev == "mps":
        torch.mps.synchronize()
    elif dev == "cuda":
        torch.cuda.synchronize()
    el = time.perf_counter() - t0
    u = m.u[:, 5, -2].cpu().numpy(); z = g.zc
    ua = 6 * 0.1 * (z / 2e-3) * (1 - z / 2e-3)
    return dict(cells=g.size, steps=n, ms_per_step=round(1e3 * el / n, 3), umax=float(u.max()),
                profile_err=float(np.abs(u - ua).max() / 0.15),
                poisson_its_per_step=round(st["iters"] / max(1, st.get("calls", n)), 2))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--only", default="", help="comma list of: selftest,channel,checkB,buck_forced,buck_lvel,buck_still")
    a = ap.parse_args()
    dev = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
    SUMMARY["machine"] = dict(python=platform.python_version(), os=platform.platform(), torch=torch.__version__,
                              device=dev, cpu_count=os.cpu_count(),
                              gpu_name=torch.cuda.get_device_name(0) if dev == "cuda" else None)
    only = set(v for v in a.only.split(",") if v)
    want = lambda k: not only or k in only
    t_start = time.time()
    try:
        kernels = dev in ("mps", "cuda")
        poisson = "device"
        if want("selftest") and kernels:
            try:
                ok, st = self_tests(dev)
                SUMMARY["self_test"] = st
                if not ok:
                    NOTES.append("a kernel failed its self-test: using the eager twins")
                    kernels = False
            except Exception as e:
                NOTES.append(f"self-test error ({type(e).__name__}: {_msg(e)}): using the eager twins")
                NOTES.append(traceback.format_exc(limit=3))
                kernels = False
        if dev == "cpu":
            NOTES.append("no GPU: CPU only (eager torch); runs will be slow")
        SUMMARY["kernels"] = kernels
        runs = SUMMARY.setdefault("runs", [])

        def run(name, fn):
            print(f"{name} ...", flush=True)
            t0 = time.perf_counter()
            try:
                r = fn()
                r = {k: v for k, v in r.items() if k not in ("history",)}
                r.update(name=name, wall_s=round(time.perf_counter() - t0, 1), rss_gb=rss_gb())
                if dev == "mps":
                    r["mps_driver_gb"] = round(torch.mps.driver_allocated_memory() / 2**30, 2)
                    torch.mps.empty_cache()
                elif dev == "cuda":
                    r["cuda_peak_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
                    torch.cuda.reset_peak_memory_stats(); torch.cuda.empty_cache()
                runs.append(r)
                print("  ", json.dumps(r, default=float)[:600], flush=True)
            except Exception as e:
                runs.append(dict(name=name, error=f"{type(e).__name__}: {_msg(e)}"))
                NOTES.append(traceback.format_exc(limit=3))
        if want("channel"):
            run("channel", lambda: channel(dev, kernels, poisson))
            if kernels:
                run("channel_eager", lambda: channel(dev, False, poisson))
        from voxel import check_b, drive_air
        if want("checkB"):
            for h in ((1.0, 0.5, 0.25) if a.full else (1.0, 0.5)):
                run(f"checkB_h{h}", lambda h=h: check_b.run(h * 1e-3, 2.0, steps_max=60000, check_every=1500,
                                                             device=dev, dtype=torch.float32, kernels=kernels,
                                                             poisson=poisson, log=lambda *x: None))
        from kitherm import project as P
        base = P.load(str(REPO / "examples/buck_dcdc/buck_dcdc.thermal.json"))
        forced = dict(base, airflow={"enabled": True, "speed_m_s": 2.0, "inlet": "-x", "method": "simulation",
                                     "turbulence": "laminar", "obstacles": {"enabled": False}})
        still = dict(base, airflow={"enabled": True, "speed_m_s": 0.0, "inlet": "-x", "method": "simulation",
                                    "buoyancy": True, "turbulence": "laminar", "obstacles": {"enabled": False}})
        if want("buck_forced"):
            for h in ((0.8, 0.4) if a.full else (0.8,)):
                run(f"buck_forced_h{h}", lambda h=h: drive_air.run_forced(
                    forced, h * 1e-3, device=dev, dtype=torch.float32, kernels=kernels, poisson=poisson,
                    energy_checks=False, check_ft=0.25, max_ft=3.0, log=lambda *x: print("   ", *x, flush=True)))
        if want("buck_lvel"):
            for mode in ("lvel-wake", "lvel"):
                lv = dict(forced, airflow=dict(forced["airflow"], turbulence=mode))
                run(f"buck_forced_{mode}_h0.8", lambda lv=lv: drive_air.run_forced(
                    lv, 0.8e-3, device=dev, dtype=torch.float32, kernels=kernels, poisson=poisson,
                    energy_checks=False, check_ft=0.25, max_ft=3.0, log=lambda *x: print("   ", *x, flush=True)))
        if want("buck_still"):
            for h in ((0.8, 0.4) if a.full else (0.8,)):
                run(f"buck_still_h{h}", lambda h=h: drive_air.run_buoyant(
                    still, h * 1e-3, device=dev, dtype=torch.float32, kernels=kernels, poisson=poisson,
                    window_s=0.1, log=lambda *x: print("   ", *x, flush=True)))
    except Exception as e:
        SUMMARY["error"] = f"{type(e).__name__}: {_msg(e)}"
        NOTES.append(traceback.format_exc(limit=4))
    finally:
        SUMMARY["notes"] = NOTES
        SUMMARY["wall_s"] = round(time.time() - t_start, 1)
        blob = json.dumps(SUMMARY, separators=(",", ":"), default=str)
        print("\n=== VOXEL_GPU SUMMARY v1 (mac flow F2) ===")
        print(blob)
        print("=== END VOXEL_GPU SUMMARY ===", flush=True)
        try:
            path = HERE / f"voxel_gpu_mac_flow_{time.strftime('%Y%m%d_%H%M%S')}.json"
            path.write_text(blob)
            print(f"(also saved to {path})")
        except Exception:
            pass


if __name__ == "__main__":
    main()
