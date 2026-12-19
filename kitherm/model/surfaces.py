"""Physical groups: one per volume group, and the exposed faces sorted into
surface groups (part tops and sides, edges, top/bottom copper and bare).
"""
from __future__ import annotations

import json
import os

from .. import project as P
from .checks import _faces_away
from .copper import _seg_dist
from .frame import Frame


def _physical_volumes(fr: Frame, owner, kinds):
    """One physical group per volume group; returns its tags and its volume."""
    gmsh, occ = fr.gmsh, fr.occ
    vol_groups: dict[str, list] = {}
    for tag, k in owner.items():
        vol_groups.setdefault(k, []).append(tag)
    volumes = {}
    for k, tags in vol_groups.items():
        gmsh.model.addPhysicalGroup(3, tags, name=k)
        volumes[k] = dict(kinds[k], volume_mm3=sum(occ.getMass(3, t) for t in tags))
    return vol_groups, volumes


def _classify_surfaces(fr: Frame, owner, kinds, sources_meta):
    """Group the exposed faces (part tops and sides, board edges, top and
    bottom copper or bare laminate); returns surfaces and the edge loops."""
    gmsh, occ, board, region, local, out, log = fr.gmsh, fr.occ, fr.board, fr.region, fr.local, fr.out, fr.log
    rx0, ry0, rx1, ry1, cx, cy, z_mid = fr.rx0, fr.ry0, fr.rx1, fr.ry1, fr.cx, fr.cy, fr.z_mid
    edge_loops = [[local(*p) for p in l] for l in board.outline]
    if region:
        u0, v1 = local(rx0, ry0)
        u1, v0 = local(rx1, ry1)
        edge_loops.append([(u0, v0), (u1, v0), (u1, v1), (u0, v1)])
    segs = [(l[j], l[(j + 1) % len(l)]) for l in edge_loops for j in range(len(l))]
    src_far = {g: s["z_far"] for s in sources_meta for g in (s.get("groups") or [s["group"]])}
    src_side = {g: s.get("side", "top") for s in sources_meta for g in (s.get("groups") or [s["group"]])}
    surf_groups: dict[str, list] = {}
    for _, s in gmsh.model.getEntities(2):
        up, _down = gmsh.model.getAdjacencies(2, s)
        up = [v for v in up if v in owner]
        if len(up) != 1:
            continue
        k = owner[up[0]]
        bb = gmsh.model.getBoundingBox(2, s)
        horiz = abs(bb[5] - bb[2]) < 1e-6
        zc = (bb[2] + bb[5]) / 2
        if k.startswith(("src_", "att_")):
            ref = P.safe(kinds[k]["ref"])
            g = f"src_{ref}_sides"
            # a part's top: a flat face looking away from the board (the part below it), at
            # any height; or, failing that test, the flat face at its far end. Bounding boxes
            # are padded by the model's tolerance (5 µm on some STEP models), so "flat" and
            # "at the far end" by bounding box alone missed the tops of e.g. the TDSON-8 parts
            if k.startswith("src_") and (_faces_away(gmsh, s, up[0], src_side.get(k, "top"))
                                         or (abs(bb[5] - bb[2]) < 1e-4 and abs(zc - src_far[k]) < 1e-4)):
                g = f"src_{ref}_top"
        else:
            pc = ((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2)
            if not horiz and min(_seg_dist(pc, a, b) for a, b in segs) < 5e-3:
                g = "edges"
            elif zc < z_mid:
                g = "bottom_cu" if horiz and k.startswith(("cu_", "via_")) else "bottom_bare"
            else:
                g = "top_cu" if horiz and k.startswith(("cu_", "via_")) else "top_bare"
        surf_groups.setdefault(g, []).append(s)
    # faces that should have been merged by the fragment but were not show up
    # as pairs of 'exposed' faces with the same bounding box
    seen, dups = {}, []
    for g, tags in surf_groups.items():
        for t in tags:
            bb = gmsh.model.getBoundingBox(2, t)
            key = tuple(round(v, 4) for v in bb)
            if key in seen:
                dups.append((seen[key], t, bb))
            else:
                seen[key] = t
    if dups:
        locs = "; ".join(f"x {(b[0] + b[3]) / 2 + cx:.3f}, y {cy - (b[1] + b[4]) / 2:.3f}, z {(b[2] + b[5]) / 2:.3f}"
                         for _, _, b in dups[:5])
        log(f"warning: {len(dups)} pairs of coincident unmerged faces (non-conformal geometry), e.g. at {locs}")
        dup_info = [dict(faces=[a, b], bbox=bb) for a, b, bb in dups[:50]]
    else:
        dup_info = []
    surfaces = {}
    for g, tags in sorted(surf_groups.items()):
        gmsh.model.addPhysicalGroup(2, tags, name=g)
        surfaces[g] = dict(area_mm2=sum(occ.getMass(2, t) for t in tags), count=len(tags))
    log("surfaces: " + ", ".join(f"{g} ({v['area_mm2']:.2f} mm2)" for g, v in surfaces.items()))
    if os.environ.get("KT_STOP_AFTER") == "fragment":
        gmsh.write(str(out / "debug_geometry.brep"))
        (out / "debug_dups.json").write_text(json.dumps(dup_info, indent=1))
        gmsh.finalize()
        raise SystemExit("stopped after surface classification (KT_STOP_AFTER)")
    return surfaces, edge_loops
