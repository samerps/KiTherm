"""KiCad's own copper (the STEP file kicad-cli exports): its faces read and
rebuilt in the model frame without 3D booleans.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

from .. import kicad
from .copper import _bbox, FUSE_TOL, _overlap, _seg_dist


def _kicad_copper(gmsh, step: Path, z_of: dict, copper_names: list, cx: float, cy: float, board,
                  extrude, log) -> dict:
    """Copper from KiCad's fused STEP export (kicad_step.export).

    For each copper layer, the faces lying in its bottom plane are its copper,
    already merged by KiCad. Each is rebuilt here as its outer outline minus
    its real holes (antipads, clearances), moved into the model frame and
    extruded; no 3D booleans (splitting the fused solids per layer took over
    10 min). KiCad drills the copper at every via and plated hole: those holes
    are left out, so the copper is solid there and the model's own via prisms
    overlap it as with the built-in reader (cylinders fitted into the holes
    failed to mesh on thin boards). Faces no larger than a via pad on a via
    are isolated lands and are left out on the inner layers.

    Two scratch Gmsh models do the work, as an OCC boolean (and each
    remove) costs in proportion to the entities bound in the model, not just
    to its arguments: one reads the import into plain loops of lines and
    arcs, the other rebuilds the faces from them, with no boolean (see
    `_kicad_copper_faces`), and merges overlapping ones. The faces come back
    into this model through a BREP file. -> {layer: [(3, tag), ...]}"""
    import tempfile
    occ = gmsh.model.occ
    cur = gmsh.model.getCurrent()
    gmsh.model.add("_kt_copper_read")
    try:
        planes_of, plan, counts = _kicad_copper_read(gmsh, step, z_of, copper_names, board, log)
    finally:
        gmsh.model.remove()
        gmsh.model.setCurrent(cur)
    tmp = Path(tempfile.mkdtemp(prefix="kt_cu_"))
    brep = tmp / "copper.brep"
    gmsh.model.add("_kt_copper")
    try:
        faces_of = _kicad_copper_faces(gmsh, planes_of, plan, log)
        occ.synchronize()
        # write only the copper faces (not failed attempts, or leftover curves)
        gmsh.model.setVisibility(gmsh.model.getEntities(), 0)
        gmsh.model.setVisibility([e for fs in faces_of.values() for e in fs], 1, recursive=True)
        vis0 = gmsh.option.getNumber("Geometry.OCCExportOnlyVisible")
        gmsh.option.setNumber("Geometry.OCCExportOnlyVisible", 1)
        try:
            gmsh.write(str(brep))
        finally:
            gmsh.option.setNumber("Geometry.OCCExportOnlyVisible", vis0)
    finally:
        gmsh.model.remove()
        gmsh.model.setCurrent(cur)
    try:
        faces = [e for e in occ.importShapes(str(brep), highestDimOnly=True) if e[0] == 2]
    finally:
        brep.unlink(missing_ok=True)
        tmp.rmdir()
    by_layer: dict = {c: [] for c in planes_of}
    for e in faces:
        z = occ.getBoundingBox(*e)[2]
        by_layer[min(planes_of, key=lambda k: abs(planes_of[k] - z))].append(e)
    vols = {}
    for c, zb in planes_of.items():
        fs = by_layer[c]
        n_iso, n_fill = counts[c]
        if len(fs) != len(faces_of[c]):
            log(f"note: {c}: {len(fs)} KiCad copper face(s) read back, {len(faces_of[c])} written")
        z0, z1 = z_of[c]
        if fs:
            occ.translate(fs, -cx, cy, z0 - zb)
        vols[c] = [e for _, f in fs for e in extrude(f, z1 - z0)]
        log(f"copper {c}: {len(faces_of[c])} shape(s) from KiCad, {n_fill} drill holes filled"
            + (f", {n_iso} isolated via lands left out" if n_iso else ""))
    return vols


def _loop_chain(gmsh, curves):
    """A curve loop of an imported OCC face as a head-to-tail chain of
    segments, for rebuilding it with a known winding (OCC's addCurveLoop
    orients a wire by its first curve, and getCurveLoops gives no signs).
    Only lines and circle arcs (all KiCad's STEP export holds); a full circle
    becomes two arcs. -> ([(x, y), ...] junctions, [None | (x, y) arc middle per
    segment], exact signed area), or None for another curve type."""
    segs = []
    for c in curves:
        kind = gmsh.model.getType(1, c)
        lo, hi = gmsh.model.getParametrizationBounds(1, c)
        u0, u1 = float(lo[0]), float(hi[0])
        if kind == "Line":
            v = gmsh.model.getValue(1, c, [u0, u1])
            segs.append([(v[0], v[1]), (v[3], v[4])])
        elif kind == "Circle":
            v = gmsh.model.getValue(1, c, [u0 + (u1 - u0) * k / 4 for k in range(5)])
            p = [(v[3 * k], v[3 * k + 1]) for k in range(5)]
            if math.dist(p[0], p[4]) < 1e-9:          # a full circle: two half arcs
                segs.append([p[0], p[1], p[2]])
                segs.append([p[2], p[3], p[0]])
            else:
                segs.append([p[0], p[2], p[4]])
        else:
            return None
    # chain them head to tail; getCurveLoops lists a loop's curves in order
    # (either way round), each running either way
    chain = [segs[0]]
    fwd = len(segs) < 2 or min(math.dist(segs[0][-1], q) for q in (segs[1][0], segs[1][-1])) < 1e-7
    rest = segs[:0:-1] if fwd else segs[1:]      # the next curve is popped from the end
    while rest:
        end = chain[-1][-1]
        if math.dist(end, rest[-1][0]) < 1e-7:
            k, flip = len(rest) - 1, False
        elif math.dist(end, rest[-1][-1]) < 1e-7:
            k, flip = len(rest) - 1, True
        else:
            k, flip = min(((i, f) for i in range(len(rest)) for f in (False, True)),
                          key=lambda t: math.dist(end, rest[t[0]][-1] if t[1] else rest[t[0]][0]))
        s = rest.pop(k)
        chain.append(s[::-1] if flip else s)
    if max(math.dist(chain[i][-1], chain[(i + 1) % len(chain)][0]) for i in range(len(chain))) > 1e-6:
        return None
    pts = [s[0] for s in chain]
    mids = [s[1] if len(s) == 3 else None for s in chain]
    return pts, mids, _chain_area(pts, mids)


def _arc_geom(p0, m, p1):
    """Circle arc from p0 through m to p1 -> (cx, cy, r, start angle, signed
    sweep, counter-clockwise > 0), or None for three collinear points."""
    (x0, y0), (xm, ym), (x1, y1) = p0, m, p1
    d = 2 * (x0 * (ym - y1) + xm * (y1 - y0) + x1 * (y0 - ym))
    if abs(d) < 1e-18:
        return None
    s0, sm, s1 = x0 * x0 + y0 * y0, xm * xm + ym * ym, x1 * x1 + y1 * y1
    ux = (s0 * (ym - y1) + sm * (y1 - y0) + s1 * (y0 - ym)) / d
    uy = (s0 * (x1 - xm) + sm * (x0 - x1) + s1 * (xm - x0)) / d
    tau = 2 * math.pi
    a0, am, a1 = (math.atan2(y - uy, x - ux) for x, y in (p0, m, p1))
    d01, d0m = (a1 - a0) % tau, (am - a0) % tau
    return ux, uy, math.hypot(x0 - ux, y0 - uy), a0, (d01 if d0m < d01 else d01 - tau)


def _chain_area(pts, mids):
    """Exact signed area (counter-clockwise > 0) of a loop of lines and circle
    arcs: the chord polygon plus each arc's circular segment."""
    n = len(pts)
    a = 0.0
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        a += 0.5 * (x0 * y1 - x1 * y0)
        g = _arc_geom(pts[i], mids[i], pts[(i + 1) % n]) if mids[i] is not None else None
        if g is not None:
            r, th = g[2], g[4]
            # a counter-clockwise arc bulges to the right of its chord, adding area
            a += math.copysign(0.5 * r * r * (abs(th) - math.sin(abs(th))), th)
    return a


def _chain_ring(pts, mids, sag=0.02):
    """A chain as a closed polyline, arcs split so that no chord strays more
    than `sag` from its arc. -> ([(x, y), ...], [how far each chord may stray])"""
    out, slack = [], []
    n = len(pts)
    for i in range(n):
        out.append(pts[i])
        g = _arc_geom(pts[i], mids[i], pts[(i + 1) % n]) if mids[i] is not None else None
        if g is None:
            slack.append(0.0)
            continue
        ux, uy, r, a0, th = g
        step = 2 * math.acos(max(-1.0, 1 - sag / r)) if r > sag else math.pi
        k = max(1, math.ceil(abs(th) / step))
        out += [(ux + r * math.cos(a0 + th * j / k), uy + r * math.sin(a0 + th * j / k)) for j in range(1, k)]
        slack += [r * (1 - math.cos(abs(th) / (2 * k)))] * k
    return out, slack


def _touch_groups(rings_of: list, tol: float) -> list:
    """Group the faces that touch or overlap: their outlines come within tol
    (plus how far the chords may stray from the arcs), or one holds a point of
    the other. rings_of[i] = [outer ring, hole rings...] from `_chain_ring`.
    Errs on the side of grouping. -> a group index per face"""
    n = len(rings_of)
    parent = list(range(n))

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    bb = [_bbox(r[0][0]) for r in rings_of]
    h = 0.5                                   # mm: spatial hash cell
    cells: dict = {}
    for i, rings in enumerate(rings_of):
        for pts, slack in rings:
            m = len(pts)
            for k in range(m):
                a, b = pts[k], pts[(k + 1) % m]
                e = slack[k] + tol
                for cx_ in range(math.floor((min(a[0], b[0]) - e) / h), math.floor((max(a[0], b[0]) + e) / h) + 1):
                    for cy_ in range(math.floor((min(a[1], b[1]) - e) / h), math.floor((max(a[1], b[1]) + e) / h) + 1):
                        cells.setdefault((cx_, cy_), []).append((i, a, b, slack[k]))
    for items in cells.values():
        if len({it[0] for it in items}) < 2:
            continue
        for x in range(len(items)):
            i, a, b, sa = items[x]
            for y in range(x + 1, len(items)):
                j, c, d, sb = items[y]
                if i == j or root(i) == root(j):
                    continue
                if _segs_dist(a, b, c, d) <= tol + sa + sb:
                    parent[root(i)] = root(j)

    def inside(p, rings):
        return kicad.point_in_poly(p, rings[0][0]) and not any(
            kicad.point_in_poly(p, hp) for hp, _ in rings[1:])
    for i in range(n):
        for j in range(i + 1, n):
            if root(i) != root(j) and _overlap(bb[i], bb[j]) and (
                    inside(rings_of[i][0][0][0], rings_of[j]) or inside(rings_of[j][0][0][0], rings_of[i])):
                parent[root(i)] = root(j)
    return [root(i) for i in range(n)]


def _segs_dist(a, b, c, d) -> float:
    """Distance between the 2D segments ab and cd."""
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0) and o1 and o2 and o3 and o4:
        return 0.0
    return min(_seg_dist(c, a, b), _seg_dist(d, a, b), _seg_dist(a, c, d), _seg_dist(b, c, d))


def _chain_loop(occ, pts, mids, z, reverse=False):
    """A curve loop of new lines / arcs along the chain (reversed if asked)."""
    n = len(pts)
    if reverse:
        pts = [pts[0]] + pts[:0:-1]
        mids = mids[::-1]
    p = [occ.addPoint(x, y, z) for x, y in pts]
    cs = []
    for i in range(n):
        m = mids[i]
        if m is None:
            cs.append(occ.addLine(p[i], p[(i + 1) % n]))
        else:
            cs.append(occ.addCircleArc(p[i], occ.addPoint(m[0], m[1], z), p[(i + 1) % n], center=False))
    return occ.addCurveLoop(cs)


def _kicad_copper_read(gmsh, step: Path, z_of: dict, copper_names: list, board, log):
    """Read KiCad's copper STEP export (into the current, scratch model) as
    plain data: per layer, the z of its bottom plane and, for each face there,
    its outer loop and real holes as `_loop_chain`s and the area it must have
    once its drill holes are filled.
    -> ({layer: z}, {layer: [(outer, [holes], area)]}, {layer: (isolated lands, drill holes filled)})"""
    occ = gmsh.model.occ
    occ.importShapes(str(step))
    occ.synchronize()
    fb = {f: gmsh.model.getBoundingBox(2, f) for _, f in gmsh.model.getEntities(2)}
    planes = sorted({round(q[2], 6) for q in fb.values() if abs(q[5] - q[2]) < 1e-6})
    layers = sorted(copper_names, key=lambda c: z_of[c][0])
    # KiCad 9 always makes outer pads 5 um thicker (KiCad 10 does too, unless
    # --no-extra-pad-thickness): their outer faces are an extra plane just
    # outside each outer layer. Only the faces towards the laminate are read
    # below, so those planes are dropped.
    while len(planes) > 2 * len(layers) and planes[1] - planes[0] < 0.01:
        planes.pop(0)
    while len(planes) > 2 * len(layers) and planes[-1] - planes[-2] < 0.01:
        planes.pop()
    if len(planes) != 2 * len(layers):
        raise RuntimeError(f"the KiCad export has {len(planes)} copper planes, {2 * len(layers)} expected")
    # KiCad's STEP frame: x as on the board, y up
    vias = [(v.x, -v.y, v.size / 2) for v in board.vias]
    drills = [(v.x, -v.y, v.drill / 2) for v in board.vias] + \
             [(p.x, -p.y, p.drill / 2) for fp in board.footprints for p in fp.pads if p.type == "thru_hole" and p.drill > 0]
    keep_lands = bool(os.environ.get("KT_KEEP_ISOLATED_LANDS"))
    plan, planes_of, counts = {}, {}, {}
    for i, c in enumerate(layers):
        zlo, zhi = planes[2 * i], planes[2 * i + 1]
        # each layer is read in the plane that faces the laminate: there KiCad's
        # copper has a hole of the drill's radius at every via and plated hole
        # (where the barrel joins it), which is filled below. On the bottom
        # layer's outer face a plated hole shows only its bore (the drill less
        # the plating, 0.775 mm for a 0.8 mm hole) and no via at all, so read
        # there (as it was), no hole was filled and every plated through-hole
        # was cut off from the bottom copper.
        zb = zhi if i == 0 and len(layers) > 1 else zlo
        z0, z1 = z_of[c]
        if abs((zhi - zlo) - (z1 - z0)) > 2e-4:
            log(f"note: {c} is {1000 * (zhi - zlo):.1f} um thick in the KiCad export and {1000 * (z1 - z0):.1f} um in the "
                "model's stack-up (a thickness override, or a differently read stack-up); using the model's")
        todo, n_iso, n_fill = [], 0, 0
        for f, q in fb.items():
            if abs(q[2] - zb) > 1e-6 or abs(q[5] - zb) > 1e-6:
                continue
            w, h, mx, my = q[3] - q[0], q[4] - q[1], (q[0] + q[3]) / 2, (q[1] + q[4]) / 2
            # isolated lands are dropped on inner layers only: on an outer layer a
            # land is the via's face to a cold plate, a heatsink or the air
            if not keep_lands and 0 < i < len(layers) - 1 and any(w <= 2 * r + 2e-3 and h <= 2 * r + 2e-3 and abs(mx - x) < 2e-3
                                      and abs(my - y) < 2e-3 for x, y, r in vias):
                n_iso += 1
                continue
            _, curves = occ.getCurveLoops(f)
            curves = [[abs(int(cc)) for cc in cs] for cs in curves]
            boxes = []
            for cs in curves:
                qq = [gmsh.model.getBoundingBox(1, cc) for cc in cs]
                boxes.append((min(a[0] for a in qq), min(a[1] for a in qq), max(a[3] for a in qq), max(a[4] for a in qq)))
            k_out = max(range(len(boxes)), key=lambda k: (boxes[k][2] - boxes[k][0]) * (boxes[k][3] - boxes[k][1]))
            holes, area = [], occ.getMass(2, f)
            for k, bb in enumerate(boxes):
                if k == k_out:
                    continue
                hx, hy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
                hr = max(bb[2] - bb[0], bb[3] - bb[1]) / 2
                ch = _loop_chain(gmsh, curves[k])
                if ch is None:
                    raise RuntimeError(f"a copper outline on {c} has a curve other than lines and arcs")
                if any(abs(hx - x) < 2e-3 and abs(hy - y) < 2e-3 and abs(hr - d) < 2e-3 for x, y, d in drills):
                    n_fill += 1          # a drill hole: left solid (the via prism goes here)
                    area += abs(ch[2])
                else:
                    holes.append(ch)
            outer = _loop_chain(gmsh, curves[k_out])
            if outer is None:
                raise RuntimeError(f"a copper outline on {c} has a curve other than lines and arcs")
            todo.append((outer, holes, area))
        plan[c] = todo
        planes_of[c] = zb
        counts[c] = (n_iso, n_fill)
    return planes_of, plan, counts


def _kicad_copper_faces(gmsh, planes_of: dict, plan: dict, log) -> dict:
    """The copper faces of `_kicad_copper_read`'s data, built in the current
    (scratch) model at KiCad's coordinates. -> {layer: [(2, tag), ...]}

    Each face is its outer loop and its real holes, all made of new lines and
    arcs and wound counter-clockwise: Gmsh wants hole loops wound the same way
    as the outer loop (it reverses them itself). Loops read back from an OCC
    face cannot be reused for this: OCC orients a loop of existing curves by
    its first curve, and getCurveLoops gives no signs, so about one hole in
    three came out added rather than cut. The face must come out with the
    imported face's area plus its filled drill holes; otherwise it is made by
    a 2D cut of the outline by the holes, as before (no face needed it on the
    boards tried)."""
    occ = gmsh.model.occ
    faces_of, redo = {}, 0
    for c, todo in plan.items():
        zb = planes_of[c]
        built = []
        for outer, holes, want in todo:
            loops = [_chain_loop(occ, q[0], q[1], zb, reverse=q[2] < 0) for q in [outer, *holes]]
            face = occ.addPlaneSurface(loops)
            if abs(abs(occ.getMass(2, face)) - want) <= 1e-7 * want + 1e-9:
                built.append([(2, face)])
                continue
            redo += 1
            occ.remove([(2, face)])
            face = occ.addPlaneSurface(loops[:1])
            tools = [(2, occ.addPlaneSurface([lo])) for lo in loops[1:]]
            res, _ = occ.cut([(2, face)], tools)
            built.append([e for e in res if e[0] == 2])
        # KiCad's fusing can leave overlapping solids (its log then shows
        # BOPAlgo_AlertFaceBuilderUnusedEdges; a part's exposed pad and a
        # track): merge the faces that touch or overlap, one 2D fuse per
        # group. The fuse is fuzzy (FUSE_TOL): two fills of one net that touch
        # along an edge KiCad left about 1 nm off (MHz inverter: a GND island
        # against a GND pour) stay apart in an exact fuse, and their extruded
        # walls then meet as near-coincident faces the volume mesher rejects
        # ("Invalid boundary mesh (overlapping facets)"). Groups were once all
        # faces whose boxes overlap: on a board with pours that is the whole
        # layer, 4-7 s a fuse with nothing to merge (BMS C1); faces that do not
        # touch come out of a fuse unchanged.
        rings = [[_chain_ring(q[0], q[1]) for q in [outer, *holes]] for outer, holes, _ in todo]
        grp: dict = {}
        for k, g_ in enumerate(_touch_groups(rings, FUSE_TOL)):
            grp.setdefault(g_, []).extend(built[k])
        out = []
        for g in grp.values():
            if len(g) > 1:
                tol0 = gmsh.option.getNumber("Geometry.ToleranceBoolean")
                gmsh.option.setNumber("Geometry.ToleranceBoolean", FUSE_TOL)
                try:
                    res, _ = occ.fuse(g[:1], g[1:])
                    g = [e for e in res if e[0] == 2]
                except Exception as e:     # noqa: BLE001
                    log(f"note: {c}: could not merge overlapping KiCad copper ({e})")
                finally:
                    gmsh.option.setNumber("Geometry.ToleranceBoolean", tol0)
            out += g
        faces_of[c] = out
    if redo:
        log(f"note: {redo} KiCad copper face(s) made by a 2D cut (the direct rebuild missed the area)")
    return faces_of
