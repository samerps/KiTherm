"""Own solver (fem.py) against Elmer, one boundary-condition variant at a time.

For every variant: a copy of the project with other boundaries (same board,
same output folder, so the same mesh) is solved with Elmer (`solve`), then
the case Elmer solved is solved again by fem.py, and both results go through
results.Case.analyse. By default the own side runs end to end (elmer.solve(engine="own"): its own
natural-convection loop, mask split, ...); --sif solves Elmer's final case.sif
with fem.py instead.

    python -m kitherm.fem_check <project.thermal.json> [--only a,b] [--out results.json]

Needs Elmer (ELMER_CMD etc., as for `solve`) and SPARTA or SciPy.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from . import project as P

TOP, BOT, EDGE = ["top_cu", "top_bare"], ["bottom_cu", "bottom_bare"], ["edges"]


def conv(name, surf, h, eps=0.0, **kw):
    return dict(name=name, type="convection", surfaces=surf, h=h, emissivity=eps, **kw)


VARIANTS = {
    # name: (boundaries, extra project changes)
    "fixed": ([dict(name="plate", type="fixed", T=25.0, surfaces=BOT)], {}),
    "conv": ([conv("top", TOP, 10.0), conv("bottom", BOT, 5.0), conv("edges", EDGE, 5.0)], {}),
    "conv_rad": ([conv("top", TOP, 10.0, 0.9), conv("bottom", BOT, 5.0, 0.9), conv("edges", EDGE, 5.0, 0.9)], {}),
    "rad_hot": ([conv("top", TOP, 2.0, 0.9), conv("bottom", BOT, 2.0, 0.9)], {"power_x": 20.0}),
    "fixed_conv_rad": ([dict(name="plate", type="fixed", T=40.0, surfaces=BOT), conv("top", TOP, 15.0, 0.8)], {}),
    "two_fixed": ([dict(name="plate", type="fixed", T=25.0, surfaces=["bottom_cu"]),
                   dict(name="hot edge", type="fixed", T=60.0, surfaces=EDGE)], {}),
    "flux": ([dict(name="heater", type="flux", q=500.0, surfaces=["top_cu"]), conv("bottom", BOT, 20.0)], {}),
    "interface": ([dict(name="plate", type="fixed", T=25.0, surfaces=BOT,
                        interface=[dict(name="TIM", t=0.2, k=3.0)])], {}),
    "natural": ([conv("top", TOP, 0.0, 0.9, h_mode="natural"), conv("bottom", BOT, 0.0, 0.9, h_mode="natural")], {}),
    # every face in still air: board faces, edges (vertical, L = thickness) and the
    # part's top / sides (up-facing and vertical correlations), as the studies use it
    # solder mask read from the board: board faces split into masked / exposed
    # parts per case (mask.split_case_mesh); masked: mask t/k in series,
    # exposed copper: the finish's emissivity; cold plate: exposed copper at T,
    # masked areas through the mask
    "mask_conv_rad": ([conv("top", TOP, 10.0, 0.9), conv("bottom", BOT, 5.0, 0.9), conv("edges", EDGE, 5.0, 0.9)],
                      {"geometry": {"solder_mask": "board"}}),
    "mask_fixed": ([dict(name="plate", type="fixed", T=25.0, surfaces=BOT), conv("top", TOP, 10.0, 0.9)],
                   {"geometry": {"solder_mask": "board"}}),
    "mask_natural": ([conv("top", TOP, 0.0, 0.9, h_mode="natural"), conv("bottom", BOT, 0.0, 0.9, h_mode="natural")],
                     {"geometry": {"solder_mask": "board"}}),
    "natural_all": ([conv("top", TOP + ["sources_top", "sources_sides"], 0.0, 0.9, h_mode="natural"),
                     conv("bottom", BOT, 0.0, 0.9, h_mode="natural"), conv("edges", EDGE, 0.0, 0.9, h_mode="natural")], {}),
}


def variant_project(base: dict, name: str) -> Path:
    bcs, extra = VARIANTS[name]
    p = copy.deepcopy({k: v for k, v in base.items() if not k.startswith("_")})
    p["boundaries"] = bcs
    p["case"] = f"chk_{name}"
    if "geometry" in extra:
        p["geometry"] = dict(p.get("geometry") or {}, **extra["geometry"])
    if "power_x" in extra:
        for s in p["sources"]:
            s["power"] = float(s.get("power") or 0) * extra["power_x"]
            for r in (s.get("body_model") or {}).get("solids", []):
                if r.get("power"):
                    r["power"] = float(r["power"]) * extra["power_x"]
    src = Path(base["_path"])
    f = src.with_name(src.name.replace(".thermal.json", f".chk_{name}.thermal.json"))
    P.save(p, f)
    return f


def own_case(out: Path, case: str) -> Path:
    """<case>_own: the Elmer case's sif and json, mesh files hard-linked."""
    a, b = out / case, out / f"{case}_own"
    if b.exists():
        shutil.rmtree(b)
    (b / "mesh").mkdir(parents=True)
    for f in ("case.sif", "case.json", "model.json"):
        if (a / f).exists():
            shutil.copy2(a / f, b / f)
    for f in (a / "mesh").glob("mesh.*"):
        try:
            os.link(f, b / "mesh" / f.name)
        except OSError:
            shutil.copy2(f, b / "mesh" / f.name)
    return b


def elmer_final_h(case_dir: Path, meta: dict) -> dict:
    """The natural-convection h of each surface group the case was last solved
    with, read back from its case.sif ("Heat Transfer Coefficient" of the BC
    named after the group's boundary part)."""
    from .fem import parse_sif
    secs = parse_sif(case_dir / "case.sif")
    out = {}
    for b in meta["bcs"]:
        if not b.get("nat_key"):
            continue
        for name, d in secs.items():
            if name.startswith("Boundary Condition") and d.get("name") == b["name"] \
                    and sorted(int(float(x)) for x in d["target boundaries"]) == sorted(b["ids"]):
                out[b["nat_key"]] = float(d["heat transfer coefficient"][0])
    return out


def compare(out: Path, case: str) -> dict:
    from .results import Case
    A, B = Case(out, case), Case(out, f"{case}_own")
    ra, rb = A.analyse(), B.analyse()
    rise = float(A.temp.max() - A.temp.min()) or 1.0
    d = np.abs(B.temp - A.temp)
    row = dict(max_dT_K=float(d.max()), max_dT_pct=float(100 * d.max() / rise),
               Tmax_elmer=ra["T_max_C"], Tmax_own=rb["T_max_C"],
               power_W=ra.get("power_in_W"), heat_out_elmer=ra.get("heat_out_W"), heat_out_own=rb.get("heat_out_W"),
               energy_err_elmer_pct=ra.get("energy_error_pct"), energy_err_own_pct=rb.get("energy_error_pct"))
    worst = 0.0
    for s, v in (ra.get("surfaces") or {}).items():
        w = (rb.get("surfaces") or {}).get(s, {})
        if abs(v.get("heat_out_W") or 0) > 1e-3 * max(abs(row["power_W"] or 0), 1e-9):
            worst = max(worst, abs(w.get("heat_out_W", 0) / v["heat_out_W"] - 1))
    row["surface_heat_worst_rel"] = worst
    return row


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--only")
    ap.add_argument("--out")
    ap.add_argument("--solver", default=None)
    ap.add_argument("--reuse", action="store_true", help="keep an existing Elmer result of the variant")
    ap.add_argument("--sif", action="store_true",
                    help="solve Elmer's final case.sif with fem.py instead of running solve(engine='own')")
    a = ap.parse_args(argv)
    from . import fem
    base = P.load(a.project)
    names = a.only.split(",") if a.only else list(VARIANTS)
    rows = {}
    for n in names:
        f = variant_project(base, n)
        proj = P.load(f)
        out = P.output_dir(proj)
        case = proj["case"]
        t = time.time()
        if a.reuse and list((out / case).rglob("case*.vtu")):
            print(f"== {n}: reusing Elmer's result", flush=True)
            r = subprocess.CompletedProcess([], 0, "", "")
            te = float("nan")
        else:
            print(f"== {n}: Elmer ...", flush=True)
            r = subprocess.run([sys.executable, "-m", "kitherm", "solve", str(f)], capture_output=True, text=True)
            te = time.time() - t
        if r.returncode or not list((out / case).rglob("case*.vtu")):
            print((r.stdout + r.stderr)[-1500:])
            rows[n] = dict(error="Elmer failed")
            continue
        if a.sif:       # fem.py on Elmer's final case.sif (natural convection: Elmer's last h)
            b = own_case(out, case)
            t = time.time()
            st = fem.solve_case(b, a.solver, log=lambda m: None)
            own_s, extra = time.time() - t, dict(own_solve_s=st["solve_s"], nodes=st["nodes"])
        else:           # end to end: solve(engine="own"), its own natural-convection loop, mask split ...
            from . import elmer
            po = dict(proj, case=f"{case}_own")
            nat = []
            t = time.time()
            elmer.solve(po, log=lambda m: nat.append(m) if m.startswith("natural convection") else None, engine="own")
            own_s = time.time() - t
            meta_e = json.loads((out / case / "case.json").read_text())
            meta_o = json.loads((out / f"{case}_own" / "case.json").read_text())
            extra = dict(nodes=meta_o.get("mesh_nodes"), own_log=nat[-1] if nat else None)
            if meta_e.get("natural_h"):
                he = elmer_final_h(out / case, meta_e)
                ho = elmer_final_h(out / f"{case}_own", meta_o)
                extra["natural_h_elmer"], extra["natural_h_own"] = he, ho
                extra["natural_h_worst_rel"] = max(abs(ho[k] / he[k] - 1) for k in he if k in ho) if he else None
        row = compare(out, case)
        row.update(elmer_total_s=te, own_s=own_s, **extra)
        rows[n] = row
        print(f"   max|dT| {row['max_dT_K']:.2e} K ({row['max_dT_pct']:.4f} % of range), Tmax {row['Tmax_elmer']:.4f} / "
              f"{row['Tmax_own']:.4f}, heat out {row['heat_out_elmer']:.5g} / {row['heat_out_own']:.5g} W, "
              f"energy err {row['energy_err_elmer_pct']:.2e} / {row['energy_err_own_pct']:.2e} %, "
              f"surfaces worst {100 * row['surface_heat_worst_rel']:.3f} %, Elmer {te:.0f} s / own {row['own_s']:.1f} s"
              + (f", natural h worst {100 * row['natural_h_worst_rel']:.3f} %" if row.get("natural_h_worst_rel") is not None else ""),
              flush=True)
        if row.get("own_log"):
            print("   own:", row["own_log"][:300], flush=True)
        f.unlink()
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1))
    return rows


if __name__ == "__main__":
    main()
