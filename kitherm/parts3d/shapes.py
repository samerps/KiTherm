"""Importing a STEP model into Gmsh and splitting its solids (by colour and
by the user's split).
"""
from __future__ import annotations

import math
from pathlib import Path

from .die import add_die


# ---------------------------------------------------------------- import + split
def _hex(rgb) -> str:
    return "%02x%02x%02x" % tuple(int(c) for c in rgb[:3])


def colour_name(rgb) -> str:
    """black / grey / silver / copper (orange, brown) / gold / red / green /
    blue / coloured, from hue, saturation and value."""
    import colorsys
    r, g, b = [c / 255 for c in rgb[:3]]
    h, sat, v = colorsys.rgb_to_hsv(r, g, b)
    h *= 360
    if v < 0.25:
        return "black"
    if sat < 0.15:
        return "silver" if v > 0.6 else "grey"
    if h < 10 or h >= 340:
        return "red"
    if h < 38:
        return "copper" if v > 0.35 else "brown"
    if h < 65:
        return "gold"
    if h < 170:
        return "green"
    if h < 260:
        return "blue"
    return "coloured"


def colour_groups(gmsh, vol: int):
    """{hex: dict(rgb, faces, area)} of a solid's faces (colour as read from
    the STEP file; uncoloured faces inherit the solid's colour)."""
    vc = gmsh.model.getColor(3, vol)
    out = {}
    for _, f in gmsh.model.getBoundary([(3, vol)], oriented=False, combined=False):
        c = gmsh.model.getColor(2, f)
        if c == (0, 0, 255, 0) or not c[3]:
            c = vc
        h = _hex(c)
        g = out.setdefault(h, dict(rgb=list(c[:3]), faces=[], area=0.0))
        g["faces"].append(f)
        g["area"] += gmsh.model.occ.getMass(2, f)
    return out


def _patches(gmsh, faces):
    """Connected patches (sharing an edge) of a set of faces."""
    faces = list(faces)
    edges = {f: {abs(c) for _, c in gmsh.model.getBoundary([(2, f)], oriented=False, combined=False)}
             for f in faces}
    parent = {f: f for f in faces}

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    by_edge = {}
    for f, es in edges.items():
        for e in es:
            if e in by_edge:
                parent[root(f)] = root(by_edge[e])
            else:
                by_edge[e] = f
    out = {}
    for f in faces:
        out.setdefault(root(f), []).append(f)
    return list(out.values())


def load_shapes(gmsh, path: Path, split: dict | None = None, heal: float = 0.0, log=None):
    """Import a STEP file into the current Gmsh model (after the entities
    already there) and return its rows:

        [dict(id, name, rgb, vols=[volume tags], src_solid, split_colour)]

    ``split`` = {"<solid index>": ["rrggbb", ...]} splits those colours off
    that solid (see the module docstring)."""
    occ = gmsh.model.occ
    gmsh.option.setNumber("Geometry.OCCImportLabels", 1)
    ents = occ.importShapes(str(path), highestDimOnly=True)
    occ.synchronize()
    vols = [t for d, t in ents if d == 3]
    if not vols:
        # some exporters write closed shells only: make solids from them
        shells = [t for d, t in ents if d == 2]
        if shells:
            try:
                h = occ.healShapes([(2, t) for t in shells], makeSolids=True)
                occ.synchronize()
                vols = [t for d, t in h if d == 3]
            except Exception:       # noqa: BLE001
                vols = []
    if not vols:
        raise ValueError(f"{path.name} contains no solids")
    if heal > 0:
        try:
            h = occ.healShapes([(3, v) for v in vols], tolerance=heal, fixDegenerated=True,
                               fixSmallEdges=True, fixSmallFaces=True, sewFaces=True, makeSolids=True)
            occ.synchronize()
            healed = [t for d, t in h if d == 3]
            if len(healed) == len(vols):
                vols = healed
        except Exception as e:      # noqa: BLE001
            if log:
                log(f"note: healing {path.name} failed ({e}); using it as it is")
    rows = []
    split = split or {}
    for i, v in enumerate(vols, 1):
        name = gmsh.model.getEntityName(3, v) or ""
        name = name.rstrip("/").split("/")[-1] or f"solid {i}"
        vc = gmsh.model.getColor(3, v)
        cols = colour_groups(gmsh, v)
        want = [c for c in split.get(str(i), []) if c in cols]
        if not want:
            dom = max(cols.values(), key=lambda g: g["area"])["rgb"] if cols else list(vc[:3])
            rows.append(dict(id=f"s{i}", name=name, rgb=dom, vols=[v],
                             src_solid=i, split_colour=None))
            continue
        # boxes around each connected patch of a split colour
        tools, owner = [], []
        bb = gmsh.model.getBoundingBox(3, v)
        diag = math.dist(bb[:3], bb[3:])
        for c in want:
            for patch in _patches(gmsh, cols[c]["faces"]):
                lo, hi = [math.inf] * 3, [-math.inf] * 3
                for f in patch:
                    b = gmsh.model.getBoundingBox(2, f)
                    for k in range(3):
                        lo[k] = min(lo[k], b[k])
                        hi[k] = max(hi[k], b[k + 3])
                pad = 1e-4 * diag
                for k in range(3):        # flat patch (a pad seen only from below): give it depth
                    if hi[k] - lo[k] < 1e-3 * diag:
                        lo[k] -= 0.02 * diag
                        hi[k] += 0.02 * diag
                    lo[k] -= pad
                    hi[k] += pad
                tools.append(occ.addBox(lo[0], lo[1], lo[2], hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]))
                owner.append(c)
        res, mp = occ.fragment([(3, v)], [(3, t) for t in tools])
        occ.synchronize()
        solid_pieces = {t for d, t in mp[0] if d == 3}
        assigned = {}
        for j, c in enumerate(owner):
            for d, t in mp[j + 1]:
                if d == 3 and t in solid_pieces and t not in assigned:
                    assigned[t] = c
        extra = {t for m in mp[1:] for d, t in m if d == 3} - solid_pieces
        if extra:
            occ.remove([(3, t) for t in extra], recursive=True)
            occ.synchronize()
        body = sorted(t for t in solid_pieces if t not in assigned)
        if body:
            dom = max((g for h, g in cols.items() if h not in want), key=lambda g: g["area"], default=None)
            rows.append(dict(id=f"s{i}", name=name, rgb=dom["rgb"] if dom else list(vc[:3]), vols=body,
                             src_solid=i, split_colour=None))
        for c in want:
            pcs = sorted(t for t, cc in assigned.items() if cc == c)
            if pcs:
                rows.append(dict(id=f"s{i}c{c}", name=f"{name}: {colour_name(cols[c]['rgb'])} parts ({len(pcs)})",
                                 rgb=cols[c]["rgb"], vols=pcs, src_solid=i, split_colour=c))
    if isinstance(split.get("die"), dict):
        rows = add_die(gmsh, rows, split["die"])
    return rows
