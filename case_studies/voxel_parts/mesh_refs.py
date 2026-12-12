"""Mesh-method references for the boards made here (make_fine_boards.py,
make_buck_parts.py): the default mesh, the same at half the sizes, and an
adaptive run (3 passes), so the voxel results can be set against a mesh
answer whose own convergence is known.

    python case_studies/voxel_parts/mesh_refs.py spokes qfn
    KICAD10_3DMODEL_DIR=... python case_studies/voxel_parts/mesh_refs.py buck_parts --runs default adapt

One run at a time. Results: results/mesh/<project>.json, logs beside it.
"""
import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNS = ("default", "half", "adapt")


def summary(res):
    out = {}
    for s in res["sources"]:
        out[s["ref"]] = dict(T_max_C=round(s["T_max_C"], 3), rise_K=round(s["rise_K"], 3),
                             rth_K_per_W=round(s["rth_K_per_W"], 3) if s.get("rth_K_per_W") else None,
                             solids={x["name"]: round(x["T_max_C"], 3) for x in s.get("solids") or []})
    return dict(sources=out, energy_error_pct=res.get("energy_error_pct"), elements=res.get("elements"))


def run(name, how, out):
    src = HERE / f"{name}.thermal.json"
    proj = json.loads(src.read_text())
    p = copy.deepcopy(proj)
    p["method"] = "mesh"
    p["case"] = f"mesh_{how}"
    cmd = "run"
    if how == "half":
        p["mesh"] = {k: (v / 2 if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                     for k, v in proj["mesh"].items()}
        p["output_dir"] = proj["output_dir"] + "_half"
    elif how == "adapt":
        cmd = "adapt"
    tmp = HERE / f"_mesh_{name}_{how}.thermal.json"
    tmp.write_text(json.dumps(p, indent=1))
    log = out / f"{name}_{how}.log"
    t0 = time.time()
    try:
        with open(log, "w") as fh:
            args = [sys.executable, "-u", "-m", "kitherm", cmd, str(tmp)] + (["--passes", "3"] if how == "adapt" else [])
            r = subprocess.run(args, cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT, text=True)
    finally:
        tmp.unlink()
    if r.returncode:
        raise SystemExit(f"{name} {how} failed; see {log}")
    res = json.loads((HERE / p["output_dir"] / p["case"] / "results.json").read_text())
    d = summary(res)
    d["seconds"] = round(time.time() - t0, 1)
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="+")
    ap.add_argument("--runs", nargs="+", default=list(RUNS), choices=RUNS)
    a = ap.parse_args()
    out = HERE / "results" / "mesh"
    out.mkdir(parents=True, exist_ok=True)
    for n in a.names:
        f = out / f"{n}.json"
        data = json.loads(f.read_text()) if f.exists() else {}
        for how in a.runs:
            print(f"== {n} [{how}]", flush=True)
            data[how] = run(n, how, out)
            f.write_text(json.dumps(data, indent=1) + "\n")
            s = data[how]["sources"]
            print("   " + ", ".join(f"{k}: rise {v['rise_K']} K" for k, v in s.items())
                  + f"; {data[how]['elements']} elements, {data[how]['seconds']} s", flush=True)


if __name__ == "__main__":
    main()
