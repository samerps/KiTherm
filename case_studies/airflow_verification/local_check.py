"""Test the forced-air work on your own machine: one command, PASS / FAIL per check.

    python3 case_studies/airflow_verification/local_check.py --project <path>/<board>.thermal.json
        [--quick-only] [--an1520] [--buoyancy] [--speed 2] [--inlet -x]

Run it from main (forced air: PRs #26-#33).
It writes nothing into the repository: each run uses a copy of your project
next to it (<name>_lc.thermal.json, same output folder, so the mesh is
reused) and cases named lc_*. At the end it prints a table and writes
local_check_report.md next to the project, to paste back.

Steps (docs/airflow/TESTING.md has the browser part):
 1. environment: Python, numpy, Gmsh, SciPy, SPARTA (optional), Elmer
 2. fan off: the project's own boundaries (the regression baseline)
 3. quick: one textbook h; energy balance, cooler than still air, the
    tall-part check
 4. airflow simulation: the air mesh (as the Mesh step builds it), the flow
    (about 10 min the first time, cached after), then the loop; convergence,
    energy balances, board vs air heat, the air kept for Results' sections,
    and quick against the simulation behind tall parts
 5. saved h: at the same powers it must match the simulation; with the
    biggest source at 2x it is compared with a full loop
 6. --an1520 (optional, 1-1.5 h): TI AN-1520's measured theta_JA with
    airflow, into a scratch results file
 7. --buoyancy (optional, about 1-1.5 h on the 4-layer buck DC-DC board): still air (0 m/s) with
    buoyancy, the flow solved every round; convergence, energy balances,
    against the container's run

Tolerances are relative: your board, settings and Gmsh build differ from the
container runs in the study, whose numbers are printed for reference only.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

# the container's runs on the 4-layer buck DC-DC board (case_studies/airflow_verification/README.md), for reference
REF_BUCK = {"still": {"U1": 71.47, "L4": 76.54, "Q1": 75.89, "Q2": 83.90},
           "quick": {"U1": 53.4, "L4": 58.9, "Q1": 58.04, "Q2": 66.08},       # forced + natural (no obstacles)
           "simulation": {"U1": 58.82, "L4": 63.28, "Q1": 62.89, "Q2": 71.06},   # with the obstacles (default on)
           "buoyant_still": {"U1": 86.26, "L4": 92.80, "Q1": 91.47, "Q2": 99.73}}   # still air with buoyancy, flat board

ROWS = []          # (step, check, ok: True/False/None, detail)


def check(step, name, ok, detail=""):
    ROWS.append((step, name, ok, detail))
    tag = {True: "PASS", False: "FAIL", None: "info"}[ok]
    print(f"  [{tag}] {name}" + (f": {detail}" if detail else ""), flush=True)
    return ok


def run_cli(args, log_file: Path) -> tuple[int, float]:
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "kitherm"] + args, cwd=ROOT, capture_output=True, text=True)
    log_file.write_text(r.stdout + r.stderr)
    return r.returncode, round(time.time() - t0, 1)


def results(out: Path, case: str) -> dict:
    return json.loads((out / case / "results.json").read_text())


def tmax(res: dict) -> dict:
    return {s["ref"]: s["T_max_C"] for s in res["sources"]}


def environment() -> bool:
    print("1. environment", flush=True)
    from kitherm import elmer
    from kitherm.gmsh_loader import describe
    ok = True
    check(1, "Python", None, f"{platform.python_version()} ({sys.executable})")
    np_ok = importlib.util.find_spec("numpy") is not None
    ok &= bool(check(1, "numpy", np_ok, "" if np_ok else "python3 -m pip install numpy"))
    gv, gw = describe()
    ok &= bool(check(1, "Gmsh", gv is not None, f"{gv} ({gw})" if gv else f"not found: {gw}"))
    own = elmer.own_status()
    check(1, "SciPy (the air's temperature, the quick and saved-h board solves with the own solver)", own.get("scipy"),
          "" if own.get("scipy") else "python3 -m pip install scipy")
    check(1, "SPARTA (optional, faster)", None, own.get("sparta") or "not installed: SciPy's solver is used")
    el = elmer.find_elmer()
    check(1, "Elmer (the airflow, FlowSolve)", bool(el.get("mode")),
          f"{el.get('value')} {el.get('version') or ''}".strip() if el.get("mode") else
          "not found: set it in the tool (Settings › Tool locations)")
    return ok and bool(own.get("scipy")) and bool(el.get("mode"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--quick-only", action="store_true", help="steps 1-3 only (a few minutes)")
    ap.add_argument("--an1520", action="store_true", help="also the AN-1520 measured comparison (1-1.5 h)")
    ap.add_argument("--buoyancy", action="store_true",
                    help="also still air with buoyancy (the flow solved every round; about 1-1.5 h on the 4-layer buck DC-DC board)")
    ap.add_argument("--speed", type=float, help="air speed, m/s (default: the project's, else 2)")
    ap.add_argument("--inlet", help="-x, +x, -y or +y (default: the project's, else -x)")
    a = ap.parse_args()
    from kitherm import airbox, project as P
    t_all = time.time()
    pf0 = Path(a.project).resolve()
    base = json.loads(pf0.read_text())
    proj0 = P.load(pf0)
    out = P.output_dir(proj0)
    logs = out / "local_check_logs"
    logs.mkdir(parents=True, exist_ok=True)
    pf = pf0.with_name(pf0.name.replace(".thermal.json", "_lc.thermal.json"))
    af0 = dict(base.get("airflow") or {})
    inlet = a.inlet or af0.get("inlet") or "-x"
    speed = a.speed or (af0.get("speed_m_s") if not af0.get("cfm") else None) or 2.0
    # the 4-layer buck DC-DC board of the study (not in the repository): recognised by its four heat sources
    is_buck = {"U1", "L4", "Q1", "Q2"} <= {s["ref"] for s in base["sources"]}
    times = {}

    def project(case, airflow=None, powers=None):
        q = json.loads(json.dumps(base))
        q["case"] = case
        q["airflow"] = airflow or {"enabled": False}
        st = (q.get("solver") or {}).get("study") or {}
        if st.get("type") not in (None, "general"):         # the check runs the general study
            q["solver"]["study"] = dict(st, type="general")
        if (q.get("solver") or {}).get("adapt", {}).get("enabled"):
            q["solver"]["adapt"]["enabled"] = False
        for s in q["sources"]:
            k = (powers or {}).get(s["ref"], 1.0)
            s["power"] = float(s["power"]) * k
            for x in (s.get("body_model") or {}).get("solids", []):
                if x.get("role") == "source" and x.get("power") is not None:
                    x["power"] = float(x["power"]) * k
        pf.write_text(json.dumps(q, indent=1))
        return pf

    env_ok = environment()
    if not env_ok and not a.quick_only:
        print("\nThe airflow needs SciPy and Elmer (see above); run with --quick-only meanwhile.", flush=True)

    # 2. fan off
    print("2. fan off (your boundaries)", flush=True)
    rc, sec = run_cli(["run", str(project("lc_off")), "--case", "lc_off"], logs / "off.log")
    times["fan off"] = sec
    if not check(2, "solves", rc == 0, f"{sec:.0f} s" if rc == 0 else f"see {logs / 'off.log'}"):
        return report(pf0, out, times, t_all, speed, inlet)
    off = results(out, "lc_off")
    T_off = tmax(off)
    check(2, "energy balance < 0.1 %", abs(off["energy_error_pct"] or 0) < 0.1, f"{off['energy_error_pct']:+.4f} %")
    check(2, "hottest point per part", None, ", ".join(f"{k} {v:.2f} C" for k, v in T_off.items())
          + (" (study, natural convection: " + ", ".join(f"{k} {v:.2f}" for k, v in REF_BUCK['still'].items()) + ")"
             if is_buck else ""))

    # 3. quick
    print(f"3. quick: one textbook h, {speed:g} m/s from the {inlet} side", flush=True)
    fan = dict(enabled=True, inlet=inlet, speed_m_s=speed, cfm=None)
    rc, sec = run_cli(["run", str(project("lc_quick", dict(fan, method="quick"))), "--case", "lc_quick"],
                      logs / "quick.log")
    times["quick"] = sec
    if not check(3, "solves", rc == 0, f"{sec:.0f} s" if rc == 0 else f"see {logs / 'quick.log'}"):
        return report(pf0, out, times, t_all, speed, inlet)
    qr = results(out, "lc_quick")
    T_q = tmax(qr)
    aq = qr.get("airflow") or {}
    check(3, "the result is a quick forced-air case", aq.get("method") == "quick",
          f"h {aq.get('h', 0):.1f} W/m2K over {aq.get('L_mm', 0):.0f} mm")
    check(3, "energy balance < 0.1 %", abs(qr["energy_error_pct"] or 0) < 0.1, f"{qr['energy_error_pct']:+.4f} %")
    check(3, "every part cooler than with your own boundaries", all(T_q[k] < T_off[k] for k in T_q),
          ", ".join(f"{k} {T_q[k]:.2f} C" for k in T_q))
    tall = aq.get("tall") or []
    if is_buck and inlet == "-x":
        t4 = next((t for t in tall if t["ref"] == "L4"), None)
        check(3, "tall-part check: L4 flagged, U1 / Q1 / Q2 in its wake",
              bool(t4) and {"U1", "Q1", "Q2"} <= set(t4["wake"]),
              "; ".join(f"{t['ref']} {t['height_mm']:.2f} mm > {t['delta_mm']:.2f} mm, wake {', '.join(t['wake']) or '-'}"
                        for t in tall) or "nothing flagged")
        check(3, "reference (study, quick = forced + natural, no obstacles)", None, ", ".join(f"{k} {v:.2f}" for k, v in REF_BUCK["quick"].items()))
    else:
        check(3, "tall-part check", None, "; ".join(f"{t['ref']} {t['height_mm']:.2f} mm > {t['delta_mm']:.2f} mm, "
                                                    f"wake {', '.join(t['wake']) or '-'}" for t in tall) or "nothing flagged")
    if a.quick_only or not env_ok:
        return report(pf0, out, times, t_all, speed, inlet)

    # 4. airflow simulation: the air mesh first (what the Mesh step does), then the loop
    print("4. airflow simulation (the air mesh, then the flow (about 10 min the first time) and the loop)", flush=True)
    rc, sec = run_cli(["airflow", str(project("lc_sim", dict(fan, method="simulation"))), "--mesh-only"],
                      logs / "air_mesh.log")
    times["air mesh"] = sec
    if not check(4, "the air mesh builds (the Mesh step's air stage)", rc == 0,
                 f"{sec:.0f} s" if rc == 0 else f"see {logs / 'air_mesh.log'}"):
        return report(pf0, out, times, t_all, speed, inlet)
    try:
        from kitherm import project as P2
        pq = P2.load(pf)
        st_ = airbox.settings(pq, json.loads((out / "model.json").read_text()))
        obs = st_.get("_obstacles") or []
        check(4, "parts in the air's way (obstacles)", None,
              ", ".join(f"{o['ref']} {o['height_mm']:.1f} mm ({o['source']}{', bottom' if o['side'] == 'bottom' else ''})"
                        for o in obs) or "none taller than the minimum height")
    except Exception as e:      # noqa: BLE001
        check(4, "parts in the air's way (obstacles)", None, f"not listed: {e}")
    rc, sec = run_cli(["airflow", str(project("lc_sim", dict(fan, method="simulation"))), "--loop", "--case", "lc_sim"],
                      logs / "simulation.log")
    times["simulation"] = sec
    if not check(4, "runs", rc == 0, f"{sec:.0f} s" if rc == 0 else f"see {logs / 'simulation.log'}"):
        return report(pf0, out, times, t_all, speed, inlet)
    check(4, "the solve reuses the Mesh step's air mesh", "air mesh: cached" in (logs / "simulation.log").read_text())
    sr = results(out, "lc_sim")
    T_s = tmax(sr)
    asim = sr.get("airflow") or {}
    check(4, "converged in at most 8 rounds", bool(asim.get("converged")) and asim.get("rounds", 99) <= 8,
          f"{asim.get('rounds')} rounds; mismatch " + " -> ".join(f"{100 * h['mismatch']:.2f} %" for h in asim.get("history", [])))
    check(4, "board energy balance < 0.1 %", abs(sr["energy_error_pct"] or 0) < 0.1, f"{sr['energy_error_pct']:+.4f} %")
    hin, hout = asim.get("air_heat_in_W") or 0, asim.get("air_heat_out_W") or 0
    check(4, "air: heat in = heat out within 0.5 %", hin > 0 and abs(hout - hin) <= 0.005 * hin, f"{hin:.4f} / {hout:.4f} W")
    conv = sum(f["conv_W"] for f in asim.get("faces", []))
    check(4, "board's heat into the air = the air's within 0.5 %", hin > 0 and abs(conv - hin) <= 0.005 * hin,
          f"board {conv:.4f} W, air {hin:.4f} W")
    fl = asim.get("flow") or {}
    check(4, "the flow", None, f"{fl.get('nodes', 0):,} air nodes, {fl.get('seconds', 0):.0f} s, "
                               f"mass out/in {fl.get('mass_out_in', 0):.6f}, peak {fl.get('peak_children_bytes', 0) / 2**30:.1f} GB")
    check(4, "hottest point per part", None, ", ".join(f"{k} {T_s[k]:.2f} C" for k in T_s)
          + (" (study: " + ", ".join(f"{k} {v:.2f}" for k, v in REF_BUCK['simulation'].items()) + ")" if is_buck else ""))
    # the air for Results' sections
    try:
        import struct
        from kitherm import airview
        model = json.loads((out / "model.json").read_text())
        b = airview.field_payload(out, "lc_sim", model, "along", None, "T")
        hd = json.loads(b[4:4 + struct.unpack("<I", b[:4])[0]])
        T_in = float(hd.get("T_in_C") or 25.0)
        un = hd.get("undershoot") or {}
        check(4, "the air's temperature is kept for Results (a section along the flow)",
              hd["nodes"] > 0 and hd["air_T_max"] <= max(T_s.values()) + 0.05,
              f"{hd['nodes']:,} points, air {T_in:.1f} … {hd['air_T_max']:.2f} C (board Tmax {max(T_s.values()):.2f} C)")
        check(4, "air below the inlet (discretisation wiggle, reported)", None,
              f"down to {un.get('min_C', T_in):.2f} C; {un.get('below_half_K_pct', 0):.2f} % of the air more than 0.5 K below")
    except Exception as e:      # noqa: BLE001
        check(4, "the air's temperature is kept for Results", False, f"{type(e).__name__}: {e}")
    behind = sorted({w for t in tall for w in t["wake"]})
    if behind:
        d = {k: T_s[k] - T_q[k] for k in behind}
        check(4, "quick reads cooler than the simulation behind tall parts (the 4-layer buck DC-DC board: 3-4 K)",
              all(0.5 <= v <= 8.0 for v in d.values()), ", ".join(f"{k} {v:+.2f} K" for k, v in d.items()))
    else:
        d = {k: T_s[k] - T_q[k] for k in T_s}
        check(4, "quick against the simulation (no tall parts: expect close)", None,
              ", ".join(f"{k} {v:+.2f} K" for k, v in d.items()))

    # 5. saved h
    print("5. saved h", flush=True)
    rc, sec = run_cli(["airflow", str(project("lc_saved", dict(fan, method="frozen", frozen_case="lc_sim"))), "--frozen",
                       "--case", "lc_saved"], logs / "saved.log")
    times["saved h"] = sec
    if check(5, "runs (same powers)", rc == 0, f"{sec:.0f} s" if rc == 0 else f"see {logs / 'saved.log'}"):
        T_f = tmax(results(out, "lc_saved"))
        dd = {k: T_f[k] - T_s[k] for k in T_s}
        check(5, "matches the simulation within 0.05 K", all(abs(v) <= 0.05 for v in dd.values()),
              ", ".join(f"{k} {v:+.3f} K" for k, v in dd.items()))
    big = max(base["sources"], key=lambda s: float(s.get("power") or 0))["ref"]
    pw = {big: 2.0}
    rc1, s1 = run_cli(["airflow", str(project("lc_sim_2x", dict(fan, method="simulation"), pw)), "--loop", "--case",
                       "lc_sim_2x"], logs / "simulation_2x.log")
    rc2, s2 = run_cli(["airflow", str(project("lc_saved_2x", dict(fan, method="frozen", frozen_case="lc_sim"), pw)),
                       "--frozen", "--case", "lc_saved_2x"], logs / "saved_2x.log")
    times[f"simulation, {big} x2"], times[f"saved h, {big} x2"] = s1, s2
    if check(5, f"{big} at 2x power: a full loop and the saved h both run", rc1 == 0 and rc2 == 0,
             "" if rc1 == 0 and rc2 == 0 else f"see {logs}"):
        Ts2, Tf2 = tmax(results(out, "lc_sim_2x")), tmax(results(out, "lc_saved_2x"))
        dd = {k: Tf2[k] - Ts2[k] for k in Ts2}
        check(5, f"saved h within 0.3 K of the loop with {big} at 2x", all(abs(v) <= 0.3 for v in dd.values()),
              ", ".join(f"{k} {v:+.2f} K" for k, v in dd.items()) + f"  ({s2:.0f} s against {s1:.0f} s)")

    # 6. AN-1520
    if a.an1520:
        print("6. TI AN-1520 with airflow (about 1-1.5 h)", flush=True)
        work = out / "local_check_an1520"
        res_f = work / "results_local.json"
        work.mkdir(exist_ok=True)
        r = subprocess.run([sys.executable, str(HERE / "an1520_airflow.py"), "--work", str(work), "--results", str(res_f)],
                           cwd=ROOT, capture_output=True, text=True)
        (logs / "an1520.log").write_text(r.stdout + r.stderr)
        if check(6, "runs", r.returncode == 0 and res_f.exists(), "" if r.returncode == 0 else f"see {logs / 'an1520.log'}"):
            for k in json.loads(res_f.read_text()).get("K", []):
                dev = 100 * (k["theta_ja"] / k["measured"] - 1)
                long_side = k["condition"].endswith("-y")
                check(6, f"{k['board']} {k['condition']}: theta_JA {k['theta_ja']:.2f} against {k['measured']}",
                      (abs(dev) <= 2.0) if long_side else None, f"{dev:+.1f} %")

    # 7. buoyancy: still air, the flow solved every round
    if a.buoyancy:
        buoyant_still(project, out, logs, times, T_off, is_buck)
    report(pf0, out, times, t_all, speed, inlet)


def buoyant_still(project, out: Path, logs: Path, times: dict, T_off: dict, is_buck: bool):
    print("7. still air with buoyancy (the air mesh, then the flow every round: about 1-1.5 h on the 4-layer buck DC-DC board)", flush=True)
    still = dict(enabled=True, inlet="-x", speed_m_s=0.0, cfm=None, method="simulation", buoyancy=True)
    pf = project("lc_buoy", still)
    vertical = (json.loads(pf.read_text()).get("geometry") or {}).get("orientation") == "vertical"
    rc, sec = run_cli(["airflow", str(pf), "--mesh-only"], logs / "buoy_mesh.log")
    times["buoyant air mesh"] = sec
    if not check(7, "the air mesh builds (larger box above the board)", rc == 0,
                 f"{sec:.0f} s" if rc == 0 else f"see {logs / 'buoy_mesh.log'}"):
        return
    rc, sec = run_cli(["airflow", str(pf), "--loop", "--case", "lc_buoy"], logs / "buoyancy.log")
    times["buoyancy, still air"] = sec
    if not check(7, "runs", rc == 0, f"{sec / 60:.0f} min" if rc == 0 else f"see {logs / 'buoyancy.log'}"):
        return
    br = results(out, "lc_buoy")
    T_b = tmax(br)
    ab = br.get("airflow") or {}
    fl = ab.get("flow") or {}
    check(7, "the result is a buoyant still-air case",
          bool((ab.get("settings") or {}).get("buoyancy")) and fl.get("buoyancy") is True,
          f"gravity {(ab.get('settings') or {}).get('gravity')}")
    check(7, "converged in at most 8 rounds", bool(ab.get("converged")) and ab.get("rounds", 99) <= 8,
          f"{ab.get('rounds')} rounds; mismatch " + " -> ".join(f"{100 * h['mismatch']:.2f} %" for h in ab.get("history", [])))
    check(7, "board energy balance < 0.1 %", abs(br["energy_error_pct"] or 0) < 0.1, f"{br['energy_error_pct']:+.4f} %")
    hin, hout = ab.get("air_heat_in_W") or 0, ab.get("air_heat_out_W") or 0
    check(7, "air: heat in = heat out within 0.5 %", hin > 0 and abs(hout - hin) <= 0.005 * hin, f"{hin:.4f} / {hout:.4f} W")
    rounds = fl.get("rounds") or []
    check(7, "the flow per round", None, "; ".join(f"round {r.get('round')}: {r.get('seconds', 0) / 60:.1f} min, "
                                                   f"peak {r.get('max_speed', 0) * 100:.1f} cm/s" for r in rounds))
    ref = REF_BUCK["buoyant_still"]
    if is_buck and not vertical:
        check(7, "within 3 K of the container's run (flat board)", all(abs(T_b[k] - ref[k]) <= 3.0 for k in ref),
              ", ".join(f"{k} {T_b[k]:.2f} C ({T_b[k] - ref[k]:+.2f})" for k in ref))
    else:
        check(7, "hottest point per part", None, ", ".join(f"{k} {v:.2f} C" for k, v in T_b.items()))
    check(7, "against step 2 (your boundaries; on the 4-layer buck DC-DC board natural convection reads 15-16 K cooler)", None,
          ", ".join(f"{k} {T_b[k] - T_off[k]:+.2f} K" for k in T_b if k in T_off))


def report(pf0: Path, out: Path, times: dict, t_all: float, speed, inlet):
    import subprocess as sp
    n_pass = sum(1 for r in ROWS if r[2] is True)
    n_fail = sum(1 for r in ROWS if r[2] is False)
    try:
        commit = sp.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        branch = sp.run(["git", "-C", str(ROOT), "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
    except OSError:
        commit = branch = "?"
    lines = [f"# Forced-air local check: {n_pass} passed, {n_fail} failed", "",
             f"- project: `{pf0.name}`, air {speed:g} m/s from the {inlet} side",
             f"- branch `{branch}` at {commit}; {platform.platform()}; Python {platform.python_version()}",
             f"- total {(time.time() - t_all) / 60:.1f} min; " + ", ".join(f"{k} {v:.0f} s" for k, v in times.items()), "",
             "| Step | Check | Result | Detail |", "|---|---|---|---|"]
    for step, name, ok, detail in ROWS:
        lines.append(f"| {step} | {name} | {'PASS' if ok is True else 'FAIL' if ok is False else '–'} | {detail} |")
    lines += ["", f"Logs: `{out / 'local_check_logs'}`. Cases: `lc_*` in `{out}`."]
    f = pf0.parent / "local_check_report.md"
    f.write_text("\n".join(lines) + "\n")
    print(f"\n{n_pass} passed, {n_fail} failed. Report: {f}")
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
