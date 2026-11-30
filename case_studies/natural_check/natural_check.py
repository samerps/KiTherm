"""Natural convection against measured still-air boards: the tool's natural h
with the small faces' own lengths (today) and with the board's h on them.

    KICAD10_3DMODEL_DIR=<3D models> python case_studies/natural_check/natural_check.py --work <scratch> [--sets an1520,lm1117,nexperia] [--jobs 3]

Per board, on one mesh (only the boundaries change):
- fixed       the example's own still-air boundaries (the h each study set
              by hand from a correlation at one temperature rise);
- nat_own     every convection boundary h_mode "natural", the board's edges
              and the parts' faces with their own orientation and length
              (natural.small_faces "own", the default);
- nat_board   the same, the edges and the parts' faces with the board top's
              h (natural.small_faces "board").
Emissivities are the example's. theta = the source's rth_K_per_W, as each
study reports it. Results: results.json next to this file.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import copy
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EX = ROOT / "case_studies"
CASES = ("fixed", "nat_own", "nat_board")


def an1520_boards():
    sys.path.insert(0, str(EX / "ti_an1520_htssop"))
    import study as S  # noqa: E402
    for b in S.BOARDS:
        q = S.load(b)
        S.surf_bc(q, b)
        q["board"] = str((S.HERE / q["board"]).resolve())
        txt = json.dumps(q)        # the STEP model's absolute path from the checkout it was made in
        for old in set(re.findall(r'"([^"]*?/case_studies/ti_an1520_htssop/tools/[^"]+\.step)"', txt)):
            txt = txt.replace(old, str(S.HERE / "tools" / Path(old).name))
        q = json.loads(txt)
        yield "AN-1520", b, q, q["reference"]["theta_ja_measured"]


def lm1117_boards():
    for n in (1, 3, 6, 9):
        d = EX / "lm1117_to252"
        q = json.loads((d / f"lm1117_to252_L{n}.thermal.json").read_text())
        q["board"] = str((d / q["board"]).resolve())
        yield "LM1117", f"L{n}", q, q["reference"]["theta_ja_measured"]


def nexperia_boards():
    sys.path.insert(0, str(EX / "nexperia_an50019"))
    import importlib
    N = importlib.import_module("study")
    if not hasattr(N, "still_air"):          # another example's study.py was imported first
        sys.modules.pop("study")
        sys.path.insert(0, str(EX / "nexperia_an50019"))
        N = importlib.import_module("study")
    d = EX / "nexperia_an50019"
    for pkg in N.PACKAGES:
        for sub in N.SUBS:
            q = json.loads((d / f"an50019_{pkg}_{sub}.thermal.json").read_text())
            q = N.still_air(q)
            q["board"] = str((d / q["board"]).resolve())
            yield "Nexperia AN50019", f"{pkg} {sub}", q, q["reference"]["measured_stillair"]


SETS = {"an1520": an1520_boards, "lm1117": lm1117_boards, "nexperia": nexperia_boards}


def run_board(work: Path, set_name: str, board: str, base: dict, measured: float) -> dict:
    tag = re.sub(r"[^A-Za-z0-9]+", "_", f"{set_name}_{board}").strip("_")
    d = work / tag
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    for case in CASES:
        q = copy.deepcopy(base)
        q["output_dir"] = str(d / "thermal_sim")
        q["case"] = case
        q.pop("airflow", None)
        if case != "fixed":
            for b in q["boundaries"]:
                if b.get("type") == "convection":
                    b["h_mode"] = "natural"
            q["natural"] = {"small_faces": "own" if case == "nat_own" else "board"}
        pf = d / f"{tag}_{case}.thermal.json"
        pf.write_text(json.dumps(q, indent=1))
        res_f = d / "thermal_sim" / case / "results.json"
        t0 = time.time()
        if not res_f.exists():
            r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(pf)], cwd=ROOT,
                               capture_output=True, text=True)
            (d / f"{case}.log").write_text(r.stdout + r.stderr)
        if not res_f.exists():
            out[case] = dict(ok=False, log=str(d / f"{case}.log"))
            continue
        r = json.loads(res_f.read_text())
        th = r["sources"][0]["rth_K_per_W"]
        cj = json.loads((d / "thermal_sim" / case / "case.json").read_text())
        out[case] = dict(ok=True, theta=th, error_pct=100 * (th / measured - 1), energy_error_pct=r["energy_error_pct"],
                         seconds=round(time.time() - t0, 1), natural_h=cj.get("natural_h"))
    rec = dict(set=set_name, board=board, measured=measured, cases=out)
    print(f"{set_name} {board}: measured {measured} | " + " | ".join(
        f"{c} {v['theta']:.2f} ({v['error_pct']:+.1f} %)" if v.get("ok") else f"{c} FAILED" for c, v in out.items()), flush=True)
    return rec


def summary(rows):
    s = {}
    for set_name in sorted({r["set"] for r in rows}) + ["all"]:
        rs = [r for r in rows if set_name in ("all", r["set"])]
        s[set_name] = {}
        for c in CASES:
            e = [r["cases"][c]["error_pct"] for r in rs if r["cases"].get(c, {}).get("ok")]
            if e:
                s[set_name][c] = dict(n=len(e), mean_pct=sum(e) / len(e), mean_abs_pct=sum(map(abs, e)) / len(e),
                                      max_abs_pct=max(map(abs, e)))
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--sets", default="an1520,lm1117,nexperia")
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    boards = [b for s in a.sets.split(",") for b in SETS[s]()]
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        rows = list(ex.map(lambda b: run_board(work, *b), boards))
    res_f = HERE / "results.json"
    R = json.loads(res_f.read_text()) if res_f.exists() else {}
    old = {(r["set"], r["board"]): r for r in R.get("rows", [])}
    old.update({(r["set"], r["board"]): r for r in rows})
    R["rows"] = list(old.values())
    R["summary"] = summary(R["rows"])
    res_f.write_text(json.dumps(R, indent=1, default=float))
    for k, v in R["summary"].items():
        print(f"{k}: " + " | ".join(f"{c} mean {x['mean_pct']:+.1f} %, |mean| {x['mean_abs_pct']:.1f} %, max {x['max_abs_pct']:.1f} %"
                                    for c, x in v.items()), flush=True)


if __name__ == "__main__":
    main()
