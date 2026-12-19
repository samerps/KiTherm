"""The airflow settings (Boundary conditions › Airflow): defaults, the tuning
constants of the flow solve, gravity, validation, and the advice when a
flow does not settle.
"""
from __future__ import annotations

import copy
import os

from .obstacles import obstacle_boxes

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
    from ..elmer import default_engine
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
        from ..settings import load_settings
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
