"""The air box from model.json: the board's shape, the parts' boxes, the flow
axis, the domain and the inlet speed.
"""
from __future__ import annotations

import numpy as np

CFM = 0.0004719474                 # m3/s per ft3/min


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
