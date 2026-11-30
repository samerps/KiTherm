"""Check K: forced air against measurement, TI AN-1520 (SNVA183B) Table 2.

    python case_studies/airflow_verification/an1520_airflow.py --work <scratch> [--boards ideal,jedec_mod] [--textbook]

The LM2652 (HTSSOP-28, die inside) at 1 W on the Ideal and the modified JEDEC
board (case_studies/ti_an1520_htssop: the two that match in still air within
2 %), with that study's base-case boundaries (per-surface emissivity:
copper 0.15, laminate 0.9, package 0.7). Still air, then the board <-> air
loop at 200 and 400 LFPM. AN-1520 does not say how the air met the board:
along the long side (86 mm), and along the short side at 400 LFPM.
theta_JA = (T_die,max - 25 C) / 1 W. Results: results.json "K".

--buoyancy: still air with the buoyant airflow simulation instead (phase 6:
the air's flow solved every round with Boussinesq buoyancy, flat board,
gravity -z): condition "still, buoyant simulation", against the same
measured still-air theta_JA and the correlations' run.
"""
from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.json"            # --results: write elsewhere (local_check.py uses a scratch copy)
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "case_studies" / "ti_an1520_htssop"))
import study as S  # noqa: E402

LFPM = 0.00508                                   # m/s per ft/min
MEASURED = {"ideal": {"still": 26.7, 200: 18.3, 400: 16.8},
            "jedec_mod": {"still": 32.4, 200: 27.0, 400: 25.5}}      # AN-1520 Table 2, 1 W
RUNS = [(200, "-y"), (400, "-y"), (400, "-x")]   # board 67.31 (x) x 86.36 (y) mm


def project(board: str, work: Path) -> Path:
    q = S.load(board)
    S.surf_bc(q, board)
    q["sources"][0]["power"] = 1.0
    for s in q["sources"][0]["body_model"]["solids"]:
        if s["role"] == "source":
            s["power"] = 1.0
    q["reference"]["power_W"] = 1.0
    d = work / f"an1520_{board}"
    d.mkdir(parents=True, exist_ok=True)
    q["board"] = str((S.HERE / q["board"]).resolve())
    # the study's project files hold the STEP model's absolute path from the
    # checkout they were made in: point it at this one
    txt = json.dumps(q)
    for old in set(__import__("re").findall(r'"([^"]*?/case_studies/ti_an1520_htssop/tools/[^"]+\.step)"', txt)):
        txt = txt.replace(old, str(S.HERE / "tools" / Path(old).name))
    q = json.loads(txt)
    q["output_dir"] = "thermal_sim"
    q["case"] = "still"
    q.setdefault("solver", {})["engine"] = "own"
    f = d / f"an1520_{board}.thermal.json"
    f.write_text(json.dumps(q, indent=1))
    return f


def textbook(boards, work: Path):
    """What we'd get without the airflow solver: the same board model with one
    fixed h from the laminar flat-plate correlation, h = 0.664 Re_L^1/2 Pr^1/3
    k / L (mean over the length L along the flow; 2 x airflow.flat_plate_h).
    Variant "one": the board's h on every face, package included (the usual
    hand calculation). Variant "surface": the package top and sides get h
    over the package's own length along the flow. Variant "mixed": the
    tool's quick method, each face's natural convection blended with the
    board's h, (h_N^3 + h_F^3)^(1/3). Radiation and emissivities
    as in the loop's runs. Results: results.json "K_textbook"."""
    from kitherm import airbox, airflow as A
    R = json.loads(RESULTS.read_text())
    out = R.get("K_textbook", [])
    for b in boards:
        f = project(b, work)
        base = json.loads(f.read_text())
        model = json.loads((f.parent / "thermal_sim" / "model.json").read_text())
        box = airbox.part_boxes(model)[0]["box"]
        for lfpm, inlet in RUNS:
            U = lfpm * LFPM
            ax, _ = airbox.flow_axis(dict(inlet=inlet))
            L = S_board_length(model, ax)
            Lp = box[ax + 3] - box[ax]
            hb = float(2 * A.flat_plate_h(L * 1e-3, U))
            hp = float(2 * A.flat_plate_h(Lp * 1e-3, U))
            for var in ("one", "surface", "mixed"):
                q = json.loads(json.dumps(base))
                q["airflow"] = {"enabled": False}
                for bc in q["boundaries"]:
                    if bc["type"] == "convection":
                        if var == "mixed":          # the tool's quick method: natural blended with the flat plate
                            bc["h_mode"] = "natural"
                            bc["h_forced"] = hb
                            continue
                        bc.pop("h_mode", None)
                        bc["h"] = hp if (var == "surface" and bc["name"] == "Package") else hb
                case = f"tb_{var}_{lfpm}{inlet[1]}"
                q["case"] = case
                pf = f.parent / f"an1520_{b}_textbook.thermal.json"
                pf.write_text(json.dumps(q, indent=1))
                t0 = time.time()
                r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(pf), "--case", case], cwd=ROOT,
                                   capture_output=True, text=True)
                res_f = f.parent / "thermal_sim" / case / "results.json"
                if r.returncode or not res_f.exists():
                    (f.parent / f"{case}.log").write_text(r.stdout + r.stderr)
                    print(f"{b} {case}: FAILED, see {f.parent / (case + '.log')}", flush=True)
                    continue
                res = json.loads(res_f.read_text())
                th = res["sources"][0]["rth_K_per_W"]
                cond = f"{lfpm} LFPM {inlet}"
                rec = dict(board=b, condition=cond, variant=var, lfpm=lfpm, inlet=inlet, L_mm=L, L_package_mm=Lp,
                           h_board=hb, h_package=hp if var == "surface" else hb, theta_ja=th,
                           measured=MEASURED[b][lfpm], energy_error_pct=res.get("energy_error_pct"),
                           seconds=round(time.time() - t0, 1))
                out = [x for x in out if not (x["board"] == b and x["condition"] == cond and x["variant"] == var)] + [rec]
                R = json.loads(RESULTS.read_text())
                R["K_textbook"] = out
                RESULTS.write_text(json.dumps(R, indent=1, default=float))
                print(f"K textbook {b} {cond} {var}: h {hb:.1f}" + (f" / package {hp:.1f}" if var == "surface" else "")
                      + f" W/m2K, theta_JA {th:.2f} (measured {rec['measured']}), {rec['seconds']:.0f} s", flush=True)


def buoyant_still(boards, work: Path):
    """Still air with buoyancy: the airflow loop at 0 m/s, the flow and the
    air's temperature solved every round (phase 6)."""
    from kitherm import airbox, project as P
    cond = "still, buoyant simulation"
    for b in boards:
        f = project(b, work)
        q = json.loads(f.read_text())
        q["airflow"] = dict(enabled=True, speed_m_s=0.0, inlet="-y", method="simulation", buoyancy=True)
        f.write_text(json.dumps(q, indent=1))
        proj = P.load(f)
        logf = f.parent / "still_buoyant.log"
        t0 = time.time()
        with open(logf, "w") as lg:
            def log(m):
                lg.write(f"[{time.time() - t0:7.0f} s] {m}\n")
                lg.flush()
            s = airbox.run_board_loop(proj, case="still_buoy", log=log)
        src = next(iter(s["sources"].values()))
        fl = s.get("flow") or {}
        rec = dict(board=b, condition=cond, lfpm=0, theta_ja=src["rth_K_per_W"], measured=MEASURED[b]["still"],
                   rounds=s["rounds"], converged=s["converged"], board_energy_error_pct=s["board_energy_error_pct"],
                   air_heat_in_W=s["air_heat_in_W"], air_heat_out_W=s["air_heat_out_W"], flow=fl,
                   area_board_over_air=s["tiles"].get("area_board_over_air"),
                   times=s["times"], seconds=round(time.time() - t0, 1))
        R = json.loads(RESULTS.read_text())
        R["K"] = [x for x in R.get("K", []) if not (x["board"] == b and x["condition"] == cond)] + [rec]
        RESULTS.write_text(json.dumps(R, indent=1, default=float))
        print(f"K {b} {cond}: theta_JA {rec['theta_ja']:.2f} (measured {rec['measured']}), {rec['rounds']} rounds, "
              f"{rec['seconds']:.0f} s, {fl.get('tets')} air tets", flush=True)


def S_board_length(model: dict, ax: int) -> float:
    """The board's length along the flow axis (mm), as airbox.domain sees it."""
    from kitherm import airbox
    _, bbx, L, _ = airbox.domain(model, dict(airbox.DEFAULTS, inlet="-" + "xy"[ax]), [])
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--boards", default="ideal,jedec_mod")
    ap.add_argument("--textbook", action="store_true",
                    help="the same boards with one textbook h instead of the airflow loop (results.json K_textbook)")
    ap.add_argument("--buoyancy", action="store_true",
                    help="still air with the buoyant airflow simulation (results.json K, condition 'still, buoyant simulation')")
    ap.add_argument("--results", help="the results.json to update (default: the study's own)")
    ap.add_argument("--flow-engine", default=None, choices=("elmer", "sparta"),
                    help="the airflow's solver (default: the app's setting); the condition gets a suffix")
    ap.add_argument("--turbulence", default=None, choices=("auto", "laminar", "lvel-wake", "lvel"),
                    help="the SPARTA flow's turbulence (default auto)")
    ap.add_argument("--runs", default=None, help="e.g. 200-y,400-y (default: all three)")
    a = ap.parse_args()
    global RESULTS
    if a.results:
        RESULTS = Path(a.results).resolve()
        if not RESULTS.exists():
            RESULTS.write_text((HERE / "results.json").read_text())
    work = Path(a.work)
    if a.textbook:
        textbook(a.boards.split(","), work)
        return
    from kitherm import airbox, project as P
    if a.buoyancy:
        buoyant_still(a.boards.split(","), work)
        return
    R = json.loads(RESULTS.read_text())
    out = R.get("K", [])
    for b in a.boards.split(","):
        f = project(b, work)
        res_f = f.parent / "thermal_sim" / "still" / "results.json"
        if not res_f.exists():
            t0 = time.time()
            r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(f)], cwd=ROOT, capture_output=True,
                               text=True)
            (f.parent / "still.log").write_text(r.stdout + r.stderr)
            if not res_f.exists():
                print(f"{b} still air: FAILED, see {f.parent / 'still.log'}", flush=True)
                continue
            print(f"{b} still air: {time.time() - t0:.0f} s", flush=True)
        th = json.loads(res_f.read_text())["sources"][0]["rth_K_per_W"]
        rec = dict(board=b, condition="still", theta_ja=th, measured=MEASURED[b]["still"])
        out = [x for x in out if not (x["board"] == b and x["condition"] == "still")] + [rec]
        print(f"K {b} still air: theta_JA {th:.2f} (measured {MEASURED[b]['still']})", flush=True)
        runs = RUNS if not a.runs else [(int(r[:-2]), r[-2:]) for r in a.runs.split(",")]
        suffix = "".join(f", {x}" for x in (a.flow_engine, a.turbulence) if x)
        for lfpm, inlet in runs:
            cond = f"{lfpm} LFPM {inlet}" + (f" ({suffix[2:]})" if suffix else "")
            q = json.loads(f.read_text())
            q["airflow"] = dict(enabled=True, speed_m_s=lfpm * LFPM, inlet=inlet,
                                **({"flow_engine": a.flow_engine} if a.flow_engine else {}),
                                **({"turbulence": a.turbulence} if a.turbulence else {}))
            f.write_text(json.dumps(q, indent=1))
            proj = P.load(f)
            t0 = time.time()
            s = airbox.run_board_loop(proj, case=f"air{lfpm}{inlet[1]}" + suffix.replace(", ", "_").replace("-", "_"), log=lambda m: None)
            src = next(iter(s["sources"].values()))
            rec = dict(board=b, condition=cond, lfpm=lfpm, inlet=inlet, theta_ja=src["rth_K_per_W"],
                       measured=MEASURED[b][lfpm], flow_engine=a.flow_engine, turbulence=a.turbulence, rounds=s["rounds"], converged=s["converged"],
                       board_energy_error_pct=s["board_energy_error_pct"],
                       air_heat_in_W=s["air_heat_in_W"], air_heat_out_W=s["air_heat_out_W"], flow=s["flow"],
                       area_board_over_air=s["tiles"].get("area_board_over_air"),
                       times=s["times"], seconds=round(time.time() - t0, 1))
            out = [x for x in out if not (x["board"] == b and x["condition"] == cond)] + [rec]
            R = json.loads(RESULTS.read_text())
            R["K"] = out
            RESULTS.write_text(json.dumps(R, indent=1, default=float))
            print(f"K {b} {cond}: theta_JA {rec['theta_ja']:.2f} (measured {rec['measured']}), {rec['rounds']} rounds, "
                  f"{rec['seconds']:.0f} s", flush=True)
        R = json.loads(RESULTS.read_text())
        R["K"] = out
        RESULTS.write_text(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main()
