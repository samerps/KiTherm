"""The time-averaged flow (kitherm/flow.py, unsteady), an experiment:
the flow solved in time and averaged, for wakes that shed eddies. It is off
in the tool (airbox.UNSTEADY_ON): on the 4-layer buck DC-DC board with its obstacles the mean
still wandered after 371 ms of air (results.json flow_unsteady). Checks:

    python case_studies/airflow_verification/flow_unsteady_check.py --work <scratch> \\
        --off <the 4-layer buck DC-DC board project, obstacles off> --on <the 4-layer buck DC-DC board project, obstacles on> [--only block,off,on,eddy]

block  the study block (coarse, 2 m/s), where a steady flow exists: the time
       steps from the steady flow keep it (the mean against the steady flow).
off    the 4-layer buck DC-DC board, obstacles off (a steady flow exists): the time-averaged flow
       forced from the steady one; the loop's parts against the steady loop.
on     the 4-layer buck DC-DC board, obstacles on: the loop run through the tool (flow_engine
       "sparta", case fu_on, with KT_FLOW_SNAPSHOTS saving every 5th step of
       the average); the parts from the first and the second half of the
       window against the whole window; Elmer's (snapshot) flow for
       comparison.
eddy   the eddies' own heat transport, left out by the mean flow: the air's
       heat at the board's temperatures (case fu_on) on each saved
       instantaneous velocity, averaged, against the same on the mean.

Results: results.json "flow_unsteady".
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))


def _air(project: Path):
    from kitherm import airbox as AB, airflow as A, project as P
    proj = P.load(project)
    out = P.output_dir(proj)
    model = json.loads((out / "model.json").read_text())
    st = AB.settings(proj, model)
    m, meta = AB.build_air(model, st, out / "air", lambda *_: None)
    mt = A.retag(m, AB.tiling(meta, float(st["tile_mm"])))
    return proj, out, st, meta, mt, AB.flow_kinds(meta, st, mt["boundaries"])


def _loop(project: Path, case: str, velocity: np.ndarray | None = None, env=None) -> dict:
    """The tool's loop with flow_engine sparta; with `velocity`, that flow put
    in the cache first (and the cached one restored after)."""
    from kitherm import project as P
    base = json.loads(project.read_text())
    out = P.output_dir(P.load(project))
    q = json.loads(json.dumps(base))
    q["case"] = case
    q.setdefault("airflow", {})["flow_engine"] = "sparta"
    pf = project.with_name(project.name.replace(".thermal.json", "_fu.thermal.json"))
    pf.write_text(json.dumps(q, indent=1))
    saved = None
    if velocity is not None:
        key = json.loads((out / "air" / "summary.json").read_text())["mesh"]["key"]
        fd = next((out / "air" / key).glob("flow_U*_sparta"))
        saved = fd / "velocity.npy"
        shutil.copy(saved, fd / "velocity_kept.npy")
        np.save(saved, np.asarray(velocity, np.float32))
    try:
        t0 = time.time()
        r = subprocess.run([sys.executable, "-m", "kitherm", "airflow", str(pf), "--loop", "--case", case],
                           cwd=ROOT, capture_output=True, text=True, env=dict(os.environ, **(env or {})))
        (out / f"{case}.log").write_text(r.stdout + r.stderr)
        if r.returncode:
            raise SystemExit(f"{case} failed, see {out / (case + '.log')}")
    finally:
        if saved is not None:
            shutil.move(saved.with_name("velocity_kept.npy"), saved)
    res = json.loads((out / case / "results.json").read_text())
    return dict(sources={s["ref"]: s["T_max_C"] for s in res["sources"]}, seconds=round(time.time() - t0, 1),
                energy=res["energy_error_pct"], airflow={k: (res.get("airflow") or {}).get(k) for k in ("rounds", "flow")})


def check_block(work: Path) -> dict:
    import cases as C
    import run as R
    from kitherm import airflow as A, flow as FL
    m, tag = R.block_mesh(work, near=1.0, near_block=0.8)
    air = A.retag(A.submesh(m, ["air"]), R.tiling(3.0))
    kinds = dict(C.BLOCK_FLOW, **{t: "wall" for t in air["boundaries"] if R.is_tile(t)})
    us, _, inf = FL.solve(air, kinds, 2.0, rho=A.AIR["rho"], mu=A.AIR["mu"], tol=1e-3, log=lambda *_: None)
    probe = np.argsort(np.linalg.norm(air["X"] - np.array([30.0, 2.0, 6.0]), axis=1))[:3]
    u, _, info = FL.solve(air, kinds, 2.0, rho=A.AIR["rho"], mu=A.AIR["mu"], tol=1e-2, u0=us, log=lambda *_: None,
                          unsteady=dict(dt=1.3e-3, dev=20, avg_min=60, avg_max=200, probe=probe))
    d = np.linalg.norm(u - us, axis=1)
    return dict(steady_s=inf["seconds"], unsteady=info["unsteady"], unsteady_s=info["seconds"],
                mean_vs_steady_rms_over_U=float(np.sqrt((d ** 2).mean()) / 2))


def check_off(project: Path) -> dict:
    from kitherm import airbox as AB, airflow as A, flow as FL
    proj, out, st, meta, mt, kinds = _air(project)
    steady = _loop(project, "fu_off_steady")                  # solves and caches the steady flow
    key = meta["key"]
    us = np.load(next((out / "air" / key).glob("flow_U*_sparta")) / "velocity.npy").astype(float)
    plan = AB.unsteady_plan(mt, meta, st, 2.0, float(np.linalg.norm(us, axis=1).max()))
    u, _, info = FL.solve(mt, kinds, 2.0, axis=meta["axis"], sign=meta["sign"], rho=A.AIR["rho"], mu=A.AIR["mu"],
                          tol=AB.FLOW_TOL_OWN, u0=us, unsteady=plan, log=lambda *_: None)
    d = np.linalg.norm(u - us, axis=1)
    mean = _loop(project, "fu_off_mean", velocity=u)
    return dict(steady=steady, mean=mean, unsteady=info["unsteady"], unsteady_s=info["seconds"],
                mean_vs_steady_rms_over_U=float(np.sqrt((d ** 2).mean()) / 2),
                diff_K={k: mean["sources"][k] - steady["sources"][k] for k in steady["sources"]})


def check_on(project: Path, snaps: Path, reuse: str | None = None) -> dict:
    """reuse: a case already run this way (its snapshots in `snaps`)."""
    from kitherm import project as P
    out = P.output_dir(P.load(project))
    if reuse:
        res = json.loads((out / reuse / "results.json").read_text())
        whole = dict(sources={s["ref"]: s["T_max_C"] for s in res["sources"]}, energy=res["energy_error_pct"],
                     reused=reuse)
    else:
        whole = _loop(project, "fu_on", env={"KT_FLOW_SNAPSHOTS": str(snaps)})
    key = json.loads((out / "air" / "summary.json").read_text())["mesh"]["key"]
    fl = json.loads((next((out / "air" / key).glob("flow_U*_sparta")) / "flow.json").read_text())
    fs = sorted(snaps.glob("u*.npy"))
    h = len(fs) // 2
    halves = {}
    for name, part in (("first_half", fs[:h]), ("second_half", fs[h:])):
        mean = np.mean([np.load(f).astype(float) for f in part], axis=0)
        halves[name] = _loop(project, f"fu_on_{name}", velocity=mean)
    elmer = None
    ed = out / "air" / key / "flow_U2"
    if (ed / "velocity.npy").exists() or (ed / "mesh" / "flow_t0001.vtu").exists():
        from kitherm import airview
        elmer = _loop(project, "fu_on_elmer", velocity=airview.velocity(ed))
    return dict(whole=whole, flow=fl, snapshots=len(fs), **halves, elmer_snapshot=elmer,
                halves_spread_K={k: abs(halves["first_half"]["sources"][k] - halves["second_half"]["sources"][k])
                                 for k in whole["sources"]})


def check_eddy(project: Path, snaps: Path, every: int = 2, case_name: str = "fu_on") -> dict:
    from kitherm import airbox as AB
    from kitherm.results import Case
    proj, out, st, meta, mt, kinds = _air(project)
    m = __import__("kitherm.mesh_io", fromlist=["x"]).load_npz(out / "air" / meta["key"] / "mesh.npz")
    case = Case(out, case_name)
    tmp = out / "air" / meta["key"] / "_eddy"
    tmp.mkdir(exist_ok=True)
    fd = next((out / "air" / meta["key"]).glob("flow_U*_sparta"))
    q_mean = AB.one_way(case, m, meta, st, fd, mt, log=lambda *_: None)
    fs = sorted(snaps.glob("u*.npy"))[::every]
    qs = []
    for f in fs:
        shutil.copy(f, tmp / "velocity.npy")
        qs.append(AB.one_way(case, m, meta, st, tmp, mt, log=lambda *_: None))
    shutil.rmtree(tmp, ignore_errors=True)
    q_inst = float(np.mean([q["q_air_W"] for q in qs]))
    parts = {}
    for k in q_mean["q_by_surface_W"]:
        a, b = float(np.mean([q["q_by_surface_W"][k] for q in qs])), q_mean["q_by_surface_W"][k]
        parts[k] = dict(instantaneous_mean_W=a, mean_flow_W=b, diff_pct=100 * (a - b) / b if b else None)
    res = json.loads((out / case_name / "results.json").read_text())
    T_in = float(st["T_in"])
    d = (q_inst - q_mean["q_air_W"]) / q_mean["q_air_W"]
    return dict(snapshots=len(fs), q_air_mean_flow_W=q_mean["q_air_W"], q_air_instantaneous_mean_W=q_inst,
                diff_pct=100 * d, by_surface=parts,
                # an upper estimate: the whole rise were the air side's
                Tmax_effect_upper_K={s["ref"]: -d * (s["T_max_C"] - T_in) for s in res["sources"]})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--off")
    ap.add_argument("--on")
    ap.add_argument("--only", default="block,off,on,eddy")
    ap.add_argument("--on-case", help="reuse this obstacles-on case (run with KT_FLOW_SNAPSHOTS=--snapshots)")
    ap.add_argument("--snapshots", help="the instantaneous velocities of --on-case")
    a = ap.parse_args()
    work = Path(a.work)
    snaps = Path(a.snapshots) if a.snapshots else work / "fu_on_snapshots"
    import run as R
    res = R.load().get("flow_unsteady", {})
    for part in a.only.split(","):
        t0 = time.time()
        if part == "block":
            res["block"] = check_block(work)
        elif part == "off" and a.off:
            res["off"] = check_off(Path(a.off).resolve())
        elif part == "on" and a.on:
            if not a.on_case:
                shutil.rmtree(snaps, ignore_errors=True)
            res["on"] = check_on(Path(a.on).resolve(), snaps, reuse=a.on_case)
        elif part == "eddy" and a.on:
            res["eddy"] = check_eddy(Path(a.on).resolve(), snaps, case_name=a.on_case or "fu_on")
        else:
            continue
        print(f"{part} ({time.time() - t0:.0f} s): {json.dumps(res[part], default=float)[:1500]}", flush=True)
        R.save("flow_unsteady", res)


if __name__ == "__main__":
    main()
