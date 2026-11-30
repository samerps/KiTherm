"""4-layer buck DC-DC board with its obstacles (the parts in the air's way: C1, J1, J2, L2 on
top, L1, L3 underneath), from still air to 2 m/s, with our airflow solver
(SPARTA, no Elmer), laminar and with the LVEL turbulence model:

    python case_studies/airflow_verification/buck_obstacles_sweep.py --project <the 4-layer buck DC-DC board project, obstacles on> \\
        [--speeds 2,1,0.5,0.25,0.1,0] [--methods quick,laminar,lvel] [--buoyancy-max 0.5]

At each air speed (inlet -x, the board horizontal):
- quick     the textbook h (forced + natural); no obstacles in it
- laminar   the airflow simulation, flow_engine "sparta", turbulence "auto"
            (laminar; a flow that does not settle stops the run: recorded as
            "did not settle", with the message and the step it stopped at)
- lvel      the same with the LVEL turbulence model (opt-in in the tool)
- laminar-forced, lvel-forced: the same without buoyancy at any speed (where
            does a steady laminar flow start to exist with the obstacles?)
Buoyancy is on at and below --buoyancy-max (Ri >= ~0.2 on the 4-layer buck DC-DC board, as the
tool advises), off above. One `python -m kitherm airflow --loop` per
cell, each in its own process; a cell already in results.json is skipped
unless --rerun.

References (read, not run): Elmer's buoyant runs without obstacles (cases
bz_*, results.json "buoyancy_buck"), the obstacles-on Elmer snapshot at 2 m/s
(ob_sim, flow_sparta_check "obstacles"), laminar SPARTA without obstacles at
2 m/s (fs_fast).

Results: results.json "buck_obstacles" (and further keys, one per run alongside).

A second setup (--setup, e.g. "user": the user's 4-layer buck DC-DC board, four parts at
0.5 W, Q1/Q2 from STEP, the board's mask) keeps its own keys; --report
--setup user prints its tables. Several runs at once: each its own --key,
--slots/--budget to share a memory budget, --fields drop to keep
the disk free.

Another board: --board "MHz inverter" --setup mhz --key mhz_obstacles...
(its tables list its own heat sources), and --need quick,buoyant,forced (GB
per cell) for a bigger air mesh.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))


def tag(U: float) -> str:
    return f"{U:g}".replace(".", "p")


def run_cell(args: list[str], log: Path) -> tuple[int, float]:
    """One CLI run, its output streamed into `log` (tail it while it runs)."""
    t0 = time.time()
    with open(log, "w") as f:
        r = subprocess.run([sys.executable, "-m", "kitherm"] + args, cwd=ROOT, stdout=f,
                           stderr=subprocess.STDOUT, text=True)
    return r.returncode, round(time.time() - t0, 1)


def reserve(slots: Path, need_gb: float, budget_gb: float, tag_: str, poll_s: float = 20.0) -> tuple[Path, float]:
    """A memory budget shared by every sweep run alongside: wait until the
    running cells' reservations (one file each in `slots`, with its peak in
    GB) leave room for need_gb within budget_gb, then add ours. A check of
    the free memory at launch is not enough: the runs' peaks come later and
    overlap (three at once were killed for lack of memory). Returns (our
    reservation, seconds waited); remove the file when the cell ends."""
    import fcntl
    slots.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    while True:
        with open(slots / ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            used = 0.0
            for f in slots.glob("*.slot"):
                pid = int(f.name.split("-")[0])
                try:
                    os.kill(pid, 0)
                    used += float(f.read_text())
                except (ProcessLookupError, ValueError):
                    f.unlink(missing_ok=True)          # a run that died: its reservation goes
            if used + need_gb <= budget_gb or used == 0:
                mine = slots / f"{os.getpid()}-{tag_}.slot"
                mine.write_text(f"{need_gb:g}")
                return mine, time.time() - t0
        time.sleep(poll_s)


def not_settled(log: Path) -> dict:
    """What a run that stopped on an unsettled flow said: its ERROR line, the
    flow steps it did and their last changes."""
    txt = log.read_text(errors="replace")
    err = next((ln[len("ERROR: "):] for ln in txt.splitlines() if ln.startswith("ERROR: ")), None)
    steps = [(int(m.group(1)), float(m.group(2))) for m in re.finditer(r"flow it\s+(\d+).*?change\s+([0-9.eE+-]+)", txt)]
    return dict(settled=False, message=err, steps=len(steps), last_changes=[c for _, c in steps[-5:]],
                tail=txt.splitlines()[-6:] if not err else None)


def sim_record(res: dict) -> dict:
    af = res.get("airflow") or {}
    fl = af.get("flow") or {}
    rounds = fl.get("rounds") or []
    turb = fl.get("turbulence") or next((r_.get("turbulence") for r_ in rounds[::-1] if r_.get("turbulence")), None)
    peak = max([fl.get("peak_bytes") or 0] + [r_.get("peak_bytes") or 0 for r_ in rounds])
    return dict(settled=True, sources={s["ref"]: s["T_max_C"] for s in res["sources"]},
                energy=res["energy_error_pct"], rounds=af.get("rounds"), converged=af.get("converged"),
                flow=dict(method=fl.get("method"), settled=fl.get("settled"), iterations=fl.get("iterations"),
                          seconds=fl.get("seconds"),
                          mass_out_in=fl.get("mass_out_in"), max_speed=fl.get("max_speed"),
                          buoyant_rounds=[dict(round=r_["round"], iterations=r_.get("iterations"),
                                               seconds=r_.get("seconds"), last_change=r_.get("last_change"),
                                               settled=r_.get("settled"))
                                          for r_ in rounds] or None),
                turbulence=dict(model=turb["model"], nut_over_nu_max=turb["nut_over_nu_max"],
                                nut_over_nu_p50=turb["nut_over_nu_p50"]) if turb else None,
                peak_GB=round(peak / 2 ** 30, 2) if peak else None)


def references(out: Path) -> dict:
    """The runs this sweep is read against (already in the output folder and
    results.json)."""
    import run as R
    allr = R.load()

    def case(name):
        f = out / name / "results.json"
        if not f.exists():
            return None
        r = json.loads(f.read_text())
        return {s["ref"]: s["T_max_C"] for s in r["sources"]}
    bz = {json.dumps(r_["U"]): r_["sources"] for r_ in (allr.get("buoyancy_buck") or {}).get("rows", [])}
    for U in (0.0, 0.1, 0.25, 0.5, 2.0):          # the Elmer buoyant runs, obstacles off
        c = case(f"bz_{tag(U)}")
        if c:
            bz[json.dumps(U)] = c
    return dict(elmer_buoyant_no_obstacles=bz, natural=(allr.get("buoyancy_buck") or {}).get("natural", {}).get("sources"),
                elmer_snapshot_obstacles_2=case("ob_sim"), lvel_obstacles_2_earlier=case("ob_lvel"),
                sparta_laminar_no_obstacles_2=case("fs_fast"))


def gather(setup: str = "study", allr: dict | None = None) -> tuple[dict, dict, dict]:
    """(cells with obstacles, cells without, references) of one setup: every
    results.json key "buck_obstacles*" whose "setup" matches ("study", the
    3.5 W sweep, when it has none), and any other sweep key that names its
    setup (another board: the MHz inverter's "mhz_obstacles*"), merged by
    its obstacles flag."""
    import run as R
    allr = allr if allr is not None else R.load()
    on, off, refs = {}, {}, {}
    for k, v in sorted(allr.items()):
        if not (isinstance(v, dict) and "cells" in v and (k.startswith("buck_obstacles") or v.get("setup"))):
            continue
        if (v.get("setup") or "study") != setup:
            continue
        (on if v.get("obstacles", True) else off).update(v["cells"])
        if v.get("obstacles", True) and v.get("references") and not refs:
            refs = v["references"]
    return on, off, refs


def parts_of(setup: str, allr: dict) -> list[str]:
    """The heat sources a setup's tables list: the 4-layer buck DC-DC board's four, or the
    sources (power_W) another board's sweep recorded."""
    for v in allr.values():
        if isinstance(v, dict) and "cells" in v and v.get("setup") == setup and v.get("board") not in (None, "4-layer buck DC-DC board"):
            return sorted(v.get("power_W") or {}) or ["U1", "L4", "Q1", "Q2"]
    return ["U1", "L4", "Q1", "Q2"]


def report(setup: str = "study") -> str:
    """The sweep's tables (markdown) from results.json: the parts' Tmax per
    speed and method, with the obstacles and without, and the derived
    offsets (the obstacles' effect, LVEL against laminar). The Elmer columns
    only where the setup has Elmer runs (the 3.5 W study)."""
    import run as R
    allr = R.load()
    on, off, refs = gather(setup, allr)
    ls = {r_["U"]: r_["simulation"]["sources"] for r_ in (allr.get("low_speed") or {}).get("rows", [])} \
        if setup == "study" else {}
    bz = {float(k): v for k, v in (refs.get("elmer_buoyant_no_obstacles") or {}).items()}
    parts = parts_of(setup, allr)

    def cell(c):
        if not c:
            return "–"
        if c.get("settled") is False:
            return f"did not settle ({c.get('steps') or '?'} steps)"
        if c.get("settled") is None:
            return f"failed (exit {c.get('failed')})"
        return " / ".join(f"{c['sources'][k]:.1f}" for k in parts)

    def q2(c):
        return c["sources"]["Q2"] if c and c.get("sources") else None
    speeds = sorted({c["U"] for c in list(on.values()) + list(off.values())}, reverse=True)
    out = [f"Hottest point, °C, {' / '.join(parts)} (buoyancy at ≤ 0.5 m/s where marked):", "",
           "| Air | Laminar, buoyant | LVEL, buoyant | Laminar, forced | LVEL, forced | Quick |",
           "|---|---|---|---|---|---|"]
    for U in speeds:
        g = lambda m: on.get(f"{m}@{U:g}")          # noqa: E731
        bl = g("laminar") if U <= 0.5 else None
        bv = g("lvel") if U <= 0.5 else None
        fl = g("laminar") if U > 0.5 else g("laminar-forced")
        fv = g("lvel") if U > 0.5 else g("lvel-forced")
        out.append(f"| {U:g} m/s | {cell(bl)} | {cell(bv)} | {cell(fl)} | {cell(fv)} | {cell(g('quick'))} |")
    elmer = bool(ls or bz)
    pairs = [(U, on.get(f"laminar@{U:g}"), on.get(f"lvel@{U:g}")) for U in speeds if U <= 0.5]
    pairs = [(U, a_, b_) for U, a_, b_ in pairs if a_ and b_ and a_.get("sources") and b_.get("sources")]
    if not (off or elmer):                     # another board: no obstacle-free runs, no Elmer
        if pairs:
            out += ["", f"LVEL − laminar, buoyant (K), {' / '.join(parts)}:", "", "| Air | LVEL − laminar |", "|---|---|"]
            out += [f"| {U:g} m/s | " + " / ".join(f"{b_['sources'][k] - a_['sources'][k]:+.2f}" for k in parts) + " |"
                    for U, a_, b_ in pairs]
        return "\n".join(out)
    out += ["", "Without obstacles (same settings)" + (", our solver against Elmer," if elmer else ",")
            + " and Q2 offsets (K):", "",
            "| Air | Laminar, ours | LVEL, ours | " + ("Elmer laminar (low_speed) | Elmer buoyant (bz) | " if elmer else "")
            + "obstacles (laminar) | obstacles (LVEL) | LVEL − laminar, no obstacles |",
            "|---|---|---|" + ("---|---|" if elmer else "") + "---|---|---|"]
    for U in speeds:
        lo, vo = off.get(f"laminar-forced@{U:g}"), off.get(f"lvel-forced@{U:g}")
        fl = on.get(f"laminar@{U:g}") if U > 0.5 else on.get(f"laminar-forced@{U:g}")
        fv = on.get(f"lvel@{U:g}") if U > 0.5 else on.get(f"lvel-forced@{U:g}")
        d = lambda a_, b_: f"{a_ - b_:+.1f}" if a_ is not None and b_ is not None else "–"   # noqa: E731
        el = ls.get(U)
        out.append(f"| {U:g} m/s | {cell(lo)} | {cell(vo)} | "
                   + (((" / ".join(f"{el[k]:.1f}" for k in parts) if el else "–") + " | "
                       + (" / ".join(f"{bz[U][k]:.1f}" for k in parts) if U in bz else "–") + " | ") if elmer else "")
                   + f"{d(q2(fl), q2(lo))} | {d(q2(fv), q2(vo))} | {d(q2(vo), q2(lo))} |")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", help="4-layer buck DC-DC board, obstacles on (airflow.obstacles.enabled)")
    ap.add_argument("--speeds", default="2,1,0.5,0.25,0.1,0")
    ap.add_argument("--methods", default="quick,laminar,lvel")
    ap.add_argument("--buoyancy-max", type=float, default=0.5)
    ap.add_argument("--inlet", default="-x")
    ap.add_argument("--rerun", action="store_true")
    ap.add_argument("--no-obstacles", action="store_true",
                    help="the obstacles off (the same board otherwise): their effect, our solver on both sides")
    ap.add_argument("--key", default="buck_obstacles", help="the results.json key (a second sweep run alongside: its own)")
    ap.add_argument("--report", action="store_true", help="print the tables from results.json and stop")
    ap.add_argument("--setup", default="study", help="the setup's name (its keys, its report): study (3.5 W), user, ...")
    ap.add_argument("--slots", help="a folder shared by runs alongside: each cell reserves its peak memory (buoyant "
                                    "6, forced 4.6, quick 1.5 GB) and starts only within --budget")
    ap.add_argument("--budget", type=float, default=14.0, help="GB that the runs' reservations may add up to")
    ap.add_argument("--fields", choices=("keep", "drop"), default="keep",
                    help="drop: delete a simulation cell's result fields once its numbers are recorded")
    ap.add_argument("--expect-obstacles", help="comma-separated refs the air must hold (checked before the first cell)")
    ap.add_argument("--board", default="4-layer buck DC-DC board", help="the board's name, recorded with the sweep (another board: "
                                                         "its tables list its own heat sources)")
    ap.add_argument("--need", default="1.5,6,4.6", help="GB each cell reserves with --slots: quick,buoyant,forced "
                                                        "(the 4-layer buck DC-DC board's 1.13 M air tets; a bigger air mesh needs more)")
    a = ap.parse_args()
    if a.report:
        print(report(a.setup))
        return
    import run as R
    from kitherm import project as P
    pf0 = Path(a.project).resolve()
    base = json.loads(pf0.read_text())
    out = P.output_dir(P.load(pf0))
    logs = out / "buck_obstacles_logs"
    logs.mkdir(exist_ok=True)
    pre = "nob" if a.no_obstacles else "obs"
    pf = pf0.with_name(pf0.name.replace(".thermal.json", f"_{pre}_{a.key}.thermal.json"))   # one per sweep run
    res = R.load().get(a.key) or {}
    cells = res.setdefault("cells", {})
    res.update(board=a.board, inlet=a.inlet, obstacles=not a.no_obstacles, buoyancy_max_m_s=a.buoyancy_max,
               solder_mask=(base.get("geometry") or {}).get("solder_mask"), setup=a.setup,
               power_W={s_["ref"]: s_["power"] for s_ in base.get("sources") or []},
               references=references(out) if a.setup == "study" else {})
    if not a.no_obstacles:                 # the parts in the air's way, as the tool finds them
        from kitherm import airbox as AB
        model = json.loads((out / "model.json").read_text())
        st = AB.settings(dict(base, airflow=dict(base.get("airflow") or {}, enabled=True, method="simulation",
                                                 obstacles={"enabled": True})), model)
        obs = AB.obstacle_boxes(P.load(pf0), model, st)
        res["obstacle_list"] = [dict(ref=o["ref"], height_mm=o["height_mm"], source=o["source"], side=o["side"])
                                for o in obs]
        print("obstacles: " + ", ".join(f"{o['ref']} {o['height_mm']:g} mm ({o['source']}, {o['side']})" for o in obs),
              flush=True)
        if a.expect_obstacles:
            want, got = set(a.expect_obstacles.split(",")), {o["ref"] for o in obs}
            if want != got:
                raise SystemExit(f"obstacles: expected {sorted(want)}, the tool finds {sorted(got)}")
    R.save(a.key, res)
    for U in [float(x) for x in a.speeds.split(",")]:
        for method in a.methods.split(","):
            buoy = U <= a.buoyancy_max and not method.endswith("-forced")
            key = f"{method}@{U:g}"
            if key in cells and not a.rerun and cells[key].get("settled") is not None:
                continue                                # a cell that failed (killed, crashed) runs again
            case = f"{pre}_{method.replace('-', '_')}_{tag(U)}"
            q = json.loads(json.dumps(base))
            q["case"] = case
            fan = dict(enabled=True, inlet=a.inlet, speed_m_s=U, cfm=None, obstacles={"enabled": not a.no_obstacles})
            if method == "quick":
                q["airflow"] = dict(fan, method="quick")
                args = ["run", str(pf), "--case", case]
            else:
                q["airflow"] = dict(fan, method="simulation", flow_engine="sparta", buoyancy=buoy,
                                    turbulence="lvel" if method.startswith("lvel") else "auto")
                args = ["airflow", str(pf), "--loop", "--case", case]
            pf.write_text(json.dumps(q, indent=1))
            log = logs / f"{case}.log"
            print(f"=== {key} ({'buoyant' if buoy and method != 'quick' else 'forced'}), log {log}", flush=True)
            (out / case / "results.json").unlink(missing_ok=True)
            slot = None
            if a.slots:
                nq, nb, nf = (float(x) for x in a.need.split(","))
                need = nq if method == "quick" else nb if buoy else nf
                slot, waited = reserve(Path(a.slots), need, a.budget, case)
                if waited > 1:
                    print(f"   (waited {waited / 60:.1f} min for room for {need:g} GB within {a.budget:g} GB)", flush=True)
            try:
                code, secs = run_cell(args, log)
            finally:
                if slot is not None:
                    slot.unlink(missing_ok=True)
            if code == 0:
                rec = sim_record(json.loads((out / case / "results.json").read_text())) if method != "quick" else \
                    dict(settled=True, sources={s["ref"]: s["T_max_C"] for s in
                                                json.loads((out / case / "results.json").read_text())["sources"]})
            elif code == 3:
                rec = not_settled(log)
            else:
                rec = dict(settled=None, failed=code, tail=log.read_text(errors="replace").splitlines()[-15:])
            rec.update(U=U, method=method, buoyancy=buoy and method != "quick", seconds=secs, case=case)
            cells[key] = rec
            R.save(a.key, res)
            src = rec.get("sources")
            print(f"{key}: " + (", ".join(f"{k} {v:.2f}" for k, v in src.items()) if src else
                                f"did not settle: {rec.get('message') or rec.get('tail')}")
                  + f"  [{secs / 60:.1f} min{', ' + str(rec.get('rounds')) + ' rounds' if rec.get('rounds') else ''}]",
                  flush=True)
            for f_ in (out / case / "mesh").glob("*.vtu"):        # disk: the numbers are kept, not the fields
                if method == "quick" or a.fields == "drop":
                    f_.unlink()
            if a.fields == "drop":
                import shutil
                shutil.rmtree(out / case / "flow" / "mesh", ignore_errors=True)


if __name__ == "__main__":
    main()
