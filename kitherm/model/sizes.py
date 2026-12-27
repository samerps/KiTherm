"""Element sizes: the mesh size fields (near the heat sources or per part,
along pad edges, graded copper, STEP solids, adaptive size maps) and
Gmsh's meshing options.
"""
from __future__ import annotations

import os

from ..current import spec
from .frame import Frame
from .options import gmsh_threads

PAD_EDGE_FRACTION = 0.25        # pad-edge element size = this x the part's near size
TRACK_EDGE_FRACTION = 0.2       # element size along the edges of a track with a current = this x its width
TRACK_EDGE_GROWTH = 0.4         # and how much it grows per mm away from them


def _pad_edge_fields(gmsh, owner, sources_meta, levels, per_part, fine, size_max, board_vols, mesh):
    """Size fields along the edges of the outer copper under and right next to
    each heat source (pads, the edge of a pour under it): the part's near size
    x PAD_EDGE_FRACTION at the edge, growing to the near size over a few
    near sizes. mesh["pad_edges"] = False turns it off; mesh["pad_edge_frac"]
    changes the fraction (0.25: near / 10 gave 0.4-1 % more on the analytic
    cases and the 4-layer buck DC-DC board for 30-70 % more elements).
    -> ([field tags], log text)."""
    if mesh.get("pad_edges") is False or not board_vols or not sources_meta:
        return [], ""
    mdl = gmsh.model
    out, notes = [], []
    cu_tags = {t for t, k in owner.items() if k.startswith("cu_")}
    for sm in sources_meta:
        ref = sm["ref"]
        near = (per_part.get(ref) or {}).get("near") if per_part else None
        near = float(near or fine)
        h = max(0.005, float(mesh.get("pad_edge_frac") or PAD_EDGE_FRACTION) * near)
        lev = levels[-1] if sm.get("side", "top") == "top" else levels[0]
        if lev["type"] != "copper":
            continue
        xs = [q[0] for q in sm["outline"]]
        ys = [q[1] for q in sm["outline"]]
        m = near                       # copper edges up to one near size outside the part count too
        eps = 1e-4
        ents = mdl.getEntitiesInBoundingBox(min(xs) - m, min(ys) - m, lev["z0"] - eps,
                                            max(xs) + m, max(ys) + m, lev["z1"] + eps, dim=1)
        curves = []
        for _, c in ents:
            surfs = mdl.getAdjacencies(1, c)[0]
            if any(v in cu_tags for f in surfs for v in mdl.getAdjacencies(2, f)[0]):
                curves.append(c)
        if not curves:
            continue
        fd = mdl.mesh.field.add("Distance")
        mdl.mesh.field.setNumbers(fd, "CurvesList", curves)
        mdl.mesh.field.setNumber(fd, "Sampling", 40)
        ft = mdl.mesh.field.add("Threshold")
        mdl.mesh.field.setNumber(ft, "InField", fd)
        mdl.mesh.field.setNumber(ft, "SizeMin", h)
        mdl.mesh.field.setNumber(ft, "SizeMax", size_max)
        mdl.mesh.field.setNumber(ft, "DistMin", h)
        mdl.mesh.field.setNumber(ft, "DistMax", h + 4 * near + 2 * size_max)
        fr = mdl.mesh.field.add("Restrict")
        mdl.mesh.field.setNumber(fr, "InField", ft)
        mdl.mesh.field.setNumbers(fr, "VolumesList", board_vols)
        mdl.mesh.field.setNumber(fr, "IncludeBoundary", 1)
        out.append(fr)
        notes.append(f"{ref} {h:g}")
    return out, ("pad edges " + ", ".join(notes) + " mm") if notes else ""


def _track_edge_fields(fr: Frame, owner, board_vols):
    """Size fields along the edges of the tracks of nets with a current (the
    project's currents): TRACK_EDGE_FRACTION x the track's width at the edge,
    growing away from it. Such a track heats itself, and most of its rise is in
    the laminate within a few track widths: at the usual sizes a lone 0.7 mm
    track on a cold plate read 40 % low, with these 12 % (test_copper_heat.py). A track inside a
    pour has no edges of its own and changes nothing. mesh["track_edges"] =
    False turns it off; mesh["track_edge_frac"] changes the fraction.
    -> ([field tags], log text)."""
    import numpy as np
    if fr.mesh.get("track_edges") is False or not board_vols or not fr.geo.get("include_tracks", True):
        return [], ""
    nets = spec.track_nets(fr.proj, fr.board)
    tracks = {}
    for layer, net, xa, ya, xb, yb, w in fr.board.tracks:
        if net in nets and fr.on_net(net) and fr.in_region([(xa, ya), (xb, yb)]):
            tracks.setdefault(layer, []).append((*fr.local(xa, ya), *fr.local(xb, yb), w))
    mdl = fr.gmsh.model
    cu = [t for t, k in owner.items() if k.startswith("cu_")]
    curves = {c for v in cu for f in mdl.getAdjacencies(3, v)[1] for c in mdl.getAdjacencies(2, f)[1]} if tracks else ()
    by_width: dict = {}
    for c in curves:
        lo, hi = mdl.getParametrizationBounds(1, c)
        P = np.array(mdl.getValue(1, c, [lo[0] + f * (hi[0] - lo[0]) for f in (0.2, 0.5, 0.8)])).reshape(3, 3)
        if abs(P[2, 2] - P[0, 2]) > 1e-4:
            continue                                     # upright, between the copper's two faces
        for lev in fr.levels:
            if lev["type"] == "copper" and lev["z0"] - 1e-3 < P[1, 2] < lev["z1"] + 1e-3 and lev["name"] in tracks:
                t = np.array(tracks[lev["name"]], float)
                a, u = t[:, 0:2], t[:, 2:4] - t[:, 0:2]
                at = np.clip(np.einsum("pti,ti->pt", P[:, None, :2] - a, u) / np.maximum((u * u).sum(1), 1e-12), 0, 1)
                off = np.linalg.norm(P[:, None, :2] - a - at[..., None] * u, axis=2) - t[:, 4] / 2
                hit = np.flatnonzero((np.abs(off) < 5e-3).all(axis=0))      # all three points on the edge of one track
                if len(hit):
                    by_width.setdefault(round(float(t[hit[0], 4]), 3), []).append(c)
                break
    out, sizes = [], []
    size_max = float(fr.mesh["max"])
    frac = float(fr.mesh.get("track_edge_frac") or TRACK_EDGE_FRACTION)
    for w, cs in sorted(by_width.items()):
        h = min(max(0.005, frac * w), size_max)
        fd = mdl.mesh.field.add("Distance")
        mdl.mesh.field.setNumbers(fd, "CurvesList", sorted(cs))
        mdl.mesh.field.setNumber(fd, "Sampling", 200)
        ft = mdl.mesh.field.add("Threshold")
        for k, v in dict(InField=fd, SizeMin=h, SizeMax=size_max, DistMin=h, DistMax=h + 1e-3 + (size_max - h) / TRACK_EDGE_GROWTH).items():
            mdl.mesh.field.setNumber(ft, k, v)
        fre = mdl.mesh.field.add("Restrict")
        mdl.mesh.field.setNumber(fre, "InField", ft)
        mdl.mesh.field.setNumbers(fre, "VolumesList", board_vols)
        mdl.mesh.field.setNumber(fre, "IncludeBoundary", 1)
        out.append(fre)
        sizes.append(f"{h:.3g}")
    return out, (f"edges of the tracks with a current {', '.join(sizes)} mm" if out else "")


def _size_fields(fr: Frame, owner, kinds, sources_meta, part_size, size_map):
    """The element-size fields: near the heat sources (or per part), along the
    pad edges, graded copper, STEP solids' own sizes, or an adaptive pass's
    size map; and Gmsh's meshing options."""
    gmsh, mesh, per_part, levels, log = fr.gmsh, fr.mesh, fr.per_part, fr.levels, fr.log
    fine, size_cu, size_max = mesh["fine"], mesh["copper"], mesh["max"]
    # inside heat-source bodies and attach layers; unset = as before: fine at
    # the bodies' surfaces, growing inside them like on the board
    size_src = float(mesh["source"]) if mesh.get("source") else None
    src_vols = [t for t, k in owner.items() if k.startswith(("src_", "att_")) and k not in part_size]
    src_surfs = sorted({s for v in src_vols for s in gmsh.model.getAdjacencies(3, v)[1]})
    fields = []
    board_vols = [t for t, k in owner.items() if not k.startswith(("src_", "att_"))]
    if per_part:
        # each heat source: its own near size on the board next to it, its own
        # size inside a box body, its near size in its attach / solder layer
        by_ref: dict[str, list] = {}
        for t, k in owner.items():
            if k.startswith(("src_", "att_")) and kinds.get(k, {}).get("ref") in per_part:
                by_ref.setdefault(kinds[k]["ref"], []).append((t, k))
        for ref_, vk in by_ref.items():
            ps = per_part[ref_]
            surfs = sorted({f for t, _ in vk for f in gmsh.model.getAdjacencies(3, t)[1]})
            if surfs and board_vols:
                fd_ = gmsh.model.mesh.field.add("Distance")
                gmsh.model.mesh.field.setNumbers(fd_, "SurfacesList", surfs)
                ft_ = gmsh.model.mesh.field.add("Threshold")
                gmsh.model.mesh.field.setNumber(ft_, "InField", fd_)
                gmsh.model.mesh.field.setNumber(ft_, "SizeMin", ps["near"])
                gmsh.model.mesh.field.setNumber(ft_, "SizeMax", size_max)
                gmsh.model.mesh.field.setNumber(ft_, "DistMin", 2 * ps["near"])
                gmsh.model.mesh.field.setNumber(ft_, "DistMax", 2 * ps["near"] + 5 * size_max)
                fr_ = gmsh.model.mesh.field.add("Restrict")
                gmsh.model.mesh.field.setNumber(fr_, "InField", ft_)
                gmsh.model.mesh.field.setNumbers(fr_, "VolumesList", board_vols)
                gmsh.model.mesh.field.setNumber(fr_, "IncludeBoundary", 1)
                fields.append(fr_)
            for size_, tags_ in ((ps["inside"], [t for t, k in vk if k.startswith("src_") and k not in part_size]),
                                 (min(ps["near"], size_cu), [t for t, k in vk if k.startswith("att_")])):
                if size_ and tags_:
                    fc_ = gmsh.model.mesh.field.add("Constant")
                    gmsh.model.mesh.field.setNumber(fc_, "VIn", size_)
                    gmsh.model.mesh.field.setNumber(fc_, "VOut", size_max)
                    gmsh.model.mesh.field.setNumber(fc_, "IncludeBoundary", 1)
                    gmsh.model.mesh.field.setNumbers(fc_, "VolumesList", tags_)
                    fields.append(fc_)
    elif src_surfs:
        # "near heat sources": fine on the board next to the bodies, growing to
        # max; restricted to the board, so the bodies keep their own size
        f1 = gmsh.model.mesh.field.add("Distance")
        gmsh.model.mesh.field.setNumbers(f1, "SurfacesList", src_surfs)
        f2 = gmsh.model.mesh.field.add("Threshold")
        gmsh.model.mesh.field.setNumber(f2, "InField", f1)
        gmsh.model.mesh.field.setNumber(f2, "SizeMin", fine)
        gmsh.model.mesh.field.setNumber(f2, "SizeMax", size_max)
        gmsh.model.mesh.field.setNumber(f2, "DistMin", 2 * fine)
        gmsh.model.mesh.field.setNumber(f2, "DistMax", 2 * fine + 5 * size_max)
        board_vols = [t for t, k in owner.items() if not k.startswith(("src_", "att_"))]
        if size_src is None:
            fields.append(f2)
        elif board_vols:
            f2r = gmsh.model.mesh.field.add("Restrict")
            gmsh.model.mesh.field.setNumber(f2r, "InField", f2)
            gmsh.model.mesh.field.setNumbers(f2r, "VolumesList", board_vols)
            gmsh.model.mesh.field.setNumber(f2r, "IncludeBoundary", 1)
            fields.append(f2r)
    # pad edges under the heat sources: the copper under a part is nearly
    # isothermal, and the laminate elements sharing nodes with its edge carry
    # that temperature one element past the pad, so the board under a small
    # part on its own copper read 4-13 % cool (analytic verification study).
    # A fine size along the edges of the outer copper under and next to each
    # source fixes the spreading at its root.
    edge_fields, edge_txt = _pad_edge_fields(gmsh, owner, sources_meta, levels, per_part, fine, size_max,
                                             board_vols, mesh)
    track_fields, track_txt = _track_edge_fields(fr, owner, board_vols)
    edge_fields += track_fields
    edge_txt = "; ".join(t for t in (edge_txt, track_txt) if t)
    fields += edge_fields
    # "in heat sources": one size inside the bodies and attach layers
    if src_vols and size_src is not None and not per_part:
        f6 = gmsh.model.mesh.field.add("Constant")
        gmsh.model.mesh.field.setNumber(f6, "VIn", size_src)
        gmsh.model.mesh.field.setNumber(f6, "VOut", size_max)
        gmsh.model.mesh.field.setNumber(f6, "IncludeBoundary", 1)
        gmsh.model.mesh.field.setNumbers(f6, "VolumesList", src_vols)
        fields.append(f6)
    cu_vols = [t for t, k in owner.items() if k.startswith(("cu_", "via_"))]
    # graded copper: the copper size near the heat sources, growing to
    # copper_far away from them (most of the copper, and the dielectric it
    # bounds, carries almost no temperature change: one size everywhere put
    # 45 % of the 4-layer buck DC-DC board tets in copper)
    size_cu_far = max(size_cu, float(mesh.get("copper_far") or 0) or size_cu)
    g_near, g_far = (mesh.get("grade_mm") or [3.0, 15.0])[:2]
    heat_surfs = sorted({f for t, k in owner.items() if k.startswith(("src_", "att_"))
                         for f in gmsh.model.getAdjacencies(3, t)[1]}) if size_cu_far > size_cu else []
    if cu_vols and heat_surfs:
        fd = gmsh.model.mesh.field.add("Distance")
        gmsh.model.mesh.field.setNumbers(fd, "SurfacesList", heat_surfs)
        ft = gmsh.model.mesh.field.add("Threshold")
        gmsh.model.mesh.field.setNumber(ft, "InField", fd)
        gmsh.model.mesh.field.setNumber(ft, "SizeMin", size_cu)
        gmsh.model.mesh.field.setNumber(ft, "SizeMax", size_cu_far)
        gmsh.model.mesh.field.setNumber(ft, "DistMin", float(g_near))
        gmsh.model.mesh.field.setNumber(ft, "DistMax", max(float(g_far), float(g_near) + 1e-3))
        fr = gmsh.model.mesh.field.add("Restrict")
        gmsh.model.mesh.field.setNumber(fr, "InField", ft)
        gmsh.model.mesh.field.setNumbers(fr, "VolumesList", cu_vols)
        gmsh.model.mesh.field.setNumber(fr, "IncludeBoundary", 1)
        fields.append(fr)
    elif cu_vols:
        f3 = gmsh.model.mesh.field.add("Constant")
        gmsh.model.mesh.field.setNumber(f3, "VIn", size_cu)
        gmsh.model.mesh.field.setNumber(f3, "VOut", size_max)
        gmsh.model.mesh.field.setNumbers(f3, "VolumesList", cu_vols)
        fields.append(f3)
    part_fields = []
    for k, size in part_size.items():         # STEP solids: their own size
        tags = [t for t, kk in owner.items() if kk == k]
        if tags:
            f5 = gmsh.model.mesh.field.add("Constant")
            gmsh.model.mesh.field.setNumber(f5, "VIn", size)
            gmsh.model.mesh.field.setNumber(f5, "VOut", size_max)
            gmsh.model.mesh.field.setNumber(f5, "IncludeBoundary", 1)
            gmsh.model.mesh.field.setNumbers(f5, "VolumesList", tags)
            fields.append(f5)
            part_fields.append(f5)
    if size_map is not None:
        # adaptive pass: sizes from the error estimate on the previous mesh,
        # as a background view (all x, then all y, then all z of each tet's
        # corners, then its 4 nodal sizes); STEP solids still no coarser than
        # their own size
        import numpy as _np
        X_, T_, h_ = _np.asarray(size_map["X"]), _np.asarray(size_map["T"]), _np.asarray(size_map["h"])
        P4 = X_[T_]
        data = _np.hstack([P4.transpose(0, 2, 1).reshape(len(T_), 12), h_[T_]]).ravel()
        vtag = gmsh.view.add("adaptive sizes")
        gmsh.view.addListData(vtag, "SS", len(T_), data)
        fv = gmsh.model.mesh.field.add("PostView")
        gmsh.model.mesh.field.setNumber(fv, "ViewTag", vtag)
        fields = [fv] + part_fields + edge_fields     # (pad edges stay fine)
    if fields:
        f4 = gmsh.model.mesh.field.add("Min")
        gmsh.model.mesh.field.setNumbers(f4, "FieldsList", fields)
        gmsh.model.mesh.field.setAsBackgroundMesh(f4)
    gmsh.option.setNumber("Mesh.MeshSizeMax", size_max)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    # curvature sizing for the STEP models' curved faces (KiCad's copper has
    # arcs too, but the copper size already resolves pad and track corners)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 8 if part_size else 0)
    if part_size:
        # without a minimum, curvature sizing explodes on tiny spline details
        fine_ = min(v["near"] for v in per_part.values()) if per_part else fine
        gmsh.option.setNumber("Mesh.MeshSizeMin", min(fine_, 0.5 * min(part_size.values())))
    gmsh.option.setNumber("Mesh.Algorithm", int(os.environ.get("KT_ALGO2D") or 6))
    gmsh.option.setNumber("General.NumThreads", gmsh_threads())
    gmsh.option.setNumber("General.Verbosity", 1 if os.environ.get("KITHERM_QUIET") else 3)
    cu_txt = (f"{size_cu:g}..{size_cu_far:g} (graded {float(g_near):g}-{float(g_far):g} mm from the heat sources)"
              if heat_surfs and cu_vols else f"{size_cu:g}")
    if size_map is not None:
        log(f"element sizes: from the error estimate on the previous mesh ({len(size_map['T'])} tets), "
            f"{float(_np.percentile(h_, 5)):.3g}..{float(_np.percentile(h_, 95)):.3g} mm (5-95 %), max {size_max:g}")
    elif per_part:
        def _pp(r, v):
            ins = (f"inside {v['inside']:g}" if v["inside"] else
                   "inside " + "/".join(sorted({f"{part_size[k]:g}" for k in part_size if kinds[k].get("ref") == r})))
            return f"{r} near {v['near']:g} {ins}"
        log("element sizes per part (mm): " + ", ".join(_pp(r, v) for r, v in per_part.items()
                                                      if any(kd.get("ref") == r for kd in kinds.values()))
            + f"; copper {cu_txt}, max {size_max:g}" + (f"; {edge_txt}" if edge_txt else ""))
    else:
        log(f"element sizes: in heat sources {f'{size_src:g} mm' if size_src else 'as near them'}, near them {fine:g}, "
            f"copper {cu_txt}, max {size_max:g}" + (f"; {edge_txt}" if edge_txt else ""))
