"""Heat sources from STEP part models (Part models step): the part's solids
placed on the board, with their attach and mesh sizes.
"""
from __future__ import annotations

import math

from .. import project as P
from .solder import _fillets, _solder


def _step_source(gmsh, board, board_file, fp, src, groups, kinds, part_size, poly_surface, extrude, local,
                 cx, cy, z_top, top_cu, bot_cu, mesh, log, custom=True):
    """Add a heat source built from its STEP model: solder under the pads,
    then each kept solid as its own group src_<REF>_<solid id>."""
    from .. import parts3d
    occ = gmsh.model.occ
    bm = src["body_model"]
    ref = P.safe(src["ref"])
    side = fp.side
    sgn = 1 if side == "top" else -1
    z_base = z_top if side == "top" else 0.0
    ta = max(0.0, src["attach"].get("t", 0.0))
    m = parts3d.find_model(board, board_file.parent, fp, bm.get("file") or None)
    if m["file"] is None:
        raise ValueError(f"{src['ref']}: its 3D model cannot be read ({m['note']}). "
                         "Pick the STEP file in the Part models step, or switch the part back to a box.")
    rows = parts3d.load_shapes(gmsh, m["file"], bm.get("split") or {}, float(bm.get("heal") or 0), log)
    want = {r["id"]: r for r in bm["solids"]}
    keep, drop = [], []
    for r in rows:
        w = want.get(r["id"])
        if w is None:
            log(f"warning: {src['ref']}: solid '{r['name']}' ({r['id']}) is new in the STEP file and has no "
                "role yet; left out (review the part in the Part models step)")
        if w is None or w.get("role") not in ("source", "conductor"):
            drop += [(3, v) for v in r["vols"]]
        else:
            keep.append(r)
    missing = set(want) - {r["id"] for r in rows}
    if missing:
        log(f"warning: {src['ref']}: solids {', '.join(sorted(missing))} are no longer in the STEP file")
    if drop:
        occ.remove(drop, recursive=True)
    if not keep:
        raise ValueError(f"{src['ref']}: no solid of the 3D model is kept")
    T = parts3d.placement(fp, m["model"], cx, cy, z_top, ta)
    dts = [(3, v) for r in keep for v in r["vols"]]
    parts3d.transform(gmsh, dts, T, log)
    occ.synchronize()
    # Before merging with the board: how do the part's solids touch? Pairs the
    # booleans cannot merge (curved faces touching tangentially) lose their
    # heat-free member; solids with no face contact leading to the board are
    # left out now, so their line contacts do not cut the other solids' faces.
    # how the solids touch does not depend on where the part sits: use the
    # Part models analysis (cached per file + split; filled before the board
    # model was started), else work it out here (slow inside a big model)
    cached = parts3d.cached_inspect(m["key"], bm.get("split") or {}, float(bm.get("heal") or 0))
    if cached is not None and "areas" in cached:
        kept_ids = {r["id"] for r in keep}
        pairs = [p for p in cached.get("conflicts", []) if p[0] in kept_ids and p[1] in kept_ids]
        areas = {(x, y): (math.inf if ar < 0 else ar) for x, y, ar in cached["areas"]}
    else:
        pairs, areas = parts3d.contacts(gmsh, keep)
    names = {r["id"]: r["name"] for r in keep}
    roles = {r["id"]: want[r["id"]]["role"] for r in keep}
    drop2, bad = parts3d.resolve_conflicts(pairs, roles)
    if bad:
        raise ValueError(f"{src['ref']}: solids {', '.join(names[a] + ' / ' + names[b] for a, b in bad)} touch only "
                         "along curved faces and cannot be merged; set one of each pair to 'left out'")
    for k in drop2:
        log(f"warning: {src['ref']}: '{names[k]}' touches another solid only along curved faces, which cannot be "
            "merged (and carries no heat); left out")
    live = [r for r in keep if r["id"] not in drop2]
    z_reach = (z_top + 2 * ta + 0.02) if side == "top" else (-2 * ta - 0.02)
    grounded = set()
    for r in live:
        for v in r["vols"]:
            b = gmsh.model.getBoundingBox(3, v)
            if (b[2] <= z_reach) if side == "top" else (b[5] >= z_reach):
                grounded.add(r["id"])
    for k in parts3d.floating(live, areas, grounded):
        if roles[k] == "source":
            log(f"warning: {src['ref']}: '{names[k]}' makes heat but touches nothing that leads to the board; "
                "its heat can only leave through a convection boundary on that part's faces")
        else:
            drop2.add(k)
            log(f"note: {src['ref']}: '{names[k]}' touches nothing that leads to the board (air gaps or line "
                "contacts in the model); left out")
    if drop2:
        occ.remove([(3, v) for r in keep if r["id"] in drop2 for v in r["vols"]], recursive=True)
        occ.synchronize()
        keep = [r for r in keep if r["id"] not in drop2]
        dts = [(3, v) for r in keep for v in r["vols"]]
    if not keep:
        raise ValueError(f"{src['ref']}: no solid of the 3D model is left")
    if ta > 0:
        # the gap above each pad, from the cached tessellation (vertical rays,
        # no OCC): probing with OCC booleans inside the board model takes
        # minutes for a part with many pads and solids
        gaps = None
        if cached is not None and cached.get("rows"):
            fill = bm.get("fill_gap")
            fill = 0.2 if fill is None else float(fill)
            try:
                rows_k = [r for r in cached["rows"] if r["id"] in {k["id"] for k in keep}]
                B = parts3d.board_placement(fp, m["model"], ta)
                gaps = {d["i"]: d["gap_mm"] for d in parts3d.pad_contacts(fp, cached, B, side, rows_k, ta, fill, custom)}
            except Exception as e:     # noqa: BLE001
                log(f"note: {src['ref']}: pad gap check from the cached tessellation failed ({e}); probing with OCC")
                gaps = None
        _solder(gmsh, fp, src, ref, side, sgn, z_base, ta, keep, groups, kinds, poly_surface, extrude,
                top_cu, bot_cu, log, custom, gaps, local)
    _fillets(gmsh, fp, src, ref, side, z_top, groups, kinds, local, log)
    lo, hi = [1e9] * 3, [-1e9] * 3
    for d in dts:
        b = gmsh.model.getBoundingBox(*d)
        lo = [min(lo[k], b[k]) for k in range(3)]
        hi = [max(hi[k], b[k + 3]) for k in range(3)]
    diag = math.dist(lo, hi)
    user = float(bm.get("mesh_size") or 0)
    sizes = []
    for r in keep:
        name = f"src_{ref}_{r['id']}"
        groups[name] = [(3, v) for v in r["vols"]]
        kinds[name] = dict(kind="source", ref=src["ref"], solid=r["id"], solid_name=want[r["id"]].get("name") or r["name"],
                           role=want[r["id"]]["role"], pre_volume=sum(occ.getMass(3, v) for v in r["vols"]))
        # auto size: the part's size / 40, but no larger than the solid's
        # thickness (2 V / A: a plate's thickness, a wire's radius). Kept with
        # the geometry, so a cached geometry can be re-meshed at new sizes.
        vol = sum(occ.getMass(3, v) for v in r["vols"])
        area = sum(occ.getMass(2, f) for v in r["vols"]
                   for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False))
        thick = 2 * vol / area if area > 0 else diag
        kinds[name]["auto_size"] = round(min(diag / 40, thick), 3)
        part_size[name] = _part_size(kinds[name], user, mesh)
        sizes.append(part_size[name])
    gap = (lo[2] - z_top) if side == "top" else (0.0 - hi[2])
    if gap > ta + 1e-3:
        log(f"note: {src['ref']}: the lowest point of its model is {gap - ta:.3f} mm above the solder; "
            "only solids touching the solder or the board conduct heat into it")
    log(f"{src['ref']}: 3D model {m['file'].name}: {len(keep)} solid group(s) kept, {len(rows) - len(keep)} left out, "
        f"element size {min(sizes):.3g}" + (f"..{max(sizes):.3g}" if max(sizes) > min(sizes) else "") + " mm")
    z_far = hi[2] if side == "top" else lo[2]
    return dict(ref=src["ref"], group=None, groups=[f"src_{ref}_{r['id']}" for r in keep], side=side, z_far=z_far,
                outline=[(lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1])], step=True)


def _part_size(kind: dict, user: float, mesh: dict) -> float:
    """Element size inside a STEP solid: the part's own size if set, else
    its auto size, no finer than the 'in heat sources' size (or, per part,
    half that part's near size: mesh["_near"]), capped at max."""
    near = (mesh.get("_near") or {}).get(kind.get("ref"))
    floor = 0.5 * near if near else float(mesh.get("source") or mesh["fine"])
    size = user if user > 0 else max(floor, kind["auto_size"])
    return min(size, mesh["max"])
