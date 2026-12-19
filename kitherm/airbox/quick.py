"""The quick method (one textbook flat-plate h) and the tall-part check."""
from __future__ import annotations

import math

from .. import airflow as A
from .box import domain, flow_axis, inlet_speed, part_boxes
from .config import settings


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
