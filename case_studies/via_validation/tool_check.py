"""Cross-check of the tool's 2D via cells (kitherm/via_cell.py) against
the study (axisym.py, axisym_results.json): the same cells, built by the tool,
must give the same k_cal and R_ref.

    python case_studies/via_validation/tool_check.py --work <dir in the repo>

Writes tool_check.json next to this file.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import cells  # noqa: E402
from kitherm.via_cell import ViaType, compute  # noqa: E402


def lay_from(c):
    return [(a, b, "cu" if m == "cu" else "diel", c["k_plane"] if m == "cu" else c["k_fr4"])
            for a, b, m in cells.layers(c) if m != "lid"]


def cases():
    out = {}
    for n in ("baseline", "inner_planes_4", "board_0.8", "drill_0.6"):
        c = dict(cells.BASE, **dict(cells.SWEEP)[n])
        out[n] = ViaType(c["drill"], c["plating"], 0.0, c["pitch"], 398.0, lay_from(c), (0.0, c["H"]), label=n)
    V = dict(cells.VARIANTS)
    for n, kw in (("solder_wick_60", dict(solder_fill=0.6)), ("backdrill_0.4mm", dict(backdrill=0.4, backdrill_d=0.4)),
                  ("knee_thin_15um", dict(plating_mid=0.015))):
        c = dict(cells.BASE, **V[n])
        out[n] = ViaType(0.3, 0.025, 0.0, 1.0, 398.0, lay_from(c), (0.0, 1.6), label=n, **kw)
    for n, filled in (("microvia_60um", False), ("microvia_60um_filled", True)):
        m = V[n]
        lay = [(a, b, "cu" if t == "cu" else "diel", 398.0 if t == "cu" else 0.3) for a, b, t in m["layers"]]
        out[n] = ViaType(0.1, 0.015, 398.0 if filled else 0.0, 0.4, 398.0, lay, (m["prism_span"][0], m["H"]),
                         kind="micro", taper_bottom=0.075, label=n)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    ref = json.loads((HERE / "axisym_results.json").read_text())["cases"]
    rows = {}
    for n, vt in cases().items():
        r = compute(vt, Path(a.work), base=HERE.parents[1], log=lambda s: None)
        s = ref[n]
        rows[n] = dict(k_tool=r["k_cal"], k_study=s["k_cal"], dk_pct=100 * (r["k_cal"] / s["k_cal"] - 1),
                       R_tool=r["R_ref"], R_study=s["R_ref"], dR_pct=100 * (r["R_ref"] / s["R_ref"] - 1))
        print(f"{n:22s} k {r['k_cal']:8.3f} vs {s['k_cal']:8.3f} ({rows[n]['dk_pct']:+.3f} %)   "
              f"R {r['R_ref']:8.3f} vs {s['R_ref']:8.3f} ({rows[n]['dR_pct']:+.3f} %)", flush=True)
    (HERE / "tool_check.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
