"""The "saved h" (frozen) method against full airflow loops, the 4-layer buck DC-DC board.

    python case_studies/airflow_verification/board4l_frozen.py --project <board project> [--factors 1,0.5,2]

One airflow simulation (the loop) at 1x power saves each tile's h
(air/<key>/frozen_<case>.json). Then, for each power factor, a full loop and
one solve with the saved h (T_ext = the inlet air), and the difference: the
error of keeping the h while the powers change. The flow is the same for all
(cached). Results: results.json "frozen_check".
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


def scaled(base: dict, f, method: str, case: str, frozen_case=None) -> dict:
    """f: one factor for every source, or {ref: factor} (the others unchanged)."""
    q = json.loads(json.dumps(base))
    for s in q["sources"]:
        k = f if not isinstance(f, dict) else f.get(s["ref"], 1.0)
        s["power"] = float(s["power"]) * k
        for x in (s.get("body_model") or {}).get("solids", []):
            if x.get("role") == "source" and x.get("power") is not None:
                x["power"] = float(x["power"]) * k
    q["airflow"] = dict(q.get("airflow") or {}, enabled=True, method=method, frozen_case=frozen_case)
    q["case"] = case
    return q


def run(pf: Path, q: dict, args: list[str]) -> float:
    pf.write_text(json.dumps(q, indent=1))
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "kitherm", "airflow", str(pf)] + args, cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-3000:] + r.stderr[-3000:])
        sys.exit(f"failed: {args}")
    return round(time.time() - t0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--factors", default="1,0.5,2,Q2*2,L4*0", help="power factors: every source, or REF*k for one")
    a = ap.parse_args()
    from kitherm import project as P
    pf0 = Path(a.project).resolve()
    base = json.loads(pf0.read_text())
    out = P.output_dir(P.load(pf0))
    pf = pf0.with_name(pf0.name.replace(".thermal.json", "_frozen.thermal.json"))
    src = "fz_sim_1x"
    rows = []

    def temps(case):
        r = json.loads((out / case / "results.json").read_text())
        return {s["ref"]: s["T_max_C"] for s in r["sources"]}, r["energy_error_pct"]
    if not list((out / "air").glob(f"*/frozen_{src}.json")):
        sec = run(pf, scaled(base, 1.0, "simulation", src), ["--loop", "--case", src])
        print(f"loop 1x: {sec:.0f} s", flush=True)
    def parse(x):          # "2" (every source) or "Q2*2" (that source only)
        if "*" in x:
            r_, k_ = x.split("*")
            return {r_: float(k_)}
        return float(x)
    for f in [parse(x) for x in a.factors.split(",")]:
        tag = (f"{f:g}x" if not isinstance(f, dict) else "_".join(f"{r_}x{k_:g}" for r_, k_ in f.items())).replace(".", "p")
        sim = src if f == 1.0 else f"fz_sim_{tag}"
        if f != 1.0:
            s_sim = run(pf, scaled(base, f, "simulation", sim), ["--loop", "--case", sim])
        else:
            s_sim = None
        frz = f"fz_saved_{tag}"
        s_frz = run(pf, scaled(base, f, "frozen", frz, frozen_case=src), ["--frozen", "--case", frz])
        Ts, es = temps(sim)
        Tf, ef = temps(frz)
        T0 = float(base.get("ambient_C", 25.0))
        rec = dict(factor=f, sim_case=sim, saved_case=frz, sim=Ts, saved=Tf, sim_energy=es, saved_energy=ef,
                   diff_K={k: Tf[k] - Ts[k] for k in Ts},
                   diff_pct_rise={k: 100 * ((Tf[k] - T0) / (Ts[k] - T0) - 1) for k in Ts},
                   seconds_sim=s_sim, seconds_saved=s_frz)
        rows.append(rec)
        print(f"power {tag}: " + ", ".join(f"{k} loop {Ts[k]:.2f} saved {Tf[k]:.2f} ({rec['diff_K'][k]:+.2f} K)" for k in Ts)
              + f"  [{s_frz:.0f} s saved h" + (f", {s_sim:.0f} s loop]" if s_sim else "]"), flush=True)
    R = json.loads((HERE / "results.json").read_text())
    old = {json.dumps(r["factor"]): r for r in (R.get("frozen_check") or {}).get("rows", [])}
    old.update({json.dumps(r["factor"]): r for r in rows})
    R["frozen_check"] = dict(board="4-layer buck DC-DC board", source_case=src, rows=list(old.values()))
    (HERE / "results.json").write_text(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main()
