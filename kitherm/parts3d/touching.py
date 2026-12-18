"""Which solids touch (contact areas), which float, and which overlap."""
from __future__ import annotations

import math


# ---------------------------------------------------------------- touching solids
def contacts(gmsh, rows, log=None):
    """How the solids of a part touch each other, found by fragmenting copies
    of every touching pair: -> (conflicts, areas)

      conflicts  [[id_a, id_b]] pairs the OpenCASCADE booleans cannot merge
                 (typically curved faces touching tangentially, a wire wound
                 on a core): the boolean destroys one of the solids
      areas      {(id_a, id_b): shared face area in mm2} (inf if they overlap)

    A line contact (area 0) carries no heat, so for the thermal model such
    solids do not touch."""
    occ = gmsh.model.occ
    vol = {r["id"]: sum(occ.getMass(3, v) for v in r["vols"]) for r in rows}
    bad, areas = [], {}
    verb = gmsh.option.getNumber("General.Verbosity")
    gmsh.option.setNumber("General.Verbosity", 1)        # failed test merges warn loudly; we report them ourselves
    try:
        _contacts(gmsh, rows, vol, bad, areas, log)
    finally:
        gmsh.option.setNumber("General.Verbosity", verb)
    return bad, areas


def _bbox(gmsh, vols):
    b = [math.inf] * 3 + [-math.inf] * 3
    for v in vols:
        bb = gmsh.model.getBoundingBox(3, v)
        b = [min(b[k], bb[k]) for k in range(3)] + [max(b[k + 3], bb[k + 3]) for k in range(3)]
    return b


def _candidates(gmsh, rows, areas):
    """Pairs of rows whose bounding boxes touch. getDistance is left to the
    pair-by-pair fallback: on a QFN-48 body it costs 0.1 s a lead."""
    boxes = [_bbox(gmsh, r["vols"]) for r in rows]
    tol = 1e-4
    out = []
    for i, a in enumerate(rows):
        for j in range(i + 1, len(rows)):
            b = rows[j]
            if a.get("src_solid") == b.get("src_solid") and a.get("src_solid") is not None:
                areas[(a["id"], b["id"])] = math.inf     # pieces split from one solid share faces
                continue
            ba, bb = boxes[i], boxes[j]
            if any(ba[k] > bb[k + 3] + tol or bb[k] > ba[k + 3] + tol for k in range(3)):
                continue
            out.append((a, b))
    return out


def _apart(gmsh, a, b):
    try:
        d = min(gmsh.model.occ.getDistance(3, va, 3, vb)[0] for va in a["vols"] for vb in b["vols"])
    except Exception:       # noqa: BLE001
        d = 0.0
    return d > 1e-6


def _contacts(gmsh, rows, vol, bad, areas, log):
    """All candidate solids are fragmented together once (copies); only
    pairs involving a solid whose volume that does not keep are tested pair
    by pair, which tells which pair cannot be merged. Pairs with no shared
    face are left out of ``areas`` (floating() needs >= 1e-4 mm2). Pair by
    pair, the body of a QFN-48 was copied, fragmented and removed 53 times:
    165 s; together: about 8 s."""
    pairs = _candidates(gmsh, rows, areas)
    retry = pairs
    if len(pairs) > 1:
        retry = _contacts_together(gmsh, rows, pairs, vol, areas)
    for a, b in retry:
        if not _apart(gmsh, a, b):
            _contact_pair(gmsh, a, b, vol, bad, areas, log)


def _contacts_together(gmsh, rows, pairs, vol, areas):
    """Fragment copies of every row in ``pairs`` at once; fill ``areas`` for
    pairs of rows that kept their volume and return the other pairs."""
    occ = gmsh.model.occ
    ids = []
    for a, b in pairs:
        for r in (a, b):
            if r["id"] not in ids:
                ids.append(r["id"])
    by_id = {r["id"]: r for r in rows}
    copies, owner = [], []
    for k in ids:
        c = occ.copy([(3, v) for v in by_id[k]["vols"]])
        copies += c
        owner += [k] * len(c)
    try:
        res, mp = occ.fragment(copies[:1], copies[1:])
        occ.synchronize()
    except Exception:       # noqa: BLE001
        try:
            occ.remove(copies, recursive=True)
            occ.synchronize()
        except Exception:   # noqa: BLE001
            pass
        return pairs
    pieces = {k: set() for k in ids}
    for j, m in enumerate(mp):
        pieces[owner[j]] |= {t for d, t in m if d == 3}
    good = {k for k in ids if abs(sum(occ.getMass(3, t) for t in pieces[k]) - vol[k]) <= 0.005 * vol[k]}
    faces = {k: {f for t in pieces[k] for _, f in gmsh.model.getBoundary([(3, t)], oriented=False, combined=False)}
             for k in ids if k in good}
    fmass = {}
    retry = []
    for a, b in pairs:
        ka, kb = a["id"], b["id"]
        if ka not in good or kb not in good:
            retry.append((a, b))
            continue
        if pieces[ka] & pieces[kb]:
            areas[(ka, kb)] = math.inf
            continue
        ar = 0.0
        for f in faces[ka] & faces[kb]:
            if f not in fmass:
                fmass[f] = occ.getMass(2, f)
            ar += fmass[f]
        if ar > 0:
            areas[(ka, kb)] = ar
    occ.remove(res, recursive=True)
    occ.synchronize()
    return retry


def _contact_pair(gmsh, a, b, vol, bad, areas, log):
    occ = gmsh.model.occ
    ca = occ.copy([(3, v) for v in a["vols"]])
    cb = occ.copy([(3, v) for v in b["vols"]])
    ok, area = True, 0.0
    try:
        res, mp = occ.fragment(ca, cb)
        occ.synchronize()
        pa = {t for m in mp[:len(ca)] for dd, t in m if dd == 3}
        pb = {t for m in mp[len(ca):] for dd, t in m if dd == 3}
        for pcs, r in ((pa, a), (pb, b)):
            if abs(sum(occ.getMass(3, t) for t in pcs) - vol[r["id"]]) > 0.005 * vol[r["id"]]:
                ok = False
        if pa & pb:
            area = math.inf
        else:
            fa = {f for t in pa for _, f in gmsh.model.getBoundary([(3, t)], oriented=False, combined=False)}
            fb = {f for t in pb for _, f in gmsh.model.getBoundary([(3, t)], oriented=False, combined=False)}
            area = sum(occ.getMass(2, f) for f in fa & fb)
        occ.remove(res, recursive=True)
    except Exception:       # noqa: BLE001
        ok = False
        try:
            occ.remove(ca + cb, recursive=True)
        except Exception:   # noqa: BLE001
            pass
    occ.synchronize()
    if not ok:
        bad.append([a["id"], b["id"]])
        if log:
            log(f"note: '{a['name']}' and '{b['name']}' touch along curved faces that cannot be merged")
    else:
        areas[(a["id"], b["id"])] = area


def floating(rows, areas, grounded, min_area=1e-4):
    """Ids of rows not connected (through face contacts of at least min_area
    mm2) to a grounded row (one that reaches the solder / board)."""
    adj = {r["id"]: set() for r in rows}
    for (a, b), ar in areas.items():
        if ar >= min_area and a in adj and b in adj:
            adj[a].add(b)
            adj[b].add(a)
    seen = {r["id"] for r in rows if r["id"] in grounded}
    stack = list(seen)
    while stack:
        for w in adj[stack.pop()]:
            if w not in seen:
                seen.add(w)
                stack.append(w)
    return [r["id"] for r in rows if r["id"] not in seen]


def conflicts(gmsh, rows, log=None):
    return contacts(gmsh, rows, log)[0]


def resolve_conflicts(pairs, roles: dict):
    """Which ids to leave out so that no conflicting pair stays: the solid
    that makes no heat (or the later one). -> (drop set, unresolvable pairs)."""
    drop, bad = set(), []
    for a, b in pairs:
        if a in drop or b in drop or roles.get(a) == "ignore" or roles.get(b) == "ignore":
            continue
        ra, rb = roles.get(a), roles.get(b)
        if ra == "source" and rb == "source":
            bad.append((a, b))
        else:
            drop.add(a if rb == "source" else b)
    return drop, bad
