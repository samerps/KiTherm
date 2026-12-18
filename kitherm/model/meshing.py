"""Meshing: surface mesh, volume mesh (the other mesher if one fails, with
hints at overlapping faces), flat tetrahedra and the meshed volumes.
"""
from __future__ import annotations

import os
import time

from .frame import Frame
from .options import ALGO3D, algo3d, gmsh_threads


def _n_tets(gmsh) -> int:
    return sum(len(t) for t in gmsh.model.mesh.getElements(3)[1])


def _named_surfaces(fr: Frame, owner, kinds, msgs):
    """The surfaces Gmsh names in "... (overlapping facets) on surface A
    surface B": where they are, how thin, and what they bound."""
    import re as _re
    gmsh, occ, region, local, log = fr.gmsh, fr.occ, fr.region, fr.local, fr.log
    rx0, ry0, rx1, ry1, cx, cy = fr.rx0, fr.ry0, fr.rx1, fr.ry1, fr.cx, fr.cy
    tags = []
    for m in msgs:
        for mm in _re.finditer(r"surface (\d+)(?: and|,)? surface (\d+)|surfaces? (\d+) and (\d+)", m):
            for t in mm.groups():
                if t and int(t) not in tags:
                    tags.append(int(t))
    have = {t for _, t in gmsh.model.getEntities(2)}
    if region:
        ru0, rv1 = local(rx0, ry0)
        ru1, rv0 = local(rx1, ry1)
    for f in tags[:4]:
        if f not in have:
            continue
        try:
            bb = gmsh.model.getBoundingBox(2, f)
            ext = [bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]]
            vols = gmsh.model.getAdjacencies(2, f)[0]
            desc = [f"{kinds[k]['ref']} '{kinds[k].get('solid_name', k)}'" if k in kinds and kinds[k].get("solid")
                    else k for k in (owner.get(v, "?") for v in vols)]
            planar = sorted(e for e in ext if e > 1e-9)
            thin = planar[0] if planar else 0.0
            msg = (f"surface {f}: x {bb[0] + cx:.4f}..{bb[3] + cx:.4f}, y {cy - bb[4]:.4f}..{cy - bb[1]:.4f} mm "
                   f"(KiCad coords), z {bb[2]:.3f}..{bb[5]:.3f} mm, {1000 * ext[0]:.1f} x {1000 * ext[1]:.1f} x "
                   f"{1000 * ext[2]:.1f} um, area {occ.getMass(2, f):.3g} mm2; it bounds: {', '.join(desc) or 'nothing'}")
            if thin < 5e-3:
                msg += f". Only {1000 * thin:.2f} um wide"
                if region:
                    for nm, val, lo, hi in (("x", ru0, bb[0], bb[3]), ("x", ru1, bb[0], bb[3]),
                                            ("y", rv0, bb[1], bb[4]), ("y", rv1, bb[1], bb[4])):
                        if hi - lo < 5e-3 and min(abs(lo - val), abs(hi - val)) < 5e-3:
                            edge = val + cx if nm == "x" else cy - val
                            msg += (f": a copper edge {1000 * (hi - lo):.2f} um from the region edge {nm} = "
                                    f"{edge:g} mm leaves this sliver; move that region edge by about 0.1 mm")
                            break
            log(msg)
        except Exception as e:     # noqa: BLE001
            log(f"note: could not describe surface {f} ({e})")


def _overlap_hint(fr: Frame, owner, kinds, extra=()):
    """After a volume mesher failed: where the overlapping facets and the
    coincident faces the fragment did not merge are."""
    import re as _re
    gmsh, occ, cx, cy, log = fr.gmsh, fr.occ, fr.cx, fr.cy, fr.log
    msgs = gmsh.logger.get()
    gmsh.logger.stop()
    gmsh.logger.start()
    _named_surfaces(fr, owner, kinds, list(msgs) + [str(x) for x in extra])
    pts = []
    for m in msgs:
        mm = _re.search(r"1st: \[(\d+), (\d+), (\d+)\]", m)
        if mm:
            try:
                xyz = gmsh.model.mesh.getNode(int(mm.group(1)))[0]
                pts.append(f"x {xyz[0] + cx:.3f}, y {cy - xyz[1]:.3f} mm (KiCad coords), z {xyz[2]:.3f} mm")
            except Exception:      # noqa: BLE001
                pass
    if pts:
        log("overlapping surface facets near: " + "; ".join(pts[:3]))
    # HXT prints "Found two overlapping facets" straight to stdout, so the
    # logger may not have it: find surfaces that share a triangle directly
    # (two coincident faces the fragment did not merge)
    try:
        seen, dup = {}, {}
        for _, f in gmsh.model.getEntities(2):
            _, _, nodes = gmsh.model.mesh.getElements(2, f)
            for blk in nodes:
                for k in range(0, len(blk) - 2, 3):
                    key = tuple(sorted(int(n) for n in blk[k:k + 3]))
                    g = seen.setdefault(key, f)
                    if g != f:
                        dup.setdefault(tuple(sorted((g, f))), key)
        for (f1, f2), key in list(dup.items())[:4]:
            xyz = gmsh.model.mesh.getNode(key[0])[0]
            who = sorted({owner.get(v, "?") for f in (f1, f2) for v in gmsh.model.getAdjacencies(2, f)[0]})
            desc = [f"{kinds[k]['ref']} '{kinds[k].get('solid_name', k)}'" if k in kinds and kinds[k].get("solid")
                    else k for k in who]
            log(f"faces {f1} and {f2} lie on top of each other (not merged by the fragment) near x {xyz[0] + cx:.3f}, "
                f"y {cy - xyz[1]:.3f} mm (KiCad coords), z {xyz[2]:.3f} mm; they bound: {', '.join(desc)}")
            if os.environ.get("KT_DEBUG"):
                for f in (f1, f2):
                    log(f"DEBUG   face {f} {gmsh.model.getType(2, f)} area {occ.getMass(2, f):.3g} bbox "
                        f"{[round(v, 4) for v in gmsh.model.getBoundingBox(2, f)]} vols "
                        f"{[(int(v), owner.get(v), round(occ.getMass(3, v), 5)) for v in gmsh.model.getAdjacencies(2, f)[0]]} "
                        f"curves {[(gmsh.model.getType(1, abs(c)), round(occ.getMass(1, abs(c)), 4)) for _, c in gmsh.model.getBoundary([(2, f)], oriented=False)]}")
        if len(dup) > 4:
            log(f"... {len(dup)} pairs of coincident faces in all")
    except Exception as e:     # noqa: BLE001
        log(f"note: coincident face check failed ({e})")


def _mesh(fr: Frame, owner, kinds) -> int:
    """Surface mesh, then the volume mesh: the first volume mesher, the other
    one if it fails. Returns the volume mesher used (Gmsh's number)."""
    gmsh, occ, out, cx, cy, log = fr.gmsh, fr.occ, fr.out, fr.cx, fr.cy, fr.log
    t_mesh = time.time()
    try:
        gmsh.model.mesh.generate(2)
    except Exception as e:     # noqa: BLE001
        bad = []
        for _, f in gmsh.model.getEntities(2):
            if not sum(len(t) for t in gmsh.model.mesh.getElements(2, f)[1]):
                up, _ = gmsh.model.getAdjacencies(2, f)
                bad += [owner.get(v, "?") for v in up]
                if len(bad) <= 6:
                    bb = gmsh.model.getBoundingBox(2, f)
                    log(f"unmeshed face {f} ({gmsh.model.getType(2, f)}) of {[owner.get(v, '?') for v in up]} near "
                        f"x {(bb[0] + bb[3]) / 2 + cx:.3f}, y {cy - (bb[1] + bb[4]) / 2:.3f}, z {bb[2]:.3f}..{bb[5]:.3f}; "
                        "edges: " + ", ".join(f"{gmsh.model.getType(1, abs(c))} {occ.getMass(1, abs(c)):.3g}"
                                              for _, c in gmsh.model.getBoundary([(2, f)], oriented=False)))
        names = sorted(set(bad))
        parts = [f"{kinds[k]['ref']} '{kinds[k].get('solid_name', k)}'" for k in names if k in kinds and kinds[k].get("solid")]
        gmsh.finalize()
        raise RuntimeError(f"Gmsh could not mesh the surfaces ({e}). Faces left unmeshed belong to: "
                           f"{', '.join(parts or names[:8])}. For a 3D part model: leave out that solid, try another "
                           "STEP model, or use the box instead.")
    n_tri = sum(len(t) for t in gmsh.model.mesh.getElements(2)[1])
    log(f"surface mesh: {n_tri} triangles in {time.time() - t_mesh:.0f} s; meshing volume ...")
    gmsh.logger.start()


    def unmeshed():
        return [v for v in owner if not sum(len(t) for t in gmsh.model.mesh.getElements(3, v)[1])]
    # Delaunay first by default: on the 4-layer buck DC-DC board it meshed in 90 s
    # on one core where HXT took 146 s on 3, and HXT crashed with heap
    # corruption in about 2 of 5 full-board runs (Gmsh 4.15.2). On LibreSolar
    # BMS C1 HXT was 3x faster (162 vs 485 s, Gmsh 4.15.2): Settings ›
    # Meshing (mesh_algo3d) or KT_ALGO3D=hxt puts it first
    # (case_studies/gmsh5_nightly). KT_ALGO3D_RETRY (set by the server /
    # adaptive retries after a crash) swaps the order.
    first = algo3d()
    algos = (ALGO3D[first], ALGO3D["hxt" if first == "delaunay" else "delaunay"])
    if os.environ.get("KT_ALGO3D_RETRY"):
        algos = algos[::-1]
        log(f"volume mesher: {algos[0][1]} first (the other one crashed on the previous attempt)")
    else:
        log(f"volume mesher: {algos[0][1]} ({algos[1][1]} if it fails), Gmsh threads {gmsh_threads()}")
    used_algo = algos[0][0]
    for algo, label in algos:
        used_algo = algo
        gmsh.option.setNumber("Mesh.Algorithm3D", algo)
        raised = []
        try:
            gmsh.model.mesh.generate(3)
        except Exception as e:     # noqa: BLE001
            log(f"{label} volume mesher raised: {e}")
            raised.append(str(e))
        miss = unmeshed() if _n_tets(gmsh) > 0 else []
        if _n_tets(gmsh) > 0 and not miss:
            break
        if miss:
            log(f"{label} left {len(miss)} volume(s) unmeshed ({', '.join(sorted({owner[v] for v in miss}))})")
        _overlap_hint(fr, owner, kinds, raised)
        if not miss:
            log(f"{label} volume mesher produced no tetrahedra; trying the next one")
        gmsh.model.mesh.clear()
        gmsh.model.mesh.generate(2)
    miss = unmeshed() if _n_tets(gmsh) > 0 else []
    if miss:
        gmsh.finalize()
        raise RuntimeError(
            "Gmsh could not mesh " + ", ".join(sorted({owner[v] for v in miss})) + ". For a 3D part model, try a "
            "smaller element size for the part (Part models step), or leave out solids with very fine detail.")
    if _n_tets(gmsh) == 0:
        if os.environ.get("KT_DEBUG"):
            gmsh.model.mesh.clear()
            gmsh.model.mesh.generate(2)
            gmsh.option.setNumber("Mesh.SaveAll", 1)
            gmsh.write(str(out / "debug_surface.msh"))
            gmsh.write(str(out / "debug_geometry.brep"))
        gmsh.finalize()
        raise RuntimeError(
            "Gmsh could not mesh the volume (usually overlapping or near-touching copper "
            "features). Try: excluding tracks, cropping the region, moving the region's edges away "
            "from copper edges, or a coarser copper size.")
    gmsh.model.mesh.optimize("")
    log(f"volume mesh done in {time.time() - t_mesh:.0f} s")
    return used_algo


def _fix_flat_tets(fr: Frame, owner, used_algo):
    """Flat tetrahedra: mesh the volume again another way (the other mesher,
    then 3 % smaller elements), then report what is left."""
    gmsh, cx, cy, log = fr.gmsh, fr.cx, fr.cy, fr.log
    import numpy as _np

    def bad_tets(limit=1e-6):
        out_ = []
        for _, e in gmsh.model.getEntities(3):
            _, tags, nodes = gmsh.model.mesh.getElements(3, e)
            if not len(tags):
                continue
            q = _np.array(gmsh.model.mesh.getElementQualities(tags[0], "minSICN"))
            for i in _np.nonzero(q < limit)[0]:
                out_.append((e, int(tags[0][i]), [int(n) for n in nodes[0][4 * i:4 * i + 4]]))
        return out_
    bad = bad_tets()
    # Re-mesh the volume a different way rather than calling the Netgen
    # optimizer: Netgen crashed (segfault, uncatchable) with some Gmsh builds,
    # e.g. Homebrew's. Set KT_NETGEN=1 to try it anyway.
    # the other volume mesher first, then the same one with 3 % smaller elements
    other = (10, "HXT volume mesher") if used_algo == 1 else (1, "Delaunay volume mesher")
    same = "Delaunay" if used_algo == 1 else "HXT"
    attempts = [(other[1], other[0], 1.0), (f"{same} with 3 % smaller elements", used_algo, 0.97)]
    if os.environ.get("KT_NETGEN") == "1":
        attempts.insert(0, ("Netgen optimizer", None, None))
    for label, algo, factor in attempts:
        if not bad:
            break
        log(f"{len(bad)} degenerate tetrahedra; retrying with the {label} ...")
        try:
            if algo is None:
                gmsh.model.mesh.optimize("Netgen", niter=3)
            else:
                gmsh.model.mesh.clear()
                gmsh.option.setNumber("Mesh.MeshSizeFactor", factor)
                gmsh.option.setNumber("Mesh.Algorithm3D", algo)
                gmsh.model.mesh.generate(3)
                if _n_tets(gmsh) == 0:
                    log(f"  the {label} produced no tetrahedra; going back to the first mesh")
                    gmsh.model.mesh.clear()
                    gmsh.option.setNumber("Mesh.MeshSizeFactor", 1.0)
                    gmsh.option.setNumber("Mesh.Algorithm3D", used_algo)
                    gmsh.model.mesh.generate(3)
                gmsh.model.mesh.optimize("")
        except Exception as e:     # noqa: BLE001
            log(f"  {label} failed: {e}")
        bad = bad_tets()
    if bad:
        where = []
        for e, t, nodes in bad[:5]:
            corners = _np.array([gmsh.model.mesh.getNode(n)[0] for n in nodes])
            c = corners.mean(axis=0)
            where.append(f"{owner.get(e, '?')} at x {c[0] + cx:.3f}, y {cy - c[1]:.3f}, z {c[2]:.3f}")
        log(f"warning: {len(bad)} degenerate (flat) tetrahedra remain: " + "; ".join(where) +
            ". Elmer will report them; they hold no volume, so results are usually unaffected.")
    else:
        log("mesh quality check: no degenerate tetrahedra")


def _meshed_volumes(fr: Frame, owner, vol_groups, volumes):
    """Each body's volume as meshed (its CAD volume kept as cad_volume_mm3)."""
    import numpy as _np
    gmsh = fr.gmsh
    tags_, xyz_, _ = gmsh.model.mesh.getNodes()
    X = _np.asarray(xyz_).reshape(-1, 3)
    order = _np.argsort(tags_)
    st = _np.asarray(tags_)[order]
    for k, v in volumes.items():
        tot = 0.0
        for t in vol_groups.get(k, []):
            if t not in owner:
                continue
            types, _, nodes = gmsh.model.mesh.getElements(3, t)
            for et, nd in zip(types, nodes):
                if et != 4:
                    continue
                idx = order[_np.searchsorted(st, _np.asarray(nd))].reshape(-1, 4)
                P4 = X[idx]
                tot += float(_np.abs(_np.einsum("ij,ij->i", _np.cross(P4[:, 1] - P4[:, 0], P4[:, 2] - P4[:, 0]),
                                               P4[:, 3] - P4[:, 0])).sum() / 6)
        if tot > 0:
            v["cad_volume_mm3"] = v["volume_mm3"]
            v["volume_mm3"] = tot
