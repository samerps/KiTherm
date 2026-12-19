"""Parts that make no heat but stand in the air's way: their boxes and
heights (3D models, the model's name, else an estimate).
"""
from __future__ import annotations

from pathlib import Path

from .box import board_shape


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
    from .. import kicad, project as P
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
    from .. import models3d
    from ..server import estimate_height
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
    from .. import kicad, project as P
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
