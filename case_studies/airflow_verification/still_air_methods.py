"""Still air: every method of the tool side by side, on TI AN-1520 (measured)
and the 4-layer buck DC-DC board (no measurement).

    python case_studies/airflow_verification/still_air_methods.py \
        --an1520 <work>/an1520_ideal,<work2>/an1520_jedec_mod --buck <board project>

The buoyant airflow simulation is the slow one (3 h a board): it must already
have run (an1520_airflow.py --buoyancy, case still_buoy; buoyancy_check.py
--speeds 0, case bz_0). This runs the quick ones on the same board meshes:
- natural from the solved temperature (every convection boundary h_mode
  "natural", emissivities unchanged);
- quick, forced + natural, at 0 m/s;
- saved h from the buoyant still-air case, at the same powers;
- The 4-layer buck DC-DC board: one fixed h, 10 W/m2K (the boundary card's default number).
It reads the rest from results.json: AN-1520's fixed h per surface (check K
"still"), the buoyant runs (K, buoyancy_buck), and the 4-layer buck DC-DC board's simulation
without buoyancy at 0 m/s (low_speed). Results: results.json
"still_air_methods".
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = HERE / "results.json"
MEASURED = {"ideal": 26.7, "jedec_mod": 32.4}       # AN-1520 Table 2, still air, 1 W


def run(cmd: list[str], log: Path) -> float:
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "kitherm"] + cmd, cwd=ROOT, capture_output=True, text=True)
    log.write_text(r.stdout + r.stderr)
    if r.returncode:
        raise RuntimeError(f"{' '.join(cmd)} failed, see {log}")
    return round(time.time() - t0, 1)


def board_runs(pf0: Path, buoy_case: str, fixed_h: float | None) -> dict:
    """The quick methods on one board, next to its buoyant case."""
    base = json.loads(pf0.read_text())
    out = Path(base["output_dir"]) if Path(base.get("output_dir", "thermal_sim")).is_absolute() \
        else pf0.parent / base.get("output_dir", "thermal_sim")
    # the buoyant case's own project: its airflow settings give the same air box (mesh key)
    buoy_proj = json.loads((out / buoy_case / "case.json").read_text())["project"]
    logs = out / "still_air_logs"
    logs.mkdir(exist_ok=True)
    pf = pf0.with_name(pf0.name.replace(".thermal.json", "_still.thermal.json"))

    def write(case, airflow, boundaries):
        q = json.loads(json.dumps(base))
        q["case"] = case
        q["airflow"] = airflow
        q["boundaries"] = boundaries
        q["output_dir"] = str(out)
        pf.write_text(json.dumps(q, indent=1))
        return str(pf)

    def res(case):
        r = json.loads((out / case / "results.json").read_text())
        return dict(sources={s["ref"]: dict(T_max_C=s["T_max_C"], rth_K_per_W=s["rth_K_per_W"]) for s in r["sources"]},
                    energy_error_pct=r["energy_error_pct"])

    bnd = buoy_proj["boundaries"]
    natural = [dict(b, h_mode="natural") if b.get("type") == "convection" else b for b in bnd]
    rows = {}
    # natural from the solved temperature
    c = "st_natural"
    s = run(["run", write(c, {"enabled": False}, natural), "--case", c], logs / f"{c}.log")
    rows["natural"] = dict(res(c), seconds=s)
    # quick, forced + natural, at 0 m/s (the boundaries as the buoyant case had them)
    c = "st_quick"
    af = dict(buoy_proj["airflow"], method="quick", speed_m_s=0.0, buoyancy=False)
    s = run(["run", write(c, af, bnd), "--case", c], logs / f"{c}.log")
    rows["quick"] = dict(res(c), seconds=s)
    # saved h from the buoyant still-air case
    c = "st_saved"
    af = dict(buoy_proj["airflow"], method="frozen", frozen_case=buoy_case)
    s = run(["airflow", write(c, af, bnd), "--frozen", "--case", c], logs / f"{c}.log")
    rows["saved"] = dict(res(c), seconds=s)
    # one fixed h on every convection face
    if fixed_h is not None:
        c = "st_fixed"
        fixed = [dict({k: v for k, v in b.items() if k != "h_mode"}, h=fixed_h) if b.get("type") == "convection" else b
                 for b in bnd]
        s = run(["run", write(c, {"enabled": False}, fixed), "--case", c], logs / f"{c}.log")
        rows["fixed"] = dict(res(c), seconds=s, h=fixed_h)
    rows["buoyant"] = res(buoy_case)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--an1520", default="", help="comma-separated AN-1520 work folders (an1520_<board>)")
    ap.add_argument("--buck", help="the 4-layer buck DC-DC board project that holds the buoyant still-air case")
    ap.add_argument("--buck-case", default="bz_0")
    ap.add_argument("--fixed-h", type=float, default=10.0)
    a = ap.parse_args()
    R = json.loads(RESULTS.read_text())
    cur = R.get("still_air_methods") or {}
    K = {(k["board"], k["condition"]): k for k in R.get("K", [])}
    for d in [Path(x) for x in a.an1520.split(",") if x]:
        b = d.name.replace("an1520_", "")
        rows = board_runs(d / f"{d.name}.thermal.json", "still_buoy", None)
        th = lambda r: next(iter(r["sources"].values()))["rth_K_per_W"]       # noqa: E731
        rec = {m: dict(theta_ja=th(r), energy_error_pct=r["energy_error_pct"], seconds=r.get("seconds"))
               for m, r in rows.items()}
        rec["fixed"] = dict(theta_ja=K[(b, "still")]["theta_ja"], h="7.18 up / 3.59 down (study base case)")
        cur[f"an1520_{b}"] = dict(board=f"AN-1520 {b}", measured=MEASURED[b], power_W=1.0, methods=rec)
        print(f"AN-1520 {b} (measured {MEASURED[b]}): " + ", ".join(f"{m} {v['theta_ja']:.2f}" for m, v in rec.items()),
              flush=True)
        R = json.loads(RESULTS.read_text())
        R["still_air_methods"] = cur
        RESULTS.write_text(json.dumps(R, indent=1, default=float))
    if a.buck:
        rows = board_runs(Path(a.buck), a.buck_case, a.fixed_h)
        rec = {m: dict(T_max_C={k: v["T_max_C"] for k, v in r["sources"].items()},
                       energy_error_pct=r["energy_error_pct"], seconds=r.get("seconds"), h=r.get("h"))
               for m, r in rows.items()}
        ls0 = next((r for r in (R.get("low_speed") or {}).get("rows", []) if r["U"] == 0), None)
        if ls0:
            rec["simulation_no_buoyancy"] = dict(T_max_C=ls0["simulation"]["sources"], energy_error_pct=ls0["simulation"].get("energy"),
                                                 note="low_speed sweep; refused by the tool at 0 m/s")
        cur["board4l"] = dict(board="4-layer buck DC-DC board, flat", measured=None, methods=rec)
        print("4-layer buck DC-DC board Q2: " + ", ".join(f"{m} {v['T_max_C']['Q2']:.2f}" for m, v in rec.items()), flush=True)
        R = json.loads(RESULTS.read_text())
        R["still_air_methods"] = cur
        RESULTS.write_text(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main()
