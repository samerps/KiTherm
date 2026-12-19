"""A die inside the package: placed on the tab or the exposed pad, sized and
kept clear of holes, then cut into the host solid.
"""
from __future__ import annotations

import math

# ---------------------------------------------------------------- a die inside the package
DIE_ATTACH_DEFAULT = "Silver epoxy"


def _rows_bbox(gmsh, vols):
    b = [math.inf] * 3 + [-math.inf] * 3
    for v in vols:
        bb = gmsh.model.getBoundingBox(3, v)
        b = [min(b[k], bb[k]) for k in range(3)] + [max(b[k + 3], bb[k + 3]) for k in range(3)]
    return b


def _up_faces(gmsh, vols):
    """(x0, y0, x1, y1, z) of the upward-facing horizontal plane faces of vols,
    z evaluated on the surface (exact)."""
    out = []
    for v in vols:
        for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False):
            if gmsh.model.getType(2, f) != "Plane":
                continue
            lo, hi = gmsh.model.getParametrizationBounds(2, f)
            uv = [0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1])]
            n = gmsh.model.getNormal(f, uv)
            if abs(n[2]) < 0.999:
                continue
            z = gmsh.model.getValue(2, f, uv)[2]
            b = gmsh.model.getBoundingBox(2, f)
            # the face's outward side is up when the solid is below it
            inside = gmsh.model.isInside(3, v, [0.5 * (b[0] + b[3]), 0.5 * (b[1] + b[4]), z - 1e-4])
            if inside:
                out.append((b[0], b[1], b[3], b[4], z))
    return out


def _side_faces(gmsh, vols, host_vols):
    """Vertical plane faces of vols, normal along x or y, whose outer side lies
    in the host's solids (a lead frame's tab face under the moulding): ->
    [(axis, sgn, c, u0, u1, z0, z1)], axis 0 = the face is at x = c (spans y
    u0..u1), axis 1 = at y = c (spans x); sgn = +1 / -1, the direction from
    the face into the host. Only the part of the face inside the host's
    bounding box counts."""
    hb = _rows_bbox(gmsh, host_vols)
    out = []
    for v in vols:
        for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False):
            if gmsh.model.getType(2, f) != "Plane":
                continue
            lo, hi = gmsh.model.getParametrizationBounds(2, f)
            uv = [0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1])]
            n = gmsh.model.getNormal(f, uv)
            ax = 0 if abs(n[0]) > 0.999 else 1 if abs(n[1]) > 0.999 else None
            if ax is None:
                continue
            b = gmsh.model.getBoundingBox(2, f)
            c = gmsh.model.getValue(2, f, uv)[ax]
            ou = 1 - ax          # the face's horizontal axis
            u0, u1 = max(b[ou], hb[ou]), min(b[ou + 3], hb[ou + 3])
            z0, z1 = max(b[2], hb[2]), min(b[5], hb[5])
            if u1 - u0 < 1e-3 or z1 - z0 < 1e-3 or not (hb[ax] - 1e-6 <= c <= hb[ax + 3] + 1e-6):
                continue
            mid = [0.0, 0.0, 0.5 * (z0 + z1)]
            mid[ou] = 0.5 * (u0 + u1)
            for sgn in (1, -1):
                q = list(mid)
                q[ax] = c - sgn * 1e-4
                if not gmsh.model.isInside(3, v, q):          # the solid is on the other side
                    continue
                q[ax] = c + sgn * 1e-4
                if any(gmsh.model.isInside(3, h, q) for h in host_vols):
                    out.append((ax, sgn, c, u0, u1, z0, z1))
                break
    return out


def die_box(rows_bb: dict, host: str, d: dict) -> dict:
    """Where the die goes, from the solids' boxes (model coordinates, mm):
    dict(w, l, t, at, cx, cy, z0, on, note). rows_bb: {row id: (name, bbox,
    [(x0, y0, x1, y1, z) of each upward-facing flat face of its volumes])}
    (z exact: OCC bounding boxes are padded by the shape's tolerance, which
    would leave the die on a gap of a micron or so).

    The attach's bottom sits on the top of the solid under the die centre
    that ends below the host's mid-height (the exposed pad / paddle), or,
    without one (or with on = "height"), d["z"] (0.1 mm) above the host's
    bottom. On a pad the die is centred on the part of that pad the host
    covers (dx / dy from there); otherwise on the host's centre.

    on = "tab": the die stands on a vertical face of a metal solid that the
    host covers (the tab of a TO-220 standing up, a lead frame's flag), with
    the attach against that face and the die reaching into the host. rows_bb
    then carries a 4th item per row, its faces into the host (_side_faces);
    the largest one is used. w runs along the face, l up it, t into the host;
    dx moves the die along the face, dy up it."""
    hb = rows_bb[host][1]
    if d.get("on") == "tab":
        return _die_on_tab(rows_bb, host, d)
    w = float(d.get("w") or 0.45 * (hb[3] - hb[0]))
    l_ = float(d.get("l") or 0.40 * (hb[4] - hb[1]))
    at = float(d.get("attach_t") if d.get("attach_t") is not None else 0.025)
    cx = 0.5 * (hb[0] + hb[3]) + float(d.get("dx") or 0)
    cy = 0.5 * (hb[1] + hb[4]) + float(d.get("dy") or 0)
    zmid = 0.5 * (hb[2] + hb[5])
    z0, note = None, ""
    if (d.get("on") or "pad") == "pad":
        best = None
        bx, by = 0.5 * (hb[0] + hb[3]), 0.5 * (hb[1] + hb[4])
        for rid, (nm, _, ups, *_r) in rows_bb.items():
            if rid == host:
                continue
            for x0, y0, x1, y1, z in ups:      # every piece (a colour split's leads and pad are one row)
                if x0 <= bx <= x1 and y0 <= by <= y1 and hb[2] - 1e-2 <= z < zmid and (best is None or z > best[1]):
                    best = (nm, z, (max(x0, hb[0]), max(y0, hb[1]), min(x1, hb[3]), min(y1, hb[4])))
        if best:
            # centred on the part of the pad the body covers (a DPAK's tab
            # reaches out of one side of the moulding), dx / dy from there
            px0, py0, px1, py1 = best[2]
            cx = 0.5 * (px0 + px1) + float(d.get("dx") or 0)
            cy = 0.5 * (py0 + py1) + float(d.get("dy") or 0)
            z0, note = best[1], f"on '{best[0]}' (its top at z {best[1]:.3f} mm)"
            over = max(px0 - (cx - w / 2), (cx + w / 2) - px1, py0 - (cy - l_ / 2), (cy + l_ / 2) - py1)
            if over > 1e-3:
                note += f"; the die reaches {over:.2f} mm past the pad's edge under the body"
        else:
            note = "no pad or paddle under the die centre: "
    if z0 is None:
        zh = float(d.get("z") if d.get("z") is not None else 0.1)
        z0 = hb[2] + zh
        note += f"{zh:.3f} mm above the body's bottom (z {z0:.3f} mm)"
    room = hb[5] - z0 - at - 0.05
    t = float(d.get("t") or min(0.25, room))
    if t <= 0 or z0 + at + t > hb[5] - 1e-3:
        raise ValueError(f"the die ({at * 1000:.0f} µm attach + {t:.3f} mm) does not fit under the top of "
                         f"'{rows_bb[host][0]}' (z {hb[5]:.3f} mm, the die starts at z {z0:.3f} mm)")
    if cx - w / 2 < hb[0] - 1e-6 or cx + w / 2 > hb[3] + 1e-6 or cy - l_ / 2 < hb[1] - 1e-6 or cy + l_ / 2 > hb[4] + 1e-6:
        raise ValueError(f"the die ({w:.2f} x {l_:.2f} mm at {cx:.2f}, {cy:.2f}) goes outside "
                         f"'{rows_bb[host][0]}' ({hb[3] - hb[0]:.2f} x {hb[4] - hb[1]:.2f} mm)")
    return dict(w=w, l=l_, t=t, at=at, cx=cx, cy=cy, z0=z0, note=note)


def _die_on_tab(rows_bb: dict, host: str, d: dict) -> dict:
    hb = rows_bb[host][1]
    faces = [(nm, f) for rid, (nm, _, _, *rest) in rows_bb.items() if rid != host for f in (rest[0] if rest else [])]
    if not faces:
        raise ValueError(f"no metal face stands against '{rows_bb[host][0]}' to put the die on: split the tab "
                         "off the body by colour first (it must be its own solid), or place the die by height")
    nm, (ax, sgn, c, u0, u1, z0, z1) = max(faces, key=lambda t: (t[1][4] - t[1][3]) * (t[1][6] - t[1][5]))
    fw, fh = u1 - u0, z1 - z0
    w = float(d.get("w") or 0.6 * fw)
    l_ = float(d.get("l") or 0.5 * fh)
    at = float(d.get("attach_t") if d.get("attach_t") is not None else 0.025)
    cu = 0.5 * (u0 + u1) + float(d.get("dx") or 0)
    cz = 0.5 * (z0 + z1) + float(d.get("dy") or 0)
    room = (hb[ax + 3] - c) if sgn > 0 else (c - hb[ax])
    t = float(d.get("t") or min(0.25, room - at - 0.05))
    if t <= 0 or at + t > room - 1e-3:
        raise ValueError(f"the die ({at * 1000:.0f} µm attach + {t:.3f} mm) is thicker than "
                         f"'{rows_bb[host][0]}' in front of '{nm}' ({room:.3f} mm)")
    if cu - w / 2 < u0 - 1e-6 or cu + w / 2 > u1 + 1e-6 or cz - l_ / 2 < z0 - 1e-6 or cz + l_ / 2 > z1 + 1e-6:
        raise ValueError(f"the die ({w:.2f} x {l_:.2f} mm) goes outside the part of '{nm}' that "
                         f"'{rows_bb[host][0]}' covers ({fw:.2f} x {fh:.2f} mm)")
    a = "xy"[ax]
    note = (f"on the side of '{nm}' at {a} {c:.3f} mm (its face under the moulding: {fw:.2f} x {fh:.2f} mm), "
            f"facing {'+' if sgn > 0 else '-'}{a}")
    return dict(w=w, l=l_, t=t, at=at, cx=cu, cy=cz, z0=None, note=note, axis=ax, sgn=sgn, c=c, face=(u0, u1, z0, z1))


def _die_boxes(occ, g):
    """(die, attach or None, lo, hi) boxes for die_box's placement."""
    if g.get("axis") is None:
        x0, y0 = g["cx"] - g["w"] / 2, g["cy"] - g["l"] / 2
        att = occ.addBox(x0, y0, g["z0"], g["w"], g["l"], g["at"]) if g["at"] > 0 else None
        die = occ.addBox(x0, y0, g["z0"] + g["at"], g["w"], g["l"], g["t"])
        return die, att, (x0, y0, g["z0"]), (x0 + g["w"], y0 + g["l"], g["z0"] + g["at"] + g["t"])
    ax, sgn, c = g["axis"], g["sgn"], g["c"]
    ou = 1 - ax

    def box(n0, n1):          # n0..n1 along the normal (from the face)
        lo, hi = [0.0] * 3, [0.0] * 3
        a, b = sorted((c + sgn * n0, c + sgn * n1))
        lo[ax], hi[ax] = a, b
        lo[ou], hi[ou] = g["cx"] - g["w"] / 2, g["cx"] + g["w"] / 2
        lo[2], hi[2] = g["cy"] - g["l"] / 2, g["cy"] + g["l"] / 2
        return lo, hi
    lo_a, hi_a = box(0.0, g["at"])
    lo_d, hi_d = box(g["at"], g["at"] + g["t"])
    att = occ.addBox(*lo_a, *[hi_a[k] - lo_a[k] for k in range(3)]) if g["at"] > 0 else None
    die = occ.addBox(*lo_d, *[hi_d[k] - lo_d[k] for k in range(3)])
    lo, hi = box(0.0, g["at"] + g["t"])
    return die, att, tuple(lo), tuple(hi)


def _die_points(g, n=5):
    """Sample points of a tab die's box (die_box's placement), 1 µm inside."""
    ax, sgn, c = g["axis"], g["sgn"], g["c"]
    e = 1e-3
    pts = []
    for i in range(n):
        u = g["cx"] - g["w"] / 2 + e + (g["w"] - 2 * e) * i / (n - 1)
        for j in range(n):
            z = g["cy"] - g["l"] / 2 + e + (g["l"] - 2 * e) * j / (n - 1)
            for nn in (g["at"] + e, g["at"] + g["t"] - e):
                q = [0.0, 0.0, z]
                q[ax], q[1 - ax] = c + sgn * nn, u
                pts.append(q)
    return pts


def _die_inside(gmsh, g, host_vols, d, host_name):
    """A die on a tab must lie inside the moulding. A TO-247's mounting hole
    goes through its moulding in front of the tab, where the default (the
    middle of the face) puts the die. Without an offset from the user, slide
    it down (then up) the face in 0.25 mm steps to the first place it fits;
    otherwise stop with a message."""
    def fits(gg):
        return all(any(gmsh.model.isInside(3, h, q) for h in host_vols) for q in _die_points(gg))
    if fits(g):
        return g
    u0, u1, z0, z1 = g["face"]
    if not d.get("dy"):
        cz0, step = g["cy"], 0.25
        tries = []
        k = 1
        while True:
            dn, up = cz0 - k * step, cz0 + k * step
            ok_dn, ok_up = dn - g["l"] / 2 >= z0 - 1e-6, up + g["l"] / 2 <= z1 + 1e-6
            if not (ok_dn or ok_up):
                break
            tries += ([dn] if ok_dn else []) + ([up] if ok_up else [])
            k += 1
        dn_first = sorted(tries, key=lambda z: (z > cz0, abs(z - cz0)))
        for z in dn_first:
            gg = dict(g, cy=z)
            if fits(gg):
                gg["note"] = g["note"] + (f"; moved {'down' if z < cz0 else 'up'} {abs(z - cz0):.2f} mm to stay "
                                          f"inside '{host_name}' (a hole goes through it)")
                return gg
    raise ValueError(f"the die ({g['w']:.2f} x {g['l']:.2f} mm) reaches out of '{host_name}' (a hole through it, "
                     "or its edge): make it smaller or move it with the offsets")


def add_die(gmsh, rows, d: dict):
    """Cut a die and its attach (boxes) out of the solids they overlap and add
    them as rows "die" and "die_attach" (split["die"], see die_box)."""
    occ = gmsh.model.occ
    if not rows:
        return rows
    vol = {r["id"]: sum(occ.getMass(3, v) for v in r["vols"]) for r in rows}
    host = d.get("host") if d.get("host") in vol else max(vol, key=vol.get)
    host_vols = next(r["vols"] for r in rows if r["id"] == host)
    tab = d.get("on") == "tab"
    bbs = {r["id"]: (r["name"], _rows_bbox(gmsh, r["vols"]), _up_faces(gmsh, r["vols"]))
           + ((_side_faces(gmsh, r["vols"], host_vols) if r["id"] != host else [],) if tab else ())
           for r in rows}
    g = die_box(bbs, host, d)
    if tab:
        g = _die_inside(gmsh, g, host_vols, d, bbs[host][0])
    die, att, lo, hi = _die_boxes(occ, g)
    tools = [(3, die)] + ([(3, att)] if att else [])
    out = []
    for r in rows:
        b = bbs[r["id"]][1]
        if any(b[k + 3] <= lo[k] + 1e-9 or b[k] >= hi[k] - 1e-9 for k in range(3)):
            out.append(r)
            continue
        res, _ = occ.cut([(3, v) for v in r["vols"]], tools, removeObject=True, removeTool=False)
        occ.synchronize()
        r["vols"] = sorted(t for dm, t in res if dm == 3)
        if r["vols"]:
            out.append(r)
    occ.synchronize()
    out.append(dict(id="die", name="die (added)", rgb=[70, 70, 90], vols=[die], src_solid=None, split_colour=None,
                    added="die", host=host, place=g["note"], size=[round(g["w"], 4), round(g["l"], 4), round(g["t"], 4)],
                    on=d.get("on") or "pad"))
    if att:
        out.append(dict(id="die_attach", name="die attach (added)", rgb=[200, 200, 205], vols=[att], src_solid=None,
                        split_colour=None, added="attach", attach_mat=d.get("attach_mat") or DIE_ATTACH_DEFAULT))
    return out
