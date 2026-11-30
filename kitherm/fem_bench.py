"""SPARTA backends on this computer: CPU (double precision) against the GPU
(Metal on Apple Silicon, Vulkan elsewhere; single precision + refinement),
alone and hybrid, on a real board and optionally on generated boards.

    python -m kitherm.fem_bench <project.thermal.json>             # the project's mesh
    python -m kitherm.fem_bench <project> --synthetic 0.5,1,2       # + generated boards (M nodes)
    python -m kitherm.fem_bench --synthetic 0.5,1,2,4               # generated boards only

The project must have a mesh (build it in the app first). Its case is
prepared once with the own solver on the CPU (natural convection, mask and
vias included); every configuration then solves that same case in a fresh
process, factorizing twice (the first includes Metal's one-time start-up),
and is compared with the CPU temperatures. Writes fem_bench_<host>.json in
the current folder (send it back), and prints a table.

Configurations: cpu · gpu · gpu + hybrid 0.3 (the CPU factors 30 % of the
tree at the same time; Apple only). RAYON_NUM_THREADS = the number of
performance cores often helps the hybrid (SPARTA's README).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

CONFIGS = [("cpu", "cpu", None), ("gpu", "gpu", None), ("gpu_hybrid", "gpu", 0.3)]


# ---------------------------------------------------------------- one run (child process)
def _synthetic(mnodes: float):
    """Flat board 80 x 80 x 1.6 mm, copper skins on FR4, 1e5 W/m3 in the core,
    bottom at 300 K: about mnodes million nodes. (K, f, fixed, Tfix)."""
    from . import fem
    nz = 10
    N = int(round((mnodes * 1e6 / (nz + 1)) ** 0.5)) - 1
    xs = np.linspace(0, 80, N + 1)
    zs = np.linspace(0, 1.6, nz + 1)
    X = np.array(np.meshgrid(xs, xs, zs, indexing="ij")).reshape(3, -1).T * 1e-3
    I, J, K_ = (a.ravel() for a in np.meshgrid(np.arange(N), np.arange(N), np.arange(nz), indexing="ij"))
    idx = lambda i, j, k: (i * (N + 1) + j) * (nz + 1) + k      # noqa: E731
    c = np.stack([idx(I + a, J + b, K_ + d) for a, b, d in
                  [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]], 1)
    tet = np.concatenate([c[:, list(t)] for t in [(0, 1, 2, 6), (0, 2, 3, 6), (0, 3, 7, 6), (0, 7, 4, 6), (0, 4, 5, 6), (0, 5, 1, 6)]])
    body = np.where(np.isin(np.tile(K_, 6), [0, nz - 1]), 1, 2)
    bot = np.where(K_ == 0)[0]
    tri = np.concatenate([c[bot][:, [0, 1, 2]], c[bot][:, [0, 2, 3]]])
    setup = dict(k={1: np.eye(3) * 390, 2: np.eye(3) * 0.3}, q={2: 1e5},
                 bcs=[dict(type="fixed", ids=[1], T=300.0)])
    K, f, fixed, Tfix, rad, ex = fem.assemble(X, tet, body, tri, np.ones(len(tri), int), setup)
    return K, f, fixed, Tfix, len(X)


def run_one(a):
    from . import fem, sysmem
    t0 = time.perf_counter()
    rad, sigma, T0 = [], fem.SIGMA, 300.0
    if a.synthetic_one:
        K, f, fixed, Tfix, n = _synthetic(a.synthetic_one)
    else:
        case = Path(a.case_dir)
        setup = fem.case_setup(fem.parse_sif(case / "case.sif"))
        from .mesh_io import load_npz
        m = load_npz(case / "mesh" / "mesh.npz")
        K, f, fixed, Tfix, rad, ex = fem.assemble(m["X"] * setup["scale"], m["bulk"], m["body"], m["bnd"], m["bnd_id"], setup)
        n, sigma, T0 = len(m["X"]), setup["sigma"], setup["T0"]
    prep = time.perf_counter() - t0
    lin = fem.Linear("sparta", backend=a.backend, hybrid=a.hybrid, log=lambda m: print(m, flush=True))
    times = []
    for _ in range(2):          # 1st: analysis + factor(s) (+ Metal start-up); 2nd: refactor(s) only
        t = time.perf_counter()
        T, loads, info = fem.solve_system(K, f, fixed, Tfix, rad, sigma, T0, "sparta", log=lambda m: None, lin=lin)
        times.append(time.perf_counter() - t)
    np.save(a.out, T)
    free = ~fixed
    A = K[free][:, free].tocsr()
    b = f[free] - K[free][:, fixed] @ Tfix[fixed]
    res = None if rad else float(np.linalg.norm(b - A @ T[free]) / np.linalg.norm(b))
    row = dict(nodes=int(n), unknowns=int(free.sum()), backend=lin.info.get("backend"), hybrid=a.hybrid,
               radiation=bool(rad), factorizations=len(lin.info.get("linear_s", [])),
               prep_s=prep, analyse_s=lin.info.get("analyze_s"), first_s=times[0], second_s=times[1],
               residual=res, peak_MB=(sysmem.peak_self() or 0) / 2 ** 20,
               gpu=(lin.info.get("gpu_solves") or [None])[-1], fallbacks=lin.info.get("fallbacks"),
               sparta_info=lin.info.get("sparta_info"))
    print("RESULT " + json.dumps(row), flush=True)


# ---------------------------------------------------------------- driver
def _child(args: list[str]) -> dict:
    r = subprocess.run([sys.executable, "-m", "kitherm.fem_bench", "--one", *args],
                       capture_output=True, text=True)
    out = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
    logs = [l for l in r.stdout.splitlines() if not l.startswith("RESULT ")]
    if r.returncode or not out:
        return dict(error=(r.stderr or r.stdout)[-1500:], log=logs[-10:])
    row = json.loads(out[-1][7:])
    row["log"] = logs[-10:]
    return row


def bench(label: str, base_args: list[str], tmp: Path) -> dict:
    rows, ref = {}, None
    for name, backend, hybrid in CONFIGS:
        out = tmp / f"T_{label}_{name}.npy"
        args = base_args + ["--backend", backend, "--out", str(out)] + (["--hybrid", str(hybrid)] if hybrid else [])
        print(f"  {label}: {name} ...", flush=True)
        row = _child(args)
        if "error" not in row:
            T = np.load(out)
            if name == "cpu":
                ref = T
            row["max_dT_vs_cpu_K"] = float(np.abs(T - ref).max()) if ref is not None else None
            out.unlink()
        rows[name] = row
        if "error" in row:
            print("    ERROR " + row["error"][-300:], flush=True)
        else:
            res = f"residual {row['residual']:.1e}, " if row.get("residual") is not None else ""
            fb = f", fallbacks {row['fallbacks']}" if row.get("fallbacks") else ""
            print(f"    backend {row.get('backend')}, 1st {row['first_s']:.2f} s, 2nd {row['second_s']:.2f} s, "
                  f"peak {row['peak_MB']:.0f} MB, {res}max|dT| vs CPU {row['max_dT_vs_cpu_K']:.2e} K{fb}", flush=True)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", nargs="?")
    ap.add_argument("--case", default="fem_bench")
    ap.add_argument("--synthetic", default="", help="generated boards, million nodes, comma-separated (e.g. 0.5,1,2)")
    ap.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--case-dir", help=argparse.SUPPRESS)
    ap.add_argument("--synthetic-one", type=float, help=argparse.SUPPRESS)
    ap.add_argument("--backend", help=argparse.SUPPRESS)
    ap.add_argument("--hybrid", type=float, help=argparse.SUPPRESS)
    ap.add_argument("--out", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.one:
        return run_one(a)
    from .sparta_loader import import_sparta
    sparta = import_sparta()
    from . import elmer, project as P
    host = socket.gethostname().split(".")[0] or "host"
    tmp = Path.cwd()
    report = dict(host=host, machine=platform.machine(), system=platform.platform(), python=sys.version.split()[0],
                  sparta=getattr(sparta, "__version__", "?"), blas=sparta.blas_library(), gpu=str(sparta.gpu_status()),
                  gpu_available=bool(sparta.gpu_available()), rayon_threads=os.environ.get("RAYON_NUM_THREADS"),
                  cpu_count=os.cpu_count(), date=time.strftime("%Y-%m-%d %H:%M"), runs={})
    print(f"SPARTA {report['sparta']} · {report['blas']} · GPU: {report['gpu']}", flush=True)
    if a.project:
        proj = P.load(a.project)
        proj["case"] = a.case
        print(f"preparing case '{a.case}' with the own solver (CPU) ...", flush=True)
        os.environ["KT_SPARTA_BACKEND"] = "cpu"
        case_dir = elmer.solve(proj, a.case, log=lambda m: None, engine="own")
        del os.environ["KT_SPARTA_BACKEND"]
        meta = json.loads((case_dir / "case.json").read_text())
        if meta.get("radiation"):
            print("the case radiates: each solve is a few Newton steps (one refactor each)", flush=True)
        report["runs"]["project"] = dict(project=str(a.project), case=a.case,
                                         **bench("project", ["--case-dir", str(case_dir)], tmp))
    for s_ in [float(v) for v in a.synthetic.split(",") if v.strip()]:
        report["runs"][f"synthetic_{s_:g}M"] = bench(f"synthetic {s_:g} M", ["--synthetic-one", str(s_)], tmp)
    f = Path.cwd() / f"fem_bench_{host}.json"
    f.write_text(json.dumps(report, indent=1))
    print(f"\nwritten: {f}")


if __name__ == "__main__":
    sys.exit(main())
