"""Check J on a real board: the air temperature in the convective form against
the energy-conserving one, on the one-way check (tiles held at a solved
board case's temperatures). Heat carried through planes behind the board,
and h per surface. Results under results.json "J" -> "board".

    python case_studies/airflow_verification/board_energy.py --project <p.thermal.json> --air <air dir> \
        --case-out <thermal_sim of a solved case> --case <case name>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from board_plots import plane_slice  # noqa: E402
from kitherm import airbox as AB, airflow as A, fem  # noqa: E402
from kitherm.results import Case  # noqa: E402


def plane_heat(v, T, x0, axis, T_in):
    """rho cp integral (T - T_in) u_axis dA over the plane X[axis] = x0 (exact for linear fields)."""
    ua = v["fields"]["velocity"][:, axis]
    P, tri, (u_, t_) = plane_slice(v["X"], v["tet"], axis, x0, [ua, T - A.K0 - T_in])
    o = [k for k in range(3) if k != axis]
    Pp = P[:, o]
    e1, e2 = Pp[tri[:, 1]] - Pp[tri[:, 0]], Pp[tri[:, 2]] - Pp[tri[:, 0]]
    a = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) * 1e-6
    ut, tt = u_[tri], t_[tri]
    return float(A.AIR["rho"] * A.AIR["cp"] * (((ut.sum(1) * tt.sum(1) + (ut * tt).sum(1)) / 12.0) * a).sum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--air", required=True)
    ap.add_argument("--case-out", required=True)
    ap.add_argument("--case", required=True)
    a = ap.parse_args()
    proj = json.loads(Path(a.project).read_text())
    model = json.loads((Path(a.project).parent / "thermal_sim" / "model.json").read_text())
    st = AB.settings(proj)
    m, meta = AB.build_air(model, st, Path(a.air), log=lambda *_: None)
    d, mt, fs = AB.solve_flow(m, meta, st, Path(a.air), log=lambda *_: None)
    c = Case(Path(a.case_out), a.case)
    Tb, _ = AB.board_tile_temperatures(c, meta, float(st["tile_mm"]))
    b = mt["boundaries"]
    tiles = [k for k in b if AB.is_tile(k)]
    Tt = {k: Tb.get(k, float(np.mean(list(Tb.values())))) for k in tiles}
    v = A.read_vtu(d / "mesh" / "flow_t0001.vtu", mt["bnd_id"])
    T_in = float(st["T_in"])
    fixed = {b["inlet"]: T_in + A.K0, **{b[k]: Tt[k] + A.K0 for k in tiles}}
    ax, sg = meta["axis"], meta["sign"]
    trail = meta["board_bbox"][ax + 2] if sg > 0 else meta["board_bbox"][ax]
    out = {}
    for cons in (False, True):
        T, L, info = fem.solve_advection(mt["X"] * 1e-3, mt["bulk"], mt["bnd"], mt["bnd_id"], v["fields"]["velocity"],
                                         A.AIR["k"], A.AIR["rho"] * A.AIR["cp"], fixed, log=lambda *_: None,
                                         conservative=cons, T_ref=T_in + A.K0)
        vv = dict(v, fields=dict(v["fields"], temperature=T, **{"temperature loads": L}))
        q = A.tile_loads(vv, b, tiles + ["inlet"])
        qin = sum(q[k] for k in tiles)
        planes = {}
        for dx in (0.5, 5, 15, 30, 60):
            x0 = trail + sg * dx
            if (meta["box"][ax] < x0 < meta["box"][ax + 3]):
                planes[dx] = plane_heat(v, T, x0, ax, T_in) * sg
        area = mt["_area"]
        h = {k: (q[k] / (area[k] * 1e-6 * (Tt[k] - T_in)) if Tt[k] - T_in > 0.05 else None) for k in tiles}
        by = {}
        for k in tiles:
            key = k.split("_")[1] if k.startswith("p_") else {"bt": "board top", "bb": "board bottom",
                                                              "be": "board edges"}[k[:2]]
            by[key] = by.get(key, 0.0) + q[k]
        out["cons" if cons else "conv"] = dict(q_in_W=qin, planes_W=planes, q_by_surface_W=by, h=h,
                                               exact_out_in=(info.get("heat_out_W"), info.get("heat_in_W")))
        print(("conservative" if cons else "convective  "), f"q in {qin:.3f} W;",
              ", ".join(f"{k} mm: {v_:.3f} W ({100 * (v_ - qin) / qin:+.1f} %)" for k, v_ in planes.items()), flush=True)
    hc, hn = out["cons"]["h"], out["conv"]["h"]
    parts = sorted({k.split("_")[1] for k in tiles if k.startswith("p_")})
    chg = {}
    for p in parts:
        ks = [k for k in tiles if k.startswith(f"p_{p}_") and hc[k] and hn[k]]
        w = np.array([mt["_area"][k] for k in ks])
        chg[p] = float(100 * (np.dot([hc[k] for k in ks], w) / np.dot([hn[k] for k in ks], w) - 1)) if ks else None
    out["h_change_pct_by_part"] = chg
    print("h change (conservative vs convective), area-weighted per part:",
          ", ".join(f"{k} {v_:+.1f} %" for k, v_ in chg.items() if v_ is not None))
    R = json.loads((HERE / "results.json").read_text())
    R.setdefault("J", {})["board"] = {k: v_ for k, v_ in out.items()} | dict(board="4-layer buck DC-DC board", case=a.case)
    A.save_json(HERE / "results.json", R)


if __name__ == "__main__":
    main()
