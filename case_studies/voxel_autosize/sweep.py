"""Cell-size sweep for the automatic voxel cell size (case_studies/voxel_autosize).

Solves each board on uniform in-plane cell sizes from coarse to fine (the
z cells as the defaults: 0.2 mm in the dielectric, 0.1 mm in the parts; no
local refinement) and records every source's Tmax, the cell count and the
time, with what the automatic size picks for that board. From these the
README (analyse.py) finds how far each size is from the finest grids and
sets the rule's constants (kitherm/voxel/autosize.py).

    python case_studies/voxel_autosize/sweep.py                 # every board, every size that fits
    python case_studies/voxel_autosize/sweep.py spokes trace45  # some boards
    python case_studies/voxel_autosize/sweep.py --max-cells 12  # M cells per run (default 20)
    KITHERM_VOXEL_BACKEND=shim python ...                       # no GPU (cloud): the CPU shim, small boards only

All boards at a size before the next size, so a stopped sweep still has
whole rows. Results (resumable: done runs are skipped):
results/<machine>/sweep.json, logs in results/<machine>/logs/. One GPU job
at a time.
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
sys.path.insert(0, str(ROOT))

# board -> project file (repo-relative)
BOARDS = {
    "trace0": "case_studies/voxel_autosize/trace0.thermal.json",
    "trace45": "case_studies/voxel_autosize/trace45.thermal.json",
    "spokes": "case_studies/voxel_parts/spokes.thermal.json",
    "spokes45": "case_studies/voxel_autosize/spokes45.thermal.json",
    "qfn": "case_studies/voxel_parts/qfn.thermal.json",
    "buck": "examples/buck_dcdc/buck_dcdc.thermal.json",
    "an1520": "case_studies/ti_an1520_htssop/an1520_real1.thermal.json",
    "dpak_1in2": "case_studies/power_packages/dpak_1in2_die.thermal.json",
    "dpak_min": "case_studies/power_packages/dpak_min_die.thermal.json",
    "to220_pour": "case_studies/to220_vertical/pour_edited_die.thermal.json",
    "to247_pour": "case_studies/power_packages/to247_pour_edited_die.thermal.json",
    "buck_parts": "case_studies/voxel_parts/buck_parts.thermal.json",
}
SIZES = (0.5, 0.4, 0.3, 0.25, 0.2, 0.15, 0.12, 0.1, 0.08, 0.06, 0.05)


def machine():
    if os.environ.get("KITHERM_VOXEL_BACKEND") == "shim":
        return "cloud_shim"
    # KITHERM_SWEEP_MACHINE names the results folder (the M4 runs: apple_m4)
    return os.environ.get("KITHERM_SWEEP_MACHINE") or platform.node().split(".")[0].lower() or "gpu"


def load(name):
    src = ROOT / BOARDS[name]
    proj = json.loads(src.read_text())
    for sd in proj.get("sources", []):           # the package studies keep their STEP files in tools/ too
        bm = sd.get("body_model") or {}
        emb = (bm.get("path") or "").replace("kicad-embed://", "")
        if emb and not bm.get("file") and (src.parent / "tools" / emb).exists():
            bm["file"] = str(src.parent / "tools" / emb)
    return src, proj


def project_for(name, cell):
    src, proj = load(name)
    p = copy.deepcopy(proj)
    p["method"] = "voxel"
    p["voxel"] = {"cell_mm": cell} if cell != "auto" else {}
    p.pop("airflow", None)
    p["case"] = f"sweep_{cell}".replace(".", "p")
    p["output_dir"] = str(Path(p.get("output_dir") or "thermal_sim") / "autosize_sweep")
    return src, p


def cells_for(name, cell):
    from kitherm import project as P
    from kitherm.voxel import raster as RA
    src, p = project_for(name, cell)
    p["_path"] = str(src)
    return RA.grid_counter(p)(cell)


def auto_for(name):
    from kitherm.voxel import autosize as A
    from kitherm import project as P
    src, p = project_for(name, "auto")
    p["_path"] = str(src)
    a = A.choose(p)
    return {k: a[k] for k in ("cell_mm", "wanted_mm", "raw_mm", "why", "cells", "max_cells", "coarsened")} | \
        dict(features=[{k: f[k] for k in ("ref", "kind", "width_mm", "cell_mm")} for f in a["features"]])


def run(name, cell, out):
    src, p = project_for(name, cell)
    tmp = src.with_name(f"_autosize_{name}_{p['case']}.thermal.json")
    tmp.write_text(json.dumps(p, indent=1))
    log = out / "logs" / f"{name}_{p['case']}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    try:
        with open(log, "w") as fh:
            r = subprocess.run([sys.executable, "-u", "-m", "kitherm", "run", str(tmp), "--method", "voxel"], cwd=ROOT,
                               stdout=fh, stderr=subprocess.STDOUT, text=True)
    finally:
        tmp.unlink()
    if r.returncode:
        return dict(error=f"exit {r.returncode}; see {log.relative_to(HERE)}", seconds=round(time.time() - t0, 1))
    res = json.loads((src.parent / p["output_dir"] / p["case"] / "results.json").read_text())
    srcs = {}
    for s in res["sources"]:
        srcs[s["ref"]] = dict(T_max_C=round(s["T_max_C"], 4), rise_K=round(s["rise_K"], 4),
                              solids={x["name"]: round(x["T_max_C"], 4) for x in s.get("solids") or []})
    return dict(cell_mm=cell, sources=srcs, cells=res.get("cells"), active=res.get("active_cells"), grid=res.get("grid"),
                energy_error_pct=res.get("energy_error_pct"), seconds=round(time.time() - t0, 1),
                solve_s=round(((res.get("timing") or {}).get("total") or 0), 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("boards", nargs="*")
    ap.add_argument("--sizes", help="comma-separated cell sizes (mm)")
    ap.add_argument("--max-cells", type=float, default=20.0, help="M cells: larger runs are skipped")
    a = ap.parse_args()
    names = a.boards or list(BOARDS)
    sizes = [float(x) for x in a.sizes.split(",")] if a.sizes else list(SIZES)
    out = HERE / "results" / machine()
    out.mkdir(parents=True, exist_ok=True)
    f = out / "sweep.json"
    data = json.loads(f.read_text()) if f.exists() else {}
    data.setdefault("_machine", dict(node=machine(), system=platform.platform(), python=sys.version.split()[0]))
    for n in names:
        try:
            data.setdefault(n, {})["auto"] = auto_for(n)
        except Exception as e:                      # noqa: BLE001
            data.setdefault(n, {})["auto"] = dict(error=str(e))
        f.write_text(json.dumps(data, indent=1))
    for cell in sizes:
        for n in names:
            key = f"{cell:g}"
            row = data.setdefault(n, {}).setdefault("runs", {})
            if key in row and "error" not in row[key]:
                continue
            try:
                nc = cells_for(n, cell)
            except Exception as e:                  # noqa: BLE001
                row[key] = dict(error=f"grid: {e}")
                f.write_text(json.dumps(data, indent=1))
                continue
            if nc > a.max_cells * 1e6:
                print(f"{n} {cell} mm: {nc / 1e6:.1f} M cells, skipped", flush=True)
                continue
            print(f"{n} {cell} mm: {nc / 1e6:.2f} M cells ...", end=" ", flush=True)
            row[key] = run(n, cell, out)
            r = row[key]
            print(r.get("error") or ", ".join(f"{k} {v['T_max_C']:.2f}" for k, v in r["sources"].items())
                  + f" ({r['seconds']} s)", flush=True)
            f.write_text(json.dumps(data, indent=1))


if __name__ == "__main__":
    main()
