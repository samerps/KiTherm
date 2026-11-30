"""Phase 6 on a real board: the 4-layer buck DC-DC board with buoyancy, still air to 2 m/s.

    python case_studies/airflow_verification/buoyancy_check.py --project <board project> \
        [--speeds 0,0.1,0.25,0.5,2] [--vertical] [--mesh near,part,wall,far]

Per speed (from -x; obstacles off, like the low-speed sweep it is compared
with): the airflow simulation with buoyancy (airbox.run_board_loop, the
flow and the air's temperature solved every round), against
- the low-speed sweep (results.json "low_speed"): the simulation without
  buoyancy, the mixed quick method, natural convection alone;
- at 2 m/s, the simulation without buoyancy (it should not move).
--vertical: the board standing (gravity along its height), with its own
natural-convection reference (the vertical correlations).
Results: results.json "buoyancy_buck".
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
        print(r.stdout[-3000:] + r.stderr[-3000:])
        raise SystemExit(f"failed: {args}  (see {log})")
    return round(time.time() - t0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--speeds", default="0,0.1,0.25,0.5,2")
    ap.add_argument("--inlet", default="-x")
    ap.add_argument("--vertical", action="store_true")
    ap.add_argument("--mesh", help="air mesh near,part,wall,far (mm); default the tool's")
    ap.add_argument("--tag", default="")
    ap.add_argument("--no-buoyancy", action="store_true",
                    help="the same runs without buoyancy (with --margins, on the buoyant box: buoyancy alone)")
    ap.add_argument("--margins", help="above,below mm (the buoyant box on the 4-layer buck DC-DC board: 40,20)")
    a = ap.parse_args()
    from kitherm import project as P
    pf0 = Path(a.project).resolve()
    base = json.loads(pf0.read_text())
    if a.vertical:
        base["geometry"] = dict(base.get("geometry") or {}, orientation="vertical")
    out = P.output_dir(P.load(pf0))
    logs = out / "buoyancy_logs"
    logs.mkdir(exist_ok=True)
    pre = ("bzv" if a.vertical else "bz") + ("nb" if a.no_buoyancy else "") + a.tag
    # one project copy per run (several runs side by side), same output folder
    pf = pf0.with_name(pf0.name.replace(".thermal.json", f"_{pre}_{a.speeds.replace(',', '-').replace('.', 'p')}.thermal.json"))

    def proj(case, airflow=None, natural=False):
        q = json.loads(json.dumps(base))
        q["case"] = case
        q["airflow"] = airflow or {"enabled": False}
        if natural:
            for b in q["boundaries"]:
                if b.get("type") == "convection":
                    b["h_mode"] = "natural"
                    b.pop("h_forced", None)
        pf.write_text(json.dumps(q, indent=1))
        return str(pf)

    def res(case):
        return json.loads((out / case / "results.json").read_text())

    def tmax(r):
        return {s["ref"]: s["T_max_C"] for s in r["sources"]}

    R = json.loads((HERE / "results.json").read_text())
    LS = {r["U"]: r for r in (R.get("low_speed") or {}).get("rows", [])}
    key = ("buoyancy_buck_vertical" if a.vertical else "buoyancy_buck") + ("_off_same_box" if a.no_buoyancy else "")
    cur = R.get(key) or {}
    def row_key(r):         # a vertical board runs up and down at the same speed
        return json.dumps([r["U"], r.get("inlet", cur.get("inlet"))])

    rows = {row_key(r): r for r in cur.get("rows", [])}
    nat = cur.get("natural")
    if a.vertical and not nat:
        sec = run(["run", proj(f"{pre}_natural", natural=True), "--case", f"{pre}_natural"], logs / f"{pre}_natural.log")
        rn = res(f"{pre}_natural")
        nat = dict(sources=tmax(rn), energy=rn["energy_error_pct"], seconds=sec)
        print("natural (vertical): " + ", ".join(f"{k} {v:.2f}" for k, v in nat["sources"].items()), flush=True)
    elif not nat:
        nat = (R.get("low_speed") or {}).get("natural")
    mesh = None
    if a.mesh:
        n_, p_, w_, f_ = [float(x) for x in a.mesh.split(",")]
        mesh = dict(near=n_, part=p_, wall=w_, far=f_)
    for U in [float(x) for x in a.speeds.split(",")]:
        tag = f"{U:g}".replace(".", "p")
        fan = dict(enabled=True, inlet=a.inlet, speed_m_s=U, cfm=None, method="simulation",
                   buoyancy=not a.no_buoyancy, obstacles=dict(enabled=False))
        if mesh:
            fan["mesh"] = mesh
        if a.margins:
            ab, bl = [float(x) for x in a.margins.split(",")]
            fan["margins"] = dict(up=None, down=None, side=None, above=ab, below=bl)
        case = f"{pre}_{tag}"
        s_mesh = run(["airflow", proj(case, fan), "--mesh-only"], logs / f"{case}_mesh.log")
        s_sim = run(["airflow", proj(case, fan), "--loop", "--case", case], logs / f"{case}.log")
        rs = res(case)
        af = rs.get("airflow") or {}
        fl = af.get("flow") or {}
        rec = dict(U=U, inlet=a.inlet, sources=tmax(rs), energy=rs["energy_error_pct"], rounds=af.get("rounds"),
                   converged=af.get("converged"), seconds=s_sim, mesh_seconds=s_mesh,
                   air_tets=fl.get("tets"), flow_rounds=fl.get("rounds"), flow_seconds=fl.get("seconds"),
                   air_heat_in_W=af.get("air_heat_in_W"), air_heat_out_W=af.get("air_heat_out_W"),
                   conv_W=sum(f["conv_W"] for f in af.get("faces", [])),
                   rad_W=sum(f["rad_W"] for f in af.get("faces", [])), mesh=mesh)
        ls = LS.get(U)
        if ls and not a.vertical:
            rec["without_buoyancy"] = ls["simulation"]["sources"]
            rec["mixed"] = ls["mixed"]["sources"]
            rec["Ri"] = ls.get("Ri")
        print(f"U {U:g} m/s: {'without buoyancy' if a.no_buoyancy else 'buoyancy'} " + ", ".join(f"{k} {v:.2f}" for k, v in rec["sources"].items())
              + (f" | without {', '.join(f'{k} {v:.1f}' for k, v in rec['without_buoyancy'].items())}"
                 f" | mixed {', '.join(f'{k} {v:.1f}' for k, v in rec['mixed'].items())}" if ls and not a.vertical else "")
              + f"  [{rec['rounds']} rounds, {s_sim:.0f} s; flow {fl.get('seconds')} s; {fl.get('tets')} tets]", flush=True)
        # merge with what other runs have written meanwhile
        R = json.loads((HERE / "results.json").read_text())
        cur = R.get(key) or {}
        rows = {row_key(r): r for r in cur.get("rows", [])}
        rows[row_key(rec)] = rec
        R[key] = dict(board="4-layer buck DC-DC board", inlet=cur.get("inlet", a.inlet), vertical=a.vertical, natural=nat,
                      rows=sorted(rows.values(), key=lambda r: -r["U"]))
        (HERE / "results.json").write_text(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main()
