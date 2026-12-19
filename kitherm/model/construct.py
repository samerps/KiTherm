"""The board geometry built from scratch: dielectric slabs, vias, copper,
heat sources, the crop to the region and the fragment into one conformal
model, saved to the geometry cache.
"""
from __future__ import annotations

import json
import math
import os
import time

from .. import kicad, project as P
from .cache import _load_geometry, _save_geometry
from .checks import _check_box_sources, _drop_floating
from .copper import _bbox, _covered, _land_touches, _near, _plane_vertices
from .frame import Frame, _shape_tools
from .kicad_copper import _kicad_copper
from .options import gmsh_threads
from .pads import _pad_attach
from .parts import _step_source
from .vias import _convex_hull, _via_blocks


def _dielectric(fr: Frame, poly_surface, extrude, groups, kinds):
    """One slab of the board outline per dielectric layer."""
    board, levels, log = fr.board, fr.levels, fr.log
    outer, holes = board.outline[0], board.outline[1:]
    for i, l in enumerate(levels):
        if l["type"] != "dielectric":
            continue
        z0, z1 = l["z0"], l["z1"]
        # embed the inner copper layer directly above (not the top layer)
        if i + 1 < len(levels) - 1 and levels[i + 1]["type"] == "copper":
            z1 = levels[i + 1]["z1"]
        s = poly_surface(outer, z0, holes)
        name = "diel_" + P.safe(l["name"])
        groups[name] = extrude(s, z1 - z0)
        kinds[name] = dict(kind="dielectric", layer=l["name"])
    log(f"dielectric slabs: {sum(1 for k in kinds.values() if k['kind'] == 'dielectric')}")


def _kicad_copper_step(fr: Frame):
    """KiCad's own copper export (kicad-cli), or None: the built-in reader."""
    geo, board_file, out, log, keep_nets = fr.geo, fr.board_file, fr.out, fr.log, fr.keep_nets
    cu_step = None
    if geo.get("copper_source", "kicad") == "kicad":
        from .. import kicad_step
        try:
            cu_step = kicad_step.export(board_file, out, geo.get("include_tracks", True),
                                        geo.get("include_zones", True), log, nets=keep_nets)
        except Exception as e:     # noqa: BLE001
            log(f"note: copper from KiCad not available ({e}); using the built-in copper reader")
    return cu_step


def _vias(fr: Frame, extrude, groups, kinds):
    """Vias and plated holes as prisms (or dense arrays as blocks), grouped by
    drill and span; returns via_meta (for previews) and each copper layer's
    via lands."""
    geo, board, occ, local, on_net, in_region = fr.geo, fr.board, fr.occ, fr.local, fr.on_net, fr.in_region
    z_of, copper_names, top_cu, bot_cu, log = fr.z_of, fr.copper_names, fr.top_cu, fr.bot_cu, fr.log
    via_groups: dict[float, list] = {}
    pth_groups: dict = {}       # components' plated holes, same keys
    via_meta: list = []               # (board x, board y, drill, z0, z1) for previews
    n_via = 0
    lands: dict[str, list] = {c: [] for c in copper_names}
    if geo.get("include_vias", True):
        holes_list = []      # (x, y, drill, lower layer, upper layer)
        for v in board.vias:
            if not on_net(v.net):
                continue
            la, lb = v.layers
            if la not in z_of or lb not in z_of:
                la, lb = top_cu, bot_cu
            holes_list.append((v.x, v.y, v.drill, la, lb, False))
            span = sorted([copper_names.index(la), copper_names.index(lb)])
            for c in copper_names[span[0]:span[1] + 1]:
                lands[c].append((kicad.circle_points(v.x, v.y, v.size / 2, 16), (v.x, v.y), v.size / 2))
        for fp in board.footprints:
            for p in fp.pads:
                if p.type == "thru_hole" and p.drill > 0 and on_net(p.net):
                    # a component's plated hole: soldered (materials.pth_fill_k)
                    holes_list.append((p.x, p.y, p.drill, top_cu, bot_cu, True))
        holes_list = [h for h in holes_list if h[2] > 0 and in_region([(h[0], h[1])])]
        n_blk = 0
        if geo.get("via_mode", "prisms") == "blocks":
            # Experimental: each dense via array becomes one block (anisotropic
            # conductivity, elmer.body_conductivity) instead of one prism per via
            for blk, members in _via_blocks([h for h in holes_list if not h[5]]).items():
                d, la, lb = blk[:3]
                za, zb = sorted([z_of[la], z_of[lb]])
                z0, z1 = za[1], zb[0]
                if z1 - z0 <= 1e-6:
                    continue
                pts_b = [(x, y) for x, y, *_ in members]
                pitch = blk[3]
                corners = [local(x + sx * pitch / 2, y + sy * pitch / 2) for x, y in pts_b for sx in (-1, 1) for sy in (-1, 1)]
                hull = _convex_hull(corners)
                area = abs(kicad.poly_area(hull))
                pp = [occ.addPoint(u_, w_, z0) for u_, w_ in hull]
                ll = [occ.addLine(pp[k], pp[(k + 1) % len(pp)]) for k in range(len(pp))]
                face = occ.addPlaneSurface([occ.addCurveLoop(ll)])
                n_blk += 1
                name = f"via_blk_{n_blk}"
                groups[name] = extrude(face, z1 - z0)
                kinds[name] = dict(kind="via", block=True, drill=round(d, 4), count=len(members),
                                   area=round(area, 4), pitch=round(pitch, 4), layers=[la, lb],
                                   z0=round(z0, 5), z1=round(z1, 5))
                for x, y, *_ in members:
                    via_meta.append((round(x, 4), round(y, 4), d, round(z0, 5), round(z1, 5)))
                done = {(round(x, 6), round(y, 6)) for x, y, *_ in members}
                holes_list = [h for h in holes_list if (round(h[0], 6), round(h[1], 6)) not in done]
            log(f"via blocks: {n_blk} (dense arrays as one anisotropic block each)")
        for x, y, d, la, lb, pth in holes_list:
            za, zb = sorted([z_of[la], z_of[lb]])
            z0, z1 = za[1], zb[0]          # dielectric between the outer lands
            if z1 - z0 <= 1e-6:
                continue
            via_meta.append((round(x, 4), round(y, 4), d, round(z0, 5), round(z1, 5)))
            u, w = local(x, y)
            # 8-sided prism with the drill's area (not a true cylinder): all
            # faces planar, so the thin bands where a via crosses 35 um copper
            # levels mesh cleanly
            n_side = int(os.environ.get("KT_VIA_SIDES", "8"))
            r_eq = d / 2 * math.sqrt(2 * math.pi / (n_side * math.sin(2 * math.pi / n_side)))
            ring = [(u + r_eq * math.cos(2 * math.pi * k / n_side), w + r_eq * math.sin(2 * math.pi * k / n_side))
                    for k in range(n_side)]
            pp = [occ.addPoint(x, y, z0) for x, y in ring]
            ll = [occ.addLine(pp[k], pp[(k + 1) % n_side]) for k in range(n_side)]
            face = occ.addPlaneSurface([occ.addCurveLoop(ll)])
            prism = [e for e in occ.extrude([(2, face)], 0, 0, z1 - z0) if e[0] == 3]
            # one group per drill size, and per span for blind / buried /
            # micro vias (through-only boards keep the names via_1, via_2, ...)
            full = abs(z0 - z_of[bot_cu][1]) < 1e-6 and abs(z1 - z_of[top_cu][0]) < 1e-6
            vkey = (round(d, 4),) if full else (round(d, 4), round(z0, 5), round(z1, 5))
            (pth_groups if pth else via_groups).setdefault(vkey, []).extend(prism)
            n_via += 1
    full_span = (round(z_of[bot_cu][1], 5), round(z_of[top_cu][0], 5)) if copper_names else (0, 0)
    for i, (gk, ents) in enumerate(sorted(via_groups.items(), key=lambda kv: (kv[0][0], kv[0][1:] or full_span))):
        z0g, z1g = gk[1:] or full_span
        groups[f"via_{i + 1}"] = ents
        kinds[f"via_{i + 1}"] = dict(kind="via", drill=gk[0], count=len(ents), z0=z0g, z1=z1g,
                                     span="through" if len(gk) == 1 else "partial")
    # components' plated holes (the lead's solder fills what the lead leaves)
    for i, (gk, ents) in enumerate(sorted(pth_groups.items(), key=lambda kv: (kv[0][0], kv[0][1:] or full_span))):
        z0g, z1g = gk[1:] or full_span
        groups[f"via_pth_{i + 1}"] = ents
        kinds[f"via_pth_{i + 1}"] = dict(kind="via", pth=True, drill=gk[0], count=len(ents), z0=z0g, z1=z1g,
                                         span="through" if len(gk) == 1 else "partial")
    log(f"vias/plated holes: {n_via} in {len(via_groups) + len(pth_groups)} drill size / span group(s)"
        + (f" ({len(pth_groups)} of component holes)" if pth_groups else ""))
    return via_meta, lands


def _copper(fr: Frame, cu_step, lands, poly_surface, extrude, groups, kinds, fused3d):
    """Each copper layer: KiCad's copper (cu_step), else zones, pads, tracks
    and via lands from the board file, merged in 2D and extruded."""
    gmsh, geo, board, occ, on_net, in_region = fr.gmsh, fr.geo, fr.board, fr.occ, fr.on_net, fr.in_region
    z_of, copper_names, top_cu, bot_cu, cx, cy, log = fr.z_of, fr.copper_names, fr.top_cu, fr.bot_cu, fr.cx, fr.cy, fr.log
    cu_kicad = None
    if cu_step is not None:
        try:
            cu_kicad = _kicad_copper(gmsh, cu_step, z_of, copper_names, cx, cy, board, extrude, log)
        except Exception as e:     # noqa: BLE001
            log(f"note: the KiCad copper could not be used ({e}); using the built-in copper reader")
    for c, vols in (cu_kicad or {}).items():
        if vols:
            groups["cu_" + P.safe(c)] = vols
            kinds["cu_" + P.safe(c)] = dict(kind="copper", layer=c, source="kicad")
    for c in ([] if cu_kicad is not None else copper_names):
        z0, z1 = z_of[c]
        polys = []
        if geo.get("include_zones", True):
            polys += [kicad.unfracture(p.pts) for p in board.zones if p.layer == c and on_net(p.net)]
            polys += [kicad.unfracture(g.pts) for g in board.graphics if g.layer == c and on_net(g.net)]
        zones_c = [(o, h, _bbox(o), [_bbox(x) for x in h]) for o, h in polys]
        small = []
        for fp in board.footprints:
            for p in fp.pads:
                if c in p.layers and on_net(p.net) and kicad.pad_has_copper(p):
                    small += kicad.pad_polygons(p, geo.get("custom_pads", True))
        if geo.get("include_tracks", True):
            small += [kicad.track_polygon(*t[2:]) for t in board.tracks if t[0] == c and on_net(t[1])]
        # A via's land on a layer where it touches no other copper (the via
        # passes through a plane's clearance hole) is an isolated ring that
        # carries no heat, and the board can be fabricated without it. Each
        # one is a separate small solid pierced by the via: on the 4-layer buck DC-DC board the
        # 263 isolated lands took 445 s of the 727 s fragment.
        # On an outer layer the land is kept: it is the via's face to a cold
        # plate, a heatsink or the air (dropped, the via touched a cold plate
        # only through its drill-sized end, 71 um up in the laminate: on the
        # buck DC-DC board under a cold plate Q2 read 2.1 K too hot).
        keep_all = bool(os.environ.get("KT_KEEP_ISOLATED_LANDS")) or c in (top_cu, bot_cu)
        n_iso = 0
        for pts, cxy, r in lands[c]:
            if keep_all or _covered(pts, zones_c) or _land_touches(cxy, r, polys, small):
                small.append(pts)
            else:
                n_iso += 1
        # pads, tracks and lands lying wholly inside a zone add nothing and make
        # the boolean operations much slower on boards with copper planes
        n_cov = 0
        for pts in small:
            if _covered(pts, zones_c):
                n_cov += 1
            else:
                polys.append((pts, []))
        faces = []
        for pts, holes_ in polys:
            if not in_region(pts):
                continue
            s = poly_surface(pts, z0, holes_)
            if s:
                faces.append((2, s))
        if not faces:
            continue
        # merge the outlines in 2D, then extrude once: much faster than
        # fusing 3D solids. Fall back to 3D if the 2D union fails.
        vols = []
        try:
            merged = faces
            if len(faces) > 1:
                merged, _ = occ.fuse(faces[:1], faces[1:])
            for f in merged:
                if f[0] == 2:
                    vols += extrude(f[1], z1 - z0)
        except Exception as e:     # noqa: BLE001
            log(f"note: 2D copper union on {c} failed ({e}); fusing in 3D")
            fused3d.add("cu_" + P.safe(c))
            vols = [e for f in faces for e in occ.extrude([f], 0, 0, z1 - z0) if e[0] == 3]
            if len(vols) > 1:
                try:
                    vols, _ = occ.fuse(vols[:1], vols[1:])
                except Exception as e2:     # noqa: BLE001  (fragment resolves overlaps anyway)
                    log(f"warning: copper fuse on {c} failed ({e2}); continuing unfused")
        name = "cu_" + P.safe(c)
        groups[name] = vols
        kinds[name] = dict(kind="copper", layer=c)
        log(f"copper {c}: {len(polys)} shapes ({n_cov} pads/tracks inside zones skipped"
            + (f", {n_iso} isolated via lands left out" if n_iso else "") + ")")


def _sources(fr: Frame, poly_surface, extrude, groups, kinds):
    """The heat sources: a STEP part's solids (_step_source) or a box body on
    its attach layer; returns sources_meta and the STEP groups' mesh sizes."""
    gmsh, proj, board, board_file, geo, mesh = fr.gmsh, fr.proj, fr.board, fr.board_file, fr.geo, fr.mesh
    occ, local, cx, cy, z_top, top_cu, bot_cu, log = fr.occ, fr.local, fr.cx, fr.cy, fr.z_top, fr.top_cu, fr.bot_cu, fr.log
    skip_refs = fr.skip_refs
    sources_meta = []
    part_size: dict[str, float] = {}          # STEP-model group -> mesh size
    for src in proj.get("sources", []):
        if src["ref"] in skip_refs:
            continue
        fp = board.footprint(src["ref"])
        if fp is None:
            raise ValueError(f"heat source {src['ref']} not found on the board")
        if P.step_model(src):
            sources_meta.append(_step_source(gmsh, board, board_file, fp, src, groups, kinds, part_size,
                                             poly_surface, extrude, local, cx, cy, z_top, top_cu, bot_cu,
                                             mesh, log, geo.get("custom_pads", True)))
            continue
        sources_meta.append(_box_source(fr, src, fp, poly_surface, extrude, groups, kinds))
    occ.synchronize()
    log(f"heat sources: {len(sources_meta)}")
    return sources_meta, part_size


def _box_source(fr: Frame, src, fp, poly_surface, extrude, groups, kinds) -> dict:
    """A box heat source: its body on an attach layer (the whole footprint, or
    its pads), the attach reaching down to the laminate where no copper lies."""
    gmsh, geo, occ, levels, local, on_net = fr.gmsh, fr.geo, fr.occ, fr.levels, fr.local, fr.on_net
    z_top, top_cu, bot_cu, log = fr.z_top, fr.top_cu, fr.bot_cu, fr.log
    b, a = src["body"], src["attach"]
    box = (b["cx"] - b["w"] / 2, b["cy"] - b["h"] / 2, b["cx"] + b["w"] / 2, b["cy"] + b["h"] / 2)
    outline = fp.box_board(box)
    ta = max(0.0, a.get("t", 0.0))
    side = fp.side
    sgn = 1 if side == "top" else -1
    z_base = z_top if side == "top" else 0.0
    ref = P.safe(src["ref"])
    if ta > 0:
        if src.get("contact") == "pads":
            layer = top_cu if side == "top" else bot_cu
            pads = [pts for p in fp.pads if layer in p.layers and kicad.pad_solderable(p)
                    for pts in kicad.pad_polygons(p, geo.get("custom_pads", True))]
            if not pads:
                log(f"warning: {src['ref']} has no pads on {layer}; using full contact")
                pads = [outline]
            else:
                # pads beyond the body (a package's leads, with a body sized to the
                # package outline) still get attach, standing alone outside the body
                n_out = sum(1 for q in pads if not kicad.point_in_poly(
                    (sum(x for x, _ in q) / len(q), sum(y for _, y in q) / len(q)), outline))
                if n_out:
                    log(f"note: {src['ref']}: {n_out} of its {len(pads)} pad shapes on {layer} lie outside "
                        "its body; their attach stands alone there (a lead outside the package)")
        else:
            pads = [outline]
        occ.synchronize()
        cxs, cys = _plane_vertices(gmsh, groups.get("cu_" + P.safe(layer if src.get("contact") == "pads" else
                                                                (top_cu if side == "top" else bot_cu)), []), z_base)

        # snapped onto the copper's own vertices (KiCad's copper is ~1 nm off)
        def snap(q):
            return (_near(cxs, q[0]), _near(cys, q[1]))
        att, n_kept = _pad_attach(gmsh, pads, z_base, sgn * ta, poly_surface, extrude, snap)
        if len(pads) > 1:
            a_att = sum(occ.getMass(*e) for e in att) / ta
            log(f"{src['ref']}: attach on {len(pads)} pad shapes"
                + (f" ({len(pads) - n_kept} inside larger pads left out)" if n_kept < len(pads) else "")
                + f", {a_att:.4g} mm²")
        # Where no copper lies under the attach (bare laminate, a pad on a net left
        # out), the outer copper level is empty there and the attach, which starts
        # at the copper's top, would float above the laminate: fill that gap with
        # the attach material, down to the laminate. Under pad contact only the
        # pads on nets left out can lack copper (both copper readers keep every
        # pad of a kept net), so the fill and its cut against the copper, ~45 s
        # per TOLL FET with KiCad's copper, are skipped for the others.
        if src.get("contact") == "pads" and pads[0] is not outline:
            fill_pads = [pts for p in fp.pads if layer in p.layers and not on_net(p.net)
                         and kicad.pad_solderable(p) for pts in kicad.pad_polygons(p, geo.get("custom_pads", True))]
        else:
            fill_pads = pads
        lev = levels[-1] if side == "top" else levels[0]
        t_lev = lev["z1"] - lev["z0"]
        if lev["type"] == "copper" and t_lev > 0 and fill_pads:
            z_lam = lev["z0"] if side == "top" else lev["z1"]
            fill, _ = _pad_attach(gmsh, fill_pads, z_lam, sgn * t_lev, poly_surface, extrude, snap)
            if fill:
                occ.synchronize()
                fb = [occ.getBoundingBox(*e) for e in fill]
                flo = [min(b_[k] for b_ in fb) for k in range(3)]
                fhi = [max(b_[k + 3] for b_ in fb) for k in range(3)]
                cu_here = []
                for e in groups.get("cu_" + P.safe(top_cu if side == "top" else bot_cu), []):
                    cb = occ.getBoundingBox(*e)
                    if all(cb[k] <= fhi[k] and cb[k + 3] >= flo[k] for k in range(3)):
                        cu_here.append(e)
                a0 = sum(occ.getMass(*e) for e in fill)
                if cu_here:
                    try:
                        fill, _ = occ.cut(fill, cu_here, removeObject=True, removeTool=False)
                    except Exception:      # noqa: BLE001  (the whole footprint is copper)
                        fill = []
                    fill = [e for e in fill if e[0] == 3]
                occ.synchronize()
                a1 = sum(occ.getMass(*e) for e in fill)
                if fill and a1 > 1e-6 * max(a0, 1e-12):
                    att += fill
                    log(f"note: {src['ref']}: {a1 / t_lev:.3g} mm² of its attach has no copper under it; "
                        "the attach reaches down to the laminate there")
                elif fill:
                    occ.remove(fill, recursive=True)
        groups[f"att_{ref}"] = att
        kinds[f"att_{ref}"] = dict(kind="attach", ref=src["ref"])
    s = poly_surface(outline, z_base + sgn * ta)
    groups[f"src_{ref}"] = extrude(s, sgn * b["t"])
    kinds[f"src_{ref}"] = dict(kind="source", ref=src["ref"])
    z_far = z_base + sgn * (ta + b["t"])
    return dict(ref=src["ref"], group=f"src_{ref}", side=side, z_far=z_far,
                outline=[local(*p) for p in outline])


def _crop_to_region(fr: Frame, groups, kinds, part_size, sources_meta, fused3d) -> set:
    """Cut what still reaches past the region (vias, copper fused in 3D, STEP
    solids crossing its edge); returns the refs of the parts that cross it."""
    occ, region, local, z_top, log = fr.occ, fr.region, fr.local, fr.z_top, fr.log
    rx0, ry0, rx1, ry1 = fr.rx0, fr.ry0, fr.rx1, fr.ry1
    crossed: set[str] = set()
    if region:
        u0, v1 = local(rx0, ry0)
        u1, v0 = local(rx1, ry1)
        zlo = min([0.0] + [s["z_far"] for s in sources_meta]) - 1
        zhi = max([z_top] + [s["z_far"] for s in sources_meta]) + 1
        # faces were already clipped in 2D; only vias crossing the edge and
        # copper that fell back to 3D fusing still need a 3D crop
        def crosses(name):         # a STEP solid needs cropping only if it reaches past the region
            for d in groups[name]:
                bb = occ.getBoundingBox(*d)
                if bb[0] < u0 or bb[1] < v0 or bb[3] > u1 or bb[4] > v1:
                    return True
            return False
        cut_parts = [n for n in groups if n in part_size and crosses(n)]
        for ref_ in dict.fromkeys(kinds[n]["ref"] for n in cut_parts):
            crossed.add(ref_)
            log(f"warning: {ref_} crosses the edge of the region simulated: only its part inside the region is "
                "modelled")
        for name in [n for n in groups if n.startswith("via_") or n in fused3d or n in cut_parts]:
            box = occ.addBox(u0, v0, zlo, u1 - u0, v1 - v0, zhi - zlo)
            try:
                res, _ = occ.intersect(groups[name], [(3, box)], removeObject=True, removeTool=True)
            except Exception:          # noqa: BLE001
                res = []
            res = [e for e in res if e[0] == 3]
            if res:
                groups[name] = res
            else:
                del groups[name]
            if name in part_size:     # (the damage check compares with what the crop left)
                occ.synchronize()
                kinds[name]["pre_volume"] = sum(occ.getMass(*e) for e in res)
                if not res:
                    part_size.pop(name)
                    log(f"note: {kinds[name]['ref']}: solid '{kinds[name].get('solid_name')}' lies outside the "
                        "region simulated; left out")
        occ.synchronize()
        log(f"cropped to region x {rx0}..{rx1}, y {ry0}..{ry1} mm")
    return crossed


def _fragment(fr: Frame, groups, kinds, part_size) -> dict:
    """One conformal model (OpenCASCADE fragment): later groups win overlaps.
    Returns owner (volume tag -> group); stops on a damaged STEP solid."""
    gmsh, occ, out, log, t_start = fr.gmsh, fr.occ, fr.out, fr.log, fr.t_start
    order = [k for k in groups if k.startswith("diel_")] + \
            [k for k in groups if k.startswith("via_")] + \
            [k for k in groups if k.startswith("cu_")] + \
            [k for k in groups if k.startswith("att_")] + \
            [k for k in groups if k.startswith("src_")]
    obj = [e for k in order for e in groups[k]]
    # OpenCASCADE's own switches (experiments: KT_OCC_PARALLEL, KT_OCC_SIMPLIFY)
    if os.environ.get("KT_OCC_PARALLEL"):
        gmsh.option.setNumber("General.NumThreads", gmsh_threads())
        gmsh.option.setNumber("Geometry.OCCParallel", int(os.environ["KT_OCC_PARALLEL"]))
    if os.environ.get("KT_OCC_SIMPLIFY") is not None:
        gmsh.option.setNumber("Geometry.OCCBooleanSimplify", int(os.environ["KT_OCC_SIMPLIFY"]))
    log(f"fragmenting {len(obj)} solids ...")
    t_frag = time.time()
    _, mapping = occ.fragment(obj, [])
    occ.synchronize()
    log("fragment done")
    if os.environ.get("KT_DEBUG"):
        import collections
        for d, v in gmsh.model.getEntities(3):
            b = gmsh.model.getBoundary([(3, v)], oriented=False, combined=False)
            c = collections.Counter(t for _, t in b)
            for t, n in c.items():
                if n > 1:
                    bb = gmsh.model.getBoundingBox(2, t)
                    log(f"DEBUG face {t} appears {n}x in volume {v}: bbox {[round(x, 4) for x in bb]}")
        for d, v in gmsh.model.getEntities(3):
            m = occ.getMass(3, v)
            bb = gmsh.model.getBoundingBox(3, v)
            ext = min(bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2])
            if m < 1e-6 or ext < 1e-4:
                log(f"DEBUG tiny volume {v} (?): mass {m:.3g} mm3, bbox {[round(x, 4) for x in bb]}")
        for d, sface in gmsh.model.getEntities(2):
            up, _ = gmsh.model.getAdjacencies(2, sface)
            if len(up) == 0 or len(up) > 2:
                bb = gmsh.model.getBoundingBox(2, sface)
                log(f"DEBUG face {sface} has {len(up)} volumes: bbox {[round(x, 4) for x in bb]}")
    if os.environ.get("KT_STOP_AFTER") == "fragment_raw":
        gmsh.write(str(out / "debug_geometry.brep"))
        gmsh.finalize()
        raise SystemExit("stopped after fragment (KT_STOP_AFTER)")
    owner: dict[int, str] = {}
    pieces_of: dict[str, set] = {}        # every piece each group's solids became (shared ones included)
    i = 0
    for k in order:
        for _ in groups[k]:
            for e in mapping[i]:
                if e[0] == 3:
                    owner[e[1]] = k
                    pieces_of.setdefault(k, set()).add(e[1])
            i += 1
    if os.environ.get("KT_STOP_AFTER") == "fragment_stats":
        vol_by = {}
        for t, k in owner.items():
            g = k.split("_")[0] if k.startswith(("via_", "src_", "att_")) else k
            vol_by.setdefault(g, [0, 0.0])
            vol_by[g][0] += 1
            vol_by[g][1] += occ.getMass(3, t)
        stats = dict(fragment_s=round(time.time() - t_frag, 1), solids_in=len(obj),
                     volumes=len(gmsh.model.getEntities(3)), faces=len(gmsh.model.getEntities(2)),
                     curves=len(gmsh.model.getEntities(1)), groups=vol_by,
                     build_s=round(time.time() - t_start, 1))
        (out / "fragment_stats.json").write_text(json.dumps(stats, indent=1))
        log(f"fragment stats: {stats['fragment_s']} s, {stats['volumes']} volumes, {stats['faces']} faces")
        gmsh.finalize()
        raise SystemExit(0)
    if part_size:
        # A STEP solid is damaged if its pieces no longer add up to its volume
        # (the boolean failed on it). Pieces it shares with another solid
        # (solids drawn overlapping, e.g. IHLP terminals reaching into the
        # body) are fine: the overlap goes to the later group.
        for k in part_size:
            pre = kinds[k]["pre_volume"]
            got = sum(occ.getMass(3, t) for t in pieces_of.get(k, ()))
            if pre > 0 and got < 0.99 * pre:
                gmsh.finalize()
                raise RuntimeError(
                    f"{kinds[k]['ref']}: solid '{kinds[k]['solid_name']}' was damaged when merging it with the board "
                    f"({got:.3g} of {pre:.3g} mm3 left). This happens with solids that touch others only "
                    "along curved faces. Leave out the solid it touches, or the solid itself (Part models step).")
            kept = sum(occ.getMass(3, t) for t, kk in owner.items() if kk == k)
            if pre > 0 and kept < 0.99 * pre:
                others = sorted({kinds[owner[t]].get("solid_name") or owner[t]
                                 for t in pieces_of.get(k, ()) if owner.get(t) != k})
                log(f"note: {kinds[k]['ref']}: {pre - kept:.3g} mm3 of '{kinds[k]['solid_name']}' overlaps "
                    f"{', '.join(others) or 'another body'} in the model; the overlap belongs to the latter")
    return owner


def _construct(fr: Frame, gkey, _use_cache: bool):
    """Build the board geometry from scratch, merge it and save it to the
    geometry cache. Returns (owner, kinds, sources_meta, via_meta, part_size),
    or None when the saved geometry could not be read back (the files are
    gone and Gmsh is finalized: build again without the cache)."""
    gmsh, proj, out, log = fr.gmsh, fr.proj, fr.out, fr.log
    poly_surface, extrude, skipped = _shape_tools(fr)
    groups: dict[str, list] = {}
    kinds: dict[str, dict] = {}
    fused3d: set[str] = set()

    # ---- dielectric slabs -----------------------------------------------------
    _dielectric(fr, poly_surface, extrude, groups, kinds)

    # ---- copper source: KiCad's own export (kicad-cli), else the built-in reader
    cu_step = _kicad_copper_step(fr)

    # ---- vias and plated holes ------------------------------------------------
    via_meta, lands = _vias(fr, extrude, groups, kinds)

    # ---- copper ----------------------------------------------------------------
    _copper(fr, cu_step, lands, poly_surface, extrude, groups, kinds, fused3d)

    # ---- heat sources -----------------------------------------------------------
    sources_meta, part_size = _sources(fr, poly_surface, extrude, groups, kinds)
    if skipped:
        log(f"warning: {len(skipped)} copper shape(s) could not be built and were skipped "
            f"(first error: {skipped[0]})")

    # ---- crop to region ---------------------------------------------------------
    crossed = _crop_to_region(fr, groups, kinds, part_size, sources_meta, fused3d)

    # ---- fragment: one conformal model, later groups win overlaps ---------------
    owner = _fragment(fr, groups, kinds, part_size)
    if part_size:
        _drop_floating(gmsh, owner, kinds, proj, log, crossed)
    _check_box_sources(gmsh, owner, kinds)
    _save_geometry(gmsh, out, gkey, owner, kinds, sources_meta, via_meta, log)
    # mesh the geometry as read back from the file, exactly like a build
    # from the cache: one path for both (and a fresh build meshing the
    # model straight after the fragment crashed inside Gmsh now and then)
    if _use_cache and (out / "geometry.json").exists():
        gmsh.clear()
        gmsh.model.add("board")
        again = _load_geometry(gmsh, out, gkey, log)
        if again is None:
            gmsh.finalize()
            for f in ("geometry.brep", "geometry.json"):
                (out / f).unlink(missing_ok=True)
            log("note: the geometry could not be read back; building once more without the cache")
            return None
        owner = again[0]
    return owner, kinds, sources_meta, via_meta, part_size
