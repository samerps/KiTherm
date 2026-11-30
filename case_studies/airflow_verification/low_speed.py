"""Slowing the fan: 2 m/s down to 0, the airflow simulation against the calculations.

    python case_studies/airflow_verification/low_speed.py --project <board project> [--speeds 2,1,0.5,0.25,0.1,0.05,0]

At each air speed (from -x), four results for the same board model:
- "simulation": the board <-> air loop (forced flow, no buoyancy; at 0 m/s
  the air is at rest and heat crosses it by conduction only)
- "quick": one textbook flat-plate h on every face (forced only; 0 at 0 m/s,
  radiation alone)
- "mixed": per surface h = (h_N^3 + h_F^3)^(1/3) (Churchill-Usagi, n = 3):
  the natural-convection correlations (natural.py, at each surface's solved
  temperature) blended with the flat-plate h
- "natural": the natural-convection calculations alone (speed-independent,
  the U = 0 reference)
plus the Richardson number Ri = Gr / Re^2 (board length, mean board rise).
Results: results.json "low_speed".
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


def run(args, log):
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "kitherm"] + args, cwd=ROOT, capture_output=True, text=True)
    log.write_text(r.stdout + r.stderr)
    if r.returncode:
        print(r.stdout[-2000:] + r.stderr[-2000:])
        raise SystemExit(f"failed: {args}  (see {log})")
    return round(time.time() - t0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--speeds", default="2,1,0.5,0.25,0.1,0.05,0")
    ap.add_argument("--inlet", default="-x")
    a = ap.parse_args()
    from kitherm import airbox, airflow as A, project as P
    pf0 = Path(a.project).resolve()
    base = json.loads(pf0.read_text())
    out = P.output_dir(P.load(pf0))
    logs = out / "low_speed_logs"
    logs.mkdir(exist_ok=True)
    pf = pf0.with_name(pf0.name.replace(".thermal.json", "_ls.thermal.json"))
    model = json.loads((out / "model.json").read_text())
    T0 = float(base.get("ambient_C", 25.0))

    def proj(case, airflow=None, natural=False, h_forced=None):
        q = json.loads(json.dumps(base))
        q["case"] = case
        q["airflow"] = airflow or {"enabled": False}
        if natural:                       # every convection boundary natural, optionally + the fan's forced h
            for b in q["boundaries"]:
                if b.get("type") == "convection":
                    b["h_mode"] = "natural"
                    if h_forced is not None:
                        b["h_forced"] = float(h_forced)
                    else:
                        b.pop("h_forced", None)
        pf.write_text(json.dumps(q, indent=1))
        return str(pf)

    def res(case):
        return json.loads((out / case / "results.json").read_text())

    def tmax(r):
        return {s["ref"]: s["T_max_C"] for s in r["sources"]}

    def mean_rise(r):
        sf = [v for g, v in (r.get("surfaces") or {}).items() if g.startswith(("top", "bottom", "bt_", "bb_"))
              and v.get("area_mm2")]
        A_ = sum(v["area_mm2"] for v in sf)
        return sum((v["T_mean_C"] - T0) * v["area_mm2"] for v in sf) / A_ if A_ else None

    R = json.loads((HERE / "results.json").read_text())
    rows = {json.dumps(r["U"]): r for r in (R.get("low_speed") or {}).get("rows", [])}
    # natural convection alone, once
    sec = run(["run", proj("ls_natural", natural=True), "--case", "ls_natural"], logs / "natural.log")
    rn = res("ls_natural")
    nat = dict(sources=tmax(rn), energy=rn["energy_error_pct"], seconds=sec, mean_rise_K=mean_rise(rn))
    print("natural: " + ", ".join(f"{k} {v:.2f}" for k, v in nat["sources"].items()), flush=True)
    for U in [float(x) for x in a.speeds.split(",")]:
        tag = f"{U:g}".replace(".", "p")
        fan = dict(enabled=True, inlet=a.inlet, speed_m_s=U, cfm=None)
        st = airbox.settings(dict(base, airflow=fan))
        tb = airbox.textbook_h(model, st)
        rec = dict(U=U, h_textbook=tb["h"], L_mm=tb["L_mm"])
        # simulation
        s_mesh = run(["airflow", proj(f"ls_sim_{tag}", dict(fan, method="simulation")), "--mesh-only"], logs / f"mesh_{tag}.log")
        s_sim = run(["airflow", proj(f"ls_sim_{tag}", dict(fan, method="simulation")), "--loop", "--case", f"ls_sim_{tag}"],
                    logs / f"sim_{tag}.log")
        rs = res(f"ls_sim_{tag}")
        af = rs.get("airflow") or {}
        rec["simulation"] = dict(sources=tmax(rs), energy=rs["energy_error_pct"], rounds=af.get("rounds"),
                                 converged=af.get("converged"), seconds=s_sim,
                                 flow=dict((af.get("flow") or {}), last_changes=None),
                                 conv_W=sum(f["conv_W"] for f in af.get("faces", [])),
                                 rad_W=sum(f["rad_W"] for f in af.get("faces", [])))
        # quick (forced only)
        s_q = run(["run", proj(f"ls_quick_{tag}", dict(fan, method="quick")), "--case", f"ls_quick_{tag}"],
                  logs / f"quick_{tag}.log")
        rq = res(f"ls_quick_{tag}")
        rec["quick"] = dict(sources=tmax(rq), energy=rq["energy_error_pct"], seconds=s_q)
        # mixed: natural correlations + the flat-plate h
        s_m = run(["run", proj(f"ls_mixed_{tag}", natural=True, h_forced=tb["h"]), "--case", f"ls_mixed_{tag}"],
                  logs / f"mixed_{tag}.log")
        rm = res(f"ls_mixed_{tag}")
        hs = {g: v.get("h_W_m2K") for g, v in (rm.get("surfaces") or {}).items() if v.get("h_W_m2K") is not None}
        rec["mixed"] = dict(sources=tmax(rm), energy=rm["energy_error_pct"], seconds=s_m,
                            h_range=[min(hs.values()), max(hs.values())] if hs else None)
        dT = mean_rise(rm) or 20.0
        rec["Ri"] = (float(A.richardson(dT, tb["L_mm"] * 1e-3, U)) if U > 0 else None)
        rec["mean_rise_K"] = dT
        rows[json.dumps(U)] = rec
        print(f"U {U:g} m/s (h_F {tb['h']:.1f}, Ri {rec['Ri'] if rec['Ri'] is None else round(rec['Ri'], 3)}): "
              + " | ".join(f"{k} " + ", ".join(f"{r_}{v:.1f}" for r_, v in rec[k]["sources"].items())
                           for k in ("simulation", "quick", "mixed"))
              + f"  [{rec['simulation']['rounds']} rounds, mesh {s_mesh:.0f} s, sim {s_sim:.0f} s]", flush=True)
        R = json.loads((HERE / "results.json").read_text())
        R["low_speed"] = dict(board="4-layer buck DC-DC board", inlet=a.inlet, T_in_C=T0, natural=nat,
                              rows=sorted(rows.values(), key=lambda r: -r["U"]))
        (HERE / "results.json").write_text(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main()
