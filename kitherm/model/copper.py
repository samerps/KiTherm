"""The stack-up levels and the built-in copper reader's 2D helpers: outlines,
zone coverage, via lands, and moving region edges off copper slivers.
"""
from __future__ import annotations

import math

from .. import kicad


def stack_levels(board: kicad.Board):
    """List of layers bottom -> top with z0, z1 (mm from the board bottom)."""
    lz = board.layer_z()
    out = []
    for l in reversed(board.stackup):
        z0, z1 = lz[l.name]
        out.append(dict(name=l.name, type=l.type, z0=z0, z1=z1, material=l.material))
    return out


def _bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _overlap(a, b):
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def _covered(pts, zones):
    """True if the polygon lies inside one zone's outline and clear of all its holes."""
    bb = _bbox(pts)
    for outer, holes, obb, hbbs in zones:
        if not (obb[0] <= bb[0] and obb[1] <= bb[1] and obb[2] >= bb[2] and obb[3] >= bb[3]):
            continue
        if any(_overlap(bb, h) for h in hbbs):
            continue
        if all(kicad.point_in_poly(p, outer) for p in pts):
            return True
    return False


FUSE_TOL = 1e-5     # mm: tolerance of the 2D fuse of touching KiCad copper faces (10 nm; KiCad's vertices sit ~1 nm off)
REGION_EDGE_TOL = 5e-3     # mm: a region edge this close to a copper vertex ...
REGION_EDGE_SHIFT = 1e-2   # mm: ... is moved outward by this much (_clear_region_edges)


def _copper_polygons(board):
    """(points, what) for every copper outline of the board, in KiCad mm:
    zone fills, copper graphics, tracks, pads and via lands."""
    for z in board.zones:
        yield z.pts, f"{z.layer} zone"
    for g in board.graphics:
        if g.layer.endswith(".Cu"):
            yield g.pts, f"{g.layer} graphic"
    for t in board.tracks:
        yield kicad.track_polygon(*t[2:7]), f"{t[0]} track"
    for fp in board.footprints:
        for p in fp.pads:
            if not kicad.pad_has_copper(p):
                continue
            for poly in kicad.pad_polygons(p):
                yield poly, f"{fp.ref} pad {p.number}"
    for v in board.vias:          # (16 points: the four extremes are exact)
        yield kicad.circle_points(v.x, v.y, v.size / 2, 16), "via"


def _sliver_hit(polys, axis: int, val: float, lo: float, hi: float, tol: float):
    """The copper outline that would leave a sliver against the line
    (axis = 0: x = val, 1: y = val) between lo and hi on the other axis:
    an outline edge lying along the line (both ends within tol, and running
    along it rather than across: flattened arcs have um-short edges), or an
    outline whose outermost point on the axis is within tol of it (copper
    touching the line from one side: a via land, a round pad's tip). Copper
    crossing the line, flattened arcs included, leaves no sliver and does
    not count. -> (distance, what) of the nearest, or None."""
    o = 1 - axis
    best = None
    for pts, what in polys:
        if not pts:
            continue
        cs = [p[axis] for p in pts]
        if min(cs) > val + tol or max(cs) < val - tol:
            continue
        ds = [abs(c - val) for c in cs]
        for k in range(len(pts)):
            j = k - 1
            if (ds[k] < tol and ds[j] < tol and abs(cs[k] - cs[j]) <= 0.2 * abs(pts[k][o] - pts[j][o])
                    and max(pts[k][o], pts[j][o]) >= lo and min(pts[k][o], pts[j][o]) <= hi):
                d = max(ds[k], ds[j])
            elif ds[k] < tol and lo <= pts[k][o] <= hi and (cs[k] == min(cs) or cs[k] == max(cs)):
                d = ds[k]
            else:
                continue
            if best is None or d < best[0]:
                best = (d, what)
    return best


def _clear_region_edges(board, region, log=print, tol: float = REGION_EDGE_TOL,
                        shift: float = REGION_EDGE_SHIFT) -> list:
    """The region to model: `region` ([x0, y0, x1, y1], KiCad mm) with each
    edge that copper runs along or touches (within `tol`, `_sliver_hit`)
    moved outward by `shift` (again, at most 5 times, if the moved edge
    lands on more copper).

    KiCad's STEP export puts copper vertices 1 nm to 1 um off the board grid,
    and `_kicad_copper` places them unsnapped (only the built-in reader goes
    through `local()`'s 2 um snap). A region edge on such a copper edge then
    leaves a face under 1 um wide between the crop face and the copper wall,
    and the volume mesh fails with "Invalid boundary mesh (overlapping
    facets)" (LibreSolar BMS C1, region x1 = 142, copper at 141.9994).
    Edges at or beyond the board's own edge crop nothing and are left alone."""
    r = [float(v) for v in region]
    bb = board.bbox
    polys = list(_copper_polygons(board))
    m = 0.5                                 # copper this far past the edge's ends still counts
    for i, (name, axis, sgn) in enumerate((("x0", 0, -1), ("y0", 1, -1), ("x1", 0, 1), ("y1", 1, 1))):
        for _ in range(5):
            val = r[i]
            if (val - bb[i]) * sgn > -tol:      # at or beyond the board's edge: nothing is cropped there
                break
            lo, hi = (r[1], r[3]) if axis == 0 else (r[0], r[2])
            hit = _sliver_hit(polys, axis, val, lo - m, hi + m, tol)
            if hit is None:
                break
            r[i] = round(val + sgn * shift, 6)
            log(f"region {name} {val:g} -> {r[i]:g} mm: a copper edge ({hit[1]}) {1000 * hit[0]:.1f} um from it "
                f"would leave a sliver face, so the edge is moved {1000 * shift:g} um outward")
    return r


def _near(vals: list, v: float, tol: float = 2e-3) -> float:
    """The value in the sorted list vals nearest to v, if within tol, else v."""
    import bisect
    k = bisect.bisect_left(vals, v)
    best = min((vals[j] for j in (k - 1, k) if 0 <= j < len(vals)), key=lambda w: abs(w - v), default=None)
    return best if best is not None and abs(best - v) <= tol else v


def _plane_vertices(gmsh, dts, z: float):
    """Sorted x and y values of the vertices of solids dts lying in plane z."""
    xs, ys = set(), set()
    for _, t in gmsh.model.getBoundary(dts, combined=False, oriented=False, recursive=True):
        x, y, zz = gmsh.model.getValue(0, t, [])
        if abs(zz - z) <= 1e-6:
            xs.add(round(x, 9))
            ys.add(round(y, 9))
    return sorted(xs), sorted(ys)


def _land_touches(c, r, zones, others) -> bool:
    """Does a via land (centre c, radius r) touch other copper on its layer?
    zones: [(outer, holes)] fill polygons; others: pad / track polygons."""
    x, y = c

    def near(poly):
        return min(_seg_dist(c, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))) < r

    def boxed(poly):
        bb = _bbox(poly)
        return not (x + r < bb[0] or x - r > bb[2] or y + r < bb[1] or y - r > bb[3])
    for outer, holes in zones:
        if not boxed(outer):
            continue
        if near(outer):
            return True
        if kicad.point_in_poly(c, outer):
            hole = next((h for h in holes if boxed(h) and kicad.point_in_poly(c, h)), None)
            if hole is None or near(hole):
                return True
    return any(boxed(q) and (kicad.point_in_poly(c, q) or near(q)) for q in others)


def _seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)
