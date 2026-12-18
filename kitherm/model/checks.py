"""Checks on the merged model: part tops, box sources that touch nothing,
and STEP solids left floating.
"""
from __future__ import annotations

from .. import project as P


def _faces_away(gmsh, face, vol, side) -> bool:
    """Is this face of a heat source a flat face looking away from the board
    (its outward normal along +z for a part on top, -z on the bottom)? Normal
    and point from the surface itself, inside / outside from the volume."""
    try:
        lo, hi = gmsh.model.getParametrizationBounds(2, face)
        uv = [0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1])]
        n = gmsh.model.getNormal(face, uv)
        if abs(n[2]) < 0.95:
            return False
        p = gmsh.model.getValue(2, face, uv)
        sgn = 1.0 if side == "top" else -1.0
        e = 1e-4
        below = gmsh.model.isInside(3, vol, [p[0], p[1], p[2] - sgn * e])
        above = gmsh.model.isInside(3, vol, [p[0], p[1], p[2] + sgn * e])
        return bool(below) and not above
    except Exception:          # noqa: BLE001  (a face gmsh cannot evaluate: keep the bounding-box rule)
        return False


def _check_box_sources(gmsh, owner, kinds):
    """A box heat source (body and attach) must share a face with the board
    (dielectric, copper or a via): otherwise its heat has nowhere to go and
    the solve is singular (stop here, before meshing). STEP parts have their
    own check (_drop_floating)."""
    board = {v for v, k in owner.items() if k.startswith(("diel_", "cu_", "via_"))}
    boxes = {v for v, k in owner.items() if k.startswith(("src_", "att_")) and not kinds.get(k, {}).get("solid")}
    if not boxes or not board:
        return
    adj: dict[int, set] = {v: set() for v in owner}
    for _, s in gmsh.model.getEntities(2):
        up = [v for v in gmsh.model.getAdjacencies(2, s)[0] if v in owner]
        for a in up:
            adj[a].update(x for x in up if x != a)
    seen, stack = set(board), list(board)
    while stack:
        for w in adj[stack.pop()]:
            if w not in seen:
                seen.add(w)
                stack.append(w)
    lone = sorted({kinds[owner[v]].get("ref") or owner[v] for v in boxes if v not in seen})
    if lone:
        gmsh.finalize()
        raise ValueError(f"heat source {', '.join(lone)} touches nothing that leads to the board (a gap between "
                         "its body or attach and the copper / laminate): its heat would have nowhere to go. "
                         "Check its contact (pads / whole body) and that the copper under it is in the model.")


def _drop_floating(gmsh, owner, kinds, proj, log, crossed=()):
    """Remove STEP solids that touch nothing (no shared face with the board,
    the solder or another solid that does): they cannot exchange heat with
    the model. A floating solid that makes heat is kept but reported, unless
    the region's edge cut its part away from what it touched (crossed: refs
    of parts the crop cut), which is an error: its heat would have nowhere
    to go."""
    adj: dict[int, set] = {v: set() for v in owner}
    for _, s in gmsh.model.getEntities(2):
        up, _ = gmsh.model.getAdjacencies(2, s)
        up = [v for v in up if v in owner]
        for a in up:
            for b in up:
                if a != b:
                    adj[a].add(b)
    seen = {v for v, k in owner.items() if not kinds[k].get("solid")}
    stack = list(seen)
    while stack:
        v = stack.pop()
        for w in adj[v]:
            if w not in seen:
                seen.add(w)
                stack.append(w)
    floating = [v for v in owner if v not in seen]
    if not floating:
        return
    roles = {}
    for s in proj.get("sources", []):
        bm = P.step_model(s)
        if bm:
            for r in bm["solids"]:
                roles[(s["ref"], r["id"])] = r
    drop, warn = [], []
    for v in floating:
        k = owner[v]
        r = roles.get((kinds[k]["ref"], kinds[k]["solid"]), {})
        label = f"{kinds[k]['ref']} '{kinds[k].get('solid_name')}'"
        if r.get("role") == "source" and float(r.get("power") or 0) > 0:
            warn.append(label)
        else:
            drop.append(v)
            log(f"note: {label} touches nothing else in the model (an air gap in the STEP model); left out")
    if drop:
        gmsh.model.occ.remove([(3, v) for v in drop], recursive=True)
        gmsh.model.occ.synchronize()
        for v in drop:
            owner.pop(v)
    cut = [label for label in dict.fromkeys(warn) if label.split(" ", 1)[0] in set(crossed)]
    if cut:
        gmsh.finalize()
        ref = cut[0].split(" ", 1)[0]
        raise ValueError(f"{ref} crosses the edge of the region simulated, and what is left of it inside the region "
                         f"({', '.join(cut)}) touches nothing that leads to the board: its heat has nowhere to go. "
                         "Widen the region to take in the whole part (Fit around heat sources), or move it so the "
                         "part is wholly outside (then it is left out).")
    for label in dict.fromkeys(warn):
        log(f"warning: {label} makes heat but touches nothing else in the model; its heat can only leave "
            "through a convection boundary on that part's faces")
