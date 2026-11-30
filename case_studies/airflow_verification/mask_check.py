"""The solder mask under forced air: the airflow simulation and saved h put the
mask's t/k in series on the masked board tiles, as every other boundary does.

    python case_studies/airflow_verification/mask_check.py --project <board project>

The 4-layer buck DC-DC board at 2 m/s from -x, obstacles off, on the cached flow:
- quick and the airflow simulation, mask "none" against "board";
- saved h from the simulation with the mask;
- a stress case, the mask's k / 100 (t/k a fifth of 1/h), with the
  simulation and saved h from it.
Results: results.json "mask_airflow".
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
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    a = ap.parse_args()
    pf0 = Path(a.project).resolve()
    base = json.loads(pf0.read_text())
    from kitherm import project as P
    out = P.output_dir(P.load(pf0))
    logs = out / "mask_logs"
    logs.mkdir(exist_ok=True)
    pf = pf0.with_name(pf0.name.replace(".thermal.json", "_maskcheck.thermal.json"))
    fan = dict(enabled=True, inlet="-x", speed_m_s=2.0, cfm=None, obstacles=dict(enabled=False))

    def run(case, mask, method, mask_k=None, frozen=None):
        q = json.loads(json.dumps(base))
        q["case"] = case
        q.setdefault("geometry", {})["solder_mask"] = mask
        if mask_k is not None:
            q.setdefault("materials", {})["mask_k"] = mask_k
        q["airflow"] = dict(fan, method=method, **({"frozen_case": frozen} if frozen else {}))
        pf.write_text(json.dumps(q, indent=1))
        cmd = {"quick": ["run", str(pf), "--case", case],
               "simulation": ["airflow", str(pf), "--loop", "--case", case],
               "frozen": ["airflow", str(pf), "--frozen", "--case", case]}[method]
        t0 = time.time()
        r = subprocess.run([sys.executable, "-m", "kitherm"] + cmd, cwd=ROOT, capture_output=True, text=True)
        (logs / f"{case}.log").write_text(r.stdout + r.stderr)
        if r.returncode:
            raise SystemExit(f"{case} failed, see {logs / (case + '.log')}")
        res = json.loads((out / case / "results.json").read_text())
        af = res.get("airflow") or {}
        rec = dict(case=case, mask=mask, method=method, mask_k=mask_k, seconds=round(time.time() - t0, 1),
                   sources={s["ref"]: s["T_max_C"] for s in res["sources"]}, energy=res["energy_error_pct"],
                   rounds=af.get("rounds"), converged=af.get("converged"), air_heat_in_W=af.get("air_heat_in_W"),
                   air_heat_out_W=af.get("air_heat_out_W"), mask_tiles=(af.get("mask") or {}).get("tiles"))
        print(f"{case}: " + ", ".join(f"{k} {v:.3f}" for k, v in rec["sources"].items())
              + f"  [energy {rec['energy']:+.4f} %, rounds {rec['rounds']}, masked tiles {rec['mask_tiles']}, {rec['seconds']:.0f} s]",
              flush=True)
        return rec

    rows = [run("mk_quick_none", "none", "quick"), run("mk_quick_board", "board", "quick"),
            run("mk_sim_none", "none", "simulation"), run("mk_sim_board", "board", "simulation"),
            run("mk_saved_board", "board", "frozen", frozen="mk_sim_board"),
            run("mk_sim_stress", "board", "simulation", mask_k=0.0025),
            run("mk_saved_stress", "board", "frozen", mask_k=0.0025, frozen="mk_sim_stress")]
    R = json.loads((HERE / "results.json").read_text())
    R["mask_airflow"] = dict(board="4-layer buck DC-DC board", speed_m_s=2.0, inlet="-x", rows=rows)
    (HERE / "results.json").write_text(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main()
