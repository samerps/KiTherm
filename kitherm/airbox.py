"""Forced air around a real board (airflow phase 2): the air box, its mesh,
the tiles and the flow, from a built model (thermal_sim/model.json).

The air sees a simplified board: the board outline extruded to its
thickness (holes cut through), each heat source as its placed box (the
footprint body, or a STEP part's measured box), in a box of air with the fan
on one face. The board model itself is untouched (it keeps copper, vias, STEP
parts); the two meet through tiles (airflow.py).

    python -m kitherm airflow <project> [--mesh-only] [--case <solved case>]

See docs/AIRFLOW_PLAN.md and case_studies/airflow_verification.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import os
import time
from pathlib import Path

import numpy as np

from . import airflow as A
from . import mesh_io

AIRBOX_VERSION = 3                 # (obstacles add their boxes to the key; no bump needed)
DEFAULTS = {
    "enabled": False,
    "inlet": "-x",                 # the face the air comes in through: air flows from -x to +x
    "speed_m_s": 2.0,
    "cfm": None,                   # or a fan flow rate (ft3/min) over the inlet face
    "T_in": None,                  # None: the project's ambient
    "walls": "slip",               # side / top / bottom of the box: slip (open air) or "wall" (duct)
    "margins": {"up": None, "down": None, "side": None, "above": 20.0, "below": 10.0},   # mm; None: 1 L, 2 L, 0.5 W
    "mesh": {"near": 0.5, "part": 0.4, "far": 4.0, "wall": 0.2, "wall_d": 0.6},   # wall: surface cells on the parts (check H)
    "tile_mm": 3.0,
    # "simulation": the board <-> air loop; "quick": one textbook flat-plate h on
    # every convection face (one solve); "frozen": the h of a finished loop
    # case (frozen_case), one solve
    "method": "simulation",
    "frozen_case": None,
    # parts that make no heat but stand in the air's way (tall capacitors,
    # connectors): adiabatic, no-slip boxes in the air, from the 3D models
    # (parts.json), else the model's name, else an estimate
    "obstacles": {"enabled": True, "min_height_mm": 2.0, "exclude": []},
    # the airflow simulation with buoyancy (Boussinesq): the flow solved again
    # every round with the air's temperature; for slow fans (Ri > 0.2) and
    # still air (0 m/s). Gravity from the board's orientation (natural.py)
    "buoyancy": False,
    # who solves the flow: "sparta" (flow.py: our own assembly, SPARTA's
    # factorisations; no Elmer needed for the air; the default) or "elmer"
    # (FlowSolve). Without SciPy but with Elmer, Elmer (default_flow_engine)
    "flow_engine": "sparta",
    # the SPARTA flow's turbulence: "auto" (laminar; if it does not settle,
    # eddies behind tall parts, wake-only LVEL), "laminar" (an error then),
    # "lvel-wake" (LVEL beyond the boundary layers) or "lvel" (plain LVEL)
    "turbulence": "auto",
}
TURBULENCE = ("auto", "laminar", "lvel-wake", "lvel")
FLOW_ENGINES = ("elmer", "sparta")


class FlowNotSettled(RuntimeError):
    """The air's flow did not settle: the run stops, with no results (a last,
    unsettled iterate would give confident-looking but wrong temperatures)."""


SETTLE_ADVICE = ("No results were written. A steady laminar flow does not exist here: the air sheds eddies behind "
                 "tall parts. Try leaving the tallest obstacles out (Boundary conditions › Airflow › Parts in the "
                 "air's way), the quick method, or, with the SPARTA airflow solver, Turbulence: LVEL (Airflow; "
                 "it settles such flows but reads cool: about 5 % on a measured board).")
# the same stop with LVEL already on: the advice above would suggest what is set
SETTLE_ADVICE_LVEL = ("No results were written. Even with the LVEL turbulence model the flow did not settle: the wake "
                      "behind a tall part still moves. Try leaving the tallest obstacles out (Boundary conditions › "
                      "Airflow › Parts in the air's way), or the quick method.")


def air_bcs(bcs: list) -> list:
    """The boundary parts the air replaces: the convection ones. A fixed temperature behind interface
    layers or the solder mask is solved as a convection part (project.effective_bc, elmer.bc_parts:
    via_interface) but is still a cold plate or heatsink: it keeps its faces, as a bare fixed
    temperature does."""
    return [b for b in bcs if b["type"] == "convection" and not b.get("via_interface")]


def settle_advice(turb: str | None) -> str:
    """The advice for a flow that did not settle, by the turbulence model it ran with."""
    return SETTLE_ADVICE_LVEL if turb in ("lvel", "lvel-wake") else SETTLE_ADVICE
METHODS = ("simulation", "quick", "frozen")
CFM = 0.0004719474                 # m3/s per ft3/min
FLOW_TOL = 2.0e-3                  # the flow's nonlinear stop (relative change)
FLOW_MAX_IT_OWN = int(os.environ.get("KT_FLOW_MAX_IT") or 40)   # flow.py gives up after this many steps (the 4-layer buck DC-DC board, obstacles off: 17)
WAKE_C = float(os.environ.get("KT_WAKE_C") or 0.25)  # wake-only LVEL's cut-off, in boundary-layer thicknesses
# (TI AN-1520 Ideal, 200 / 400 LFPM: c 1 +0.5 / +0.9 %, 0.5 +0.2 / +0.2 %, 0.25 -2.1 / -2.7 %, plain LVEL -4.6 / -5.5 %;
# The 4-layer buck DC-DC board with its obstacles settled only from about 0.25 down)
TURB_AUTO = "lvel-wake"            # auto's turbulence model when the laminar flow does not settle
TURB_ON = False                     # a laminar flow that does not settle: solved again with LVEL turbulence
UNSTEADY_ON = False                 # a steady flow that does not settle: solved in time and averaged
UNSTEADY_CFL = 4.0                 # the time step: CFL at the parts' mesh size (implicit, SUPG)
UNSTEADY_PERIODS = 4               # the average covers at least this many shedding periods
FLOW_AVG_STEPS = 0                 # an oscillating wake: average this many steps (0: off; see flow.solve)
# forced LVEL: local pseudo-time steps (dt per node = CFL h / |u|) damp the
# steady Picard steps. The MHz inverter at 2 m/s (L5 13.5 mm tall, all its
# obstacles): without them the change bottomed at 2.9 % and grew to 5.2 % by
# step 39 (the user's Mac stopped at 3.6 %); with CFL 5 it fell every step to
# 1 % in 30 steps (examples/mhz_inverter/README.md). 0: off
FLOW_CFL_LVEL = float(os.environ.get("KT_FLOW_CFL_LVEL") or 5.0)
FLOW_TOL_OWN = 1.0e-2              # flow.py: the change of the velocity itself; the 4-layer buck DC-DC board: the parts within 0.09 K of a converged flow (Elmer at its FLOW_TOL: 0.17 K of its own)


def default_flow_engine() -> str:
    """The airflow solver when nothing names one: "sparta" (our own, SciPy and
    SPARTA) unless SciPy is missing and Elmer is found (then "elmer"), as
    elmer.default_engine for the board."""
    from .elmer import default_engine
    return "sparta" if default_engine() == "own" else "elmer"


def settings(proj: dict, model: dict | None = None) -> dict:
    """The project's airflow settings over the defaults; with the built
    model, also the obstacle boxes ("_obstacles", obstacle_boxes)."""
    st = copy.deepcopy(DEFAULTS)
    for k, v in (proj.get("airflow") or {}).items():
        if isinstance(v, dict) and isinstance(st.get(k), dict):
            st[k].update(v)
        else:
            st[k] = v
    if st["T_in"] is None:
        st["T_in"] = float(proj.get("ambient_C", 25.0))
    if not (proj.get("airflow") or {}).get("flow_engine"):
        # the app's choice (Settings, settings.json "flow_engine"); a project's own wins
        from .settings import load_settings
        st["flow_engine"] = load_settings().get("flow_engine") or default_flow_engine()
    st["_gravity"] = gravity(proj)
    if st.get("buoyancy") and st["_gravity"][1] < 0 and not st.get("cfm"):
        try:
            still = float(st.get("speed_m_s") or 0) <= 0
        except (TypeError, ValueError):
            still = False
        if still:
            st["inlet"] = "-y"         # a vertical board in still air: the air comes in at the bottom and rises
    if model is not None:
        try:
            st["_obstacles"] = obstacle_boxes(proj, model, st)
        except Exception:      # noqa: BLE001 - no board file, etc.: no obstacles
            st["_obstacles"] = []
    return st


def gravity(proj: dict) -> tuple:
    """The direction of gravity in the model frame: a horizontal board -z; a
    vertical one -y (the drawing's top is up: the same "board height" as the
    natural-convection correlations, natural._board_height)."""
    vertical = ((proj.get("geometry") or {}).get("orientation") or "horizontal") == "vertical"
    return (0, -1, 0) if vertical else (0, 0, -1)


def _name_height(paths) -> float | None:
    """A part's height from its KiCad 3D model's name, when the file can't be
    read: CP_Elec_10x10.5 (diameter x height), names ending in LxWxH."""
    import re
    for p in paths:
        n = Path(str(p)).stem
        m = re.search(r"(?:CP|C)_Elec_(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)", n)
        if m:
            return float(m.group(2))
        m = re.search(r"_(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(?:mm)?(?:_|$)", n)
        if m:
            return float(m.group(3))
    return None


def obstacle_boxes(proj: dict, model: dict, st: dict) -> list[dict]:
    """Footprints with a 3D model that are not heat sources and stand taller
    than obstacles.min_height_mm (2 mm: lower parts sit in the board's slow
    near-wall air), as boxes in model mm (like part_boxes), with where the
    height came from. The order is the Board step's (app.js bodyOf), so the
    air box shows what the Board view shows: a height typed in the parts
    table (parts_override: "edited"), else the 3D model (parts.json, Board
    step > Read sizes from 3D models: its box too), else the model's name,
    else the estimate."""
    ob = st.get("obstacles") or {}
    if not ob.get("enabled", True):
        return []
    from . import kicad, project as P
    board = kicad.load_board(P.board_path(proj))
    srcs = {s["ref"] for s in model.get("sources") or []}
    t = float(model["thickness"])
    cx, cy = model["frame"]["cx"], model["frame"]["cy"]
    outer, _, region = board_shape(model)
    xs, ys = [p[0] for p in outer], [p[1] for p in outer]
    bb = [min(xs), min(ys), max(xs), max(ys)]
    if region:
        bb = [max(bb[0], region[0]), max(bb[1], region[1]), min(bb[2], region[2]), min(bb[3], region[3])]
    out = []
    for f, h, src, lb in _obstacle_heights(proj, st, board, srcs):
        pts = [(bx - cx, cy - by) for bx, by in f.box_board(lb)]           # board -> model mm
        x0, x1 = min(q[0] for q in pts), max(q[0] for q in pts)
        y0, y1 = min(q[1] for q in pts), max(q[1] for q in pts)
        if x1 <= bb[0] or x0 >= bb[2] or y1 <= bb[1] or y0 >= bb[3]:
            continue                                                       # off the board / outside the region
        x0, x1, y0, y1 = max(x0, bb[0]), min(x1, bb[2]), max(y0, bb[1]), min(y1, bb[3])
        z0, z1 = (t, t + h) if f.side == "top" else (-h, 0.0)
        out.append(dict(ref=f.ref, box=(round(x0, 4), round(y0, 4), z0, round(x1, 4), round(y1, 4), round(z1, 4)),
                        height_mm=round(h, 3), source=src, side=f.side, obstacle=True))
    return out


def _obstacle_heights(proj: dict, st: dict, board, srcs=()):
    """The parts that stand in the air's way, before any placing:
    (footprint, height mm, where the height came from, footprint-local box),
    by obstacle_boxes' rules. Heat sources (the project's, and `srcs`),
    excluded parts, parts with neither a 3D model nor a typed height, and
    parts lower than obstacles.min_height_mm are left out."""
    from . import models3d
    from .server import estimate_height
    ob = st.get("obstacles") or {}
    sized = (models3d.load_parts(proj) or {}).get("parts", {})
    over = proj.get("parts_override") or {}
    srcs = set(srcs) | {s["ref"] for s in proj.get("sources") or []}
    excl = set(ob.get("exclude") or [])
    hmin = float(ob.get("min_height_mm", 2.0))
    for f in board.footprints:
        if f.ref in srcs or f.ref in excl:
            continue
        p = sized.get(f.ref) or {}
        try:
            edited = float((over.get(f.ref) or {}).get("t"))
        except (TypeError, ValueError):
            edited = None
        if p.get("w") is not None:
            h, src = float(p.get("t") or 0.0), "3D model"
            lb = (p["cx"] - p["w"] / 2, p["cy"] - p["h"] / 2, p["cx"] + p["w"] / 2, p["cy"] + p["h"] / 2)
        else:
            if not getattr(f, "models", None) and edited is None:
                continue                    # no 3D model and no typed height (mounting holes, logos): not a body
            h, src = estimate_height(f)
            lb = f.local_box()
        if edited is not None:
            h, src = edited, "edited"
        if not h or h < hmin:
            continue
        yield f, h, src, lb


def obstacle_list(proj: dict, st: dict) -> list[dict]:
    """The obstacles before the board is meshed (the Forced-air card's list):
    ref, height, where it came from and side, by obstacle_boxes' rules,
    kept to the board outline and the project's region (KiCad mm). No boxes:
    those need the built model's frame."""
    ob = st.get("obstacles") or {}
    if not ob.get("enabled", True):
        return []
    from . import kicad, project as P
    board = kicad.load_board(P.board_path(proj))
    pts = [p for poly in board.outline for p in poly]
    bb = [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]
    reg = (proj.get("geometry") or {}).get("region")
    if reg:
        bb = [max(bb[0], reg[0]), max(bb[1], reg[1]), min(bb[2], reg[2]), min(bb[3], reg[3])]
    out = []
    for f, h, src, lb in _obstacle_heights(proj, st, board):
        q = f.box_board(lb)
        x0, x1 = min(p[0] for p in q), max(p[0] for p in q)
        y0, y1 = min(p[1] for p in q), max(p[1] for p in q)
        if x1 <= bb[0] or x0 >= bb[2] or y1 <= bb[1] or y0 >= bb[3]:
            continue                                                       # off the board / outside the region
        out.append(dict(ref=f.ref, height_mm=round(h, 3), source=src, side=f.side, obstacle=True))
    return out


def validate(st: dict) -> list[str]:
    errs = []
    if (st.get("flow_engine") or "elmer") not in FLOW_ENGINES:
        errs.append(f"Airflow: flow_engine must be one of {', '.join(FLOW_ENGINES)} (got {st.get('flow_engine')!r}).")
    if (st.get("turbulence") or "auto") not in TURBULENCE:
        errs.append(f"Airflow: turbulence must be one of {', '.join(TURBULENCE)} (got {st.get('turbulence')!r}).")
    if st.get("method") not in METHODS:
        errs.append(f"Airflow: method must be one of {', '.join(METHODS)} (got {st.get('method')!r}).")
    sp0 = float(st.get("speed_m_s") or 0) if not st.get("cfm") else float(st.get("cfm") or 0)
    if st.get("enabled") and st.get("method") in ("simulation", "frozen") and sp0 <= 0 and not st.get("buoyancy"):
        errs.append("Airflow: no fan (0 m/s): without buoyancy the airflow simulation would keep the air still; "
                    "tick 'include buoyancy', or use the quick method (it equals natural convection at 0 m/s) or a "
                    "natural-convection boundary.")
    if st.get("method") == "frozen" and not st.get("frozen_case"):
        errs.append("Airflow: saved h: choose the airflow-simulation case whose h to keep.")
    if st["inlet"] not in ("-x", "+x", "-y", "+y"):
        errs.append(f"Airflow: inlet face must be -x, +x, -y or +y (got {st['inlet']!r}).")
    sp = st.get("speed_m_s")
    if not st.get("cfm") and (sp is None or not (float(sp) >= 0)):
        errs.append("Airflow: give an air speed (m/s) or a fan flow rate (CFM).")
    m = st["mesh"]
    try:
        if not (0 < float(m["near"]) <= float(m["far"])):
            errs.append("Airflow: mesh sizes need 0 < near <= far.")
        if m.get("wall") and not (0 < float(m["wall"]) < float(m["near"])):
            errs.append("Airflow: the surface cell size must be smaller than the near size.")
        if not float(m.get("part") or m["near"]) > 0:
            errs.append("Airflow: the parts' mesh size must be positive.")
        if not float(st.get("tile_mm") or 0) > 0:
            errs.append("Airflow: the tile size must be positive.")
        for k, v in (st.get("margins") or {}).items():
            if v is not None and float(v) < 0:
                errs.append(f"Airflow: the {k} margin can't be negative.")
    except (TypeError, ValueError):
        errs.append("Airflow: mesh sizes, margins and the tile size must be numbers.")
    if st["walls"] not in ("slip", "wall"):
        errs.append("Airflow: walls must be 'slip' or 'wall'.")
    return errs


# ------------------------------------------------------------------ geometry from model.json
def _area(loop):
    x = np.array([p[0] for p in loop])
    y = np.array([p[1] for p in loop])
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def board_shape(model: dict):
    """(outer loop, holes, region rectangle or None) in model mm."""
    loops = [list(map(tuple, l)) for l in model["outline"]]
    region = None
    if model.get("region"):
        r = loops.pop()                       # model.build appends the region rectangle last
        xs, ys = [p[0] for p in r], [p[1] for p in r]
        region = (min(xs), min(ys), max(xs), max(ys))
    loops.sort(key=_area, reverse=True)
    return loops[0], loops[1:], region


def part_boxes(model: dict) -> list[dict]:
    t = float(model["thickness"])
    out = []
    for s in model.get("sources") or []:
        xs = [p[0] for p in s["outline"]]
        ys = [p[1] for p in s["outline"]]
        zf = float(s["z_far"])
        z0, z1 = (t, zf) if s.get("side", "top") == "top" else (zf, 0.0)
        if z1 - z0 < 1e-6:
            continue
        out.append(dict(ref=s["ref"], box=(min(xs), min(ys), z0, max(xs), max(ys), z1)))
    return out


def flow_axis(st: dict):
    """(axis index, sign of the air velocity)."""
    ax = "xy".index(st["inlet"][1])
    return ax, (1.0 if st["inlet"][0] == "-" else -1.0)


def domain(model: dict, st: dict, boxes: list[dict]):
    """The air box (x0, y0, z0, x1, y1, z1), mm."""
    outer, _, region = board_shape(model)
    xs, ys = [p[0] for p in outer], [p[1] for p in outer]
    bx = [min(xs), min(ys), max(xs), max(ys)]
    if region:
        bx = [max(bx[0], region[0]), max(bx[1], region[1]), min(bx[2], region[2]), min(bx[3], region[3])]
    t = float(model["thickness"])
    ax, sg = flow_axis(st)
    L = bx[2 + ax] - bx[ax]                    # board length along the flow
    W = bx[3 - ax] - bx[1 - ax]
    mg = st["margins"]
    # defaults 1 L / 2 L / 0.5 W, at least 10 / 20 / 10 mm (a small board's wake
    # would otherwise still be there at the outlet)
    up = mg["up"] if mg["up"] is not None else max(L, 10.0)
    down = mg["down"] if mg["down"] is not None else max(2 * L, 20.0)
    side = mg["side"] if mg["side"] is not None else max(0.5 * W, 10.0)
    lo, hi = (up, down) if sg > 0 else (down, up)
    box = [0.0] * 6
    box[ax], box[ax + 3] = bx[ax] - lo, bx[2 + ax] + hi
    o = 1 - ax
    box[o], box[o + 3] = bx[o] - side, bx[2 + o] + side
    allb = list(boxes) + list(st.get("_obstacles") or [])
    ztop = max([t] + [b["box"][5] for b in allb])
    zbot = min([0.0] + [b["box"][2] for b in allb])
    above, below = float(mg["above"]), float(mg["below"])
    if st.get("buoyancy"):
        # room for the warm air: a plume above a horizontal board; a vertical
        # board's two faces are alike
        Lm = max(L, W)
        if (st.get("_gravity") or (0, 0, -1))[2] < 0:
            above, below = max(above, 0.8 * Lm), max(below, 0.4 * Lm)
        else:
            above = below = max(above, below, 0.5 * Lm)
    box[2] = zbot - below
    box[5] = max(t + above, ztop + 0.5 * above)
    return tuple(box), tuple(bx), L, W


def inlet_speed(st: dict, box) -> float:
    if st.get("cfm"):
        ax, _ = flow_axis(st)
        o = 1 - ax
        area = (box[o + 3] - box[o]) * (box[5] - box[2]) * 1e-6
        return float(st["cfm"]) * CFM / area
    return float(st["speed_m_s"])


# ------------------------------------------------------------------ quick method and the tall-part check
def textbook_h(model: dict, st: dict) -> dict:
    """The quick method's h: the laminar flat plate's mean over the board's
    length L along the flow, h = 0.664 Re_L^1/2 Pr^1/3 k / L (2 x the local
    h at L, airflow.flat_plate_h), with the loop's air properties. On TI
    AN-1520 this one h on every face matched the measured theta_JA within
    1.4 % (case_studies/airflow_verification, K_textbook)."""
    boxes = part_boxes(model)
    box, _, L, _ = domain(model, st, boxes)
    U = inlet_speed(st, box)
    return dict(h=float(2 * A.flat_plate_h(L * 1e-3, U)), L_mm=float(L), U=float(U), inlet=st["inlet"])


def tall_parts(model: dict, st: dict) -> list[dict]:
    """Heat sources that stick out of the board's slow near-wall air: height
    above their board face > the laminar layer thickness at their upstream
    face, delta = 5 x / sqrt(Re_x). Such a part sheds a wake; parts behind it
    (downstream, across-flow band overlapping its own widened by its height,
    same side) get much less cooling than one textbook h assumes (the 4-layer buck DC-DC board:
    L4 4.05 mm against delta 1.56 mm; Q1, Q2, U1 in its wake, 3-4 K cooler
    with one h than the loop)."""
    boxes = part_boxes(model) + list(st.get("_obstacles") or [])
    box, bb, _, _ = domain(model, st, part_boxes(model))
    U = inlet_speed(st, box)
    ax, sg = flow_axis(st)
    o = 1 - ax
    lead = bb[ax] if sg > 0 else bb[ax + 2]
    t = float(model["thickness"])
    rows = []
    for b in boxes:
        x0, x1 = b["box"][ax], b["box"][ax + 3]
        up, dn = (x0, x1) if sg > 0 else (x1, x0)
        x = max(abs(up - lead), 1.0)
        top = b["box"][5] > t - 1e-6
        hgt = (b["box"][5] - t) if top else (0.0 - b["box"][2])
        Re = U * x * 1e-3 / A.AIR["nu"]
        delta = 5.0 * x / math.sqrt(max(Re, 1e-9))
        rows.append(dict(ref=b["ref"], height_mm=float(hgt), x_mm=float(x), delta_mm=float(delta), top=top,
                         up=up, dn=dn, o0=b["box"][o], o1=b["box"][o + 3], obstacle=bool(b.get("obstacle")),
                         source=b.get("source")))
    out = []
    for r in rows:
        if r["height_mm"] <= r["delta_mm"]:
            continue
        w0, w1 = r["o0"] - r["height_mm"], r["o1"] + r["height_mm"]
        wake = [q["ref"] for q in rows if q is not r and q["top"] == r["top"] and not q["obstacle"]
                and (q["up"] - r["dn"]) * sg >= -1e-6 and q["o1"] > w0 and q["o0"] < w1]
        out.append(dict(ref=r["ref"], height_mm=r["height_mm"], delta_mm=r["delta_mm"], x_mm=r["x_mm"], wake=wake,
                        obstacle=r["obstacle"], source=r["source"]))
    return out


def quick_for(proj: dict, model: dict) -> dict | None:
    """The quick method's settings for a solve (None unless forced air is on
    with method "quick")."""
    st = settings(proj, model)
    if not st.get("enabled") or st.get("method") != "quick":
        return None
    q = textbook_h(model, st)
    try:
        q["tall"] = tall_parts(model, st)
    except Exception:      # noqa: BLE001 - the check is advice only
        q["tall"] = []
    q["T_in_C"] = float(st["T_in"])
    q["mixed"] = True
    try:
        q["Ri_30K"] = richardson_est(model, st)
    except Exception:      # noqa: BLE001
        q["Ri_30K"] = None
    return q


def richardson_est(model: dict, st: dict, dT: float = 30.0):
    """Ri = Gr / Re^2 over the board's length along the flow at a rise dT
    (30 K before any solve): above about 0.2 buoyancy is about as strong as
    the fan and the forced-only airflow simulation reads too hot (the
    low-speed sweep). None at 0 m/s."""
    boxes = part_boxes(model)
    box, _, L, _ = domain(model, st, boxes)
    U = inlet_speed(st, box)
    if U <= 0:
        return None
    return float(A.richardson(dT, L * 1e-3, U))


def apply_quick(proj: dict, h: float) -> dict:
    """A copy of the project for the quick method: every convection boundary
    becomes mixed convection, natural convection (natural.py, each surface at
    its solved temperature) blended with the fan's flat-plate h per surface,
    h = (h_N^3 + h_F^3)^(1/3) (natural.mixed): the flat-plate h at a fast fan,
    natural convection as the fan stops (the low-speed sweep: one forced h
    alone read hotter than no fan below about 0.5 m/s on the 4-layer buck DC-DC board).
    Emissivity, fixed and flux boundaries unchanged."""
    p = dict(proj)
    p["boundaries"] = []
    for b in proj.get("boundaries") or []:
        b = dict(b)
        if b.get("type") == "convection":
            b["h_mode"] = "natural"
            b["h_forced"] = float(h)
            b["h"] = float(h) or b.get("h") or 5.0
        p["boundaries"].append(b)
    return p


def mesh_key(model: dict, st: dict) -> str:
    """The air mesh depends only on what the air sees: the board's outline,
    thickness and region, the parts' boxes, and the airflow settings (not the
    copper, vias or materials: boards that differ only inside share one air
    mesh and one flow)."""
    outer, holes, region = board_shape(model)
    rnd = lambda v: round(float(v), 4)      # noqa: E731
    geom = dict(outer=[(rnd(x), rnd(y)) for x, y in outer], holes=[[(rnd(x), rnd(y)) for x, y in h] for h in holes],
                region=[rnd(x) for x in region] if region else None, t=rnd(model["thickness"]),
                parts=[(b["ref"], [rnd(x) for x in b["box"]]) for b in part_boxes(model)])
    keys = dict(v=AIRBOX_VERSION, geom=geom, inlet=st["inlet"], walls=st["walls"],
                margins=st["margins"], mesh=st["mesh"])
    if st.get("_obstacles"):
        keys["obstacles"] = [(b["ref"], [rnd(x) for x in b["box"]]) for b in st["_obstacles"]]
        keys["obstacle_mesh"] = 2           # 2: the near size on obstacles (1 used the 0.2 mm surface cells)
    if st.get("buoyancy"):                  # a larger box (domain); gravity sets it
        keys["buoyancy"] = list(st.get("_gravity") or (0, 0, -1))
    return hashlib.sha1(json.dumps(keys, sort_keys=True).encode()).hexdigest()[:12]


def _poly_face(occ, loop, z):
    pts = [occ.addPoint(x, y, z) for x, y in loop]
    lines = [occ.addLine(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    return occ.addPlaneSurface([occ.addCurveLoop(lines)])


def build_air(model: dict, st: dict, out: Path, log=print) -> tuple[dict, dict]:
    """The air mesh (mesh_io.to_elmer dict) and its meta (groups, box, parts,
    flow axis). Cached in out/<key>/."""
    from .gmsh_loader import import_gmsh
    gmsh = import_gmsh()
    key = mesh_key(model, st)
    d = Path(out) / key
    if (d / "mesh.npz").exists() and (d / "meta.json").exists():
        log(f"air mesh: cached ({d.name})")
        return mesh_io.load_npz(d / "mesh.npz"), json.loads((d / "meta.json").read_text())
    d.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    t = float(model["thickness"])
    boxes = part_boxes(model)
    box, bbx, L, W = domain(model, st, boxes)
    outer, holes, region = board_shape(model)
    ax, sg = flow_axis(st)
    ms = st["mesh"]
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("air")
        occ = gmsh.model.occ
        slab = occ.extrude([(2, _poly_face(occ, outer, 0.0))], 0, 0, t)
        slab = [x for x in slab if x[0] == 3]
        if holes:
            cut = []
            for h in holes:
                cut += [x for x in occ.extrude([(2, _poly_face(occ, h, -1.0))], 0, 0, t + 2) if x[0] == 3]
            slab, _ = occ.cut(slab, cut)
        if region:
            rb = occ.addBox(region[0], region[1], -1.0, region[2] - region[0], region[3] - region[1], t + 2)
            slab, _ = occ.intersect(slab, [(3, rb)])
        solids = list(slab)
        obst = list(st.get("_obstacles") or [])
        for b in boxes + obst:
            x0, y0, z0, x1, y1, z1 = b["box"]
            solids.append((3, occ.addBox(x0, y0, z0, x1 - x0, y1 - y0, z1 - z0)))
        air_box = occ.addBox(box[0], box[1], box[2], box[3] - box[0], box[4] - box[1], box[5] - box[2])
        air, _ = occ.cut([(3, air_box)], solids)
        occ.synchronize()
        vols = [tg for dm, tg in air if dm == 3]
        if len(vols) != 1:
            log(f"air mesh: {len(vols)} air volumes (expected 1); a part may cut the air in two")
        faces = sorted({tg for _, tg in gmsh.model.getBoundary([(3, v) for v in vols], oriented=False)})
        groups: dict[str, list] = {}
        names = {0: ("x0", "x1"), 1: ("y0", "y1"), 2: ("bottom", "top")}
        tol = 1e-6
        for f in faces:
            bb = gmsh.model.getBoundingBox(2, f)
            g = None
            for k in range(3):
                if abs(bb[k] - box[k]) < tol and abs(bb[k + 3] - box[k]) < tol:
                    g = names[k][0]
                elif abs(bb[k] - box[k + 3]) < tol and abs(bb[k + 3] - box[k + 3]) < tol:
                    g = names[k][1]
            if g is None:
                c = [(bb[i] + bb[i + 3]) / 2 for i in range(3)]
                for b in obst:
                    x0, y0, z0, x1, y1, z1 = b["box"]
                    if x0 - tol <= bb[0] and bb[3] <= x1 + tol and y0 - tol <= bb[1] and bb[4] <= y1 + tol \
                            and z0 - tol <= bb[2] and bb[5] <= z1 + tol and not (abs(bb[2] - bb[5]) < tol and
                                                                               abs(bb[2] - (t if z0 >= t - tol else 0.0)) < tol):
                        g = f"obst_{b['ref']}"
                        break
                for b in ([] if g else boxes):
                    x0, y0, z0, x1, y1, z1 = b["box"]
                    if x0 - tol <= bb[0] and bb[3] <= x1 + tol and y0 - tol <= bb[1] and bb[4] <= y1 + tol \
                            and z0 - tol <= bb[2] and bb[5] <= z1 + tol:
                        g = f"part_{b['ref']}"
                        break
                if g is None:
                    if abs(bb[2] - t) < tol and abs(bb[5] - t) < tol:
                        g = "board_top"
                    elif abs(bb[2]) < tol and abs(bb[5]) < tol:
                        g = "board_bottom"
                    else:
                        g = "board_edge"
            groups.setdefault(g, []).append(f)
        # inlet / outlet / walls by the flow axis
        lo, hi = names[ax]
        inlet, outlet = (lo, hi) if sg > 0 else (hi, lo)
        rename = {inlet: "inlet", outlet: "outlet"}
        groups = {rename.get(k, k): v for k, v in groups.items()}
        gmsh.model.addPhysicalGroup(3, vols, name="air")
        for k, v in groups.items():
            gmsh.model.addPhysicalGroup(2, v, name=k)
        # sizes: near at the board, finer at the parts, surface cells, wakes
        # obstacles take no heat: the near size bends the flow around them; the
        # finer part size and the 0.2 mm surface cells are for the heat sources
        # (with them on the obstacles the 4-layer buck DC-DC board's air went from 0.86 to 2.3 M tets)
        solid_faces = [f for k, v in groups.items() if k.startswith(("board_", "part_", "obst_")) for f in v]
        part_faces = [f for k, v in groups.items() if k.startswith("part_") for f in v]
        fld = gmsh.model.mesh.field
        fields = []

        def thresh(faces_, smin, smax, d0, d1, stop=False):
            fd = fld.add("Distance")
            fld.setNumbers(fd, "SurfacesList", faces_)
            fld.setNumber(fd, "Sampling", 200)
            th = fld.add("Threshold")
            for kk, vv in dict(InField=fd, SizeMin=smin, SizeMax=smax, DistMin=d0, DistMax=d1,
                               StopAtDistMax=1 if stop else 0).items():
                fld.setNumber(th, kk, vv)
            return th
        fields.append(thresh(solid_faces, ms["near"], ms["far"], 1.5, 15.0))
        if part_faces and ms["part"] < ms["near"]:
            fields.append(thresh(part_faces, ms["part"], ms["far"], 1.0, 12.0))
        if ms.get("wall") and part_faces:
            fields.append(thresh(part_faces, ms["wall"], ms["near"], ms.get("wall_d", 0.6),
                                 ms.get("wall_d", 0.6) + 2.0, stop=True))     # only near the faces
        for b in boxes + obst:                # the wake behind each part and obstacle (near size)
            x0, y0, z0, x1, y1, z1 = b["box"]
            bxf = fld.add("Box")
            lo_, hi_ = [x0, y0, z0], [x1, y1, z1]
            lng = max(15.0, 3 * (z1 - z0))
            if sg > 0:
                hi_[ax] += lng
            else:
                lo_[ax] -= lng
            lo_[1 - ax] -= 2
            hi_[1 - ax] += 2
            hi_[2] += 3
            for kk, vv in dict(VIn=1.5 * ms["near"], VOut=ms["far"], XMin=lo_[0], XMax=hi_[0], YMin=lo_[1],
                               YMax=hi_[1], ZMin=lo_[2], ZMax=hi_[2], Thickness=5).items():
                fld.setNumber(bxf, kk, vv)
            fields.append(bxf)
        mn = fld.add("Min")
        fld.setNumbers(mn, "FieldsList", fields)
        fld.setAsBackgroundMesh(mn)
        for o_, v_ in (("Mesh.MeshSizeExtendFromBoundary", 0), ("Mesh.MeshSizeFromPoints", 0),
                       ("Mesh.MeshSizeFromCurvature", 0), ("Mesh.MeshSizeMax", ms["far"]),
                       ("Mesh.MshFileVersion", 2.2), ("Mesh.Binary", 0)):
            gmsh.option.setNumber(o_, v_)
        gmsh.model.mesh.generate(3)
        gmsh.model.mesh.optimize("Netgen")
        gmsh.write(str(d / "air.msh"))
    finally:
        gmsh.finalize()
    m = mesh_io.to_elmer(mesh_io.read_msh(d / "air.msh"))
    meta = dict(key=key, box=box, board_bbox=bbx, L=L, W=W, thickness=t, parts=boxes, obstacles=obst, axis=ax, sign=sg,
                groups=sorted(m["boundaries"]), mesh_s=round(time.time() - t0, 1),
                nodes=len(m["X"]), tets=len(m["bulk"]))
    mesh_io.save_npz(m, d / "mesh.npz")
    (d / "meta.json").write_text(json.dumps(meta, indent=1))
    log(f"air mesh: {meta['nodes']:,} nodes, {meta['tets']:,} tets ({meta['mesh_s']:.0f} s)")
    return m, meta


# ------------------------------------------------------------------ tiles
def tiling(meta: dict, tile: float) -> dict:
    """Tile functions: the board's faces on a grid (from the board's corner),
    each part's faces one tile per face direction."""
    ox, oy = meta["board_bbox"][0], meta["board_bbox"][1]

    def grid(pre):
        return lambda c, a: np.array([f"{pre}_{i:03d}_{j:03d}" for i, j in zip(*A.grid_tile(c, tile, (ox, oy)))],
                                     object)
    tf = {"board_top": grid("bt"), "board_bottom": grid("bb"), "board_edge": grid("be")}
    for b in meta["parts"]:
        tf[f"part_{b['ref']}"] = (lambda bx, ref: (lambda c, a: np.array(
            [f"p_{ref}_{x}" for x in A.box_face(c, bx)], object)))(b["box"], b["ref"])
    return tf


def is_tile(name: str) -> bool:
    return name.split("_")[0] in ("bt", "bb", "be", "p")


def flow_kinds(meta: dict, st: dict, names) -> dict:
    """Boundary kinds for airflow.flow_bcs."""
    ax = meta["axis"]
    kinds = {"inlet": "inlet", "outlet": "outlet"}
    for g, axis in (("x0", "x"), ("x1", "x"), ("y0", "y"), ("y1", "y"), ("bottom", "z"), ("top", "z")):
        kinds[g] = "wall" if st["walls"] == "wall" else f"slip-{axis}"
    kinds.update({n: "wall" for n in names if is_tile(n) or n.startswith("obst_")})
    return kinds


FAR_FACES = ("inlet", "outlet", "x0", "x1", "y0", "y1", "bottom", "top")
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
    from . import sysmem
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
    from . import flow as FL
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
    from . import fem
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
    from . import airview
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
    from . import project as P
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
            from .results import Case
            ow = one_way(Case(out, case_name), m, meta, st, d, mt, log)
            summ["one_way"] = {k: v for k, v in ow.items() if k not in ("h", "T_tile", "q_tile")}
            (air / meta["key"] / f"one_way_{case_name}.json").write_text(json.dumps(ow, indent=1))
    (air / "summary.json").write_text(json.dumps(summ, indent=1, default=float))
    return summ


# ------------------------------------------------------------------ phase 3: the loop on the board's own mesh
def _read_case_mesh(mesh_dir: Path) -> tuple[dict, str]:
    """The case's mesh (npz of the own solver, or Elmer's text files) as
    arrays: X (mm), bulk, bnd (0-based), bnd_id, parents (1-based), names."""
    mesh_dir = Path(mesh_dir)
    if (mesh_dir / "mesh.npz").exists():
        return mesh_io.load_npz(mesh_dir / "mesh.npz"), "npz"
    from .elmer import read_names

    def ints(f, ncol):
        return np.array((mesh_dir / f).read_text().split(), dtype=np.float64 if f == "mesh.nodes" else np.int64)\
            .reshape(-1, ncol)
    nodes = ints("mesh.nodes", 5)
    el = ints("mesh.elements", 7)
    bd = ints("mesh.boundary", 8)
    bodies, bcs = read_names(mesh_dir)
    return dict(X=nodes[:, 2:5], bulk=el[:, 3:7] - 1, body=el[:, 1], bnd=bd[:, 5:8] - 1, bnd_id=bd[:, 1],
                parents=bd[:, 2:4], bodies=bodies, boundaries=bcs, _rows=bd), "text"


def _atomic_write(path: Path, text: str):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)                     # the case's files may be hard links to the shared mesh


def tile_mask_r(proj: dict, bt: dict, mask_op: dict | None) -> dict:
    """The solder mask's t/k (m2K/W) for each board tile on a masked board
    face, with the mask read from the board (mask.mode "board"): the same
    faces elmer.bc_parts puts the mask on (top/bottom copper and laminate, not
    their "_open" openings, part bodies or edges). {} without a mask."""
    from . import mask as _mask
    if _mask.mode(proj) != "board":
        return {}
    r = {}
    for t, rec in bt.items():
        side = _mask.SPLIT.get(rec[1])
        if side:
            r[t] = _mask.mask_resistance(proj, side, mask_op)
    return r


def tile_case_mesh(case_dir: Path, meta: dict, tile: float, groups: list[str]) -> dict:
    """Split the board case's boundary groups `groups` into tiles, named as
    the air's (bt_/bb_/be_i_j on the grid, p_<REF>_<dir> by the outward
    normal) plus "@<group>", so each keeps its own emissivity. Rewrites the
    case mesh's boundary ids and names (atomically). Returns {board tile:
    (air tile, original group, area mm2, centroid)}."""
    mesh_dir = Path(case_dir) / "mesh"
    m, fmt = _read_case_mesh(mesh_dir)
    inv = {v: k for k, v in m["boundaries"].items()}
    names = np.array([inv.get(int(i), "?") for i in m["bnd_id"]], dtype=object)
    sel = np.isin(names, groups)
    P = m["X"][m["bnd"][sel]]
    c = P.mean(axis=1)
    nrm = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    area = 0.5 * np.linalg.norm(nrm, axis=1)
    nrm /= np.maximum(2 * area, 1e-300)[:, None]
    par = m["bulk"][m["parents"][sel, 0] - 1]                 # the solid element each face bounds
    opp = np.array([[n for n in p if n not in t][0] for p, t in zip(par, m["bnd"][sel])])
    flip = np.einsum("ij,ij->i", nrm, c - m["X"][opp]) < 0
    nrm[flip] *= -1
    g = names[sel].astype(str)
    ox, oy = meta["board_bbox"][0], meta["board_bbox"][1]
    i, j = A.grid_tile(c, tile, (ox, oy))
    grid = np.array([f"{x:03d}_{y:03d}" for x, y in zip(i, j)], dtype=object)
    air = np.full(len(g), "", dtype=object)
    air[np.char.startswith(g, "top")] = "bt_" + grid[np.char.startswith(g, "top")]
    air[np.char.startswith(g, "bottom")] = "bb_" + grid[np.char.startswith(g, "bottom")]
    air[np.char.startswith(g, "edges")] = "be_" + grid[np.char.startswith(g, "edges")]
    for r in sorted((b["ref"] for b in meta["parts"]), key=len, reverse=True):
        s = np.char.startswith(g, f"src_{r}_") & (air == "")
        if s.any():
            nz = nrm[s, 2]
            d = np.where(nz > 0.7, "top", np.where(nz < -0.7, "bottom",
                         np.where(np.abs(nrm[s, 0]) >= np.abs(nrm[s, 1]), np.where(nrm[s, 0] > 0, "+x", "-x"),
                                  np.where(nrm[s, 1] > 0, "+y", "-y"))))
            air[s] = np.array([f"p_{r}_{x}" for x in d], dtype=object)
    left = air == ""
    if left.any():                                            # any other exposed group: by position
        air[left] = "bt_" + grid[left]
    board = np.array([f"{a}@{gg}" for a, gg in zip(air, g)], dtype=object)
    # new boundary ids: keep the others, append the tiles
    keep = {k: v for k, v in m["boundaries"].items() if k not in set(groups)}
    nxt = max(m["boundaries"].values()) + 1
    tiles = sorted(set(board.tolist()))
    ids = dict(keep, **{t: nxt + k for k, t in enumerate(tiles)})
    new_id = m["bnd_id"].copy()
    new_id[sel] = np.array([ids[t] for t in board], np.int64)
    out = {}
    for t in tiles:
        s = board == t
        out[t] = (t.split("@")[0], t.split("@")[1], float(area[s].sum()),
                  (c[s] * area[s, None]).sum(axis=0) / area[s].sum())
    # the solve saved each boundary triangle's surface id (boundary.npz), which
    # results.Case prefers over the mesh: replace it with the tiled ids, or the
    # tiles would read as their original groups
    np.savez_compressed(Path(case_dir) / "boundary.npz", surface=new_id.astype(np.int32))
    if fmt == "npz":
        m2 = dict(m, bnd_id=new_id, boundaries=ids)
        mesh_io.save_npz(m2, mesh_dir / "mesh.npz")
        mesh_io.write_names(m2, mesh_dir)
    else:
        rows = m["_rows"].copy()
        rows[:, 1] = new_id
        _atomic_write(mesh_dir / "mesh.boundary", "\n".join(" ".join(map(str, r)) for r in rows) + "\n")
        L = ["! ----- names for bodies -----"] + [f"$ {k} = {v}" for k, v in m["bodies"].items()]
        L += ["! ----- names for boundaries -----"] + [f"$ {k} = {v}" for k, v in ids.items()]
        _atomic_write(mesh_dir / "mesh.names", "\n".join(L) + "\n")
    return out


TILE_GROUPS = {"bt": "board top", "bb": "board bottom", "be": "board edges"}


def tile_group(name: str) -> str:
    """The face a tile belongs to: board top / bottom / edges, or the part
    (p_<REF>_<face> -> <REF>). Board tiles in the board mesh are named
    <air tile>@<group>."""
    a = name.split("@")[0]
    pre = a.split("_")[0]
    if pre == "p":
        return a[2:].rsplit("_", 1)[0]
    return TILE_GROUPS.get(pre, a)


def finite(o):
    """o with inf / NaN as None (JSON for the browser: the first round's
    Tmax change is inf, which JSON.parse rejects)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [finite(v) for v in o]
    return o


def case_summary(summary: dict, st: dict, meta: dict) -> dict:
    """The loop's summary as stored with the case (<case>/airflow.json): no
    per-tile data, the heat into the air per face, the outlet air rise."""
    box = meta["box"]
    ax = meta["axis"]
    o = 1 - ax
    U = inlet_speed(st, box)
    inlet_area = (box[o + 3] - box[o]) * (box[5] - box[2]) * 1e-6        # m2
    Q = U * inlet_area
    q_out = summary.get("air_heat_out_W")
    rise = (q_out / (A.AIR["rho"] * A.AIR["cp"] * Q)) if q_out is not None and Q > 0 else None
    by = {}
    for t, q in (summary.get("q_tiles") or {}).items():
        g = tile_group(t)
        by[g] = by.get(g, 0.0) + float(q)
    hist = [{k: v for k, v in h.items() if not k.startswith("Tmax_")} for h in summary.get("history") or []]
    return finite(dict(settings=dict(inlet=st["inlet"], speed_m_s=U, cfm=st.get("cfm"), T_in_C=float(st["T_in"]),
                              walls=st["walls"], tile_mm=st["tile_mm"], buoyancy=bool(st.get("buoyancy")),
                              gravity=list(st.get("_gravity") or (0, 0, -1))),
                box_mm=list(box), volume_flow_m3_s=Q, outlet_rise_K=rise, L_mm=float(meta.get("L") or 0.0),
                converged=summary["converged"], rounds=summary["rounds"], history=hist,
                engine=summary.get("engine"), air_solver=summary.get("air_solver"),
                flow=summary.get("flow"), times=summary.get("times"),
                air_heat_in_W=summary.get("air_heat_in_W"), air_heat_out_W=q_out,
                power_in_W=summary.get("power_in_W"), heat_to_air_W=by, tiles=summary.get("tiles"),
                mask=summary.get("mask"), key=meta["key"]))


def covered_tiles(bt: dict, meta: dict, have_air=None) -> set:
    """Board tiles the air cannot reach: centroid under an obstacle's
    footprint, on its side of the board, and (when have_air is given) no air
    tile of that name (partly covered tiles keep theirs; the area scaling
    then accounts for the cover)."""
    obs = meta.get("obstacles") or []
    if not obs:
        return set()
    t = float(meta["thickness"])
    out = set()
    for name, (a, g, A_, c) in bt.items():
        if have_air is not None and a in have_air:
            continue
        for b in obs:
            x0, y0, z0, x1, y1, z1 = b["box"]
            top = z0 >= t - 1e-6
            if x0 <= c[0] <= x1 and y0 <= c[1] <= y1 and ((top and c[2] > t - 0.05) or (not top and c[2] < 0.05)):
                out.add(name)
                break
    return out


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
    from . import fem
    from . import airview
    from .results import group_temperatures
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
    from . import elmer, project as P
    from . import mask as _mask
    from .results import Case
    from . import model as _model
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
    log(f"saved h: solving the board case '{case}' with its own boundaries (for the mesh and the tiles) ...")
    case_dir = elmer.solve(proj, case, log=log, engine=engine)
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
    ok, problem, _ = elmer._run_case(case_dir, engine, lambda *_: None, None, elmer.own_backend(proj))
    if not ok:
        raise RuntimeError(f"board solve with the saved h failed: {problem}")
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
    log(f"saved h: " + ", ".join(f"{s_['ref']} {s_['T_max_C']:.2f} C" for s_ in r["sources"])
        + f"; board energy {r['energy_error_pct']:+.3f} %")
    return dict(case=case, source=src, sources={s_["ref"]: s_["T_max_C"] for s_ in r["sources"]},
                energy_error_pct=r["energy_error_pct"])


def run_board_loop(proj: dict, case: str = "airflow", log=print, max_rounds=12) -> dict:
    """The board <-> air loop (_run_board_loop). A flow that does not settle
    stops it with FlowNotSettled, and the case keeps no results: not this
    run's board-only start, not an earlier run's."""
    try:
        return _run_board_loop(proj, case, log=log, max_rounds=max_rounds)
    except FlowNotSettled:
        from . import project as P
        d = P.output_dir(proj) / case
        for f in ("results.json", "airflow.json"):
            (d / f).unlink(missing_ok=True)
        raise


def _run_board_loop(proj: dict, case: str = "airflow", log=print, max_rounds=12) -> dict:
    """Forced air on the real board: the board case (its own mesh, either
    engine) and the air box coupled through tiles until they agree
    (airflow.run_loop). Writes the case's results.json and
    air/<key>/loop_<case>.json."""
    from . import elmer, fem, project as P
    from . import mask as _mask
    from .results import Case, group_temperatures
    from . import model as _model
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
    # 1. the board case with its own boundaries (still air): the mesh and a start
    log(f"airflow loop: solving the board case '{case}' with its own boundaries first ...")
    case_dir = elmer.solve(proj, case, log=log, engine=engine)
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

    def solid_solve(robin):
        t0 = time.time()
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
    from . import airview as _av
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
        from . import flow as FL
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
    from . import airview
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
