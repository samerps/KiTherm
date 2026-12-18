"""Solder under a STEP part's pads, the solder in its plated holes and the
fillets on the far side of through-hole parts.
"""
from __future__ import annotations

import dataclasses

from .. import kicad, project as P
from .copper import _near, _plane_vertices
from .pads import _merge_extrude


def _solder(gmsh, fp, src, ref, side, sgn, z_base, ta, keep, groups, kinds, poly_surface, extrude,
            top_cu, bot_cu, log, custom=True, gaps=None, local=None):
    """Solder under the pads of a STEP-model part. The model sits on it
    (lifted by ta) and the solder rises ta higher, wetting the bottom of the
    leads like a fillet: a round wire or a curved lead only touches a flat
    pad along a line, which would conduct no heat. Where solder and model
    overlap the model wins (it comes later in the fragment).

    Faces with a pole (zero-length edges: spline caps, sphere-like corners)
    are kept clear of the solder: once cut, Gmsh cannot mesh them."""
    occ = gmsh.model.occ
    layer = top_cu if side == "top" else bot_cu
    # not on a non-plated hole (a TO-220's tab hole): no copper there to wet, so
    # the solder would float in the hole, touching nothing
    # a plated through-hole pad's solder stays FILLET_INSET inside the pad:
    # its outline here is a polygon, KiCad's copper has true arcs, and an
    # oval pad's chords touching the arc left crescents of bare copper with
    # zero-angle tips round the solder, which crashed Gmsh's surface mesher
    # (TO-247's oval pads, 4 threads)
    def outlines(p):
        if p.type == "thru_hole" and p.shape != "custom" and min(p.w, p.h) > 2 * FILLET_INSET + p.drill:
            return [kicad.pad_polygon(dataclasses.replace(p, w=p.w - 2 * FILLET_INSET, h=p.h - 2 * FILLET_INSET))]
        return kicad.pad_polygons(p, custom)
    pad_list = [(pts, p, i) for i, p in enumerate(fp.pads) if layer in p.layers and kicad.pad_solderable(p)
                for pts in outlines(p)]
    pads = [pts for pts, _, _ in pad_list]
    if not pads:
        log(f"warning: {src['ref']} has no pads on {layer}; its model sits on the board without solder")
        return
    z_hi = z_base + sgn * 2 * ta
    keepout = []
    for r in keep:
        for v in r["vols"]:
            for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False):
                bb = gmsh.model.getBoundingBox(2, f)
                near = bb[2] <= z_hi + 1e-6 if side == "top" else bb[5] >= z_hi - 1e-6
                if not near:
                    continue
                curves = gmsh.model.getBoundary([(2, f)], oriented=False, combined=False)
                if any(occ.getMass(1, abs(c)) < 1e-9 for _, c in curves):
                    keepout.append(bb)
    # Pads the fillet does not reach (an exposed pad under a body that stands
    # off the board, or a model without one): the solder rises to meet the
    # lowest model surface above the pad, if it is within fill_gap more.
    fill = float(src["body_model"].get("fill_gap", 0.2) if src["body_model"].get("fill_gap") is not None else 0.2)
    kept_dts = [(3, v) for r in keep for v in r["vols"]]
    # STEP leads often end a fraction of a micron off the pad edge (a QFN pin
    # 0.1 um inside its pad): merged as they are, that leaves faces 0.1 um wide
    # whose triangles duplicate their neighbours' and the volume mesher fails
    # ("Found two overlapping facets"). Snap the solder outline's x and y to
    # the model's vertices within 2 um, so the walls coincide exactly.
    # ... and onto the copper under it first: KiCad's exported copper sits
    # about 1 nm off the coordinates read here (e.g. 1.849999 vs
    # 1.85), which left a zero-width sliver between solder and pad
    snap = None
    try:
        z_lo, z_hi2 = sorted((z_base, z_base + sgn * (2 * ta + fill + 0.05)))
        xs, ys = set(), set()
        for _, t in gmsh.model.getBoundary(kept_dts, combined=False, oriented=False, recursive=True):
            x, y, z = gmsh.model.getValue(0, t, [])
            if z_lo - 1e-6 <= z <= z_hi2 + 1e-6:
                xs.add(round(x, 9))
                ys.add(round(y, 9))
        xs, ys = sorted(xs), sorted(ys)
        cxs, cys = _plane_vertices(gmsh, groups.get("cu_" + P.safe(layer), []), z_base)

        def snap(p):
            x = _near(cxs, p[0])
            y = _near(cys, p[1])
            return (x if x != p[0] else _near(xs, p[0]), y if y != p[1] else _near(ys, p[1]))
    except Exception as e:     # noqa: BLE001
        log(f"note: {src['ref']}: could not line the solder up with the model ({e})")
    # Leads with a flat underside resting on the solder (QFN pins, exposed
    # pads, most gull-wing feet) already touch it over their whole bottom: the
    # solder stays at their underside instead of rising beside them. A rising
    # wall next to a QFN pin's rounded end (as wide as its pad) is tangent to
    # it and leaves a crescent of solder thinning to nothing, which Gmsh
    # cannot mesh. Round or curved leads still get the fillet.
    flats = []
    z_lead = z_base + sgn * ta
    for v in (t for _, t in kept_dts):
        for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False):
            bb = gmsh.model.getBoundingBox(2, f)
            if abs(bb[2] - z_lead) < 2e-4 and abs(bb[5] - z_lead) < 2e-4 and gmsh.model.getType(2, f) == "Plane":
                flats.append((bb[0], bb[1], bb[3], bb[4], occ.getMass(2, f)))

    def flat_under(pts):
        q = [local(*p) for p in pts]
        x0, x1 = min(x for x, _ in q), max(x for x, _ in q)
        y0, y1 = min(y for _, y in q), max(y for _, y in q)
        for a0, b0, a1, b1, area in flats:
            ov = max(0.0, min(x1, a1) - max(x0, a0)) * max(0.0, min(y1, b1) - max(y0, b0))
            if area > 1e-4 and ov > 0.3 * min(area, (x1 - x0) * (y1 - y0)):
                return True
        return False

    faces, n_flat = [], 0
    for pts, pad, i in pad_list:
        height = 2 * ta
        if flats and local is not None and flat_under(pts):
            height = ta
            n_flat += 1
        if fill > 0 and gaps is not None:      # measured beforehand (pad_contacts): no OCC work
            g = gaps.get(i)
            h0 = g if g is not None and g <= 2 * ta + fill + 1e-6 else None
        elif fill > 0 and kept_dts:
            h0 = _lowest_above(gmsh, poly_surface, extrude, pts, z_base, sgn, 2 * ta + fill, kept_dts)
        else:
            h0 = None
        if h0 is not None and h0 > 2 * ta - 1e-6:
            height = h0 + ta
            log(f"{src['ref']}: solder under pad {pad.number or '?'} raised to {h0 * 1000:.0f} um to meet the model "
                f"({(h0 - 2 * ta) * 1000:.0f} um above the normal fillet)")
        s = poly_surface(pts, z_base, snap=snap)
        if s:
            faces.append((s, sgn * height))
    if n_flat:
        log(f"{src['ref']}: {n_flat} pad(s) under flat-bottomed leads: solder up to the lead underside, no fillet")
    att = _merge_extrude(occ, faces, extrude)
    if keepout and att:
        m = 0.05
        tools = [(3, occ.addBox(b[0] - m, b[1] - m, min(z_base, z_hi) - 1, b[3] - b[0] + 2 * m, b[4] - b[1] + 2 * m,
                                abs(z_hi - z_base) + 2)) for b in keepout]
        try:
            att, _ = occ.cut(att, tools, removeObject=True, removeTool=True)
            att = [e for e in att if e[0] == 3]
            log(f"{src['ref']}: solder kept clear of {len(keepout)} model face(s) with poles (they cannot be meshed once cut)")
        except Exception as e:     # noqa: BLE001
            log(f"note: {src['ref']}: could not keep the solder clear of curved caps ({e})")
    if att:
        groups[f"att_{ref}"] = att
        kinds[f"att_{ref}"] = dict(kind="attach", ref=src["ref"])


FILLET_DEFAULT = 0.5       # mm: the solder cone round a through-hole lead on the far side
FILLET_INSET = 0.05        # mm: the cone's foot, and the near side's solder, inside a through-hole pad's edge


def fillet_height(bm: dict) -> float:
    """Height (mm) of the solder fillets on the far side of a STEP part's
    through-hole pads: body_model["fillet"], 0 = none."""
    v = (bm or {}).get("fillet")
    return FILLET_DEFAULT if v is None else max(0.0, float(v))


def _fillets(gmsh, fp, src, ref, side, z_top, groups, kinds, local, log):
    """Solder fillets on the far side of a through-hole part: a cone on each
    plated pad, from a circle inside the pad (its smaller half-size less
    FILLET_INSET) up to the
    drill's radius at fillet_height, round the lead that comes through the
    hole (where they overlap the lead wins: it comes later in the fragment).
    The solder inside the hole is the hole's own fill (materials.pth_fill_k)."""
    occ = gmsh.model.occ
    h = fillet_height(src.get("body_model"))
    if h <= 0 or local is None:
        return
    z0, dz = (0.0, -h) if side == "top" else (z_top, h)
    cones = []
    for p in fp.pads:
        if p.type != "thru_hole" or p.drill <= 0 or not kicad.pad_solderable(p):
            continue
        # 50 um inside the pad's edge: a circle tangent to a pad's straight
        # edges (r = half its width) crashed Gmsh's surface mesher
        r1 = 0.5 * min(p.w, p.h) - FILLET_INSET
        r2 = 0.5 * p.drill
        if r1 <= r2 + 0.02:
            continue                         # no annular ring to wet
        u, w = local(p.x, p.y)
        cones.append((3, occ.addCone(u, w, z0, 0, 0, dz, r1, r2)))
    if not cones:
        return
    occ.synchronize()
    groups.setdefault(f"att_{ref}", []).extend(cones)
    kinds.setdefault(f"att_{ref}", dict(kind="attach", ref=src["ref"]))
    log(f"{src['ref']}: solder fillets {h:.2f} mm high on {len(cones)} through-hole pad(s) on the far side")


def _lowest_above(gmsh, poly_surface, extrude, pts, z_base, sgn, reach, solids):
    """Height above the board surface of the lowest model surface over a pad,
    within reach; None if nothing is there. Works on copies only."""
    occ = gmsh.model.occ
    s = poly_surface(pts, z_base)
    if not s:
        return None
    prism = extrude(s, sgn * reach)
    if not prism:
        return None
    try:
        res, _ = occ.intersect(prism, occ.copy(solids), removeObject=True, removeTool=True)
    except Exception:          # noqa: BLE001
        return None
    res = [e for e in res if e[0] == 3]
    if not res:
        return None
    occ.synchronize()
    lo = min((gmsh.model.getBoundingBox(*e)[2] - z_base) if sgn > 0 else (z_base - gmsh.model.getBoundingBox(*e)[5])
             for e in res)
    occ.remove(res, recursive=True)
    occ.synchronize()
    return max(0.0, lo)
