"""The flow without Elmer: kitherm/flow.py (our assembly, SPARTA's
factorisations) against Elmer FlowSolve.

    python case_studies/airflow_verification/flow_sparta_check.py --work <scratch> [--project <board project>]
        [--only block,board]

block: the study's block (the symmetric half, tiles no-slip), Elmer and our
  flow on the same air mesh: coarse at 2, 0.5 and 0.1 m/s, nominal at 2 m/s.
  The velocity's RMS difference over U, mass out / in, time, peak memory.
  Elmer is run to a 1e-5 change with Newton after 6 iterations (converged).
board: the 4-layer buck DC-DC board at 2 m/s from -x (obstacles off, no mask): the airflow loop
  with flow_engine "elmer" and "sparta"; every part's Tmax, the flow's time
  and memory. The flows are cached per engine, so a second run only redoes
  the loops.
Results: results.json "flow_sparta".
"""
from __future__ import annotations

import argparse
import json
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

BLOCK_CASES = [("coarse", 2.0), ("coarse", 0.5), ("coarse", 0.1), ("nominal", 2.0)]
MESHES = {"coarse": (1.0, 0.8), "nominal": (0.5, 0.4)}


def one_block(work: Path, mesh: str, U: float) -> dict:
    """In its own process (its peak memory is its own)."""
    import cases as C
    import run as R
    from kitherm import airflow as A
    from kitherm import flow as FL
    near, nb = MESHES[mesh]
    m, tag = R.block_mesh(work, near=near, near_block=nb)
    air = A.retag(A.submesh(m, ["air"]), R.tiling(3.0))
    kinds = dict(C.BLOCK_FLOW, **{t: "wall" for t in air["boundaries"] if R.is_tile(t)})
    ed = work / f"elmer_{tag}_U{U}".replace(".", "p")
    if not (ed / "velocity.npy").exists():
        ed.mkdir(parents=True, exist_ok=True)
        A.write_mesh(air, ed / "mesh")
        A.write_flow_sif(ed, air["boundaries"], kinds, U, 25.0, tol=1e-5)
        t = A.run_sif(ed, "flow.sif")
        v = A.read_vtu(ed / "mesh" / "flow_t0001.vtu", air["bnd_id"])
        np.save(ed / "velocity.npy", v["fields"]["velocity"])
        (ed / "t.json").write_text(json.dumps(dict(seconds=t, peak_children_mb=resource.getrusage(
            resource.RUSAGE_CHILDREN).ru_maxrss / 1024)))
    ve = np.load(ed / "velocity.npy")
    te = json.loads((ed / "t.json").read_text())
    u, p, info = FL.solve(air, kinds, U, rho=A.AIR["rho"], mu=A.AIR["mu"], log=lambda *_: None)
    d = np.linalg.norm(u - ve, axis=1)
    b = air["boundaries"]
    vv = dict(X=air["X"], tri=air["bnd"], tri_id=air["bnd_id"], fields=dict(velocity=u))
    return dict(mesh=mesh, U=U, nodes=info["nodes"], tets=info["tets"], own_s=info["seconds"],
                elmer_s=round(te["seconds"], 1), elmer_peak_mb=te.get("peak_children_mb"),
                own_peak_mb=info["peak_rss_mb"], iterations=info["iterations"], converged=info["converged"],
                gmres_its=[g["its"] for g in info["gmres"]], vel_rms_over_U=float(np.sqrt((d ** 2).mean()) / U),
                vel_p99_over_U=float(np.percentile(d, 99) / U),
                mass_out_in=A.volume_flow(vv, b["outlet"], (1, 0, 0)) / A.volume_flow(vv, b["inlet"], (1, 0, 0)))


def board(project: Path) -> dict:
    from kitherm import project as P
    base = json.loads(project.read_text())
    out = P.output_dir(P.load(project))
    logs = out / "flow_sparta_logs"
    logs.mkdir(exist_ok=True)
    pf = project.with_name(project.name.replace(".thermal.json", "_flowcheck.thermal.json"))
    rows = {}
    for engine in ("elmer", "sparta"):
        case = f"fe_{engine}"
        q = json.loads(json.dumps(base))
        q["case"] = case
        q.setdefault("geometry", {})["solder_mask"] = "none"
        q["airflow"] = dict(enabled=True, inlet="-x", speed_m_s=2.0, cfm=None, obstacles=dict(enabled=False),
                            method="simulation", flow_engine=engine)
        pf.write_text(json.dumps(q, indent=1))
        t0 = time.time()
        r = subprocess.run([sys.executable, "-m", "kitherm", "airflow", str(pf), "--loop", "--case", case],
                           cwd=ROOT, capture_output=True, text=True)
        (logs / f"{case}.log").write_text(r.stdout + r.stderr)
        if r.returncode:
            raise SystemExit(f"{case} failed, see {logs / (case + '.log')}")
        res = json.loads((out / case / "results.json").read_text())
        af = res.get("airflow") or {}
        key = json.loads((out / "air" / "summary.json").read_text())["mesh"]["key"]
        U = "flow_U2" + ("_sparta" if engine == "sparta" else "")
        fl = json.loads((out / "air" / key / U / "flow.json").read_text())
        rows[engine] = dict(sources={s["ref"]: s["T_max_C"] for s in res["sources"]}, energy=res["energy_error_pct"],
                            rounds=af.get("rounds"), air_heat_in_W=af.get("air_heat_in_W"),
                            air_heat_out_W=af.get("air_heat_out_W"), loop_s=round(time.time() - t0, 1),
                            flow=fl)
        print(f"{engine}: " + ", ".join(f"{k} {v:.3f}" for k, v in rows[engine]["sources"].items())
              + f"  [flow {fl['seconds']:.0f} s, {fl['iterations']} iterations; rounds {rows[engine]['rounds']}]", flush=True)
    T_in = float(base.get("ambient_C") or 25.0)
    rows["diff_K"] = {k: rows["sparta"]["sources"][k] - rows["elmer"]["sources"][k] for k in rows["elmer"]["sources"]}
    rows["diff_pct_rise"] = {k: 100 * d / (rows["elmer"]["sources"][k] - T_in) for k, d in rows["diff_K"].items()}
    e, o = (np.load(out / "air" / key / f / "velocity.npy") for f in ("flow_U2", "flow_U2_sparta"))
    rows["vel_rms_over_U"] = float(np.sqrt((np.linalg.norm(e - o, axis=1) ** 2).mean()) / 2.0)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--project")
    ap.add_argument("--only", default="block,board")
    ap.add_argument("--one", nargs=2)
    a = ap.parse_args()
    work = Path(a.work)
    if a.one:
        print(json.dumps(one_block(work, a.one[0], float(a.one[1]))))
        return
    import run as R
    res = R.load().get("flow_sparta", {})
    if "block" in a.only:
        rows = []
        for mesh, U in BLOCK_CASES:
            r = subprocess.run([sys.executable, __file__, "--work", str(work), "--one", mesh, str(U)],
                               capture_output=True, text=True)
            if r.returncode:
                print(r.stderr[-3000:])
                raise SystemExit(f"block {mesh} {U} failed")
            rec = json.loads(r.stdout.strip().splitlines()[-1])
            print(f"block {mesh} {U} m/s: {rec['nodes']} nodes; own {rec['own_s']:.0f} s ({rec['iterations']} it, "
                  f"{rec['own_peak_mb']:.0f} MB) vs Elmer {rec['elmer_s']:.0f} s; |u - u_elmer| rms "
                  f"{100 * rec['vel_rms_over_U']:.2f} % of U; mass out/in {rec['mass_out_in']:.6f}", flush=True)
            rows.append(rec)
        res["block"] = rows
        R.save("flow_sparta", res)
    if "board" in a.only and a.project:
        res["board"] = dict(board="4-layer buck DC-DC board", speed_m_s=2.0, inlet="-x", **board(Path(a.project).resolve()))
        R.save("flow_sparta", res)


if __name__ == "__main__":
    main()
