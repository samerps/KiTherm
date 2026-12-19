"""The one-way check: the air's heat with the board's temperatures fixed."""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from .. import airflow as A
from .airmesh import build_air
from .airsolve import air_k, solve_flow
from .config import settings, validate
from .tiles import is_tile


# ------------------------------------------------------------------ one-way check (board temperatures fixed)
def board_tile_temperatures(case, meta: dict, tile: float) -> tuple[dict, dict]:
    """Mean surface temperature (C) per air tile from a solved board case
    (results.Case): board faces by group and position, a part's faces by
    the direction of their outward normal (the part's real shape, e.g. a STEP
    model, against its box in the air). Returns (T per tile, area mm2 per tile)."""
    ox, oy = meta["board_bbox"][0], meta["board_bbox"][1]
    c = case.X[case.tri].mean(axis=1)
    a = case.tri_area
    n = case.tri_n
    g = case.tri_group.astype(str)
    Tm = case.temp[case.tri].mean(axis=1)
    names = np.full(len(g), "", dtype=object)
    i, j = A.grid_tile(c, tile, (ox, oy))
    grid = np.array([f"{x:03d}_{y:03d}" for x, y in zip(i, j)], dtype=object)
    top = np.char.startswith(g, "top")
    bot = np.char.startswith(g, "bottom")
    edg = g == "edges"
    names[top] = "bt_" + grid[top]
    names[bot] = "bb_" + grid[bot]
    names[edg] = "be_" + grid[edg]
    refs = sorted((b["ref"] for b in meta["parts"]), key=len, reverse=True)
    for r in refs:
        s = np.char.startswith(g, f"src_{r}_") & (names == "")
        if not s.any():
            continue
        nz = n[s, 2]
        d = np.where(nz > 0.7, "top", np.where(nz < -0.7, "bottom",
                     np.where(np.abs(n[s, 0]) >= np.abs(n[s, 1]),
                              np.where(n[s, 0] > 0, "+x", "-x"), np.where(n[s, 1] > 0, "+y", "-y"))))
        names[s] = np.array([f"p_{r}_{x}" for x in d], dtype=object)
    T, A_ = {}, {}
    for k in np.unique(names[names != ""]):
        s = names == k
        A_[k] = float(a[s].sum())
        T[k] = float((Tm[s] * a[s]).sum() / A_[k])
    return T, A_


def one_way(case, m: dict, meta: dict, st: dict, flow_dir: Path, mt: dict, log=print) -> dict:
    """The air side alone on a real board: every tile held at the solved
    board's temperature there, one air heat solve (the own solver: SPARTA,
    else SciPy), heat and h per tile, and the air's energy balance."""
    from .. import fem
    T_board, _ = board_tile_temperatures(case, meta, float(st["tile_mm"]))
    b = mt["boundaries"]
    tiles = [k for k in b if is_tile(k)]
    groups = {}
    for k, v in T_board.items():
        groups.setdefault(k.split("_")[0] + ("_" + k.split("_")[1] if k.startswith("p_") else ""), []).append(v)
    T_tile, filled = {}, 0
    for k in tiles:
        if k in T_board:
            T_tile[k] = T_board[k]
        else:                                  # no board face there (e.g. under the box edge): its group's mean
            key = k.split("_")[0] + ("_" + k.split("_")[1] if k.startswith("p_") else "")
            vals = groups.get(key) or list(T_board.values())
            T_tile[k] = float(np.mean(vals))
            filled += 1
    T_in = float(st["T_in"])
    from .. import airview
    v = dict(X=mt["X"], tri=mt["bnd"], tri_id=mt["bnd_id"], fields=dict(velocity=airview.velocity(flow_dir, mt["bnd_id"])))
    fixed = {b["inlet"]: T_in + A.K0, **{b[k]: T_tile[k] + A.K0 for k in tiles}}
    t0 = time.time()
    T, loads, info = fem.solve_advection(mt["X"] * 1e-3, mt["bulk"], mt["bnd"], mt["bnd_id"], v["fields"]["velocity"],
                                         air_k(flow_dir), A.AIR["rho"] * A.AIR["cp"], fixed, log=lambda *_: None,
                                         T_ref=T_in + A.K0)
    vv = dict(v, fields=dict(v["fields"], temperature=T, **{"temperature loads": loads}))
    q = A.tile_loads(vv, b, tiles + ["inlet"])
    q_in = q.pop("inlet")
    nrm = [0, 0, 0]
    nrm[meta["axis"]] = meta["sign"]
    q_out = info.get("heat_out_W", A.outlet_enthalpy(vv, b["outlet"], nrm, T_in))   # exact with the divergence form
    area = mt["_area"]
    h = {k: (q[k] / (area[k] * 1e-6 * (T_tile[k] - T_in)) if T_tile[k] - T_in > 0.05 else None) for k in tiles}
    per_part = {}
    for k in tiles:
        key = k.split("_")[1] if k.startswith("p_") else {"bt": "board top", "bb": "board bottom", "be": "board edges"}[k[:2]]
        per_part[key] = per_part.get(key, 0.0) + q[k]
    res = dict(case=case.name, tiles=len(tiles), tiles_without_board_face=filled, q_air_W=sum(q.values()),
               q_by_surface_W=per_part, q_outlet_W=q_out, q_inlet_W=q_in,
               air_energy_err_pct=100 * (q_out - sum(q.values()) - q_in) / max(abs(sum(q.values())), 1e-30),
               solve_s=round(time.time() - t0, 1), solver=("sparta (" + info["backend"] + ")") if info.get("backend") else "scipy",
               h=h, T_tile=T_tile, q_tile=q)
    log(f"one-way: {res['q_air_W']:.3f} W into the air at the board's temperatures "
        f"({', '.join(f'{k} {v:.3f}' for k, v in per_part.items())}); air energy {res['air_energy_err_pct']:+.1f} %; "
        f"{filled} tiles had no board face; {res['solve_s']} s ({res['solver']})")
    return res


def run(proj: dict, case_name: str | None = None, mesh_only=False, log=print) -> dict:
    """The command `python -m kitherm airflow`: air mesh, flow, and
    (with a solved case) the one-way check. Writes thermal_sim/air/summary.json."""
    from .. import project as P
    out = P.output_dir(proj)
    model = json.loads((out / "model.json").read_text())
    st = settings(proj, model)
    errs = validate(st)
    if errs:
        raise ValueError("\n".join(errs))
    air = out / "air"
    m, meta = build_air(model, st, air, log)
    summ = dict(mesh={k: meta[k] for k in ("key", "nodes", "tets", "mesh_s", "box", "groups")}, settings=st)
    if not mesh_only:
        d, mt, fs = solve_flow(m, meta, st, air, log)
        summ["flow"] = fs
        if case_name:
            from ..results import Case
            ow = one_way(Case(out, case_name), m, meta, st, d, mt, log)
            summ["one_way"] = {k: v for k, v in ow.items() if k not in ("h", "T_tile", "q_tile")}
            (air / meta["key"] / f"one_way_{case_name}.json").write_text(json.dumps(ow, indent=1))
    (air / "summary.json").write_text(json.dumps(summ, indent=1, default=float))
    return summ
