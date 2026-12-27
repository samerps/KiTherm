"""The board <-> air loop on the board's own mesh (the simulation method),
and the step limits of its buoyant rounds.
"""
from __future__ import annotations

import json
import os
import re
import time

import numpy as np

from .. import airflow as A
from .airmesh import build_air
from .airsolve import air_k, bl_thickness, buoyant_faces, PR_T, solve_flow
from .box import inlet_speed
from .casemesh import _atomic_write, case_summary, covered_tiles, tile_case_mesh, tile_mask_r
from .config import air_bcs, FLOW_AVG_STEPS, FLOW_TOL_OWN, FlowNotSettled, settings, settle_advice, validate
from .frozen import save_frozen
from .tiles import is_tile, tiling

# below this speed the buoyant air is solved in pseudo-time steps (still air,
# and slow fans: the 4-layer buck DC-DC board at 0.1 m/s, Ri about 5, diverged in the steady
# iterations' fourth pass; 0.25 m/s converged with them)
BUOY_STEADY_MIN = 0.3
BUOY_OWN_MAX_IT = (120, 40)     # flow.py's buoyant rounds: iterations (or pseudo-time steps), first round and later
# a buoyant round aims for FLOW_TOL_OWN (1 %), but also ends once the change
# has levelled off below this (not halved in 8 steps): near 1 % a still-air
# plume drifts slowly with some flutter, so the first dip under 1 % was
# chance (the 4-layer buck DC-DC board: 45 to over 90 steps for the same setup). A flat 2 % stop
# instead left the loop's heat mismatch wandering at 0.6-1.3 % (each round a
# different snapshot); later rounds start close and usually reach 1 %
BUOY_LEVEL_TOL = 0.02
# the final (mass-exact) solve of a buoyant round: GMRES to 1e-6 where the
# loop can finish (the tile temperatures moved < BUOY_TIGHT_DT of the rise
# since the last round), looser in the middle rounds (about half a restarted
# round's time); the loop only stops on a tight round (run_loop accept)
BUOY_POLISH_TIGHT, BUOY_TIGHT_DT = 1e-6, 0.005
BUOY_REUSE_FACTOR = os.environ.get("KT_BUOY_REUSE", "0") == "1"   # keep the air T factor between steps (+memory)
BUOY_POLISH_LOOSE = float(os.environ.get("KT_BUOY_POLISH", "1e-5"))   # 1e-4 moved the tile heats ~1 %: 7 rounds, not 3


def run_board_loop(proj: dict, case: str = "airflow", log=print, max_rounds=12) -> dict:
    """The board <-> air loop (_run_board_loop). A flow that does not settle
    stops it with FlowNotSettled, and the case keeps no results: not this
    run's board-only start, not an earlier run's."""
    try:
        return _run_board_loop(proj, case, log=log, max_rounds=max_rounds)
    except FlowNotSettled:
        from .. import project as P
        d = P.output_dir(proj) / case
        for f in ("results.json", "airflow.json"):
            (d / f).unlink(missing_ok=True)
        raise


def _run_board_loop(proj: dict, case: str = "airflow", log=print, max_rounds=12) -> dict:
    """Forced air on the real board: the board case (its own mesh, either
    engine) and the air box coupled through tiles until they agree
    (airflow.run_loop). Writes the case's results.json and
    air/<key>/loop_<case>.json."""
    from .. import elmer, fem, project as P
    from .. import mask as _mask
    from ..results import Case, group_temperatures
    from .. import model as _model
    out = P.output_dir(proj)
    mf = out / "model.json"
    m0 = json.loads(mf.read_text()) if mf.exists() else {}
    if not m0.get("elements") or m0.get("hash") != _model.geometry_hash(proj, P.board_path(proj)):
        log("airflow loop: the board mesh is missing or out of date; building it ...")
        _model.build(proj, log=log)
    model = json.loads(mf.read_text())
    st = settings(proj, model)
    errs = validate(st)
    if errs:
        raise ValueError("\n".join(errs))
    T_in = float(st["T_in"])
    air_dir = out / "air"
    m, meta = build_air(model, st, air_dir, log)
    buoy = bool(st.get("buoyancy"))
    if buoy:
        # the flow depends on the air's temperature: solved every round (in the
        # case's own folder, below), not once and cached
        mt = A.retag(m, tiling(meta, float(st["tile_mm"])))
        U_b = inlet_speed(st, meta["box"])
        fs = dict(buoyancy=True, U=U_b, engine=st.get("flow_engine") or "elmer", gravity=list(st["_gravity"]), nodes=len(mt["X"]), tets=len(mt["bulk"]),
                  tiles=sum(map(is_tile, mt["boundaries"])), rounds=[], seconds=0.0)
        d = None
        log(f"airflow loop: buoyancy on (gravity {tuple(st['_gravity'])}): the air's flow and temperature are solved "
            f"together every round ({len(mt['bulk']):,} air tets)")
    else:
        d, mt, fs = solve_flow(m, meta, st, air_dir, log)
    engine = elmer.solver_engine(None, proj)
    elmer.check_currents(proj, engine)
    # 1. the board case with its own boundaries (still air): the mesh and a start
    log(f"airflow loop: solving the board case '{case}' with its own boundaries first ...")
    # (without the currents' heat, which can be too much for still air; it comes in below)
    case_dir = elmer.solve(dict(proj, currents=[]), case, log=log, engine=engine)
    if buoy:
        import shutil
        d = case_dir / "flow"
        shutil.rmtree(d, ignore_errors=True)
        A.write_mesh(mt, d / "mesh")
    info = json.loads((case_dir / "model.json").read_text())
    cm = json.loads((case_dir / "case.json").read_text())
    fixed = {g for b in cm["bcs"] if b["type"] == "fixed" or b.get("via_interface") for g in b["groups"]}
    conv = air_bcs(cm["bcs"])
    groups = sorted({g for b in conv for g in b["groups"]})
    if fixed & {g for g in cm["boundaries"] if g.startswith(("top", "bottom", "edges", "src_"))} - set(groups):
        log("note: fixed-temperature boundaries keep their faces; only the convection faces get the air")
    eps_of = {g: float(b.get("emissivity") or 0.0) for b in conv for g in b["groups"]}
    # 2. tiles on the board's mesh
    bt = tile_case_mesh(case_dir, meta, float(st["tile_mm"]), groups)
    air_tiles = [k for k in mt["boundaries"] if is_tile(k)]
    area_air = {t: mt["_area"][t] for t in air_tiles}
    # tile centroids in the air mesh, for the nearest-tile fallbacks
    ca, aa = A.tri_geometry(mt)
    names = mt["_tri_name"]
    cen_air = {t: (ca[names == t] * aa[names == t, None]).sum(axis=0) / aa[names == t].sum() for t in air_tiles}
    at_list = list(cen_air)
    at_xyz = np.array([cen_air[t] for t in at_list])
    to_air, nearest_b = {}, 0
    covered = covered_tiles(bt, meta, cen_air)
    if covered:
        log(f"airflow loop: {len(covered)} board tiles under obstacles: no air there (insulated)")
    for t, (a, g, A_, c) in bt.items():
        if t in covered:
            continue
        if a in cen_air:
            to_air[t] = a
        else:
            to_air[t] = at_list[int(np.argmin(np.linalg.norm(at_xyz - c, axis=1)))]
            nearest_b += 1
    from_board = {}
    for t, a in to_air.items():
        from_board.setdefault(a, []).append(t)
    bt_list = [t for t in bt if t not in covered]
    bt_xyz = np.array([bt[t][3] for t in bt_list])
    nearest_a = 0
    for a in air_tiles:
        if a not in from_board:
            from_board[a] = [bt_list[int(np.argmin(np.linalg.norm(bt_xyz - cen_air[a], axis=1)))]]
            nearest_a += 1
    log(f"airflow loop: {len(bt)} board tiles, {len(air_tiles)} air tiles; {nearest_b} board tiles and "
        f"{nearest_a} air tiles matched to the nearest tile")
    # The board's faces under an air tile are larger than the tile (the real
    # part shapes against the boxes the air sees, mask openings): +8 % on the
    # 4-layer buck DC-DC board top, up to +22 % on a small part. h_f is per air-tile
    # area, so each board tile gets h_f * A_air / A_board: the board then
    # gives the air exactly the heat the air carries away.
    a_board = {}
    for t, a in to_air.items():
        a_board[a] = a_board.get(a, 0.0) + float(bt[t][2])
    scale = {a: (area_air[a] / a_board[a] if a_board.get(a, 0.0) > 0 else 1.0) for a in air_tiles}
    ra = sum(a_board.values()) / max(sum(area_air[a] for a in a_board), 1e-30)
    log(f"airflow loop: board faces {ra:.3f} x the air tiles' area; h per board tile scaled by A_air / A_board")
    via_k = __import__("kitherm.via_cell", fromlist=["x"]).resolve(proj, info, out, log=lambda *_: None,
                                                                         engine=engine)
    names_now = set(elmer.read_names(case_dir / "mesh")[1])
    mask_split = {g: g + "_open" for g in getattr(_mask, "SPLIT", {}) if g + "_open" in names_now} or None
    mask_op = _mask._cached_openings(proj, out) if _mask.mode(proj) == "board" else None
    precond = None if engine == "own" else cm.get("precond") or None
    times = dict(board=[], air=[])
    # the solder mask under the air: its t/k in series with each masked tile's
    # h (elmer.write_sif), and the air sees the mask's outer face
    mask_r = {t: r for t, r in tile_mask_r(proj, bt, mask_op).items() if t not in covered}
    if mask_r:
        log(f"airflow loop: {len(mask_r)} board tiles under the solder mask (t/k in series with the air's h)")

    # the loss of the project's currents: each round from the board temperatures of the round before
    copper = elmer.copper_heat(proj, case_dir, info, log=lambda *_: None)

    def solid_solve(robin):
        t0 = time.time()
        if copper is not None:
            copper.step(elmer.node_temperatures(case_dir), moved=True)
            copper.save(case_dir)
        tiles = {t: (robin[to_air[t]][0] * scale[to_air[t]], robin[to_air[t]][1], eps_of.get(bt[t][1], 0.0))
                 for t in bt if t not in covered}
        tiles.update({t: (0.0, T_in, 0.0) for t in covered})
        elmer.write_sif(case_dir, proj, info, log=lambda *_: None, precond=precond, via_k=via_k,
                        mask_split=mask_split, mask_op=mask_op, tile_bcs=dict(tiles=tiles, replaced=groups, mask_r=mask_r))
        ok, problem, _ = elmer._run_case(case_dir, engine, lambda *_: None, None, elmer.own_backend(proj))
        if not ok:
            raise RuntimeError(f"board solve failed in the airflow loop: {problem}")
        Tg = group_temperatures(out, case)
        hit = sum(1 for b in bt if b in Tg)
        if hit < 0.9 * len(bt):
            raise RuntimeError(f"airflow loop: only {hit} of {len(bt)} board tiles have a temperature in the result "
                               "(the case's surface ids were not updated after tiling)")
        # a masked tile's outer face (what the air touches): T_e + (T - T_e) h_eff / h,
        # the same heat through the mask and into the air
        Ts = {}
        for b in bt:
            if b not in Tg:
                continue
            rm = mask_r.get(b, 0.0)
            h, te = tiles[b][0], tiles[b][1]
            Ts[b] = te + (Tg[b] - te) / (1.0 + h * rm) if rm > 0 and h > 0 else Tg[b]
        T_air = {}
        for a in air_tiles:
            bs = [b for b in from_board[a] if b in Ts]
            w = np.array([bt[b][2] for b in bs])
            T_air[a] = float(np.dot([Ts[b] for b in bs], w) / w.sum()) if bs else T_in
        c = Case(out, case)
        met = dict(Tmax=float(c.temp.max()))
        for nm in set(c.body):
            if str(nm).startswith("src_"):
                met["Tmax_" + str(nm)[4:]] = float(c.temp[np.unique(c.T[c.body == nm])].max())
        times["board"].append(round(time.time() - t0, 1))
        return T_air, met
    cache = {}
    from .. import airview as _av
    vel0 = np.zeros((len(mt["X"]), 3)) if buoy else np.asarray(_av.velocity(d, mt["bnd_id"]), float)
    k_air = A.AIR["k"] if buoy else air_k(d)       # with the LVEL flow: the turbulent conductivity too
    v = dict(X=mt["X"], tet=mt["bulk"], tri=mt["bnd"], tri_id=np.asarray(mt["bnd_id"]), fields=dict(velocity=vel0))
    b_ = mt["boundaries"]
    last = {}
    if buoy:
        kinds_b, amb_b, up_b = buoyant_faces(meta, st, mt["boundaries"], U_b)
        fs.update(ambient=amb_b, outflow_face=up_b)
    kround = [0]
    flow_engine = st.get("flow_engine") or "elmer"

    def air_solve_buoyant(T_air):
        """One round with buoyancy: Elmer solves the air's flow and temperature
        together (the tiles at the board's temperatures; a restart from the
        last round), then the energy-conserving air solve on that velocity
        gives the tile heats (Elmer's air temperature only drives the
        buoyancy)."""
        t0 = time.time()
        kround[0] += 1
        k = kround[0]
        if flow_engine == "sparta":
            return air_solve_buoyant_own(T_air, k, t0)
        name = f"buoy{k}"
        A.write_buoyant_air_sif(d, name, b_, kinds_b, U_b, T_in, {t: T_air[t] for t in air_tiles}, amb_b,
                                axis=meta["axis"], sign=meta["sign"], gravity=st["_gravity"],
                                restart=f"buoy{k - 1}.result" if k > 1 else None,
                                **(A.still_air_options(k) if U_b < BUOY_STEADY_MIN else {}))
        secs = A.run_sif(d, f"{name}.sif")
        vt = A.read_vtu(d / "mesh" / f"{name}_t0001.vtu", mt["bnd_id"])
        vel = np.asarray(vt["fields"]["velocity"], float)
        v["fields"]["velocity"] = vel
        for f_ in list((d / "mesh").glob(f"buoy{k - 1}.*")) + list((d / "mesh").glob(f"buoy{k - 1}_t*")):
            f_.unlink(missing_ok=True)           # the last round's restart and pictures: used
        fixed_ = {b_[a]: T_in + A.K0 for a in amb_b}
        fixed_.update({b_[t]: T_air[t] + A.K0 for t in air_tiles})
        T, loads, inf = fem.solve_advection(mt["X"] * 1e-3, mt["bulk"], mt["bnd"], mt["bnd_id"], vel, A.AIR["k"],
                                            A.AIR["rho"] * A.AIR["cp"], fixed_, log=lambda *_: None, cache={},
                                            T_ref=T_in + A.K0)
        vv = dict(v, fields=dict(v["fields"], temperature=T, **{"temperature loads": loads}))
        q = A.tile_loads(vv, b_, air_tiles + amb_b)
        q_amb = sum(q.pop(a) for a in amb_b)
        last["T_air_K"] = T
        last.update(q_inlet=q_amb, heat_out=inf.get("heat_out_W"), heat_in=inf.get("heat_in_W"),
                    solver=("sparta (" + inf["backend"] + ")") if inf.get("backend") else "scipy")
        sp = np.linalg.norm(vel, axis=1)
        rr = dict(round=k, seconds=round(secs, 1), max_speed=float(sp.max()), **A.steady_passes(d / f"{name}.log"))
        fs["rounds"].append(rr)
        fs["seconds"] = round(fs["seconds"] + secs, 1)
        log(f"airflow loop: buoyant air, round {k}: Elmer {secs:.0f} s ({rr.get('passes')} passes), "
            f"max speed {sp.max():.3f} m/s")
        times["air"].append(round(time.time() - t0, 1))
        return q

    def air_solve_buoyant_own(T_air, k, t0):
        """A buoyant round with flow.py (no Elmer): the flow with the
        Boussinesq force from the air's temperature, recomputed every
        iteration (the energy-conserving air solve on that iteration's
        velocity); pseudo-time steps in still air and slow fans; a restart
        from the last round's velocity."""
        from .. import flow as FL
        fixed_ = {b_[a]: T_in + A.K0 for a in amb_b}
        fixed_.update({b_[t]: T_air[t] + A.K0 for t in air_tiles})
        X_ = mt["X"] * 1e-3
        gvec = A.G * np.asarray(st["_gravity"], float)
        beta_rho = A.AIR["rho"] * A.AIR["beta"]
        turb = st.get("turbulence") if st.get("turbulence") in ("lvel", "lvel-wake") else None

        def k_of(nut):                    # with LVEL: the turbulent conductivity per node
            return A.AIR["k"] if nut is None else A.AIR["k"] + A.AIR["rho"] * A.AIR["cp"] * nut / PR_T

        # the air's temperature every step (fem.AdvectionStepper): the pattern
        # and geometry kept, each step's matrix added straight into it
        stepper = fem.AdvectionStepper(X_, mt["bulk"], mt["bnd"], mt["bnd_id"], A.AIR["rho"] * A.AIR["cp"], fixed_,
                                       T_in + A.K0, reuse=BUOY_REUSE_FACTOR)

        def force(u, nut=None):
            T = stepper.solve(u, k_of(nut))
            return -beta_rho * (T - (T_in + A.K0))[:, None] * gvec[None, :]
        still = U_b < BUOY_STEADY_MIN
        n_max = BUOY_OWN_MAX_IT[0 if k == 1 else 1]
        # tight where the loop can finish: the tile temperatures barely moved
        prev = last.get("T_air_in")
        rise = max(max(T_air[t] for t in air_tiles) - T_in, 1e-9)
        moved = max(abs(T_air[t] - prev[t]) for t in air_tiles) / rise if prev else float("inf")
        tight = bool(last.pop("force_tight", False)) or moved < BUOY_TIGHT_DT
        last["T_air_in"] = {t: T_air[t] for t in air_tiles}
        last["tight"] = tight
        log(f"airflow loop: buoyant air (own flow, SPARTA), round {k}: "
            + (f"pseudo-time steps of {A.STILL_DT:g} s" if still else "steady iterations")
            + f", at most {n_max}; each solves the air's temperature, then the flow"
            + (" with the LVEL turbulence model" if turb else "")
            + f"; it stops when the change is below {FLOW_TOL_OWN:.0%}, or levels off below {BUOY_LEVEL_TOL:.0%}"
            + (" (the first round is the longest)" if k == 1 else " (from the last round's flow)"))

        def flog(s_):                       # the flow's own lines, per step
            sl = stepper.last
            if sl and "body force" in s_:     # how the air's temperature was solved this step
                if BUOY_REUSE_FACTOR:
                    s_ = re.sub(r"(body force [0-9.]+ s)", r"\1 (" + ("new factor" if sl["factored"]
                                else f"last factor, {sl['its']} its") + ")", s_, count=1)
            log(f"airflow loop:   round {k} {s_.strip()}")
        try:
            vel, pres, inf = FL.solve(mt, kinds_b, U_b, axis=meta["axis"], sign=meta["sign"], rho=A.AIR["rho"],
                                   mu=A.AIR["mu"], tol=FLOW_TOL_OWN, level_tol=BUOY_LEVEL_TOL, max_it=n_max,
                                   polish_rtol=BUOY_POLISH_TIGHT if tight else BUOY_POLISH_LOOSE,
                                   u0=v["fields"]["velocity"] if k > 1 else None,
                                   p0=last.get("p") if k > 1 else None, force=force,
                                   dt=A.STILL_DT if still else None, avg_steps=FLOW_AVG_STEPS,
                                   turbulence=turb, delta=bl_thickness(meta, U_b) if turb else None,
                                   stall_ratio=0.8 if turb else 0.5, log=flog)
        except FL.FlowNotSettled as e:
            raise FlowNotSettled(f"buoyant round {k}: {e}. {settle_advice(turb)}") from None
        v["fields"]["velocity"] = vel
        last["p"] = pres                  # the next round restarts from it too (not from zero pressure)
        nut = inf.pop("nut", None)
        if nut is not None:               # kept with the round's flow (saved h, Results' air)
            np.save(d / "nut.npy", np.asarray(nut, np.float32))
            last["turbulence"] = inf.get("turbulence")
        T, loads, inf2 = fem.solve_advection(X_, mt["bulk"], mt["bnd"], mt["bnd_id"], vel, k_of(nut),
                                             A.AIR["rho"] * A.AIR["cp"], fixed_, log=lambda *_: None, cache={},
                                             T_ref=T_in + A.K0)
        vv = dict(v, fields=dict(v["fields"], temperature=T, **{"temperature loads": loads}))
        q = A.tile_loads(vv, b_, air_tiles + amb_b)
        q_amb = sum(q.pop(a) for a in amb_b)
        last["T_air_K"] = T
        last.update(q_inlet=q_amb, heat_out=inf2.get("heat_out_W"), heat_in=inf2.get("heat_in_W"),
                    solver=("sparta (" + inf2["backend"] + ")") if inf2.get("backend") else "scipy")
        sp = np.linalg.norm(vel, axis=1)
        secs = time.time() - t0
        rr = dict(round=k, seconds=round(secs, 1), max_speed=float(sp.max()), engine="sparta",
                  iterations=inf["iterations"], last_change=inf["last_change"], converged=inf["converged"],
                  peak_bytes=int((inf.get("peak_rss_mb") or 0) * 2 ** 20), turbulence=inf.get("turbulence"),
                  settled=inf.get("settled"), polish_rtol=BUOY_POLISH_TIGHT if tight else BUOY_POLISH_LOOSE,
                  heat_in_W=inf2.get("heat_in_W"), heat_out_W=inf2.get("heat_out_W"),
                  body_force=dict(stepper.stats))
        fs["rounds"].append(rr)
        fs["seconds"] = round(fs["seconds"] + secs, 1)
        log(f"airflow loop: buoyant air (own flow, SPARTA), round {k}: {secs:.0f} s, {inf['iterations']} "
            f"{'pseudo-time steps' if still else 'iterations'} (last change {inf['last_change']:.1e}"
            f"{', levelled off' if inf.get('settled') == 'levelled' else ''}; final solve "
            f"{'tight' if tight else 'loose'}), "
            f"max speed {sp.max():.3f} m/s")
        times["air"].append(round(time.time() - t0, 1))
        return q

    def air_solve(T_air):
        t0 = time.time()
        fixed_ = {b_["inlet"]: T_in + A.K0, **{b_[t]: T_air[t] + A.K0 for t in air_tiles}}
        T, loads, inf = fem.solve_advection(mt["X"] * 1e-3, mt["bulk"], mt["bnd"], mt["bnd_id"],
                                            v["fields"]["velocity"], k_air, A.AIR["rho"] * A.AIR["cp"], fixed_,
                                            log=lambda *_: None, cache=cache, T_ref=T_in + A.K0)
        vv = dict(v, fields=dict(v["fields"], temperature=T, **{"temperature loads": loads}))
        q = A.tile_loads(vv, b_, air_tiles + ["inlet"])
        last["T_air_K"] = T
        last.update(q_inlet=q.pop("inlet"), heat_out=inf.get("heat_out_W"), heat_in=inf.get("heat_in_W"),
                    solver=("sparta (" + inf["backend"] + ")") if inf.get("backend") else "scipy")
        times["air"].append(round(time.time() - t0, 1))
        return q
    # 3. the loop, from the flat-plate h at each tile's distance from the leading edge
    ax, sg = meta["axis"], meta["sign"]
    lead = meta["board_bbox"][ax] if sg > 0 else meta["board_bbox"][ax + 2]
    h0 = {t: max(float(A.flat_plate_h(max(abs(cen_air[t][ax] - lead), 1.0) * 1e-3, inlet_speed(st, meta["box"]))),
                 A.AIR["k"] / 0.005, 6.0 if buoy else 0.0) for t in air_tiles}     # buoyancy: about natural convection
    t0 = time.time()
    def accept():                          # the loop stops only on a tightly solved buoyant round
        if last.get("tight", True):
            return True
        last["force_tight"] = True
        return False
    res = A.run_loop(solid_solve, air_solve_buoyant if buoy else air_solve, area_air, T_in, h0, max_rounds=max_rounds,
                     log=lambda s_: log("airflow loop: " + s_),
                     accept=accept if buoy and flow_engine == "sparta" else None)
    if buoy and last.get("turbulence"):      # the buoyant rounds' flow with LVEL (Results says so)
        fs.update(turbulence=last["turbulence"], method="steady, " + (
            "wake-only LVEL turbulence" if "wake" in last["turbulence"]["model"] else "LVEL turbulence"))
    # write_sif rewrote case.json each round: put back what elmer.solve
    # recorded about the run (the engine, SPARTA backend, memory)
    cm2 = json.loads((case_dir / "case.json").read_text())
    for k_ in ("engine", "own_backend", "own_fallbacks", "own_gpu", "peak_mem", "precond", "mesh_nodes", "mesh_elements"):
        if k_ in cm and k_ not in cm2:
            cm2[k_] = cm[k_]
    (case_dir / "case.json").write_text(json.dumps(cm2, indent=1))
    if copper is not None:
        copper.save(case_dir, pictures=True)
    r = Case(out, case).analyse()
    summary = dict(case=case, converged=res["converged"], rounds=res["rounds"], history=res["history"],
                   engine=engine, air_solver=last.get("solver"), flow=fs, times=dict(times, total=round(time.time() - t0, 1)),
                   air_heat_in_W=last.get("heat_in"), air_heat_out_W=last.get("heat_out"),
                   power_in_W=r["power_in_W"], board_energy_error_pct=r["energy_error_pct"],
                   sources={s["ref"]: dict(T_max_C=s["T_max_C"], rise_K=s["rise_K"], rth_K_per_W=s["rth_K_per_W"])
                            for s in r["sources"]},
                   tiles=dict(board=len(bt), air=len(air_tiles), nearest_board=nearest_b, nearest_air=nearest_a,
                              area_board_over_air=ra, covered=len(covered)),
                   covered=sorted(covered), buoyancy=buoy,
                   mask=dict(tiles=len(mask_r), R_mm2K_W=round(1e6 * max(mask_r.values()), 1)) if mask_r else None,
                   flow_dir=str(d.resolve().relative_to(out.resolve())) if buoy else None,
                   h_tiles=res["h_tiles"], T_tiles=res["T_tiles"], q_tiles=res["q_tiles"])
    (air_dir / meta["key"] / f"loop_{P.safe(case)}.json").write_text(json.dumps(summary, indent=1, default=float))
    # the case's own copy for Results (results.Case.analyse merges it as res["airflow"])
    _atomic_write(case_dir / "airflow.json", json.dumps(case_summary(summary, st, meta), indent=1, default=float))
    r = Case(out, case).analyse()          # results.json now carries it
    save_frozen(r, st, meta, summary, air_dir / meta["key"] / f"frozen_{P.safe(case)}.json", mask_r=mask_r)
    from .. import airview
    if buoy:                                # the last round's flow, as a cached flow would be kept
        np.save(d / "velocity.npy", np.asarray(v["fields"]["velocity"], np.float32))
        (d / "flow.json").write_text(json.dumps(fs, indent=1, default=float))
    if last.get("T_air_K") is not None:     # the air's temperature, for Results' air sections
        airview.save_field(case_dir, np.asarray(last["T_air_K"]) - A.K0, meta["key"], d, out, T_in)
        airview.velocity(d, mt["bnd_id"])
    log(f"airflow loop: {'converged' if res['converged'] else 'stopped'} in {res['rounds']} rounds; "
        + ", ".join(f"{k} {v_['T_max_C']:.2f} C" for k, v_ in summary["sources"].items())
        + f"; board energy {r['energy_error_pct']:+.2f} %")
    return summary
