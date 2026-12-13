"""STEP part models and local refinement on the voxel grid (plan phases 4-5).

Runs the power-package projects of case_studies/power_packages and
case_studies/to220_vertical (KiCad's own STEP models, an added die) on the
voxel method, on one or more grid settings, and compares theta_JA with the
mesh method's results in those studies' study_results.json.

    python case_studies/voxel_parts/study.py                       # every project, every grid
    python case_studies/voxel_parts/study.py dpak_1in2_die --grid local
    KITHERM_VOXEL_BACKEND=shim python ...                          # no GPU (cloud): the CPU shim

One run at a time (one GPU). Results: results/<machine>/study_results.json,
logs in results/<machine>/logs/.
"""
import argparse
import copy
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

# project -> (study folder, project stem)
PROJECTS = {
    "to247_pour_edited_die": ("power_packages", "to247_pour_edited_die"),
    "to247_plain_die": ("power_packages", "to247_plain_die"),
    "dpak_1in2_die": ("power_packages", "dpak_1in2_die"),
    "dpak_min_die": ("power_packages", "dpak_min_die"),
    "to220_pour_edited_die": ("to220_vertical", "pour_edited_die"),
    "to220_plain_die": ("to220_vertical", "plain_die"),
    "spokes": ("voxel_parts", "spokes"),          # make_fine_boards.py; mesh references from mesh_refs.py
    "qfn": ("voxel_parts", "qfn"),
    "buck_parts": ("voxel_parts", "buck_parts"),  # make_buck_parts.py
}
# the plan's targets (mesh method, theta_JA in K/W at 1 W = the rise in K)
TARGETS = {"to247_pour_edited_die": 38.4, "dpak_1in2_die": 48.5, "to220_pour_edited_die": 60.9}

GRIDS = {
    "uniform": {"cell_mm": 0.2},                                   # phase 2's default: 0.2 mm everywhere
    "local": {"cell_mm": 0.8, "cell_part_mm": 0.1},               # fine under the part, graded to 0.8 mm
    "uniform_fine": {"cell_mm": 0.1},
    "uniform_dz": {"cell_mm": 0.2, "dz_dielectric_mm": 0.05},                   # thinner laminate cells
    "local_fine": {"cell_mm": 0.8, "cell_part_mm": 0.05, "dz_part_mm": 0.05, "dz_part_max_mm": 0.5},
    "local_coarse": {"cell_mm": 1.0, "cell_part_mm": 0.2},
    "local_dz": {"cell_mm": 0.8, "cell_part_mm": 0.1, "dz_part_max_mm": 0.5},   # + part cells growing in z
}
# convergence: fine cells under the parts, laminate and part cells as thin (graded to 0.8 mm outside)
GRIDS.update({f"conv_{h:g}".replace(".", "p"): {"cell_mm": 0.8, "cell_part_mm": h, "dz_dielectric_mm": h, "dz_part_mm": h}
              for h in (0.1, 0.05, 0.025)})


def machine():
    if os.environ.get("KITHERM_VOXEL_BACKEND") == "shim":
        return "cloud_shim"
    return platform.node().split(".")[0].lower() or "gpu"


def run(name, grid, out):
    study, stem = PROJECTS[name]
    src = ROOT / "case_studies" / study / f"{stem}.thermal.json"
    proj = json.loads(src.read_text())
    p = copy.deepcopy(proj)
    p["method"] = "voxel"
    p["voxel"] = dict(GRIDS[grid])
    p["case"] = f"voxel_{grid}"
    for sd in p.get("sources", []):            # the studies keep their STEP files in tools/ too: read those
        bm = sd.get("body_model") or {}       # (the same file, no zstandard needed for the board's copy)
        emb = (bm.get("path") or "").replace("kicad-embed://", "")
        if emb and not bm.get("file") and (src.parent / "tools" / emb).exists():
            bm["file"] = str(src.parent / "tools" / emb)
    tmp = src.with_name(f"_voxel_{stem}_{grid}.thermal.json")
    tmp.write_text(json.dumps(p, indent=1))
    t0 = time.time()
    log = out / "logs" / f"{name}_{grid}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(log, "w") as fh:                      # written as it runs
            r = subprocess.run([sys.executable, "-u", "-m", "kitherm", "run", str(tmp), "--method", "voxel"], cwd=ROOT,
                               stdout=fh, stderr=subprocess.STDOUT, text=True)
    finally:
        tmp.unlink()
    if r.returncode:
        raise SystemExit(f"{name} {grid} failed; see {log}")
    res = json.loads((src.parent / p["output_dir"] / p["case"] / "results.json").read_text())
    mesh, mesh_s, mesh_from = mesh_ref(study, stem)
    srcs = {}
    for s in res["sources"]:
        m = mesh.get(s["ref"], {})
        srcs[s["ref"]] = dict(rise_K=round(s["rise_K"], 3), mesh_rise_K=m.get("rise_K"),
                              diff_pct=round(100 * (s["rise_K"] - m["rise_K"]) / m["rise_K"], 2) if m.get("rise_K") else None,
                              solids={x["name"]: round(x["T_max_C"], 2) for x in s["solids"]},
                              mesh_solids=m.get("solids") or {})
    first = next(iter(srcs.values()))
    return dict(rise_K=first["rise_K"], mesh_rise_K=first["mesh_rise_K"], diff_pct=first["diff_pct"], sources=srcs,
                mesh_from=mesh_from, grid=res.get("grid", ""), cells=res.get("cells"), active_cells=res.get("active_cells"),
                energy_error_pct=res["energy_error_pct"], seconds=round(time.time() - t0, 1),
                mesh_seconds=mesh_s, settings=GRIDS[grid])


def mesh_ref(study, stem):
    """({ref: dict(rise_K, solids)}, seconds, where from): the mesh method's answer.
    The package studies' study_results.json (one source, 1 W); for the boards
    made here, mesh_refs.py's adaptive run, else its default mesh."""
    if study == "voxel_parts":
        f = HERE / "results" / "mesh" / f"{stem}.json"
        if not f.exists():
            return {}, None, None
        d = json.loads(f.read_text())
        how = "adapt" if "adapt" in d else "default"
        return ({r: dict(rise_K=v["rise_K"], solids=v["solids"]) for r, v in d[how]["sources"].items()},
                d[how]["seconds"], f"mesh_refs.py {how}")
    d = json.loads((ROOT / "case_studies" / study / "study_results.json").read_text()).get(stem, {})
    proj = json.loads((ROOT / "case_studies" / study / f"{stem}.thermal.json").read_text())
    ref = proj["sources"][0]["ref"]
    return ({ref: dict(rise_K=d.get("rise_K"), solids={k: v["T_max_C"] for k, v in (d.get("solids") or {}).items()})},
            d.get("seconds"), f"case_studies/{study}/study_results.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--grid", action="append", choices=list(GRIDS))
    a = ap.parse_args()
    out = HERE / "results" / machine()
    out.mkdir(parents=True, exist_ok=True)
    f = out / "study_results.json"
    data = json.loads(f.read_text()) if f.exists() else {}
    for n in a.names or list(PROJECTS):
        for gname in a.grid or ["local"]:
            print(f"== {n} [{gname}]", flush=True)
            r = run(n, gname, out)
            data[f"{n}/{gname}"] = r
            f.write_text(json.dumps(data, indent=1) + "\n")
            print("   " + ", ".join(f"{k}: rise {v['rise_K']} K (mesh {v['mesh_rise_K']}"
                                     + (f", {v['diff_pct']:+.2f} %)" if v["diff_pct"] is not None else ")")
                                     for k, v in r["sources"].items()) + f"; {r['seconds']} s; {r['grid']}", flush=True)


if __name__ == "__main__":
    main()
