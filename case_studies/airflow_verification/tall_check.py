"""The tall-part check (airbox.tall_parts) on the study's boards.

    python case_studies/airflow_verification/tall_check.py <project> [<project> ...] [--runs=-x:2,-y:1.016]

For each project (its built model.json) and each inlet / speed: which heat
sources rise above the board's slow near-wall air (delta = 5 x / sqrt(Re_x))
and which parts sit in their wakes. The quick (one textbook h) method warns
for these. Results: results.json "tall_check".
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("projects", nargs="+")
    ap.add_argument("--runs", default="", help="inlet:speed pairs; default: each project's own airflow settings")
    a = ap.parse_args()
    from kitherm import airbox, project as P
    rows = []
    for pf in a.projects:
        proj = P.load(Path(pf))
        model = json.loads((P.output_dir(proj) / "model.json").read_text())
        runs = [r.split(":") for r in a.runs.split(",") if r] or [(airbox.settings(proj)["inlet"], None)]
        for inlet, U in runs:
            over = dict(inlet=inlet)
            if U:
                over.update(speed_m_s=float(U), cfm=None)
            st = airbox.settings(dict(proj, airflow=dict(proj.get("airflow") or {}, **over)))
            parts = airbox.part_boxes(model)
            t = float(model["thickness"])
            tall = airbox.tall_parts(model, st)
            tb = airbox.textbook_h(model, st)
            rows.append(dict(project=Path(pf).name, inlet=inlet, U=tb["U"], h_textbook=tb["h"],
                             heights_mm={b["ref"]: round((b["box"][5] - t) if b["box"][5] > t else -b["box"][2], 3)
                                         for b in parts}, tall=tall))
            print(f"{Path(pf).name} {inlet} {tb['U']:.3g} m/s: " +
                  ("; ".join(f"{x['ref']} {x['height_mm']:.2f} mm > {x['delta_mm']:.2f} mm, wake {', '.join(x['wake']) or '-'}"
                             for x in tall) or "nothing tall"))
    R = json.loads((HERE / "results.json").read_text())
    R["tall_check"] = rows
    (HERE / "results.json").write_text(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main()
