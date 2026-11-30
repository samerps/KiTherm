"""Does Apple's GPU (Metal) speed up the flow? A benchmark for your Mac.

    python3 case_studies/airflow_verification/flow_gpu_bench.py --project <path>/<board>.thermal.json [--steps 4] [--full]

On the project's air box (built and cached by an earlier airflow run, or
built here: the air mesh takes about 10 min the first time), the flow at the
project's fan speed (default 2 m/s) with kitherm/flow.py, SPARTA on the
CPU and then on the GPU (fem.sparta_backend "cpu" / "gpu"): a few nonlinear
steps each (--steps), or the whole solve (--full). Prints per step the time
to build the matrices, to factor the preconditioner and in GMRES, the GMRES
iterations, and the peak memory. On the GPU the factors are single precision;
they only precondition FGMRES, so the steps' changes should match the CPU's
to a few digits.

Writes nothing into the repository; prints a table to paste back.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def one(project: Path, backend: str, steps: int, full: bool) -> dict:
    from kitherm import airbox as AB, airflow as A, flow as FL, project as P
    proj = P.load(project)
    out = P.output_dir(proj)
    model = json.loads((out / "model.json").read_text())
    st = AB.settings(proj, model)
    st["enabled"] = True
    m, meta = AB.build_air(model, st, out / "air", lambda *_: None)
    mt = A.retag(m, AB.tiling(meta, float(st["tile_mm"])))
    del m
    kinds = AB.flow_kinds(meta, st, mt["boundaries"])
    U = AB.inlet_speed(st, meta["box"]) or 2.0
    _, _, info = FL.solve(mt, kinds, U, axis=meta["axis"], sign=meta["sign"], rho=A.AIR["rho"], mu=A.AIR["mu"],
                          tol=AB.FLOW_TOL_OWN, max_it=60 if full else steps, backend=backend, log=lambda *_: None)
    return dict(backend=info.get("backend"), nodes=info["nodes"], seconds=info["seconds"], iterations=info["iterations"],
                changes=info["changes"], steps=info["gmres"], peak_mb=info["peak_rss_mb"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--one")
    a = ap.parse_args()
    pf = Path(a.project).resolve()
    if a.one:
        print(json.dumps(one(pf, a.one, a.steps, a.full)))
        return
    rows = []
    for backend in ("cpu", "gpu"):
        cmd = [sys.executable, __file__, "--project", str(pf), "--steps", str(a.steps), "--one", backend] + \
            (["--full"] if a.full else [])
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            print(f"{backend}: failed\n{r.stderr[-2000:]}")
            continue
        rows.append(json.loads(r.stdout.strip().splitlines()[-1]))
    for r in rows:
        print(f"\n== SPARTA on the {r['backend']}: {r['nodes']:,} air nodes, {r['iterations']} steps, {r['seconds']:.0f} s, "
              f"peak {r['peak_mb'] / 1024:.2f} GB")
        print("step  change    build s  factor s  GMRES s  GMRES its")
        for i, (c, s) in enumerate(zip(r["changes"], r["steps"]), 1):
            print(f"{i:4d}  {c:.2e}  {s['assemble_s']:7.1f}  {s['factor_s']:8.1f}  {s['gmres_s']:7.1f}  {s['its']:9d}")


if __name__ == "__main__":
    main()
