"""4-layer buck DC-DC board with a fan, without the airflow loop: one textbook h against the loop.

    python case_studies/airflow_verification/board4l_textbook.py --project <board project> \
        [--loop-case airflow_ui] [--still-case airnat]

The project's own board model with its convection replaced by a fixed h
from the laminar flat-plate correlation, h = 0.664 Re_L^1/2 Pr^1/3 k / L
(the mean over the length L along the flow; 2 x airflow.flat_plate_h), at
the project's airflow speed and direction (project["airflow"]):
- "one": the board's h on every face, parts included;
- "surface": each part's top and sides get h over the part's own length
  along the flow (its box in the model).
Radiation and emissivity stay as in the project. Compared with a solved
loop case and a still-air case of the same project. No measurement exists
for this board: it shows how far one h is from the loop, part by part.
Results: results.json "buck_textbook".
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
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))


def sources(out: Path, case: str) -> dict:
    f = out / case / "results.json"
    r = json.loads(f.read_text())
    return {s["ref"]: s["T_max_C"] for s in r["sources"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--loop-case", default="airflow_ui")
    ap.add_argument("--still-case", default="airnat")
    a = ap.parse_args()
    from kitherm import airbox, airflow as A, project as P
    pf = Path(a.project).resolve()
    proj = P.load(pf)
    out = P.output_dir(proj)
    model = json.loads((out / "model.json").read_text())
    st = airbox.settings(proj)
    boxes = airbox.part_boxes(model)
    box, _, L, _ = airbox.domain(model, st, boxes)
    U = airbox.inlet_speed(st, box)
    ax, _ = airbox.flow_axis(st)
    hb = float(2 * A.flat_plate_h(L * 1e-3, U))
    hp = {b["ref"]: float(2 * A.flat_plate_h((b["box"][ax + 3] - b["box"][ax]) * 1e-3, U)) for b in boxes}
    base = json.loads(pf.read_text())
    conv = [b for b in base["boundaries"] if b["type"] == "convection"]
    eps = conv[0].get("emissivity", 0.0) if conv else 0.0
    rows = {}
    for var in ("one", "surface"):
        q = copy.deepcopy(base)
        q["airflow"] = {"enabled": False}
        board = ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges"]
        if var == "one":
            q["boundaries"] = [dict(name="Textbook h", type="convection", h=hb, emissivity=eps,
                                    surfaces=board + ["sources_top", "sources_sides"])]
        else:
            q["boundaries"] = [dict(name="Textbook h, board", type="convection", h=hb, emissivity=eps, surfaces=board)] + [
                dict(name=f"Textbook h, {r}", type="convection", h=h, emissivity=eps,
                     surfaces=[f"src_{P.safe(r)}_top", f"src_{P.safe(r)}_sides"]) for r, h in hp.items()]
        case = f"tb_{var}_{U:.3g}".replace(".", "p")
        q["case"] = case
        tf = pf.with_name(pf.name.replace(".thermal.json", "_textbook.thermal.json"))
        tf.write_text(json.dumps(q, indent=1))
        t0 = time.time()
        r = subprocess.run([sys.executable, "-m", "kitherm", "run", str(tf), "--case", case], cwd=ROOT,
                           capture_output=True, text=True)
        if r.returncode or not (out / case / "results.json").exists():
            print(r.stdout[-3000:] + r.stderr[-3000:])
            sys.exit(f"{case} failed")
        res = json.loads((out / case / "results.json").read_text())
        rows[var] = dict(case=case, sources=sources(out, case), energy_error_pct=res.get("energy_error_pct"),
                         seconds=round(time.time() - t0, 1))
        print(f"{var}: h board {hb:.1f}" + ("" if var == "one" else ", parts " + ", ".join(f"{k} {v:.1f}" for k, v in hp.items()))
              + " W/m2K; " + ", ".join(f"{k} {v:.2f} C" for k, v in rows[var]["sources"].items()), flush=True)
    rec = dict(board="4-layer buck DC-DC board", speed_m_s=U, inlet=st["inlet"], L_mm=L, h_board=hb, h_parts=hp,
               T_in_C=float(st["T_in"]), textbook=rows,
               loop=dict(case=a.loop_case, sources=sources(out, a.loop_case)),
               still=dict(case=a.still_case, sources=sources(out, a.still_case)))
    R = json.loads((HERE / "results.json").read_text())
    R["buck_textbook"] = rec
    (HERE / "results.json").write_text(json.dumps(R, indent=1, default=float))
    T0 = rec["T_in_C"]
    print(f"{'part':6s} {'still':>7s} {'one h':>7s} {'own h':>7s} {'loop':>7s}   one h vs loop (rise)")
    for k, tl in rec["loop"]["sources"].items():
        t1, ts, s0 = rows["one"]["sources"][k], rows["surface"]["sources"][k], rec["still"]["sources"][k]
        print(f"{k:6s} {s0:7.2f} {t1:7.2f} {ts:7.2f} {tl:7.2f}   {t1 - tl:+.2f} K ({100 * ((t1 - T0) / (tl - T0) - 1):+.1f} %)")


if __name__ == "__main__":
    main()
