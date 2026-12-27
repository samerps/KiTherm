"""The frozen method: the h of a finished loop case saved and solved again
in one board solve.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from .. import airflow as A, mesh_io
from .airmesh import mesh_key
from .airsolve import air_k, solve_flow
from .box import domain, inlet_speed, part_boxes
from .casemesh import _atomic_write, covered_tiles, finite, tile_case_mesh, tile_mask_r
from .config import air_bcs, settings, validate
from .tiles import tiling


def save_frozen(res: dict, st: dict, meta: dict, summary: dict, path: Path, mask_r: dict | None = None):
    """The loop's h per board tile, kept for the "frozen" method: the
    effective h each tile got, conv / (A_board (T_tile - T_in)) (results.Case
    ._airflow_faces), to apply with T_ext = T_in in later solves of the same
    box and speed. The air's own h: on a masked tile (mask_r, m2K/W) the
    board's T_tile is under the solder mask, so the mask is taken out again
    (1/h_air = 1/h - R); run_frozen puts the mask of the case it solves back
    in series. Files from before the mask was in the loop hold the air's h
    already (that loop had no mask)."""
    h = {g: d["h_W_m2K"] for g, d in (res.get("surfaces") or {}).items()
         if "@" in g and d.get("h_W_m2K") is not None}
    for g, rm in (mask_r or {}).items():
        if g in h and h[g] and rm > 0 and 1.0 / h[g] > rm:
            h[g] = 1.0 / (1.0 / h[g] - rm)
    U = inlet_speed(st, meta["box"])
    fl = summary.get("flow") or {}
    _atomic_write(path, json.dumps(dict(case=summary["case"], key=meta["key"], U=U, inlet=st["inlet"],
                                        T_in_C=float(st["T_in"]), tile_mm=float(st["tile_mm"]),
                                        rounds=summary["rounds"], converged=summary["converged"], h=h,
                                        covered=summary.get("covered") or [],
                                        # buoyancy: the flow belonged to that case's powers
                                        buoyancy=bool(summary.get("buoyancy")), flow_dir=summary.get("flow_dir"),
                                        ambient=fl.get("ambient"),
                                        flow_engine=fl.get("engine") or st.get("flow_engine") or "elmer"), indent=1))


def frozen_sources(out: Path, key: str | None = None) -> list[dict]:
    """The saved h available (frozen_<case>.json under air/), newest first;
    with key, only that air box's."""
    rows = []
    for f in sorted((Path(out) / "air").glob("*/frozen_*.json"), key=lambda p: -p.stat().st_mtime):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if key and d.get("key") != key:
            continue
        rows.append(dict(case=d.get("case"), key=d.get("key"), U=d.get("U"), inlet=d.get("inlet"),
                         rounds=d.get("rounds"), converged=d.get("converged"), buoyancy=bool(d.get("buoyancy")),
                         file=str(f)))
    return rows


def _frozen_air(proj, out, case, case_dir, model, st, meta, bt, T_in, log, fr=None):
    """One air temperature solve at the board tiles' temperatures of a saved-h
    case, for Results' air sections (the board's answer does not use it).
    From a buoyant source case: that case's own last flow."""
    from .. import fem
    from .. import airview
    from ..results import group_temperatures
    t0 = time.time()
    m = mesh_io.load_npz(out / "air" / meta["key"] / "mesh.npz")
    amb = ["inlet"]
    if fr and fr.get("flow_dir") and (out / fr["flow_dir"] / "velocity.npy").exists():
        d = out / fr["flow_dir"]
        mt = A.retag(m, tiling(meta, float(fr.get("tile_mm") or st["tile_mm"])))
        amb = fr.get("ambient") or amb
    else:                       # the source case's flow (the engine it was solved with: cached)
        st_f = dict(st, flow_engine=(fr or {}).get("flow_engine") or st.get("flow_engine") or "elmer")
        d, mt, _ = solve_flow(m, meta, st_f, out / "air", log=lambda *_: None)
    vel = airview.velocity(d, mt["bnd_id"])
    Tg = group_temperatures(out, case)
    acc = {}
    for t, (a, g, A_, c) in bt.items():
        if t in Tg:
            s_ = acc.setdefault(a, [0.0, 0.0])
            s_[0] += Tg[t] * A_
            s_[1] += A_
    b_ = mt["boundaries"]
    fixed = {b_[f]: T_in + A.K0 for f in amb if f in b_}
    for a, (sT, sA) in acc.items():
        if a in b_ and sA > 0:
            fixed[b_[a]] = sT / sA + A.K0
    T, _, _ = fem.solve_advection(mt["X"] * 1e-3, mt["bulk"], mt["bnd"], mt["bnd_id"], vel, air_k(d),
                                  A.AIR["rho"] * A.AIR["cp"], fixed, log=lambda *_: None, T_ref=T_in + A.K0)
    airview.save_field(case_dir, np.asarray(T) - A.K0, meta["key"], d, out, T_in)
    log(f"saved h: the air's temperature for the pictures ({time.time() - t0:.0f} s)")


def run_frozen(proj: dict, case: str, log=print) -> dict:
    """Forced air with the h of a finished loop case (settings "frozen_case"):
    the board solved once, each tile with its saved h and T_ext = T_in.
    Linear in power: for re-solves where only powers or materials change.
    Refused when the air box or the speed is not the one the h was found for."""
    from .. import elmer, project as P
    from .. import mask as _mask
    from ..results import Case
    from .. import model as _model
    out = P.output_dir(proj)
    mf = out / "model.json"
    m0 = json.loads(mf.read_text()) if mf.exists() else {}
    if not m0.get("elements") or m0.get("hash") != _model.geometry_hash(proj, P.board_path(proj)):
        log("saved h: the board mesh is missing or out of date; building it ...")
        _model.build(proj, log=log)
    model = json.loads(mf.read_text())
    st = settings(proj, model)
    errs = validate(st)
    if errs:
        raise ValueError("\n".join(errs))
    src = P.safe(st["frozen_case"])
    key = mesh_key(model, st)
    box, _, _, _ = domain(model, st, part_boxes(model))
    U = inlet_speed(st, box)
    f = out / "air" / key / f"frozen_{src}.json"
    if not f.exists():
        other = [r for r in frozen_sources(out) if r["case"] == src]
        if other:
            o = other[0]
            raise ValueError(f"saved h: case '{src}' found its h for {o['U']:.3g} m/s from the {o['inlet']} side with "
                             "another air box; the box, the parts or the airflow settings changed since. Run the "
                             "airflow simulation again.")
        raise ValueError(f"saved h: no airflow-simulation result for case '{src}'. Run the airflow simulation first.")
    fr = json.loads(f.read_text())
    if abs(float(fr["U"]) - U) > 1e-6 * max(U, 1e-9):
        raise ValueError(f"saved h: case '{src}' is for {fr['U']:.3g} m/s, the project now says {U:.3g} m/s. "
                         "Run the airflow simulation again.")
    meta = json.loads((out / "air" / key / "meta.json").read_text())
    T_in = float(st["T_in"])
    engine = elmer.solver_engine(None, proj)
    elmer.check_currents(proj, engine)
    log(f"saved h: solving the board case '{case}' with its own boundaries (for the mesh and the tiles) ...")
    # (without the currents' heat, which can be too much for still air; it comes in below)
    case_dir = elmer.solve(dict(proj, currents=[]), case, log=log, engine=engine)
    info = json.loads((case_dir / "model.json").read_text())
    cm = json.loads((case_dir / "case.json").read_text())
    conv = air_bcs(cm["bcs"])
    groups = sorted({g for b in conv for g in b["groups"]})
    eps_of = {g: float(b.get("emissivity") or 0.0) for b in conv for g in b["groups"]}
    bt = tile_case_mesh(case_dir, meta, float(fr.get("tile_mm") or st["tile_mm"]), groups)
    hs = fr["h"]
    by_air = {}
    for g, h in hs.items():
        by_air.setdefault(g.split("@")[0], []).append(h)
    allh = list(hs.values()) or [0.0]
    tiles, missing = {}, 0
    # the board tiles the loop found under obstacles (no air: no convection, no
    # radiation); older saved files: worked out again (tiles without saved h)
    covered = set(fr["covered"]) if "covered" in fr else covered_tiles(bt, meta, {g_.split("@")[0] for g_ in hs})
    for t, (a, g, A_, c) in bt.items():
        if t in covered:
            tiles[t] = (0.0, T_in, 0.0)
            continue
        h = hs.get(t)
        if h is None:                       # re-meshed since: the air tile's mean, else the mean of all
            missing += 1
            h = float(np.mean(by_air.get(a) or allh))
        tiles[t] = (float(h), T_in, eps_of.get(g, 0.0))
    log(f"saved h from case '{src}' ({fr.get('rounds')} rounds): {len(tiles)} board tiles"
        + (f", {missing} matched by air tile" if missing else ""))
    if fr.get("buoyancy"):
        log("saved h: the source case had buoyancy, so its flow depended on its powers; re-run the airflow "
            "simulation when the powers change a lot")
    via_k = __import__("kitherm.via_cell", fromlist=["x"]).resolve(proj, info, out, log=lambda *_: None,
                                                                         engine=engine)
    names_now = set(elmer.read_names(case_dir / "mesh")[1])
    mask_split = {g: g + "_open" for g in getattr(_mask, "SPLIT", {}) if g + "_open" in names_now} or None
    mask_op = _mask._cached_openings(proj, out) if _mask.mode(proj) == "board" else None
    precond = None if engine == "own" else cm.get("precond") or None
    t0 = time.time()
    mask_r = tile_mask_r(proj, bt, mask_op)          # the saved h is the air's: the mask in series again
    if mask_r:
        log(f"saved h: {len(mask_r)} board tiles under the solder mask (t/k in series with h)")
    elmer.write_sif(case_dir, proj, info, log=lambda *_: None, precond=precond, via_k=via_k,
                    mask_split=mask_split, mask_op=mask_op, tile_bcs=dict(tiles=tiles, replaced=groups, mask_r=mask_r))
    copper = elmer.copper_heat(proj, case_dir, info, log=lambda *_: None)
    if copper is not None:                   # the loss of the project's currents: from the start's temperatures
        copper.step(elmer.node_temperatures(case_dir))
        copper.save(case_dir)
    settled = False
    while not settled:
        ok, problem, _ = elmer._run_case(case_dir, engine, lambda *_: None, None, elmer.own_backend(proj))
        if not ok:
            raise RuntimeError(f"board solve with the saved h failed: {problem}")
        settled = copper is None or copper.step(elmer.node_temperatures(case_dir))
        if copper is not None:
            copper.save(case_dir, pictures=settled)
    cm2 = json.loads((case_dir / "case.json").read_text())
    for k_ in ("engine", "own_backend", "own_fallbacks", "own_gpu", "peak_mem", "precond", "mesh_nodes", "mesh_elements"):
        if k_ in cm and k_ not in cm2:
            cm2[k_] = cm[k_]
    (case_dir / "case.json").write_text(json.dumps(cm2, indent=1))
    o = 1 - meta["axis"]
    bx = meta["box"]
    _atomic_write(case_dir / "airflow.json", json.dumps(finite(dict(
        method="frozen", source_case=src, source_rounds=fr.get("rounds"), source_converged=fr.get("converged"),
        source_buoyancy=bool(fr.get("buoyancy")),
        settings=dict(inlet=st["inlet"], speed_m_s=U, cfm=st.get("cfm"), T_in_C=T_in, walls=st["walls"],
                      tile_mm=fr.get("tile_mm")),
        box_mm=list(bx), volume_flow_m3_s=U * (bx[o + 3] - bx[o]) * (bx[5] - bx[2]) * 1e-6,
        tiles=dict(board=len(tiles), matched_by_air_tile=missing), times=dict(board=[round(time.time() - t0, 1)]),
        mask=dict(tiles=len(mask_r), R_mm2K_W=round(1e6 * max(mask_r.values()), 1)) if mask_r else None,
        key=key)), indent=1, default=float))
    try:
        _frozen_air(proj, out, case, case_dir, model, st, meta, bt, T_in, log, fr=fr)
    except Exception as e:      # noqa: BLE001 - the picture only
        log(f"saved h: no air picture ({type(e).__name__}: {e})")
    r = Case(out, case).analyse()
    log("saved h: " + ", ".join(f"{s_['ref']} {s_['T_max_C']:.2f} C" for s_ in r["sources"])
        + f"; board energy {r['energy_error_pct']:+.3f} %")
    return dict(case=case, source=src, sources={s_["ref"]: s_["T_max_C"] for s_ in r["sources"]},
                energy_error_pct=r["energy_error_pct"])
