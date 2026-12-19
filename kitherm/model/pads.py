"""Attach layers on pads: pad outlines merged in 2D (contained pads dropped)
and extruded once.
"""
from __future__ import annotations

from .. import kicad
from .copper import _bbox, _seg_dist


def _clusters(boxes):
    """Groups of indices whose 2D boxes (x0, y0, x1, y1) overlap, transitively."""
    n = len(boxes)
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    order = sorted(range(n), key=lambda i: boxes[i][0])
    active = []
    for i in order:
        b = boxes[i]
        active = [j for j in active if boxes[j][2] >= b[0] - 1e-9]
        for j in active:
            c = boxes[j]
            if c[1] <= b[3] + 1e-9 and b[1] <= c[3] + 1e-9:
                parent[root(i)] = root(j)
        active.append(i)
    out = {}
    for i in range(n):
        out.setdefault(root(i), []).append(i)
    return list(out.values())


def _merge_extrude(occ, faces, extrude):
    """Solder prisms from [(plane surface tag, dz)]: faces of the same height
    whose boxes overlap are fused in 2D first (an exposed pad drawn as one
    big square plus 12 paste squares inside it), then everything is extruded;
    only prisms of different heights that still overlap are fused in 3D.
    Fusing all 61 prisms of a QFN-48 in 3D took 14 s on a crop and about
    2 min inside the full board model, most of them not even touching."""
    def box2(tag):
        b = occ.getBoundingBox(2, tag)
        return (b[0], b[1], b[3], b[4])
    by_h = {}
    for s, dz in faces:
        by_h.setdefault(round(dz, 9), []).append(s)
    solids = []
    for dz, tags in by_h.items():
        for cl in _clusters([box2(t) for t in tags]):
            ft = [(2, tags[i]) for i in cl]
            if len(ft) > 1:
                try:
                    res, _ = occ.fuse(ft[:1], ft[1:])
                    ft = [e for e in res if e[0] == 2]
                except Exception:      # noqa: BLE001  (extrude them as they are; the 3D step fuses them)
                    pass
            for _, t in ft:
                solids += extrude(t, dz)
    if len(solids) < 2:
        return solids
    def box3(e):
        b = occ.getBoundingBox(*e)
        return (b[0], b[1], b[3], b[4])
    att = []
    for cl in _clusters([box3(e) for e in solids]):
        grp = [solids[i] for i in cl]
        if len(grp) > 1:
            grp, _ = occ.fuse(grp[:1], grp[1:])
            grp = [e for e in grp if e[0] == 3]
        att += grp
    return att


def _segs_cross(a, b, c, d) -> bool:
    """True if segments ab and cd cross at a point inside both (touching ends do not count)."""
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    d1, d2 = orient(c, d, a), orient(c, d, b)
    d3, d4 = orient(a, b, c), orient(a, b, d)
    return d1 * d2 < 0 and d3 * d4 < 0


def _inside_poly(inner, outer, ibb, obb, eps=1e-6) -> bool:
    """True if polygon inner lies inside polygon outer, clear of its edges by eps:
    every vertex inside and no edge crossing (outer may be concave)."""
    if not (obb[0] <= ibb[0] and obb[1] <= ibb[1] and obb[2] >= ibb[2] and obb[3] >= ibb[3]):
        return False
    m = len(outer)
    edges = [(outer[j], outer[(j + 1) % m]) for j in range(m)]
    for p in inner:
        if not kicad.point_in_poly(p, outer) or any(_seg_dist(p, a, b) <= eps for a, b in edges):
            return False
    n = len(inner)
    return not any(_segs_cross(inner[i], inner[(i + 1) % n], a, b) for i in range(n) for a, b in edges)


def _drop_contained(polys: list) -> list:
    """The polygons less those lying wholly inside a larger one. Their union is
    unchanged. A TOLL footprint (PG-HSOF-8-1 with thermal vias) has 42 plated-hole
    circles inside its tab: as separate attach prisms, one boolean each, they
    took minutes in a board model (see _pad_attach)."""
    order = sorted(range(len(polys)), key=lambda i: -abs(kicad.poly_area(polys[i])))
    kept = []                      # (index, bbox)
    for i in order:
        bb = _bbox(polys[i])
        if not any(_inside_poly(polys[i], polys[j], bb, jb) for j, jb in kept):
            kept.append((i, bb))
    return [polys[i] for i in sorted(i for i, _ in kept)]


def _union_polys(gmsh, polys: list) -> list:
    """2D union of polygons -> [(outer, [holes])], computed in a separate,
    empty Gmsh model: an OCC boolean costs in proportion to the model it runs
    in (19 polygons: 0.03 s alone, 6.7 s next to 58k entities)."""
    cur = gmsh.model.getCurrent()
    gmsh.model.add("_kt_union")
    try:
        occ = gmsh.model.occ

        def face(pts):
            pp = [occ.addPoint(x, y, 0) for x, y in pts]
            return occ.addPlaneSurface([occ.addCurveLoop([occ.addLine(pp[i], pp[(i + 1) % len(pp)])
                                                          for i in range(len(pp))])])
        faces = [(2, face(p)) for p in polys]
        res, _ = occ.fuse(faces[:1], faces[1:])
        occ.synchronize()
        out = []
        for d, f in res:
            if d != 2:
                continue
            loops = []
            for curves in occ.getCurveLoops(f)[1]:
                # chain the loop's straight edges by their shared end points
                ends = [tuple(gmsh.model.getAdjacencies(1, abs(int(c)))[1]) for c in curves]
                ring = list(ends[0])
                rest = ends[1:]
                while rest:
                    k = next(i for i, e in enumerate(rest) if ring[-1] in e)
                    a, b = rest.pop(k)
                    ring.append(b if a == ring[-1] else a)
                if ring[-1] == ring[0]:
                    ring.pop()
                loops.append([tuple(gmsh.model.getValue(0, p, [])[:2]) for p in ring])
            loops.sort(key=lambda l_: -abs(kicad.poly_area(l_)))
            out.append((loops[0], loops[1:]))
        return out
    finally:
        gmsh.model.remove()
        gmsh.model.setCurrent(cur)


def _pad_attach(gmsh, pads, z, dz, poly_surface, extrude, snap=None):
    """Prisms of height dz on the pad outlines at z, overlapping pads merged.
    -> (solids, number of pads kept).

    Pads inside a larger pad are dropped (_drop_contained), the rest are
    united in 2D in a scratch model (_union_polys), and each merged outline is
    built in the board model (snapped onto the copper's vertices like the pads)
    and extruded once: no boolean runs in the board model.

    The box attach used to extrude every pad and fuse all prisms in 3D: on the
    TOLL FETs of a 4-layer BMS board (tab of 3 polygons plus 42 plated holes)
    that one fuse ran for over 20 min. Fusing in 2D in the board model instead
    still took ~18 s per fuse with KiCad's copper loaded."""
    kept = _drop_contained(pads)
    merged = [(kept[0], [])] if len(kept) == 1 else None
    if merged is None:
        try:
            merged = _union_polys(gmsh, kept)
        except Exception:      # noqa: BLE001  (fall back to fusing in the board model)
            faces = [(s, dz) for s in (poly_surface(p, z, snap=snap) for p in kept) if s]
            return _merge_extrude(gmsh.model.occ, faces, extrude), len(kept)
    solids = []
    for outer, holes in merged:
        s = poly_surface(outer, z, holes, snap=snap)
        if s:
            solids += extrude(s, dz)
    return solids, len(kept)
