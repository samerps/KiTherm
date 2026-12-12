"""Boundary conditions, solder mask and interface layers: the voxel method
against the mesh method on the buck DC-DC board (phase 3 of the voxel plan).

Every case is the buck example with one boundary set-up changed. Both
methods read the copper with KiTherm's built-in reader (copper_source
"builtin"), so the boards are the same. The mesh method is solved with the
own solver (SPARTA); the voxel method on the GPU (Metal), or with the shim
(KITHERM_VOXEL_BACKEND=shim) for a cloud check at a coarser grid.

    python case_studies/voxel_bc/compare.py --method mesh            # every case, mesh
    python case_studies/voxel_bc/compare.py --method voxel           # every case, voxel (GPU)
    KITHERM_VOXEL_BACKEND=shim python case_studies/voxel_bc/compare.py --method voxel --cell 0.5 --tag shim05
    python case_studies/voxel_bc/compare.py --table                  # the comparison table

Results: results/<method>[_<tag>]/<case>.json (sources, boundaries, energy,
time) and results/table.md.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BUCK = REPO / "examples" / "buck_dcdc" / "buck_dcdc.thermal.json"
ALL = ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges", "sources_top", "sources_sides"]
GREASE = {"name": "thermal grease", "t": 0.05, "k": 3}
GAP_PAD = {"name": "gap pad", "t": 0.5, "k": 3}


def natural(surfaces=ALL, name="Natural convection + radiation"):
    return {"name": name, "type": "convection", "h_mode": "natural", "h": 10, "emissivity": 0.9,
            "surfaces": list(surfaces)}


def cold_plate(**kw):
    return dict({"name": "Cold plate under the board", "type": "fixed", "T": 25,
                 "surfaces": ["bottom_cu", "bottom_bare"]}, **kw)


TOP = ["top_cu", "top_bare", "edges", "sources_top", "sources_sides"]


def cases():
    """{name: (what it checks, function(project) -> project)}."""
    def bcs(*b):
        def f(p):
            p["boundaries"] = [copy.deepcopy(x) for x in b]
            return p
        return f

    def with_(fn, **geo_mat):
        def f(p):
            p = fn(p)
            for k, v in geo_mat.items():
                sect, key = k.split("__")
                p.setdefault(sect, {})[key] = v
            return p
        return f

    tops_but_q2 = ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges", "src_Q1_top", "src_L4_top", "src_U1_top",
                   "sources_sides"]
    return {
        "natural": ("natural convection + radiation everywhere (the example)", bcs(natural())),
        "fixed_h": ("convection with a fixed h = 10 W/m2K, emissivity 0.9",
                    bcs(dict(natural(), h_mode="fixed", name="Fixed h + radiation"))),
        "fixed_h_norad": ("fixed h = 15 W/m2K, no radiation",
                          bcs(dict(natural(), h_mode="fixed", h=15, emissivity=0.0, name="Fixed h"))),
        "part_top_h": ("natural elsewhere, Q2's top at h = 500 W/m2K (a part-top h)",
                       bcs(natural(tops_but_q2), {"name": "Q2 top", "type": "convection", "h": 500, "emissivity": 0.0,
                                                  "surfaces": ["src_Q2_top"]})),
        "cold_plate": ("cold plate at 25 C under the board (masked faces through the mask), natural on top",
                       bcs(cold_plate(), natural(TOP))),
        "cold_plate_nomask": ("as cold_plate, solder mask off (geometry.solder_mask none)",
                              with_(bcs(cold_plate(), natural(TOP)), geometry__solder_mask="none")),
        "cold_plate_mask_k": ("as cold_plate, mask k 0.1 W/mK instead of 0.25",
                              with_(bcs(cold_plate(), natural(TOP)), materials__mask_k=0.1)),
        "cold_plate_grease": ("cold plate through 50 um grease (k 3)",
                              bcs(cold_plate(interface=[GREASE]), natural(TOP))),
        "cold_plate_gap_pad": ("cold plate through a 0.5 mm gap pad (k 3)",
                               bcs(cold_plate(interface=[GAP_PAD]), natural(TOP))),
        "cold_plate_contact": ("cold plate, grease + contact conductance 5000 W/m2K",
                               bcs(cold_plate(interface=[GREASE], contact_h=5000), natural(TOP))),
        "cold_plate_insulated": ("cold plate through grease, masked faces insulated (masked: none)",
                                 bcs(cold_plate(interface=[GREASE], masked="none"), natural(TOP))),
        "heatsink": ("the app's heatsink preset: 45 C on every part top through grease, natural elsewhere",
                     bcs({"name": "Heatsink on the components", "type": "fixed", "T": 45, "surfaces": ["sources_top"],
                          "interface": [GREASE]}, natural([s for s in ALL if s != "sources_top"], "Still air elsewhere"))),
        "flux": ("natural everywhere, plus 500 W/m2 into the bottom copper and laminate (a heater)",
                 bcs(natural(TOP), {"name": "Heater", "type": "flux", "q": 500, "surfaces": ["bottom_cu", "bottom_bare"]})),
        "vertical": ("natural convection + radiation, the board standing up",
                     with_(bcs(natural()), geometry__orientation="vertical")),
        "region": ("natural convection + radiation on a cropped region around Q1, Q2 and L4",
                   with_(bcs(natural()), geometry__region=None)),        # filled in project(): the sources' box
    }


def project(name, work: Path, cell=None):
    p = json.loads(BUCK.read_text())
    p["board"] = str(BUCK.parent / p["board"])
    p["geometry"]["copper_source"] = "builtin"
    p["output_dir"] = str(work / ("out_region" if name == "region" else "out"))
    p = cases()[name][1](p)
    if name == "region":
        p["geometry"]["region"] = region_box(p)
    if cell:
        p["voxel"] = {"cell_mm": cell}
    f = work / f"{name}.thermal.json"
    f.write_text(json.dumps(p, indent=1))
    return f


def region_box(p):
    """A rectangle 3 mm around Q1, Q2 and L4 (board mm)."""
    sys.path.insert(0, str(REPO))
    from kitherm import project as P
    board = P.load_board(dict(p, _path=str(BUCK)))
    xs, ys = [], []
    for s in p["sources"]:
        if s["ref"] not in ("Q1", "Q2", "L4"):
            continue
        fp = board.footprint(s["ref"])
        b = s["body"]
        for x, y in fp.box_board((b["cx"] - b["w"] / 2, b["cy"] - b["h"] / 2, b["cx"] + b["w"] / 2, b["cy"] + b["h"] / 2)):
            xs.append(x); ys.append(y)
    bx0, by0, bx1, by1 = board.bbox
    return [round(max(bx0, min(xs) - 3), 2), round(max(by0, min(ys) - 3), 2),
            round(min(bx1, max(xs) + 3), 2), round(min(by1, max(ys) + 3), 2)]


def run(name, method, work, cell=None, tag=None):
    f = project(name, work, cell)
    case = name + ("_vox" if method == "voxel" else "")
    py = [sys.executable, "-m", "kitherm"]
    t0 = time.perf_counter()
    if method == "mesh":
        r = subprocess.run(py + ["run", str(f), "--case", case, "--method", "mesh", "-q"], cwd=REPO, capture_output=True, text=True)
    else:
        r = subprocess.run(py + ["run", str(f), "--case", case, "--method", "voxel", "-q"], cwd=REPO, capture_output=True, text=True)
    wall = time.perf_counter() - t0
    proj = json.loads(f.read_text())
    res_f = Path(proj["output_dir"]) / case / "results.json"
    if r.returncode != 0 or not res_f.exists():
        out = dict(case=name, method=method, error=(r.stderr or r.stdout)[-2000:], wall_s=wall)
    else:
        if method == "mesh" and not res_f.exists():
            pass
        d = json.loads(res_f.read_text())
        out = dict(case=name, method=method, what=cases()[name][0], wall_s=round(wall, 1),
                   T_ref_C=d.get("T_ref_C"), energy_error_pct=d.get("energy_error_pct"),
                   power_in_W=d.get("power_in_W"), heat_out_W=d.get("heat_out_W"),
                   sources={s["ref"]: dict(T_max_C=s["T_max_C"], T_mean_C=s.get("T_mean_C"), rise_K=s.get("rise_K"))
                            for s in d.get("sources", [])},
                   boundaries={b["name"]: dict(heat_out_W=b["heat_out_W"], parts=b.get("parts")) for b in d.get("boundaries", [])},
                   grid=d.get("grid"), cells=d.get("cells") or d.get("active_cells"), gpu=d.get("gpu"),
                   timing=d.get("timing"), problems=d.get("problems"), left_out=d.get("left_out"),
                   region=proj["geometry"].get("region"))
    d_out = HERE / "results" / (method + (f"_{tag}" if tag else ""))
    d_out.mkdir(parents=True, exist_ok=True)
    (d_out / f"{name}.json").write_text(json.dumps(out, indent=1))
    msg = out.get("error", "").strip().splitlines()[-1:] if "error" in out else \
        [", ".join(f"{k} {v['T_max_C']:.2f}" for k, v in out["sources"].items()) + f"  ({wall:.0f} s)"]
    print(f"{method:5s} {name:22s} {msg[0] if msg else ''}", flush=True)
    return out


def table(mesh_dir="mesh", vox_dir="voxel"):
    """results/table.md: per case, each source's rise over the case's reference
    temperature in both methods, and the difference as % of the mesh rise."""
    rows = ["| Case | Source | Mesh T max °C | Voxel T max °C | Rise diff % | Heat out by boundary (mesh / voxel W) |",
            "|---|---|---|---|---|---|"]
    worst = {}
    for name in cases():
        fm, fv = HERE / "results" / mesh_dir / f"{name}.json", HERE / "results" / vox_dir / f"{name}.json"
        if not (fm.exists() and fv.exists()):
            continue
        m, v = json.loads(fm.read_text()), json.loads(fv.read_text())
        if "error" in m or "error" in v:
            rows.append(f"| {name} | (error) | | | | {'mesh' if 'error' in m else 'voxel'} failed |")
            continue
        bnd = "; ".join(f"{k}: {m['boundaries'][k]['heat_out_W']:.3f} / {v['boundaries'].get(k, {}).get('heat_out_W', float('nan')):.3f}"
                        for k in m["boundaries"])
        for i, (ref, sm) in enumerate(m["sources"].items()):
            sv = v["sources"].get(ref)
            if sv is None:
                continue
            tr = m["T_ref_C"]
            d = 100 * ((sv["T_max_C"] - v["T_ref_C"]) - (sm["T_max_C"] - tr)) / (sm["T_max_C"] - tr)
            worst[name] = max(worst.get(name, 0), abs(d))
            rows.append(f"| {name if i == 0 else ''} | {ref} | {sm['T_max_C']:.2f} | {sv['T_max_C']:.2f} | {d:+.2f} | {bnd if i == 0 else ''} |")
    (HERE / "results" / "table.md").write_text("\n".join(rows) + "\n")
    print("\n".join(rows))
    return worst


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--method", choices=["mesh", "voxel"])
    ap.add_argument("--only", default="")
    ap.add_argument("--cell", type=float, default=None, help="voxel cell size (mm)")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--work", default=os.environ.get("VOXEL_BC_WORK", "/tmp/voxel_bc"))
    ap.add_argument("--table", action="store_true")
    ap.add_argument("--mesh-dir", default="mesh")
    ap.add_argument("--voxel-dir", default="voxel")
    a = ap.parse_args()
    if a.table:
        table(a.mesh_dir, a.voxel_dir)
        sys.exit(0)
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    names = [n for n in cases() if not a.only or n in a.only.split(",")]
    for n in names:
        run(n, a.method, work, a.cell, a.tag)
