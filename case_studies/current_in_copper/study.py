"""Current in copper against published measurements and charts.

    python case_studies/current_in_copper/study.py via             # Brooks and Adam's measured via board
    python case_studies/current_in_copper/study.py ipc             # the IPC-2152 coupon against the chart fit
    python case_studies/current_in_copper/study.py buck            # the buck example at a rising output current
    python case_studies/current_in_copper/study.py via --method voxel --only paper

Results go to study_results.json, keyed by case. Needs SPARTA; the voxel
method also needs a GPU, or KITHERM_VOXEL_BACKEND=shim (slow, same kernels).
One run at a time.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import make_boards as MB  # noqa: E402

RESULTS = HERE / "study_results.json"
SURF = ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges"]

# (track mil, A): track C, via C measured; track C, via C of the authors' own simulation (TRM); room at 25 C
MEASURED = {(27, 4.75): (66.0, 64.5, 72.0, 70.0), (27, 6.65): (114.0, 109.0, 118.0, 112.0),
            (200, 4.75): (30.5, 31.5, 30.0, 31.0), (200, 8.55): (40.5, 44.5, 40.0, 45.0)}
# FR4 as the authors had it measured (C-Therm): along the board, through it; and KiTherm's default
FR4 = {"paper": (0.679, 0.512), "inplane": (0.679, 0.3), "default": (0.3, 0.3)}
POLYIMIDE = 0.0138 / 0.0254        # W/mK, from 0.0138 W/in C: the IPC-2152 boards


def ipc_fit(amps, w_mil, th_mil):
    """Rise (K) of an outer track: Brooks and Adam's fit of the IPC-2152 charts (2015, Eq. 3-2)."""
    return 215.3 * amps ** 2 * w_mil ** -1.15 / th_mil


def project(board, amps_net, amps, k, method="mesh", vertical=False, mesh=None, plating=0.035, eps=0.9, eps_cu=None):
    from kitherm import kicad
    from kitherm import project as P
    f = HERE / f"{board}.kicad_pcb"
    p = P.default_project(f, kicad.load_board(f))
    p["method"] = method
    p["ambient_C"] = 25.0
    p["geometry"].update(copper_source="builtin", solder_mask="none", orientation="vertical" if vertical else "horizontal")
    layers = list(p["materials"]["dielectric_k"])
    p["materials"].update(dielectric_k={d: k[1] for d in layers}, dielectric_k_inplane={d: k[0] for d in layers}, via_plating=plating)
    air = dict(type="convection", h_mode="natural", h=10, emissivity=eps)
    p["boundaries"] = [dict(air, name="air", surfaces=SURF)] if eps_cu is None else [
        dict(air, name="air", surfaces=[s for s in SURF if not s.endswith("_cu")]),
        dict(air, name="air on copper", emissivity=eps_cu, surfaces=["top_cu", "bottom_cu"])]
    p["sources"] = []
    mil = amps_net[1:]
    p["currents"] = [dict(net=amps_net, kind="dc", pads=[dict(pad=f"IN{mil}.1", A=amps), dict(pad=f"OUT{mil}.1", A="rest")])]
    p["mesh"].update(mesh or {})
    if method == "voxel":
        p["voxel"] = dict(cell_mm=mesh["cell"], dz_dielectric_mm=0.2) if mesh and "cell" in mesh else {}
    return p


def solve(name, p):
    """Run a case; returns (project, results.json, seconds)."""
    f = HERE / f"{Path(p['board']).stem}_{p['method']}.thermal.json"
    p["output_dir"], p["case"] = f"thermal_sim/{f.name.split('.')[0]}", name
    f.write_text(json.dumps(p, indent=1))
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f), "--case", name, "--method", p["method"]], cwd=ROOT, capture_output=True, text=True)
    log = HERE / "logs" / f"{f.name.split('.')[0]}_{name}.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text(r.stdout + r.stderr)
    if r.returncode:
        raise SystemExit(f"{name} failed (exit {r.returncode}); see {log}")
    from kitherm import project as P
    p = P.load(f)
    return p, json.loads((HERE / p["output_dir"] / name / "results.json").read_text()), time.time() - t0


def along(p, name, y, x0, x1, side="top", n=200):
    """Surface temperatures (C) along a line at board y."""
    from kitherm import analysis
    ln = analysis.profile(p, name, [dict(kind=side, a=[x0, y], b=[x1, y])], n=n)["lines"][0]
    return np.array([np.nan if t is None else t for t in ln["T"]], float)


def common(res, sec):
    return dict(loss_W=round(res["copper"]["loss_W"], 4),
                energy_error_pct=res["energy_error_pct"], unknowns=res.get("elements") or res.get("cells"), seconds=round(sec, 1))


def via(a, out):
    b = MB.VIA
    x0, xv, _ = b["x"]
    for k in a.only or FR4:
        for (mil, amps), ref in MEASURED.items():
            name = f"via_{a.method}_{k}_{mil}mil_{str(amps).replace(chr(46), chr(112))}A" + a.tag
            p, res, sec = solve(name, project("via_board", f"T{mil}", amps, FR4[k], a.method, mesh=a.mesh, **a.extra))
            y = b["y"][mil]
            spot = x0 + 2 / 3 * (xv - x0)                          # "2/3 of the way between the pad and the via"
            r = dict(track_C=round(float(np.nanmean(along(p, name, y, spot - 0.5, spot + 0.5, n=21))), 2),
                     via_C=round(float(np.nanmean(along(p, name, y, xv - 0.25, xv + 0.25, n=21))), 2),
                     measured_C=ref[:2], TRM_C=ref[2:], **common(res, sec))
            out[name] = r
            print(f"{name}: track {r['track_C']} (measured {ref[0]}), via {r['via_C']} (measured {ref[1]}), {r['loss_W']} W, {r['seconds']} s", flush=True)
            RESULTS.write_text(json.dumps(out, indent=1))


def ipc(a, out):
    b = MB.IPC
    for board, oz in (("ipc_2oz", 2), ("ipc_3oz", 3)):
        th = oz * MB.OZ / MB.MIL
        for mil in b["y"]:
            for rise in ((10, 30, 60) if oz == 2 else (30,)):
                amps = round((rise * mil ** 1.15 * th / 215.3) ** 0.5, 2)
                name = f"{board}_{a.method}_{mil}mil_{rise}K" + a.tag
                if a.only and not any(s in name for s in a.only):
                    continue
                p, res, sec = solve(name, project(board, f"T{mil}", amps, (POLYIMIDE,) * 2, a.method, vertical=True, mesh=a.mesh, **a.extra))
                T = along(p, name, b["y"][mil], *b["tabs"], n=400)
                r = dict(amps=amps, rise_K=round(float(np.nanmean(T)) - 25.0, 2), fit_K=round(ipc_fit(amps, mil, th), 2), **common(res, sec))
                out[name] = r
                print(f"{name}: {amps} A, rise {r['rise_K']} K (fit {r['fit_K']}), {r['loss_W']} W, {r['seconds']} s", flush=True)
                RESULTS.write_text(json.dumps(out, indent=1))


def buck_project(amps, method, mesh=None):
    """examples/buck_dcdc in still air, its parts' losses as they are, with the
    currents of an output of `amps` (input a quarter of it, plus its ripple)."""
    from kitherm import project as P
    ex = ROOT / "examples" / "buck_dcdc"
    p = P.load(ex / "buck_dcdc.thermal.json")
    p["board"], p["method"] = str(ex / "buck_dcdc.kicad_pcb"), method
    p["geometry"]["copper_source"] = "builtin"

    def net(name, kind, *pads):
        return dict(net=name, kind=kind, pads=[dict(pad=n, A=a) for n, a in pads])

    amps = amps or 1e-3              # 0 A as 1 mA (no loss), so that every run has the same mesh
    p["currents"] = [
        net("VOUT", "dc", ("L4.2", amps), ("J2.2", "rest")),
        net("SW", "dc", ("Q2.5", amps), ("L4.1", "rest")),
        net("VIN", "dc", ("L2.2", amps / 4), ("Q1.5", "rest")),
        net("VIN", "ripple", ("L2.2", amps / 10), ("Q1.5", "rest")),
        net("GND", "dc", ("J2.1", amps), ("L3.2", -amps / 4), ("Q2", "rest"))]
    if method == "voxel":
        p["voxel"] = dict(cell_mm=(mesh or {}).get("cell", 0.4), dz_dielectric_mm=0.2)
    return p


def buck(a, out):
    for amps in (0, 10, 20, 30):
        name = f"buck_{a.method}_{amps}A" + a.tag
        if a.only and not any(s in name for s in a.only):
            continue
        p, res, sec = solve(name, buck_project(amps, a.method, a.mesh))
        cu = res.get("copper") or {}
        r = dict(amps=amps, T_max_C={s["ref"]: round(s["T_max_C"], 2) for s in res["sources"]}, parts_W=round(sum(s["power_W"] for s in res["sources"]), 3),
                 loss_W=round(cu.get("loss_W", 0.0), 4), nets_W={k: round(v["loss_W"], 4) for k, v in cu.get("nets", {}).items()},
                 energy_error_pct=res["energy_error_pct"], unknowns=res.get("elements") or res.get("cells"), seconds=round(sec, 1))
        out[name] = r
        print(f"{name}: {r['T_max_C']}, copper {r['loss_W']} W, {r['seconds']} s", flush=True)
        RESULTS.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["via", "ipc", "buck"])
    ap.add_argument("--method", default="mesh", choices=["mesh", "voxel"])
    ap.add_argument("--only", action="append", help="via: paper, inplane or default (the FR4 values); ipc and buck: part of a case's name")
    ap.add_argument("--mesh", type=json.loads, help='mesh sizes, e.g. {"copper": 0.3}; voxel: {"cell": 0.25} (the mesh is reused between currents)')
    ap.add_argument("--extra", type=json.loads, default={}, help='e.g. {"eps_cu": 0.1}, {"plating": 0.025}')
    ap.add_argument("--tag", default="", help="added to the case names")
    a = ap.parse_args()
    {"via": via, "ipc": ipc, "buck": buck}[a.what](a, json.loads(RESULTS.read_text()) if RESULTS.exists() else {})
