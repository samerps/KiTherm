"""The voxel method against measured boards, beside the mesh method's numbers.

    KICAD10_3DMODEL_DIR=<3D models> python case_studies/voxel_studies/measured.py --work <scratch>
        [--sets an1520,lm1117,nexperia,an1520_air] [--cell 0.2] [--only "LM1117 L3"]

- still air: the 22 boards of case_studies/natural_check (TI AN-1520 at 2 W,
  the LM1117 datasheet's TO-252 layouts at 1 W, Nexperia AN50019's twelve
  LFPAK boards), each with natural convection on every face (the default,
  case nat_own) and the example's emissivities; the mesh method's theta from
  natural_check/results.json;
- air: AN-1520 Table 2, the Ideal and modified JEDEC boards at 1 W in still
  air (correlations) and at 200 / 400 LFPM, with the voxel method's air
  simulated on the grid (laminar); the mesh method's theta (its board-air
  loop) from airflow_verification/results.json "K".

Each run is `kitherm run ... --method voxel` (one at a time: the GPU).
theta = the source's rth_K_per_W. Results: results_measured.json next to
this file (rows are kept between runs; --only re-runs one board).
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "case_studies" / "natural_check"))
OUT = HERE / "results_measured.json"
LFPM = 0.00508


def mesh_still():
    d = json.loads((ROOT / "case_studies" / "natural_check" / "results.json").read_text())
    return {(r["set"], r["board"]): r["cases"]["nat_own"]["theta"] for r in d["rows"] if r["cases"].get("nat_own", {}).get("ok")}


def mesh_air():
    d = json.loads((ROOT / "case_studies" / "airflow_verification" / "results.json").read_text())
    return {(r["board"], r["condition"]): r["theta_ja"] for r in d["K"] if "theta_ja" in r}


def still_projects(sets):
    import natural_check as N
    for s in sets:
        if s in N.SETS:
            for set_name, board, q, measured in N.SETS[s]():
                for b in q["boundaries"]:
                    if b.get("type") == "convection":
                        b["h_mode"] = "natural"
                q["natural"] = {"small_faces": "own"}
                q.pop("airflow", None)
                yield set_name, board, "still air", q, measured


def air_projects():
    sys.path.insert(0, str(ROOT / "case_studies" / "airflow_verification"))
    sys.modules.pop("study", None)           # the still-air sets may have loaded another example's study.py
    sys.modules.pop("an1520_airflow", None)
    sys.path.insert(0, str(ROOT / "case_studies" / "ti_an1520_htssop"))
    import an1520_airflow as K
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    for b in ("ideal", "jedec_mod"):
        base = json.loads(K.project(b, tmp).read_text())
        base["board"] = str(Path(base["board"]).resolve())
        q = copy.deepcopy(base)
        q.pop("airflow", None)
        for bc in q["boundaries"]:
            if bc.get("type") == "convection":
                bc["h_mode"] = "natural"
        yield "AN-1520 Table 2", b, "still", q, K.MEASURED[b]["still"]
        for lfpm, inlet in K.RUNS:
            q = copy.deepcopy(base)
            q["airflow"] = dict(enabled=True, method="simulation", speed_m_s=lfpm * LFPM, inlet=inlet)
            yield "AN-1520 Table 2", b, f"{lfpm} LFPM {inlet}", q, K.MEASURED[b][lfpm]


def run_one(work: Path, set_name, board, cond, q, measured, cell, extra_voxel):
    tag = re.sub(r"[^A-Za-z0-9]+", "_", f"{set_name}_{board}_{cond}").strip("_")
    d = work / tag
    d.mkdir(parents=True, exist_ok=True)
    q = copy.deepcopy(q)
    q.update(method="voxel", output_dir=str(d / "thermal_sim"), case="vox")
    q["voxel"] = dict(q.get("voxel") or {}, cell_mm=cell, **extra_voxel)
    q.setdefault("solver", {}).pop("adapt", None)
    q["solver"]["study"] = {"type": "general"}
    pf = d / f"{tag}.thermal.json"
    pf.write_text(json.dumps(q, indent=1))
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(pf), "--method", "voxel", "--case", "vox"],
                       cwd=ROOT, capture_output=True, text=True)
    (d / "run.log").write_text(r.stdout + r.stderr)
    res_f = d / "thermal_sim" / "vox" / "results.json"
    if r.returncode or not res_f.exists():
        return dict(ok=False, log=str(d / "run.log"), tail=(r.stdout + r.stderr)[-800:])
    res = json.loads(res_f.read_text())
    air = bool((q.get("airflow") or {}).get("enabled"))
    th = res["sources"][0]["rth_K_per_W"]
    return dict(ok=True, theta=th, error_pct=100 * (th / measured - 1), seconds=round(time.time() - t0, 1),
                energy_error_pct=res.get("energy_error_pct"), cells=res.get("active_cells"), grid=res.get("grid"),
                band_K=(res["sources"][0].get("band_K")), gpu=res.get("gpu"),
                air_cell_mm=((q.get("voxel") or {}).get("air_cell_mm", 0.8) if air else None),
                flow_status=((res.get("airflow") or {}).get("status") if air else None))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--sets", default="an1520,lm1117,nexperia,an1520_air")
    ap.add_argument("--cell", type=float, default=0.2)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    work = Path(a.work).resolve()
    sets = a.sets.split(",")
    R = json.loads(OUT.read_text()) if OUT.exists() else {"rows": []}
    ms, ma = mesh_still(), mesh_air()
    jobs = list(still_projects(sets))
    if "an1520_air" in sets:
        jobs += list(air_projects())
    for set_name, board, cond, q, measured in jobs:
        key = f"{set_name} {board} {cond}"
        if a.only and a.only not in key:
            continue
        if not a.only and any(r["key"] == key and r["voxel"].get("ok") and r.get("cell_mm") == a.cell for r in R["rows"]):
            continue
        v = run_one(work, set_name, board, cond, q, measured, a.cell, {})
        mesh = ms.get((set_name, board)) if cond == "still air" else ma.get((board, cond))
        if cond == "still" and mesh is None:
            mesh = ma.get((board, "still"))
        row = dict(key=key, set=set_name, board=board, condition=cond, measured=measured, cell_mm=a.cell, voxel=v,
                   mesh=mesh, mesh_error_pct=(100 * (mesh / measured - 1) if mesh else None))
        R["rows"] = [x for x in R["rows"] if x["key"] != key] + [row]
        OUT.write_text(json.dumps(R, indent=1))
        print(f"{key}: measured {measured} | voxel " + (f"{v['theta']:.2f} ({v['error_pct']:+.1f} %, {v['seconds']:.0f} s)"
              if v["ok"] else "FAILED") + (f" | mesh {mesh:.2f} ({row['mesh_error_pct']:+.1f} %)" if mesh else ""),
              flush=True)


if __name__ == "__main__":
    main()
