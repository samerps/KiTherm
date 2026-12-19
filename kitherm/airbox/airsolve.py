"""The air's flow: solved once (Elmer FlowSolve or flow.py with SPARTA), with
buoyancy, LVEL turbulence or in time when a steady laminar flow does not
settle.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import numpy as np

from .. import airflow as A
from .box import inlet_speed
from .config import (
    FLOW_AVG_STEPS, FLOW_CFL_LVEL, FLOW_MAX_IT_OWN, FLOW_TOL, FLOW_TOL_OWN, FlowNotSettled, SETTLE_ADVICE,
    settle_advice, SETTLE_ADVICE_LVEL, TURB_AUTO, TURB_ON, UNSTEADY_CFL, UNSTEADY_ON, UNSTEADY_PERIODS,
    WAKE_C,
)
from .tiles import FAR_FACES, flow_kinds, is_tile, tiling


def buoyant_faces(meta: dict, st: dict, names, U: float):
    """The buoyant air solve's far faces: (flow kinds, the faces held at the
    inlet temperature, the face the warm air rises to). With a fan: the
    inlet and outlet and the walls as without buoyancy (the study's check E).
    Still air: every far face open (traction-free), held at the ambient
    temperature except the face gravity points away from, where the plume
    leaves."""
    g = st.get("_gravity") or (0, 0, -1)
    ax, sg = meta["axis"], meta["sign"]
    if g[2] < 0:
        up = "top"
    else:                                       # vertical board: gravity -y
        up = ("outlet" if sg > 0 else "inlet") if ax == 1 else "y1"
    if U > 0:
        return flow_kinds(meta, st, names), [f for f in ("inlet",) if f in names], up
    kinds = {f: "open" for f in FAR_FACES if f in names}
    kinds.update({n: "wall" for n in names if is_tile(n) or n.startswith("obst_")})
    return kinds, [f for f in FAR_FACES if f in names and f != up], up


def solve_flow(m: dict, meta: dict, st: dict, out: Path, log=print) -> tuple[Path, dict, dict]:
    """Tile the air mesh and solve the flow once (Elmer FlowSolve, or our own
    with SPARTA: st["flow_engine"]), cached by (mesh, speed, engine).
    Returns (case dir, tiled mesh, summary)."""
    mt = A.retag(m, tiling(meta, float(st["tile_mm"])))
    U = inlet_speed(st, meta["box"])
    engine = st.get("flow_engine") or "elmer"
    turb = st.get("turbulence") or "auto"
    d = Path(out) / meta["key"] / (f"flow_U{U:.4g}".replace(".", "p") + ("_sparta" if engine == "sparta" else "")
                                   + (f"_{turb}" if engine == "sparta" and turb != "auto" else ""))
    summ = d / "flow.json"
    if summ.exists() and ((d / "mesh" / "flow_t0001.vtu").exists() or (d / "velocity.npy").exists()):
        log(f"flow: cached ({d.name})")
        return d, mt, json.loads(summ.read_text())
    d.mkdir(parents=True, exist_ok=True)
    if U <= 0:                  # no fan: the air at rest (heat crosses it by conduction only; no buoyancy here)
        np.save(d / "velocity.npy", np.zeros((len(mt["X"]), 3), np.float32))
        s = dict(U=0.0, seconds=0.0, nodes=len(mt["X"]), tets=len(mt["bulk"]), tiles=sum(map(is_tile, mt["boundaries"])),
                 mass_out_in=None, max_speed=0.0, iterations=0, last_change=None, last_changes=[], tol=FLOW_TOL,
                 note="air at rest: no flow solved")
        summ.write_text(json.dumps(s, indent=1))
        log("flow: no fan (0 m/s): the air at rest, no flow solved")
        return d, mt, s
    kinds = flow_kinds(meta, st, mt["boundaries"])
    if engine == "sparta":
        return d, mt, _solve_flow_own(d, mt, meta, kinds, U, log, st=st)
    A.write_mesh(mt, d / "mesh")
    # Picard only: Newton's ILU(1) stalled on a real board (see airflow.write_flow_sif).
    # Stop at a 0.2 % change: behind a tall part the wake is unsteady (shedding), so
    # a steady solve settles there and then wanders (0.06-0.5 % on the 4-layer buck DC-DC board behind L4)
    A.write_flow_sif(d, mt["boundaries"], kinds, U, float(st["T_in"]), axis=meta["axis"], sign=meta["sign"],
                     newton_after=1000, max_nl=60, tol=FLOW_TOL)
    log(f"flow: Elmer FlowSolve, {len(mt['X']):,} nodes, inlet {U:.3g} m/s ...")
    from .. import sysmem
    secs = A.run_sif(d, "flow.sif")
    v = A.read_vtu(d / "mesh" / "flow_t0001.vtu", mt["bnd_id"])
    b = mt["boundaries"]
    n = [0, 0, 0]
    n[meta["axis"]] = meta["sign"]
    q_in, q_out = A.volume_flow(v, b["inlet"], n), A.volume_flow(v, b["outlet"], n)
    sp = np.linalg.norm(v["fields"]["velocity"], axis=1)
    s = dict(U=U, seconds=round(secs, 1), nodes=len(mt["X"]), tets=len(mt["bulk"]), tiles=sum(map(is_tile, b)),
             mass_out_in=q_out / q_in if q_in else None, max_speed=float(sp.max()),
             **A.flow_iterations(d / "flow.log"), tol=FLOW_TOL,
             peak_children_bytes=sysmem.peak_children())
    log(f"flow: {secs:.0f} s, {s['iterations']} iterations (last change {s['last_change']:.1e}, stop at {FLOW_TOL:.0e}), "
        f"mass out/in {s['mass_out_in']:.5f}, max speed {s['max_speed']:.2f} m/s")
    if s["iterations"] >= 60 and (s["last_change"] or 1) > FLOW_TOL:
        _drop_flow_dir(d)
        raise FlowNotSettled(f"the airflow did not settle (Elmer FlowSolve): 60 iterations, the change still "
                             f"{100 * (s['last_change'] or 0):.2f} % (it stops at {100 * FLOW_TOL:g} %). {SETTLE_ADVICE}")
    summ.write_text(json.dumps(s, indent=1))
    return d, mt, s


def bl_thickness(meta: dict, U: float) -> float:
    """The laminar boundary layer's thickness at the board's trailing edge,
    5 sqrt(nu L / U) (m): wake-only LVEL keeps the eddy viscosity out of it."""
    L = max(float(meta.get("L") or 50.0), 1.0) * 1e-3
    return WAKE_C * 5.0 * math.sqrt(A.AIR["nu"] * L / max(U, 0.05))


PR_T = 0.9                         # the turbulent Prandtl number (the air's k_t = rho cp nu_t / Pr_t)


def air_k(flow_dir: Path | None):
    """The air's conductivity for the temperature solve: a number, or per
    node with the turbulent part when the flow was solved with LVEL
    (nut.npy next to the velocity)."""
    f = Path(flow_dir) / "nut.npy" if flow_dir else None
    if f is not None and f.exists():
        return A.AIR["k"] + A.AIR["rho"] * A.AIR["cp"] * np.load(f).astype(float) / PR_T
    return A.AIR["k"]


def unsteady_plan(mt: dict, meta: dict, st: dict, U: float, u_max: float) -> dict:
    """The time steps for a flow that sheds eddies (flow.solve unsteady):
    dt from a convective CFL at the parts' mesh size; development over half a
    flow-through of the box; the average over at least UNSTEADY_PERIODS
    shedding periods of the widest part in the air's way (Strouhal 0.2);
    probes just downstream of the three widest parts."""
    ax, sg = meta["axis"], meta["sign"]
    h = float((st.get("mesh") or {}).get("part") or 0.4) * 1e-3
    dt = UNSTEADY_CFL * h / max(u_max, U, 0.05)
    box = meta["box"]
    L = (box[ax + 3] - box[ax]) * 1e-3
    dev = max(30, int(math.ceil(0.5 * L / max(U, 0.05) / dt)))
    boxes = [b["box"] for b in (meta.get("obstacles") or [])] + [b["box"] for b in (meta.get("parts") or [])]
    cross = [k for k in range(3) if k != ax]

    def width(b):                      # the part's size across the flow (the smaller of its two)
        return min(b[k + 3] - b[k] for k in cross)
    boxes.sort(key=width, reverse=True)
    D = (width(boxes[0]) if boxes else 5.0) * 1e-3
    T = D / (0.2 * max(U, 0.05))
    blk = 10
    avg_min = blk * int(math.ceil(UNSTEADY_PERIODS * T / dt / blk))
    probes = []
    X = np.asarray(mt["X"], float)
    for b in boxes[:3]:
        c = np.array([(b[k] + b[k + 3]) / 2 for k in range(3)])
        c[ax] = (b[ax + 3] if sg > 0 else b[ax]) + sg * width(b)          # one width downstream
        probes.append(int(np.argmin(np.linalg.norm(X - c, axis=1))))
    return dict(dt=dt, dev=dev, avg_min=avg_min, avg_max=3 * avg_min, block=blk, probe=probes,
                D_mm=round(D * 1e3, 2), period_s=T)


def _solve_flow_own(d: Path, mt: dict, meta: dict, kinds: dict, U: float, log=print, st: dict | None = None) -> dict:
    """The flow with flow.py (no Elmer): velocity.npy and flow.json as for Elmer.
    st["turbulence"]: "auto" / "laminar" (the default: a flow that does not
    settle, eddies shed behind tall parts, stops the run), "lvel" or
    "lvel-wake" (opt-in turbulence: settles such flows, reads cool). The
    automatic fall-backs (TURB_ON: LVEL; UNSTEADY_ON: in time, averaged) are
    off: LVEL biased the 4-layer buck DC-DC board's own cooling by 3-4 K, and the time average did
    not settle in 371 ms of air."""
    from .. import flow as FL
    turb = (st or {}).get("turbulence") or "auto"
    log(f"flow: own solver (SPARTA), {len(mt['X']):,} nodes, inlet {U:.3g} m/s, "
        + {"lvel": "LVEL turbulence", "lvel-wake": "wake-only LVEL turbulence"}.get(turb, "laminar")
        + (f", local pseudo-time steps (CFL {FLOW_CFL_LVEL:g})" if turb in ("lvel", "lvel-wake") and FLOW_CFL_LVEL > 0 else "")
        + " ...")
    fallback = turb == "auto" and (TURB_ON or UNSTEADY_ON)
    forced = turb in ("lvel", "lvel-wake")
    delta = bl_thickness(meta, U)
    method = "steady" + ({"lvel": ", LVEL turbulence", "lvel-wake": ", wake-only LVEL turbulence"}.get(turb, ""))
    fail = None
    try:
        vel, pres, info = FL.solve(mt, kinds, U, axis=meta["axis"], sign=meta["sign"], rho=A.AIR["rho"],
                                   mu=A.AIR["mu"], tol=FLOW_TOL_OWN, max_it=FLOW_MAX_IT_OWN, avg_steps=FLOW_AVG_STEPS,
                                   stall_exit=True, stall_ratio=0.8 if forced else 0.5,     # stop early, no point in 40
                                   turbulence=turb if forced else None, delta=delta,
                                   cfl=FLOW_CFL_LVEL if forced and FLOW_CFL_LVEL > 0 else None,
                                   log=log)
        if forced:
            np.save(d / "nut.npy", np.asarray(info.pop("nut"), np.float32))
    except FL.FlowNotSettled as e_:
        # outside this block: the exception's traceback keeps the steady
        # solve's frame (its matrices, ~1.4 GB on the 4-layer buck DC-DC board) alive
        fail = (str(e_), e_.info, e_.u)
    if fail is not None:
        msg, steady_info, u_last = fail
        fail = None
        if u_last is None or not fallback:
            _drop_flow_dir(d)                         # nothing cached: a rerun solves again
            raise FlowNotSettled(f"{msg}{' (with the LVEL turbulence model)' if forced else ''}. {settle_advice(turb)}")
        lam = dict(iterations=steady_info["iterations"], seconds=steady_info["seconds"],
                   last_changes=steady_info["changes"][-5:])
        if TURB_ON:
            # eddies shed behind tall parts: a laminar steady flow does not
            # exist. LVEL's eddy viscosity (the algebraic model of electronics-
            # cooling codes) damps them, and the steady flow settles
            log(f"flow: {msg}: eddies shed behind the tall parts. Solving it again, steady, with the LVEL turbulence "
                "model (an eddy viscosity from each point's distance to the nearest wall and its speed)")
            fail2 = None
            try:
                vel, pres, info = FL.solve(mt, kinds, U, axis=meta["axis"], sign=meta["sign"], rho=A.AIR["rho"],
                                           mu=A.AIR["mu"], tol=FLOW_TOL_OWN, max_it=FLOW_MAX_IT_OWN,
                                           turbulence=TURB_AUTO, delta=delta, stall_exit=True, stall_ratio=0.8,
                                           log=log)
                # from the uniform start: from the stalled laminar flow, the
                # first LVEL steps oscillated (the 4-layer buck DC-DC board, obstacles on)
            except FL.FlowNotSettled as e_:
                fail2 = str(e_)
            if fail2 is not None:
                _drop_flow_dir(d)
                raise FlowNotSettled(f"{fail2} (with the LVEL turbulence model). {SETTLE_ADVICE_LVEL}")
            method = "steady, " + ("wake-only LVEL turbulence" if TURB_AUTO == "lvel-wake" else "LVEL turbulence")
            info["laminar_attempt"] = lam
            info["seconds"] = round(info["seconds"] + steady_info["seconds"], 1)
            np.save(d / "nut.npy", np.asarray(info.pop("nut"), np.float32))
        else:
            plan = unsteady_plan(mt, meta, st or {}, U, float(np.linalg.norm(u_last, axis=1).max()))
            n_est = plan["dev"] + plan["avg_min"]
            per = sum(g["assemble_s"] + g["factor_s"] / 5 + g["gmres_s"] for g in steady_info["gmres"][-5:]) / 5
            log(f"flow: {msg}: an unsteady wake (eddies shed behind the tall parts). Solving it in time and "
                f"averaging: steps of {1e3 * plan['dt']:.2f} ms, {plan['dev']} to develop, then at least "
                f"{plan['avg_min']} ({plan['avg_min'] * plan['dt'] / plan['period_s']:.0f} shedding periods of the "
                f"{plan['D_mm']:g} mm wide part); about {n_est * per / 60 * 0.6:.0f}-{n_est * per / 60:.0f} min")
            snap = os.environ.get("KT_FLOW_SNAPSHOTS")     # the validation: instantaneous velocities, every 5th step

            def on_iter(it, u, p, ch):
                if snap and it > plan["dev"] and it % 5 == 0:
                    Path(snap).mkdir(parents=True, exist_ok=True)
                    np.save(Path(snap) / f"u{it:04d}.npy", np.asarray(u, np.float32))
            fail2 = None
            try:
                vel, pres, info = FL.solve(mt, kinds, U, axis=meta["axis"], sign=meta["sign"], rho=A.AIR["rho"],
                                           mu=A.AIR["mu"], tol=FLOW_TOL_OWN, u0=u_last, unsteady=plan, log=log,
                                           on_iter=on_iter if snap else None)
            except FL.FlowNotSettled as e2:
                fail2 = str(e2)
            if fail2 is not None:
                _drop_flow_dir(d)
                raise FlowNotSettled(f"{fail2}. {SETTLE_ADVICE}")
            method = "time-averaged"
            info["steady_attempt"] = lam
            info["seconds"] = round(info["seconds"] + steady_info["seconds"], 1)
            info["unsteady"].update(D_mm=plan["D_mm"], period_s=plan["period_s"])
        del u_last
    np.save(d / "velocity.npy", np.asarray(vel, np.float32))
    np.save(d / "pressure.npy", np.asarray(pres, np.float32))
    b = mt["boundaries"]
    n = [0, 0, 0]
    n[meta["axis"]] = meta["sign"]
    v = dict(X=mt["X"], tri=mt["bnd"], tri_id=mt["bnd_id"], fields=dict(velocity=vel))
    q_in, q_out = A.volume_flow(v, b["inlet"], n), A.volume_flow(v, b["outlet"], n)
    s = dict(U=U, engine="sparta", method=method, unsteady=info.get("unsteady"),
             steady_attempt=info.get("steady_attempt"), laminar_attempt=info.get("laminar_attempt"),
             turbulence=info.get("turbulence"), seconds=info["seconds"], nodes=len(mt["X"]), tets=len(mt["bulk"]),
             tiles=sum(map(is_tile, b)), mass_out_in=q_out / q_in if q_in else None,
             max_speed=float(np.linalg.norm(vel, axis=1).max()), iterations=info["iterations"],
             last_change=info["last_change"], last_changes=info["changes"][-5:], tol=FLOW_TOL_OWN,
             converged=info["converged"], settled=info.get("settled"), average_change=info.get("average_change"),
             solver=info["solver"], backend=info.get("backend"), gmres_its=[g["its"] for g in info["gmres"]],
             peak_bytes=int((info.get("peak_rss_mb") or 0) * 2 ** 20))
    (d / "flow.json").write_text(json.dumps(s, indent=1))
    log(f"flow: {s['seconds']:.0f} s, {s['iterations']} iterations ({_settled_text(info)}), "
        f"mass out/in {s['mass_out_in']:.5f}, max speed {s['max_speed']:.2f} m/s")
    if s["mass_out_in"] is not None and abs(s["mass_out_in"] - 1) > 0.005:
        log(f"flow: warning: mass out/in {s['mass_out_in']:.4f}, more than 0.5 % off; the flow may not be "
            "converged (see the steps above)")
    return s


def _settled_text(info: dict) -> str:
    if info.get("turbulence"):
        t = info["turbulence"]
        return (f"{t['model']} turbulence, the eddy viscosity up to {t['nut_over_nu_max']:.0f}x the air's (median "
                f"{t['nut_over_nu_p50']:.1f}x); last change {info['last_change']:.1e}, stop at {FLOW_TOL_OWN:.0e}")
    if info.get("settled") == "time-averaged":
        u = info["unsteady"]
        f = u.get("frequency_hz")
        return (f"time-averaged over {1e3 * u['window_s']:.0f} ms" + (f", shedding at about {f:.0f} Hz" if f else "")
                + f", the halves of the average within {u['halves_diff']:.1e}; the eddies' own heat transport is left out")
    if info.get("settled") == "averaged":
        return (f"an oscillating wake: the mean of the last steps, settled to {info.get('average_change', 0):.1e}; "
                f"stop at {FLOW_TOL_OWN:.0e}")
    return f"last change {info['last_change']:.1e}, stop at {FLOW_TOL_OWN:.0e}"


def _drop_flow_dir(d: Path):
    import shutil
    shutil.rmtree(d, ignore_errors=True)
