#!/usr/bin/env python3
"""Voxel GPU study, step M0: probe what Apple Metal can do for a voxel thermal solver.

Run it on the Mac in a virtual environment you create yourself (the script
never installs anything):

    python3 -m venv ~/voxel-venv
    source ~/voxel-venv/bin/activate
    pip install torch numpy          # required
    pip install mlx                  # optional: also probes Apple MLX
    python voxel_gpu_mac_probe.py    # about 1-3 minutes

Then paste the block between the "=== VOXEL_GPU SUMMARY" lines back into the
chat. The same numbers are saved to voxel_gpu_probe_<time>.json next to the
script.

What it measures, all in float32 (Metal has no float64):
- the machine: chip, memory, macOS, torch / MLX versions, MPS memory limits;
- memory bandwidth (copy, triad) and the cost of one tiny GPU operation;
- eager torch (tensor slicing) versions of the solver's hot loops: the
  7-point stencil y = A x, a tridiagonal solve along z per column (Thomas),
  a dot product;
- the same loops as hand-written Metal kernels through
  torch.mps.compile_shader, checked against the eager results, plus how that
  API takes launch sizes (threads=, group_size=) and scalars (float, int,
  long, a 1-element tensor), and whether "#pragma METAL fp math_mode(safe)"
  compiles;
- torch.compile on MPS for the stencil;
- the same stencil under MLX (mx.fast.metal_kernel), if MLX is installed.

Options: --sizes 1,8,32 (million cells), --reps 5, --device cpu (dry run of the
eager parts without a GPU; Metal parts are skipped).
"""
import argparse, json, os, platform, statistics, subprocess, sys, time, traceback

import numpy as np
import torch

SUMMARY = {}
NOTES = []


def note(msg):
    print(msg, flush=True)
    NOTES.append(msg)


def sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def machine(dev):
    m = {
        "python": platform.python_version(), "os": platform.platform(),
        "torch": torch.__version__, "numpy": np.__version__, "device": dev,
        "mps_available": bool(torch.backends.mps.is_available()),
    }
    if sys.platform == "darwin":
        m["chip"] = sh(["sysctl", "-n", "machdep.cpu.brand_string"])
        mem = sh(["sysctl", "-n", "hw.memsize"])
        m["ram_gb"] = round(int(mem) / 2**30, 1) if mem.isdigit() else None
        m["gpu_cores"] = sh(["bash", "-c", "system_profiler SPDisplaysDataType | grep -i 'Total Number of Cores' | head -1"]).split(":")[-1].strip()
    else:
        m["chip"] = platform.processor() or platform.machine()
        m["cpu_count"] = os.cpu_count()
    if dev == "mps":
        try:
            m["mps_recommended_max_gb"] = round(torch.mps.recommended_max_memory() / 2**30, 1)
        except Exception as e:
            m["mps_recommended_max_gb"] = f"n/a ({e})"
    return m


def sync(dev):
    if dev == "mps":
        torch.mps.synchronize()


def timeit(fn, dev, reps, inner=1):
    fn(); sync(dev)                               # warm-up
    ts = []
    for _ in range(reps):
        t = time.perf_counter()
        for _ in range(inner):
            fn()
        sync(dev)
        ts.append((time.perf_counter() - t) / inner)
    return statistics.median(ts)


# ---------------------------------------------------------------- problem data
def shape_for(mcells):
    """[nz, ny, nx] with nz = 64 (a board + air column), x fastest."""
    nz = 64
    nxy = int(round((mcells * 1e6 / nz) ** 0.5))
    return nz, nxy, nxy


def make_problem(shape, dev):
    g = torch.Generator().manual_seed(1)
    nz, ny, nx = shape
    gx = torch.rand(shape, generator=g) + 0.5
    gy = torch.rand(shape, generator=g) + 0.5
    gz = torch.rand(shape, generator=g) * 50 + 0.5   # strong z coupling (thin layers)
    gx[:, :, -1] = 0; gy[:, -1, :] = 0; gz[-1, :, :] = 0
    d = torch.full(shape, 0.1)
    d[:, :, 1:] += gx[:, :, :-1]; d[:, :, :] += gx
    d[:, 1:, :] += gy[:, :-1, :]; d[:, :, :] += gy
    d[1:, :, :] += gz[:-1, :, :]; d[:, :, :] += gz
    x = torch.rand(shape, generator=g)
    return {k: v.contiguous().to(dev) for k, v in dict(gx=gx, gy=gy, gz=gz, d=d, x=x).items()}


# ------------------------------------------------------------- eager versions
def stencil_eager(x, d, gx, gy, gz):
    y = d * x
    y[:, :, :-1] -= gx[:, :, :-1] * x[:, :, 1:]
    y[:, :, 1:] -= gx[:, :, :-1] * x[:, :, :-1]
    y[:, :-1, :] -= gy[:, :-1, :] * x[:, 1:, :]
    y[:, 1:, :] -= gy[:, :-1, :] * x[:, :-1, :]
    y[:-1, :, :] -= gz[:-1, :, :] * x[1:, :, :]
    y[1:, :, :] -= gz[:-1, :, :] * x[:-1, :, :]
    return y


def thomas_eager(r, d, gz):
    """Solve the z-tridiagonal part (d on the diagonal, -gz off it) per column."""
    nz = d.shape[0]
    cp = torch.empty_like(d); xo = torch.empty_like(d)
    cp[0] = -gz[0] / d[0]; xo[0] = r[0] / d[0]
    for k in range(1, nz):
        a = -gz[k - 1]
        m = d[k] - a * cp[k - 1]
        cp[k] = -gz[k] / m
        xo[k] = (r[k] - a * xo[k - 1]) / m
    for k in range(nz - 2, -1, -1):
        xo[k] = xo[k] - cp[k] * xo[k + 1]
    return xo


# ------------------------------------------------------------ Metal kernels
MSL = r"""
#include <metal_stdlib>
using namespace metal;

kernel void stencil7(device float* y, device const float* x, device const float* d,
                     device const float* gx, device const float* gy, device const float* gz,
                     device const int* dims, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    int sxy = nx * ny;
    if ((int)gid >= sxy * nz) return;
    int i = gid % nx, j = (gid / nx) % ny, k = gid / sxy;
    float v = d[gid] * x[gid];
    if (i + 1 < nx) v -= gx[gid] * x[gid + 1];
    if (i > 0)      v -= gx[gid - 1] * x[gid - 1];
    if (j + 1 < ny) v -= gy[gid] * x[gid + nx];
    if (j > 0)      v -= gy[gid - nx] * x[gid - nx];
    if (k + 1 < nz) v -= gz[gid] * x[gid + sxy];
    if (k > 0)      v -= gz[gid - sxy] * x[gid - sxy];
    y[gid] = v;
}

kernel void thomas_z(device float* mark, device float* xo, device const float* r,
                     device const float* d, device const float* gz, device float* cp,
                     device const int* dims, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    int sxy = nx * ny;
    if ((int)gid >= sxy) return;
    int c = gid;
    float cpp = -gz[c] / d[c], dpp = r[c] / d[c];
    cp[c] = cpp; xo[c] = dpp;
    for (int k = 1; k < nz; k++) {
        int id = c + k * sxy;
        float a = -gz[id - sxy];
        float m = d[id] - a * cpp;
        cpp = -gz[id] / m;
        dpp = (r[id] - a * dpp) / m;
        cp[id] = cpp; xo[id] = dpp;
    }
    for (int k = nz - 2; k >= 0; k--) {
        int id = c + k * sxy;
        xo[id] = xo[id] - cp[id] * xo[id + sxy];
    }
    mark[c] = 1.0f;
}

kernel void dot_partial(device float* out, device const float* a, device const float* b,
                        device const int* dims, uint gid [[thread_position_in_grid]]) {
    int n = dims[0], T = dims[1];
    if ((int)gid >= T) return;
    float s = 0.0f;
    for (int t = gid; t < n; t += T) s += a[t] * b[t];
    out[gid] = s;
}

kernel void axpy_buf(device float* y, device const float* x, device const float* alpha,
                     uint gid [[thread_position_in_grid]]) {
    y[gid] += alpha[0] * x[gid];
}

kernel void fill_f(device float* out, constant float& v, uint gid [[thread_position_in_grid]]) { out[gid] = v; }
kernel void fill_i(device float* out, constant int& v, uint gid [[thread_position_in_grid]]) { out[gid] = (float)v; }
kernel void fill_l(device float* out, constant long& v, uint gid [[thread_position_in_grid]]) { out[gid] = (float)v; }
"""


def _msg(e, n=200):
    return (str(e).splitlines() or [""])[0][:n]


def try_(label, fn):
    try:
        out = fn()
        return True, out
    except Exception as e:
        note(f"  {label}: {type(e).__name__}: {_msg(e, 160)}")
        return False, None


def probe_metal(sizes, reps):
    res = {}
    ok, lib = try_("compile_shader", lambda: torch.mps.compile_shader(MSL))
    res["compile_shader"] = ok
    if not ok:
        return res
    ok_safe, lib_safe = try_("math_mode(safe)", lambda: torch.mps.compile_shader("#pragma METAL fp math_mode(safe)\n" + MSL))
    res["pragma_math_mode_safe"] = ok_safe
    dev = "mps"

    # how the API takes launch sizes and scalars
    out = torch.zeros(1000, device=dev)
    api = {}
    api["default_threads"], _ = try_("call without threads=", lambda: lib.fill_f(out, 1.5))
    api["threads_int"], _ = try_("threads=int", lambda: lib.fill_f(out, 2.5, threads=1000))
    api["threads_tuple"], _ = try_("threads=(n,1,1)", lambda: lib.fill_f(out, 2.5, threads=(1000, 1, 1)))
    api["group_size_int"], _ = try_("group_size=256", lambda: lib.fill_f(out, 2.5, threads=1000, group_size=256))
    # an int sent as 2**33 + 7: an int64 binding reads 7 in `int`, 8.59e9 in `long`
    big = 2 ** 33 + 7
    for name, fn, val, kw in (("scalar_float", lib.fill_f, 3.25, {}), ("scalar_int_as_int", lib.fill_i, big, {}),
                              ("scalar_int_as_long", lib.fill_l, big, {}),
                              ("scalar_int_argcast_int32", lib.fill_i, 7, {"arg_casts": "int32"})):
        out.zero_()
        ok, _ = try_(name, lambda: fn(out, val, **kw))
        try:
            sync(dev)
            api[name] = f"ok, read {out[0].item():g} (sent {val})" if ok else "failed"
        except Exception as e:
            api[name] = f"error {type(e).__name__}: {_msg(e)}"
    alpha = torch.tensor([0.5], device=dev)
    y = torch.ones(1000, device=dev); xx = torch.ones(1000, device=dev)
    ok, _ = try_("scalar from 1-element tensor", lambda: lib.axpy_buf(y, xx, alpha))
    sync(dev)
    api["scalar_tensor_buffer"] = f"ok, y={y[0].item():g} (expect 1.5)" if ok else "failed"
    res["api"] = api
    use_threads = api.get("threads_int")

    def launch(fn, args, n):
        return fn(*args, threads=n) if use_threads else fn(*args)

    # launch overhead: tiny kernel vs tiny eager op
    one = torch.zeros(1, device=dev)
    ok, t = try_("launch overhead", lambda: timeit(lambda: lib.fill_f(one, 1.0), dev, reps, inner=500))
    res["launch_us_kernel"] = round(1e6 * t, 2) if ok else None

    kernels = {}
    res["kernels"] = kernels
    for mc in sizes:
        try:
            kernels[f"{mc}M"] = _metal_one_size(lib, lib_safe, launch, mc, reps)
        except Exception as e:
            kernels[f"{mc}M"] = {"error": f"{type(e).__name__}: {_msg(e)}"}
            NOTES.append(traceback.format_exc(limit=3))
        torch.mps.empty_cache()
    return res


def _metal_one_size(lib, lib_safe, launch, mc, reps):
    """One grid size; every tensor is local, so returning frees them."""
    dev = "mps"
    if True:
        shape = shape_for(mc); nz, ny, nx = shape; n = nx * ny * nz
        p = make_problem(shape, dev)
        dims = torch.tensor([nx, ny, nz], dtype=torch.int32, device=dev)
        r = {"cells": n, "shape": list(shape)}
        # stencil
        y_ref = stencil_eager(p["x"], p["d"], p["gx"], p["gy"], p["gz"])
        y = torch.empty_like(p["x"])
        args = (y, p["x"], p["d"], p["gx"], p["gy"], p["gz"], dims)
        ok, _ = try_(f"stencil7 {mc}M", lambda: launch(lib.stencil7, args, n))
        if ok:
            sync(dev)
            r["stencil_relerr"] = float(((y - y_ref).abs().max() / y_ref.abs().max()).item())
            t = timeit(lambda: launch(lib.stencil7, args, n), dev, reps)
            r["stencil_ms"] = round(1e3 * t, 3); r["stencil_GBs"] = round(24 * n / t / 1e9, 1)
            if lib_safe is not None:          # same kernel compiled with the safe-math pragma
                y2 = torch.empty_like(y)
                ok2, _ = try_("stencil7 safe-math", lambda: launch(lib_safe.stencil7, (y2,) + args[1:], n))
                if ok2:
                    sync(dev)
                    r["stencil_relerr_safe_pragma"] = float(((y2 - y_ref).abs().max() / y_ref.abs().max()).item())
        # Thomas along z
        t_ref = thomas_eager(p["x"], p["d"], p["gz"])
        mark = torch.zeros(nx * ny, device=dev); xo = torch.empty_like(p["x"]); cp = torch.empty_like(p["x"])
        targs = (mark, xo, p["x"], p["d"], p["gz"], cp, dims)
        ok, _ = try_(f"thomas_z {mc}M", lambda: launch(lib.thomas_z, targs, nx * ny))
        if ok:
            sync(dev)
            r["thomas_relerr"] = float(((xo - t_ref).abs().max() / t_ref.abs().max()).item())
            r["thomas_all_columns"] = bool(mark.min().item() == 1.0)
            t = timeit(lambda: launch(lib.thomas_z, targs, nx * ny), dev, reps)
            # streaming traffic: forward reads r, d, gz and writes cp, x (20 B); back sweep reads cp, x, writes x (12 B)
            r["thomas_ms"] = round(1e3 * t, 3); r["thomas_GBs"] = round(32 * n / t / 1e9, 1)
        # dot product: partial sums in Metal, final sum in torch
        T = 65536
        part = torch.empty(T, device=dev); ddims = torch.tensor([n, T, 0], dtype=torch.int32, device=dev)
        a, b = p["x"].reshape(-1), p["d"].reshape(-1)
        dargs = (part, a, b, ddims)
        ok, _ = try_(f"dot_partial {mc}M", lambda: launch(lib.dot_partial, dargs, T))
        if ok:
            sync(dev)
            ref = float(torch.dot(a.cpu().double(), b.cpu().double()))
            r["dot_relerr"] = abs(float(part.sum().item()) - ref) / abs(ref)
            t = timeit(lambda: (launch(lib.dot_partial, dargs, T), part.sum()), dev, reps)
            r["dot_ms"] = round(1e3 * t, 3)
        return r


def probe_eager(dev, sizes, reps):
    res = {}
    try:
        _bandwidth(dev, reps, res)
    except Exception as e:
        res["bandwidth_error"] = f"{type(e).__name__}: {_msg(e)}"
    per = {}
    res["eager"] = per
    for mc in sizes:
        try:
            per[f"{mc}M"] = _eager_one_size(dev, mc, reps)
        except Exception as e:
            per[f"{mc}M"] = {"error": f"{type(e).__name__}: {_msg(e)}"}
            NOTES.append(traceback.format_exc(limit=3))
        if dev == "mps":
            torch.mps.empty_cache()
    return res


def _bandwidth(dev, reps, res):
    n = 64 * 2**20
    a = torch.rand(n, device=dev); b = torch.rand(n, device=dev); c = torch.empty(n, device=dev)
    t = timeit(lambda: c.copy_(a), dev, reps)
    res["copy_GBs"] = round(8 * n / t / 1e9, 1)
    t = timeit(lambda: torch.add(a, b, alpha=0.5, out=c), dev, reps)
    res["triad_GBs"] = round(12 * n / t / 1e9, 1)
    del a, b, c
    one = torch.zeros(1, device=dev)
    res["launch_us_eager_op"] = round(1e6 * timeit(lambda: one.add_(1.0), dev, reps, inner=500), 2)
    res["item_sync_us"] = round(1e6 * timeit(lambda: one.item(), dev, reps, inner=200), 2)


def _eager_one_size(dev, mc, reps):
    if True:
        shape = shape_for(mc); n = shape[0] * shape[1] * shape[2]
        p = make_problem(shape, dev)
        r = {"cells": n}
        t = timeit(lambda: stencil_eager(p["x"], p["d"], p["gx"], p["gy"], p["gz"]), dev, reps)
        r["stencil_ms"] = round(1e3 * t, 3); r["stencil_GBs_effective"] = round(24 * n / t / 1e9, 1)
        t = timeit(lambda: thomas_eager(p["x"], p["d"], p["gz"]), dev, max(2, reps // 2))
        r["thomas_ms"] = round(1e3 * t, 3)
        xf, df = p["x"].reshape(-1), p["d"].reshape(-1)
        t = timeit(lambda: torch.dot(xf, df).item(), dev, reps)
        r["dot_item_ms"] = round(1e3 * t, 3)
        if dev == "mps":
            r["mps_driver_gb"] = round(torch.mps.driver_allocated_memory() / 2**30, 2)
        return r


def probe_compile(dev, mc, reps):
    res = {}
    try:
        shape = shape_for(mc); n = shape[0] * shape[1] * shape[2]
        p = make_problem(shape, dev)
        f = torch.compile(stencil_eager)
        t0 = time.perf_counter(); y = f(p["x"], p["d"], p["gx"], p["gy"], p["gz"]); sync(dev)
        res["compile_s"] = round(time.perf_counter() - t0, 1)
        y_ref = stencil_eager(p["x"], p["d"], p["gx"], p["gy"], p["gz"])
        res["relerr"] = float(((y - y_ref).abs().max() / y_ref.abs().max()).item())
        t = timeit(lambda: f(p["x"], p["d"], p["gx"], p["gy"], p["gz"]), dev, reps)
        res["stencil_ms"] = round(1e3 * t, 3); res["cells"] = n
        res["ok"] = True
    except Exception as e:
        res["ok"] = False
        res["error"] = f"{type(e).__name__}: {_msg(e)}"
    return res


MLX_BODY = r"""
    uint gid = thread_position_in_grid.x;
    int nx = dims[0], ny = dims[1], nz = dims[2];
    int sxy = nx * ny;
    if ((int)gid >= sxy * nz) return;
    int i = gid % nx, j = (gid / nx) % ny, k = gid / sxy;
    float v = d[gid] * x[gid];
    if (i + 1 < nx) v -= gx[gid] * x[gid + 1];
    if (i > 0)      v -= gx[gid - 1] * x[gid - 1];
    if (j + 1 < ny) v -= gy[gid] * x[gid + nx];
    if (j > 0)      v -= gy[gid - nx] * x[gid - nx];
    if (k + 1 < nz) v -= gz[gid] * x[gid + sxy];
    if (k > 0)      v -= gz[gid - sxy] * x[gid - sxy];
    y[gid] = v;
"""


def probe_mlx(sizes, reps):
    try:
        import mlx.core as mx
    except Exception as e:
        return {"installed": False, "note": f"{type(e).__name__}: {e}"}
    res = {"installed": True, "version": getattr(mx, "__version__", "?")}
    try:
        n = 64 * 2**20
        a = mx.random.uniform(shape=(n,)); b = mx.random.uniform(shape=(n,)); mx.eval(a, b)
        try:
            tri = mx.compile(lambda x, y: x + 0.5 * y)
            def triad():
                mx.eval(tri(a, b))
            t = timeit(triad, "cpu", reps)
            res["triad_GBs"] = round(12 * n / t / 1e9, 1)
        except Exception as e:                      # unfused: two kernels, about 20 B per element
            def triad():
                mx.eval(a + 0.5 * b)
            t = timeit(triad, "cpu", reps)
            res["triad_GBs_unfused"] = round(20 * n / t / 1e9, 1)
        del a, b
        kern = mx.fast.metal_kernel(name="stencil7", input_names=["x", "d", "gx", "gy", "gz", "dims"],
                                    output_names=["y"], source=MLX_BODY)
        per = {}
        res["kernels"] = per
        for mc in sizes:
          try:
            shape = shape_for(mc); nz, ny, nx = shape; n = nx * ny * nz
            p = make_problem(shape, "cpu")
            ref = stencil_eager(p["x"], p["d"], p["gx"], p["gy"], p["gz"]).numpy()
            arr = {k: mx.array(v.numpy()) for k, v in p.items()}
            dims = mx.array(np.array([nx, ny, nz], dtype=np.int32))
            def run():
                (y,) = kern(inputs=[arr["x"], arr["d"], arr["gx"], arr["gy"], arr["gz"], dims],
                            grid=(n, 1, 1), threadgroup=(256, 1, 1),
                            output_shapes=[shape], output_dtypes=[mx.float32])
                mx.eval(y)
                return y
            y = np.array(run())
            t = timeit(run, "cpu", reps)
            per[f"{mc}M"] = {"cells": n, "relerr": float(np.abs(y - ref).max() / np.abs(ref).max()),
                             "stencil_ms": round(1e3 * t, 3), "stencil_GBs": round(24 * n / t / 1e9, 1)}
            del p, arr
          except Exception as e:
            per[f"{mc}M"] = {"error": f"{type(e).__name__}: {_msg(e)}"}
            NOTES.append(traceback.format_exc(limit=2))
    except Exception as e:
        res["error"] = f"{type(e).__name__}: {_msg(e)}"
        NOTES.append(traceback.format_exc(limit=2))
    return res


def section(name, fn):
    try:
        SUMMARY[name] = fn()
    except Exception as e:
        SUMMARY[name] = {"error": f"{type(e).__name__}: {_msg(e)}"}
        NOTES.append(traceback.format_exc(limit=3))


def _size(v):
    f = float(v)
    if f <= 0 or shape_for(f)[1] < 2:
        raise ValueError(v)
    return int(f) if f.is_integer() else f


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", default="1,8,32", help="million cells, comma separated")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--device", choices=["mps", "cpu"], default=None, help="mps (default when available) or cpu")
    ap.add_argument("--no-compile", action="store_true", help="skip the torch.compile probe")
    a = ap.parse_args()
    try:
        sizes = [_size(v) for v in a.sizes.split(",") if v.strip()]
    except ValueError:
        ap.error(f"bad --sizes {a.sizes!r}")
    if not sizes:
        ap.error("no sizes")
    mps = bool(torch.backends.mps.is_available())
    if a.device == "mps" and not mps:
        ap.error("MPS is not available in this torch (macOS 14+ on Apple Silicon and an arm64 Python are needed)")
    dev = a.device or ("mps" if mps else "cpu")
    if dev == "cpu" and sys.platform == "darwin":
        note(f"MPS not available (built: {torch.backends.mps.is_built()}); running the CPU parts only")
    t_start = time.time()
    try:
        section("machine", lambda: machine(dev))
        print(f"device {dev}; sizes {sizes} M cells; torch {torch.__version__}", flush=True)
        print("eager torch ...", flush=True)
        section("torch_eager", lambda: probe_eager(dev, sizes, a.reps))
        if dev == "mps":
            print("Metal kernels (torch.mps.compile_shader) ...", flush=True)
            section("metal", lambda: probe_metal(sizes, a.reps))
            print("MLX ...", flush=True)
            section("mlx", lambda: probe_mlx(sizes, a.reps))
        else:
            SUMMARY["metal"] = {"skipped": f"device {dev}"}
            SUMMARY["mlx"] = {"skipped": f"device {dev}"}
        if not a.no_compile:
            print("torch.compile ...", flush=True)
            section("torch_compile", lambda: probe_compile(dev, sizes[0], a.reps))
    finally:
        SUMMARY["notes"] = NOTES
        SUMMARY["wall_s"] = round(time.time() - t_start, 1)
        blob = json.dumps(SUMMARY, separators=(",", ":"), default=str)
        print("\n=== VOXEL_GPU SUMMARY v1 (probe M0) ===")
        print(blob)
        print("=== END VOXEL_GPU SUMMARY ===", flush=True)
        name = f"voxel_gpu_probe_{time.strftime('%Y%m%d_%H%M%S')}.json"
        import tempfile
        for d in (os.path.dirname(os.path.abspath(__file__)), os.getcwd(), tempfile.gettempdir()):
            try:
                path = os.path.join(d, name)
                with open(path, "w") as f:
                    f.write(blob)
                print(f"(also saved to {path})")
                break
            except Exception:
                continue


if __name__ == "__main__":
    main()
