"""Real 3D (STEP) models for selected heat sources: the "Part models" step.

A heat source normally is a box. With a ``body_model`` it is built from the
footprint's STEP model instead, one solid at a time, each with its own role:

  source     generates heat (watts per solid, spread over that solid)
  conductor  only carries heat (leads, terminals, core, moulding...)
  ignore     left out of the simulation

How the solids are found
  - STEP files with several solids (e.g. an inductor exported from FreeCAD:
    "17 Turn Wire", "T94 Toroid", "Top Cap"...) give one row per solid,
    named from the STEP assembly labels, coloured from the STEP colours.
  - KiCad's own library models are usually ONE fused solid whose faces are
    coloured (dark body, silver leads). Such a solid can be *split by
    colour*: each connected patch of faces of a chosen colour (one lead)
    marks a box around it; the solid is fragmented with these boxes and the
    pieces inside them become a separate row ("leads"), the rest stays the
    body. The split is stored in the project and replayed when meshing.

Rows have stable ids: "s<i>" for solid i of the file (in import order), and
"s<i>c<rrggbb>" for the pieces split from it by colour.

The same ``load_shapes()`` is used by the part viewer (in its own Gmsh
session, via ``python -m kitherm part-inspect``) and by
``model.build`` (inside the board model), so what you see is what is meshed.

Placement follows KiCad: model scale, rotate (-X, -Y, -Z), offset (model
frame, mm, y up), flipped through the board for bottom-side footprints,
then the footprint's rotation and position. z = 0 of the model sits on the
board surface plus the solder thickness.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

from . import kicad, models3d, project as P

CACHE = Path.home() / ".cache" / "kicad_thermal" / "parts"
INSPECT_VERSION = 14


# ---------------------------------------------------------------- find the model file
def model_entries(fp: kicad.Footprint):
    return [m for m in fp.models if m.get("path")]


def find_model(board: kicad.Board, board_dir: Path, fp: kicad.Footprint, override: str | None = None,
               vars_: dict | None = None):
    """-> dict(file=Path|None, key, path (as written), model (transform), note).

    Order: a STEP file the user picked (override), the footprint's model path,
    its .step sibling when the footprint points at a .wrl, an embedded model.
    """
    vars_ = vars_ if vars_ is not None else models3d.path_vars(board_dir)
    ident = dict(offset=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0), rotate=(0.0, 0.0, 0.0))
    entries = model_entries(fp)
    tr = entries[0] if entries else dict(ident, path="")
    if override:
        p = Path(override).expanduser()
        if not p.is_absolute():
            p = board_dir / p
        if not p.is_file():
            return dict(file=None, key=None, path=override, model=tr, note=f"file not found: {p}")
        return dict(file=p, key=_file_key(p), path=override, model=tr, note="")
    if not entries:
        return dict(file=None, key=None, path="", model=tr,
                    note="the footprint has no 3D model; pick a STEP file")
    notes = []
    for m in entries:
        path = m["path"]
        if path.startswith("kicad-embed://"):
            name = path[len("kicad-embed://"):]
            if not name.lower().endswith((".step", ".stp")):
                notes.append(f"embedded model {name} is not a STEP file")
                continue
            data = board.embedded.get(name)
            if not data:
                notes.append(f"embedded model {name} is not in the board file")
                continue
            digest = hashlib.sha1(data.encode() if isinstance(data, str) else data).hexdigest()[:16]
            f = CACHE / "embedded" / f"{digest}.step"
            if not f.exists():
                raw = models3d._zstd_decompress(base64.b64decode(data))
                if raw is None:
                    notes.append("this model is embedded in the board file; reading it needs the "
                                 "zstandard package (python -m pip install zstandard), or pick a STEP file")
                    continue
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(raw)
            return dict(file=f, key=f"embed:{name}:{digest}", path=path, model=m, note="")
        f, why = models3d.resolve(path, board_dir, vars_)
        if f is None:
            notes.append(why)
            continue
        if f.suffix.lower() not in (".step", ".stp"):
            notes.append(f"only a VRML model was found ({f.name}); solids need the STEP model. "
                         "Pick the .step file, or keep the box")
            continue
        return dict(file=f, key=_file_key(f), path=path, model=m, note="")
    return dict(file=None, key=None, path=entries[0]["path"], model=tr, note="; ".join(notes))


def _file_key(f: Path) -> str:
    st = f.stat()
    return f"{f.resolve()}|{st.st_mtime_ns}|{st.st_size}"


# ---------------------------------------------------------------- import + split
def _hex(rgb) -> str:
    return "%02x%02x%02x" % tuple(int(c) for c in rgb[:3])


def colour_name(rgb) -> str:
    """black / grey / silver / copper (orange, brown) / gold / red / green /
    blue / coloured, from hue, saturation and value."""
    import colorsys
    r, g, b = [c / 255 for c in rgb[:3]]
    h, sat, v = colorsys.rgb_to_hsv(r, g, b)
    h *= 360
    if v < 0.25:
        return "black"
    if sat < 0.15:
        return "silver" if v > 0.6 else "grey"
    if h < 10 or h >= 340:
        return "red"
    if h < 38:
        return "copper" if v > 0.35 else "brown"
    if h < 65:
        return "gold"
    if h < 170:
        return "green"
    if h < 260:
        return "blue"
    return "coloured"


def _face_colour(gmsh, f):
    c = gmsh.model.getColor(2, f)
    return c if c[3] else (0, 0, 255, 0)


def colour_groups(gmsh, vol: int):
    """{hex: dict(rgb, faces, area)} of a solid's faces (colour as read from
    the STEP file; uncoloured faces inherit the solid's colour)."""
    vc = gmsh.model.getColor(3, vol)
    out = {}
    for _, f in gmsh.model.getBoundary([(3, vol)], oriented=False, combined=False):
        c = gmsh.model.getColor(2, f)
        if c == (0, 0, 255, 0) or not c[3]:
            c = vc
        h = _hex(c)
        g = out.setdefault(h, dict(rgb=list(c[:3]), faces=[], area=0.0))
        g["faces"].append(f)
        g["area"] += gmsh.model.occ.getMass(2, f)
    return out


def _patches(gmsh, faces):
    """Connected patches (sharing an edge) of a set of faces."""
    faces = list(faces)
    edges = {f: {abs(c) for _, c in gmsh.model.getBoundary([(2, f)], oriented=False, combined=False)}
             for f in faces}
    parent = {f: f for f in faces}

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    by_edge = {}
    for f, es in edges.items():
        for e in es:
            if e in by_edge:
                parent[root(f)] = root(by_edge[e])
            else:
                by_edge[e] = f
    out = {}
    for f in faces:
        out.setdefault(root(f), []).append(f)
    return list(out.values())


def load_shapes(gmsh, path: Path, split: dict | None = None, heal: float = 0.0, log=None):
    """Import a STEP file into the current Gmsh model (after the entities
    already there) and return its rows:

        [dict(id, name, rgb, vols=[volume tags], src_solid, split_colour)]

    ``split`` = {"<solid index>": ["rrggbb", ...]} splits those colours off
    that solid (see the module docstring)."""
    occ = gmsh.model.occ
    gmsh.option.setNumber("Geometry.OCCImportLabels", 1)
    ents = occ.importShapes(str(path), highestDimOnly=True)
    occ.synchronize()
    vols = [t for d, t in ents if d == 3]
    if not vols:
        # some exporters write closed shells only: make solids from them
        shells = [t for d, t in ents if d == 2]
        if shells:
            try:
                h = occ.healShapes([(2, t) for t in shells], makeSolids=True)
                occ.synchronize()
                vols = [t for d, t in h if d == 3]
            except Exception:       # noqa: BLE001
                vols = []
    if not vols:
        raise ValueError(f"{path.name} contains no solids")
    if heal > 0:
        try:
            h = occ.healShapes([(3, v) for v in vols], tolerance=heal, fixDegenerated=True,
                               fixSmallEdges=True, fixSmallFaces=True, sewFaces=True, makeSolids=True)
            occ.synchronize()
            healed = [t for d, t in h if d == 3]
            if len(healed) == len(vols):
                vols = healed
        except Exception as e:      # noqa: BLE001
            if log:
                log(f"note: healing {path.name} failed ({e}); using it as it is")
    rows = []
    split = split or {}
    for i, v in enumerate(vols, 1):
        name = gmsh.model.getEntityName(3, v) or ""
        name = name.rstrip("/").split("/")[-1] or f"solid {i}"
        vc = gmsh.model.getColor(3, v)
        cols = colour_groups(gmsh, v)
        want = [c for c in split.get(str(i), []) if c in cols]
        if not want:
            dom = max(cols.values(), key=lambda g: g["area"])["rgb"] if cols else list(vc[:3])
            rows.append(dict(id=f"s{i}", name=name, rgb=dom, vols=[v],
                             src_solid=i, split_colour=None))
            continue
        # boxes around each connected patch of a split colour
        tools, owner = [], []
        bb = gmsh.model.getBoundingBox(3, v)
        diag = math.dist(bb[:3], bb[3:])
        for c in want:
            for patch in _patches(gmsh, cols[c]["faces"]):
                lo, hi = [math.inf] * 3, [-math.inf] * 3
                for f in patch:
                    b = gmsh.model.getBoundingBox(2, f)
                    for k in range(3):
                        lo[k] = min(lo[k], b[k])
                        hi[k] = max(hi[k], b[k + 3])
                pad = 1e-4 * diag
                for k in range(3):        # flat patch (a pad seen only from below): give it depth
                    if hi[k] - lo[k] < 1e-3 * diag:
                        lo[k] -= 0.02 * diag
                        hi[k] += 0.02 * diag
                    lo[k] -= pad
                    hi[k] += pad
                tools.append(occ.addBox(lo[0], lo[1], lo[2], hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]))
                owner.append(c)
        res, mp = occ.fragment([(3, v)], [(3, t) for t in tools])
        occ.synchronize()
        solid_pieces = {t for d, t in mp[0] if d == 3}
        assigned = {}
        for j, c in enumerate(owner):
            for d, t in mp[j + 1]:
                if d == 3 and t in solid_pieces and t not in assigned:
                    assigned[t] = c
        extra = {t for m in mp[1:] for d, t in m if d == 3} - solid_pieces
        if extra:
            occ.remove([(3, t) for t in extra], recursive=True)
            occ.synchronize()
        body = sorted(t for t in solid_pieces if t not in assigned)
        if body:
            dom = max((g for h, g in cols.items() if h not in want), key=lambda g: g["area"], default=None)
            rows.append(dict(id=f"s{i}", name=name, rgb=dom["rgb"] if dom else list(vc[:3]), vols=body,
                             src_solid=i, split_colour=None))
        for c in want:
            pcs = sorted(t for t, cc in assigned.items() if cc == c)
            if pcs:
                rows.append(dict(id=f"s{i}c{c}", name=f"{name}: {colour_name(cols[c]['rgb'])} parts ({len(pcs)})",
                                 rgb=cols[c]["rgb"], vols=pcs, src_solid=i, split_colour=c))
    if isinstance(split.get("die"), dict):
        rows = add_die(gmsh, rows, split["die"])
    return rows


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


# ---------------------------------------------------------------- suggestions
FRAME = "Copper alloy leadframe (C194)"
PIN_NOTE = ("most lead frames (pins, exposed pads) are copper alloy C194, 260 W/mK, not pure copper; older "
            "SOIC / TSOP / QFP parts may use Alloy 42 (13 W/mK): check the datasheet")
MOULD = "Mold compound (package)"
EFFECTIVE = "IC package body (effective)"
KEYWORDS = [  # (words, kind) - whole words of the solid name
    (("wire", "winding", "coil", "turn", "turns"), "winding"),
    (("die", "chip", "silicon", "sic", "gan"), "die"),
    (("core", "toroid", "ferrite", "bobbin"), "core"),
    (("ball", "balls", "bump", "bumps", "solder"), "ball"),
    (("bond", "bondwire"), "bondwire"),
    # (not "ep": KiCad package names are full of it, e.g. "QFN-16-1EP_..._EP1.7x1.7mm")
    (("frame", "leadframe", "lf", "dap", "paddle", "epad", "exposed", "slug", "heatsink", "flag"), "frame"),
    (("pin", "pins", "lead", "leads", "terminal", "terminals", "plate", "pad", "pads", "tab", "clip", "leg",
      "electrode", "electrodes", "termination"), "lead"),
    (("cap", "mould", "mold", "body", "epoxy", "case", "housing", "package", "resin", "encapsulant",
      "encapsulation", "compound"), "body"),
    (("label", "text", "marking", "logo", "dot", "marker", "pin1"), "marking"),
]
METAL = ("silver", "grey", "gold", "copper", "brown")

FAMILY_HINTS = [   # (family, words/patterns in footprint, model file and value) - first match wins
    ("inductor", ("ihlp", "ihlm", "inductor", "choke", "l_", "xal", "xfl", "cdrh", "we-pd", "we-hci")),
    ("electrolytic", ("cp_elec", "elec", "radial", "polymer", "tantal")),
    ("resistor", ("r_0", "r_1", "r_2", "resistor", "shunt", "wsl", "wsk")),
    ("ceramic", ("c_0", "c_1", "c_2", "mlcc", "capacitor")),
    ("discrete", ("to-252", "to-263", "to-220", "to-247", "dpak", "d2pak", "powerpak", "lfpak", "tdson", "so-8fl",
                  "pqfn", "sot-223", "sma", "smb", "smc", "sod", "powerdi", "dfn5x6", "dfn3x3")),
    ("ic", ("qfn", "dfn", "son", "soic", "sop", "ssop", "tssop", "msop", "qfp", "bga", "lga", "sot-23", "sc-70",
            "sot-363", "wson", "vqfn", "uqfn", "rgy", "rte", "rgt", "dqfn", "plcc")),
]
REF_FAMILY = {"U": "ic", "IC": "ic", "Q": "discrete", "D": "discrete", "R": "resistor", "C": "ceramic",
              "L": "inductor", "FB": "inductor", "T": "inductor"}


def part_family(fp: kicad.Footprint, model_path: str = "") -> str:
    """ic / discrete / resistor / ceramic / electrolytic / inductor / other,
    from the footprint, the model file name, the value and the reference."""
    import os
    import re
    # the footprint name (after the library), the model's file name and the value;
    # each pattern must start a word ("l_" must not match "3dmodel_dir")
    name = (fp.lib_id or "").split(":")[-1]
    text = " ".join([name, os.path.basename(model_path or ""), fp.value or ""]).lower()
    for fam, words in FAMILY_HINTS:
        if any(re.search(r"(?<![a-z0-9])" + re.escape(w), text) for w in words):
            return fam
    m = re.match(r"[A-Za-z]+", fp.ref or "")
    return REF_FAMILY.get(m.group(0).upper(), "other") if m else "other"


FAMILY_LABEL = {"ic": "IC package", "discrete": "power discrete", "resistor": "resistor", "ceramic": "ceramic capacitor",
                "electrolytic": "electrolytic capacitor", "inductor": "inductor", "other": "part"}


def suggest(rows: list[dict], pairs=(), float_ids=(), ctx: dict | None = None) -> dict:
    """{row id: dict(role, material, why)} — a starting point the user confirms.

    ctx (from part_info): family (part_family), hmin / hmax per row id
    (height above the board surface, mm, placed), reach (solder reach)."""
    import re
    ctx = ctx or {}
    fam = ctx.get("family", "other")
    hmin, hmax = ctx.get("hmin") or {}, ctx.get("hmax") or {}
    reach = ctx.get("reach", 0.12)
    lead_mat = FRAME if fam in ("ic", "discrete") else "Copper"
    vol = {r["id"]: r.get("volume", 0.0) for r in rows}
    total = sum(vol.values()) or 1.0
    body = max(rows, key=lambda r: vol[r["id"]]) if rows else None
    top = max(hmax.values()) if hmax else None
    bb = body.get("bbox") if body else None
    label = FAMILY_LABEL[fam]
    out = {}
    for r in rows:
        rid = r["id"]
        words = set(re.findall(r"[a-z0-9]+", r["name"].lower()))
        kind = next((k for kws, k in KEYWORDS if words & set(kws)), None)
        cname = colour_name(r["rgb"])
        touches = rid in hmin and hmin[rid] <= reach
        small = body is not None and vol[rid] < 0.25 * vol[body["id"]]
        inside = bool(bb and r.get("bbox") and all(bb[k] - 1e-3 <= r["bbox"][k] for k in range(3))
                      and all(r["bbox"][k + 3] <= bb[k + 3] + 1e-3 for k in range(3)))
        why = None
        if r.get("added") == "attach":
            pick, kind = ("conductor", r.get("attach_mat") or DIE_ATTACH_DEFAULT, "die attach (added)"), "attach"
        elif r.get("added") == "die":
            pick, kind = ("source", "Silicon", "the die (added): makes the heat"), "die"
        elif kind == "winding":
            pick = ("source", "Copper", "winding: makes the copper loss")
        elif kind == "die":
            pick = ("source", "Silicon", "the die: makes the heat")
        elif kind == "core":
            pick = ("conductor", "Ferrite (inductor body)", "magnetic core")
        elif kind == "ball":
            pick = ("conductor", "SAC305 solder", "solder balls / bumps")
        elif kind == "bondwire":
            pick = ("conductor", "Gold bond wire", "bond wires (gold; copper wire: choose Copper)")
        elif kind in ("frame", "lead"):
            pick = ("conductor", lead_mat, "lead frame / exposed pad" if kind == "frame" else "leads / terminals")
            why = PIN_NOTE if lead_mat == FRAME else None
        elif kind == "marking":
            pick = ("ignore", None, "marking")
        elif r.get("split_colour"):
            pick = ("conductor", lead_mat, f"{cname} parts split from the body (leads)")
            why = PIN_NOTE if lead_mat == FRAME else None
        elif body is not None and rid == body["id"] and fam != "other":
            pick = {"ic": ("source", EFFECTIVE, "package body (largest solid): makes the heat; no die or lead frame "
                                                "inside the model, so an effective k"),
                    "discrete": ("source", EFFECTIVE, "package body (largest solid): makes the heat, effective k"),
                    "resistor": ("source", "Alumina (Al2O3)", "resistor body (largest solid): alumina, makes the heat"),
                    "ceramic": ("source", "Ceramic capacitor body", "capacitor body (largest solid): makes the ESR loss"),
                    "electrolytic": ("source", "Aluminium", "capacitor can (largest solid): makes the ripple loss"),
                    "inductor": ("source", "Moulded inductor body (effective)", "moulded inductor body (largest solid) "
                                 "with the winding inside: makes the copper and core loss, effective k")}[fam]
            kind = "body"
        elif vol[rid] < 0.002 * total and not touches and top is not None and hmax.get(rid, 0) >= top - 0.05:
            pick = ("ignore", None, "tiny solid on the top face (marking / pin-1 dot)")
        elif small and (touches or cname in METAL):
            pick = ("conductor", lead_mat, ("touches the board" if touches else f"{cname} colour (metal)")
                    + ", small next to the body: leads / terminals")
            kind = "lead"
            why = PIN_NOTE if lead_mat == FRAME else None
        elif inside and cname in METAL:
            pick = ("conductor", lead_mat, "metal inside the body: internal lead frame")
        elif cname in METAL:
            pick = ("conductor", "Copper", f"{cname} colour (metal)")
        elif cname == "black":
            pick = ("conductor", MOULD, "black colour (moulding)")
        else:
            pick = ("conductor", MOULD, "no hint; assumed moulding")
        out[rid] = dict(role=pick[0], material=pick[1], why=f"{label}: {pick[2]}" + (f"; {why}" if why else ""),
                        kind=kind)
    # family rules that depend on the other solids
    roles = lambda k: [i for i, v in out.items() if v.get("kind") == k]
    if fam in ("ic", "discrete") and roles("die") and body is not None and out[body["id"]].get("kind") == "body":
        out[body["id"]].update(role="conductor", material=MOULD,
                               why=f"{label}: moulding around the die (the die makes the heat)")
    if fam == "inductor" and roles("winding") and body is not None and out[body["id"]].get("kind") == "body":
        out[body["id"]].update(role="conductor", material="Ferrite (inductor body)",
                               why=f"{label}: core / body around the winding (the winding makes the heat)")
    # something must make the heat: for a known family the largest solid (the
    # body: e.g. a chip inductor's ferrite with the winding inside it) ...
    if not any(v["role"] == "source" for v in out.values()) and fam != "other" and body is not None \
            and out[body["id"]]["role"] != "ignore":
        out[body["id"]].update(role="source", why=out[body["id"]]["why"] + "; the largest solid, so the heat is assumed "
                               "in it (the winding or element is inside)")
    # ... else the largest dark body
    if not any(v["role"] == "source" for v in out.values()):
        bodies = [r for r in rows if out[r["id"]]["material"] == MOULD]
        if bodies:
            b = max(bodies, key=lambda r: vol[r["id"]])
            out[b["id"]].update(role="source", material=EFFECTIVE,
                                why=out[b["id"]]["why"] + "; heat assumed in the package body, which has no die "
                                "or leadframe inside, so an effective k (pure mould, 0.8 W/mK, is far too pessimistic)")
    names = {r["id"]: r["name"] for r in rows}
    drop, _ = resolve_conflicts(pairs, {k: v["role"] for k, v in out.items()})
    for k in drop:
        other = [names[b if a == k else a] for a, b in pairs if k in (a, b)]
        out[k].update(role="ignore", why=f"touches {', '.join(other)} only along curved faces (tangent surfaces): "
                      "the CAD booleans cannot merge them, and such a line contact carries no heat")
    for k in float_ids:
        if out[k]["role"] != "source":
            out[k].update(role="ignore", why="touches nothing that leads to the board (only air gaps or line contacts "
                          "in the model), so it cannot take part in the heat flow")
    for v in out.values():
        v.pop("kind", None)
    return out


# ---------------------------------------------------------------- inspect (own Gmsh session)
def _cache_name(key: str, split: dict | None, heal: float) -> str:
    s = json.dumps([key, split or {}, heal, INSPECT_VERSION], sort_keys=True)
    return hashlib.sha1(s.encode()).hexdigest()[:20]


def cached_inspect(key: str, split: dict | None = None, heal: float = 0.0) -> dict | None:
    """The cached inspect() result, or None (never starts Gmsh)."""
    name = _cache_name(key, split, heal)
    try:
        return json.loads((CACHE / f"{name}.json").read_text())
    except (OSError, ValueError):
        return None


def inspect(path: Path, key: str, split: dict | None = None, heal: float = 0.0, log=print) -> dict:
    """Rows (solids) with name, colour, volume, bbox, colour groups and a
    coarse surface tessellation; cached in ~/.cache/kicad_thermal/parts."""
    name = _cache_name(key, split, heal)
    fj, fb = CACHE / f"{name}.json", CACHE / f"{name}.bin"
    if fj.exists() and fb.exists():
        return json.loads(fj.read_text())
    from .gmsh_loader import import_gmsh
    gmsh = import_gmsh()
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.Verbosity", 1)
        gmsh.option.setNumber("Geometry.OCCBoundsUseStl", 1)
        gmsh.model.add("part")
        rows = load_shapes(gmsh, path, split, heal, log)
        occ = gmsh.model.occ
        lo, hi = [math.inf] * 3, [-math.inf] * 3
        for r in rows:
            r["volume"] = sum(occ.getMass(3, v) for v in r["vols"])
            b = [math.inf] * 3 + [-math.inf] * 3
            for v in r["vols"]:
                bb = gmsh.model.getBoundingBox(3, v)
                b = [min(b[k], bb[k]) for k in range(3)] + [max(b[k + 3], bb[k + 3]) for k in range(3)]
            r["bbox"] = [round(x, 5) for x in b]
            lo = [min(lo[k], b[k]) for k in range(3)]
            hi = [max(hi[k], b[k + 3]) for k in range(3)]
            r["faces"] = sum(len(gmsh.model.getBoundary([(3, v)], oriented=False, combined=False)) for v in r["vols"])
            # colour groups of the original solid, for "split by colour"
        solids = {}
        die_host = next((r.get("host") for r in rows if r.get("added") == "die"), None)
        for r in rows:
            # (not the added die / attach, nor the solid the die is cut from: its cavity has no colour)
            if r["split_colour"] is None and len(r["vols"]) == 1 and r.get("src_solid") is not None \
                    and str(r["src_solid"]) not in (split or {}) and r["id"] != die_host:
                g = colour_groups(gmsh, r["vols"][0])
                solids[r["src_solid"]] = [dict(hex=h, rgb=v["rgb"], faces=len(v["faces"]), area=round(v["area"], 4),
                                               name=colour_name(v["rgb"]))
                                          for h, v in sorted(g.items(), key=lambda x: -x[1]["area"])]
        pairs, areas = contacts(gmsh, rows, log)
        # coarse surface mesh for the viewer
        diag = math.dist(lo, hi) or 1.0
        gmsh.option.setNumber("Mesh.MeshSizeMax", diag / 25)
        gmsh.option.setNumber("Mesh.MeshSizeMin", diag / 200)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 10)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        try:
            gmsh.model.mesh.generate(2)
        except Exception as e:      # noqa: BLE001
            log(f"note: surface mesh of {path.name} incomplete ({e})")
        blobs = []
        for r in rows:
            pts, tris, idx = [], [], {}
            for v in r["vols"]:
                for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False):
                    types, _, nodes = gmsh.model.mesh.getElements(2, f)
                    ntag, xyz, _ = gmsh.model.mesh.getNodes(2, f, includeBoundary=True)
                    loc = {int(t): (xyz[3 * k], xyz[3 * k + 1], xyz[3 * k + 2]) for k, t in enumerate(ntag)}
                    for et, nd in zip(types, nodes):
                        if et != 2:
                            continue
                        for k in range(0, len(nd), 3):
                            tri = []
                            for n in nd[k:k + 3]:
                                n = int(n)
                                if n not in idx:
                                    if n not in loc:
                                        loc[n] = tuple(gmsh.model.mesh.getNode(n)[0])
                                    idx[n] = len(pts)
                                    pts.append(loc[n])
                                tri.append(idx[n])
                            tris.append(tri)
            r["ntri"], r["npts"] = len(tris), len(pts)
            blobs.append(struct.pack(f"<{3 * len(pts)}f", *[c for p in pts for c in p]) +
                         struct.pack(f"<{3 * len(tris)}I", *[i for t in tris for i in t]))
        for r in rows:
            r.pop("vols")
        res = dict(file=str(path), key=key, split=split or {}, rows=rows, solids=solids, conflicts=pairs,
                   areas=[[a, b, (ar if ar != math.inf else -1)] for (a, b), ar in areas.items()],
                   bbox=[round(x, 5) for x in lo + hi], suggest=suggest(rows, pairs), cache=name)
        CACHE.mkdir(parents=True, exist_ok=True)
        fb.write_bytes(b"".join(blobs))
        fj.write_text(json.dumps(res))
        return res
    finally:
        gmsh.finalize()


def mesh_blob(info: dict) -> bytes:
    """Binary payload for the part viewer: uint32 header length, JSON header
    (padded to 4 bytes), then per row float32 xyz (npts*3) + uint32 tris (ntri*3)."""
    data = (CACHE / f"{info['cache']}.bin").read_bytes()
    head = json.dumps(dict(rows=[dict(id=r["id"], npts=r["npts"], ntri=r["ntri"]) for r in info["rows"]],
                           bbox=info["bbox"])).encode()
    head += b" " * (-len(head) % 4)
    return struct.pack("<I", len(head)) + head + data


# ---------------------------------------------------------------- placement
def _rot3(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    if axis == 0:
        return [[1, 0, 0], [0, c, -s], [0, s, c]]
    if axis == 1:
        return [[c, 0, s], [0, 1, 0], [-s, 0, c]]
    return [[c, -s, 0], [s, c, 0], [0, 0, 1]]


def _mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def model_local(model: dict, side: str):
    """3x3 matrix + offset: model frame -> footprint frame with x right,
    y UP (KiCad 3D viewer convention, footprint not yet rotated) and z away
    from the board (negative for bottom-side parts)."""
    sx, sy, sz = model.get("scale", (1, 1, 1))
    rx, ry, rz = model.get("rotate", (0, 0, 0))
    ox, oy, oz = model.get("offset", (0, 0, 0))
    M = [[sx, 0, 0], [0, sy, 0], [0, 0, sz]]
    for axis, ang in ((0, -rx), (1, -ry), (2, -rz)):
        M = _mm(_rot3(axis, ang), M)
    off = [ox, oy, oz]
    if side == "bottom":         # flipped through the board (180 deg about x)
        F = [[1, 0, 0], [0, -1, 0], [0, 0, -1]]
        M = _mm(F, M)
        off = [off[0], -off[1], -off[2]]
    return M, off


def _affine(f):
    o = f([0, 0, 0])
    cols = [[a - b for a, b in zip(f(e), o)] for e in ([1, 0, 0], [0, 1, 0], [0, 0, 1])]
    return [cols[0][0], cols[1][0], cols[2][0], o[0],
            cols[0][1], cols[1][1], cols[2][1], o[1],
            cols[0][2], cols[1][2], cols[2][2], o[2]]


def board_placement(fp: kicad.Footprint, model: dict, lift: float):
    """STEP model coordinates -> (board x, board y (down), height above the
    board surface; negative below a bottom-side part's surface)."""
    M, off = model_local(model, fp.side)
    sgn = 1 if fp.side == "top" else -1

    def f(p):
        q = [sum(M[i][k] * p[k] for k in range(3)) + off[i] for i in range(3)]
        bx, by = fp.to_board(q[0], -q[1])           # footprint-local: y down
        return [bx, by, q[2] + sgn * lift]
    return _affine(f)


def placement(fp: kicad.Footprint, model: dict, cx: float, cy: float, z_top: float, lift: float):
    """12 numbers for gmsh occ.affineTransform: STEP model coordinates (mm)
    -> board model frame (x - cx, cy - y, z from the board bottom)."""
    B = board_placement(fp, model, lift)
    z_surf = z_top if fp.side == "top" else 0.0

    def f(p):
        bx, by, h = apply(B, p)
        return [bx - cx, cy - by, z_surf + h]
    o = f([0, 0, 0])
    cols = [[a - b for a, b in zip(f(e), o)] for e in ([1, 0, 0], [0, 1, 0], [0, 0, 1])]
    return [cols[0][0], cols[1][0], cols[2][0], o[0],
            cols[0][1], cols[1][1], cols[2][1], o[1],
            cols[0][2], cols[1][2], cols[2][2], o[2]]


def transform(gmsh, dts, T, log=None):
    """Move solids by the 3x4 map T. A similarity (rotation, uniform scale,
    translation: always the case for KiCad placements without odd scales) is
    applied with dilate/rotate/translate, which keep the exact geometry; a
    general affine map turns every face into an approximated B-spline, which
    the booleans then often fail on."""
    occ = gmsh.model.occ
    M = [[T[4 * i + j] for j in range(3)] for i in range(3)]
    t = [T[3], T[7], T[11]]
    MtM = [[sum(M[k][i] * M[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    s2 = MtM[0][0]
    det = (M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1]) - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0])
           + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0]))
    similar = s2 > 0 and det > 0 and all(abs(MtM[i][j] - (s2 if i == j else 0.0)) < 1e-9 * max(1.0, s2)
                                         for i in range(3) for j in range(3))
    if not similar:
        if log:
            log("note: the model's scale is not uniform (or mirrors it); using a general transform")
        occ.affineTransform(dts, T)
        return
    sc = math.sqrt(s2)
    R = [[M[i][j] / sc for j in range(3)] for i in range(3)]
    if abs(sc - 1) > 1e-12:
        occ.dilate(dts, 0, 0, 0, sc, sc, sc)
    tr = R[0][0] + R[1][1] + R[2][2]
    ang = math.acos(max(-1.0, min(1.0, (tr - 1) / 2)))
    if ang > 1e-12:
        if math.pi - ang > 1e-6:
            ax = [R[2][1] - R[1][2], R[0][2] - R[2][0], R[1][0] - R[0][1]]
        else:                                   # 180 degrees: axis from R + I
            k = max(range(3), key=lambda i: R[i][i])
            ax = [(R[i][k] + (1.0 if i == k else 0.0)) for i in range(3)]
        n = math.sqrt(sum(a * a for a in ax))
        occ.rotate(dts, 0, 0, 0, ax[0] / n, ax[1] / n, ax[2] / n, ang)
    if any(abs(x) > 0 for x in t):
        occ.translate(dts, t[0], t[1], t[2])


def apply(T, p):
    return [T[4 * i] * p[0] + T[4 * i + 1] * p[1] + T[4 * i + 2] * p[2] + T[4 * i + 3] for i in range(3)]


# ---------------------------------------------------------------- project helpers
def active(src: dict) -> bool:
    bm = src.get("body_model")
    return bool(bm and bm.get("enabled", True) and bm.get("solids"))


def kept_rows(src: dict):
    return [r for r in src["body_model"]["solids"] if r.get("role") in ("source", "conductor")]


class NeedsInspect(Exception):
    """The model has not been read yet (needs a Gmsh session)."""


def is_cached(key: str, split: dict | None, heal: float) -> bool:
    name = _cache_name(key, split, heal)
    return (CACHE / f"{name}.json").exists() and (CACHE / f"{name}.bin").exists()


def part_info(proj: dict, ref: str, override: str | None = None, split: dict | None = None,
              heal: float | None = None, log=print, cached_only: bool = False) -> dict:
    board_file = P.board_path(proj)
    board = P.load_board(proj, board_file)
    fp = board.footprint(ref)
    if fp is None:
        raise KeyError(f"{ref} is not on the board")
    src = next((s for s in proj.get("sources", []) if s["ref"] == ref), {})
    bm = src.get("body_model") or {}
    if override is None:
        override = bm.get("file") or None
    if split is None:
        split = bm.get("split") or {}
    if heal is None:
        heal = float(bm.get("heal", 0.0) or 0.0)
    m = find_model(board, board_file.parent, fp, override)
    out = dict(ref=ref, side=fp.side, path=m["path"], note=m["note"], file=str(m["file"] or ""),
               key=m["key"], model=dict(m["model"]))
    out["model"].pop("path", None)
    if m["file"] is None:
        out["ok"] = False
        return out
    if cached_only and not is_cached(m["key"], split, heal):
        raise NeedsInspect(ref)
    info = inspect(m["file"], m["key"], split, heal, log)
    out["place"] = board_placement(fp, m["model"], 0.0)      # the solder lift is added by the viewer
    # the part on its own, upright as KiCad places it on the footprint (model
    # scale/rotate/offset; y up, z up from the board), for the "Part alone" view
    M, off = model_local(m["model"], "top")
    out["local"] = dict(M=M, off=off)
    # its measured footprint-local box: the heat source's outline
    if info.get("bbox"):
        out["box"] = models3d.place(info["bbox"], m["model"], fp.side)
    # which solids can reach the board: placed bbox bottom within the solder fillet
    lift = float((src.get("attach") or {}).get("t", 0.05)) if src else 0.05
    B = board_placement(fp, m["model"], lift)
    sgn = 1 if fp.side == "top" else -1
    pairs = info.get("conflicts", [])
    areas = {(a, b): (math.inf if ar < 0 else ar) for a, b, ar in info.get("areas", [])}
    roles0 = {k: v["role"] for k, v in suggest(info["rows"]).items()}
    drop_c, _ = resolve_conflicts(pairs, roles0)
    live = [r for r in info["rows"] if r["id"] not in drop_c]
    grounded, hmin, hmax = set(), {}, {}
    for r in info["rows"]:
        b = r["bbox"]
        hs = [apply(B, (x, y, z))[2] * sgn for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])]
        hmin[r["id"]], hmax[r["id"]] = min(hs), max(hs)
        if r in live and min(hs) <= 2 * lift + 0.02:
            grounded.add(r["id"])
    float_ids = floating(live, areas, grounded)
    family = part_family(fp, m["path"] or str(m["file"]))
    ctx = dict(family=family, hmin=hmin, hmax=hmax, reach=2 * lift + 0.02)
    sg = suggest(info["rows"], pairs, float_ids, ctx)
    out["family"] = family
    # does every pad have something to solder to? Use the user's roles when
    # set up, else the suggestions
    roles = {r["id"]: r.get("role") for r in bm.get("solids") or []} or {k: v["role"] for k, v in sg.items()}
    kept = [r for r in live if roles.get(r["id"], sg.get(r["id"], {}).get("role")) in ("source", "conductor")
            and r["id"] not in float_ids]
    fill = float(bm.get("fill_gap", 0.2) if bm.get("fill_gap") is not None else 0.2)
    try:
        pads = pad_contacts(fp, info, B, fp.side, kept, lift, fill,
                            (proj.get("geometry") or {}).get("custom_pads", True))
    except Exception as e:          # noqa: BLE001  (a hint only)
        log(f"note: pad contact check failed ({e})")
        pads = []
    out.update(pads=pads, fill_gap=fill)
    out.update(ok=True, rows=info["rows"], solids=info["solids"], bbox=info["bbox"], floating=float_ids,
               suggest=sg, split=info["split"], cache=info["cache"],
               conflicts=pairs)
    return out


def _row_meshes(info: dict):
    """{row id: (points (n, 3), triangles (m, 3))} from the viewer tessellation."""
    import numpy as np
    data = (CACHE / f"{info['cache']}.bin").read_bytes()
    out, off = {}, 0
    for r in info["rows"]:
        P_ = np.frombuffer(data, "<f4", r["npts"] * 3, off).reshape(-1, 3).astype(float)
        off += r["npts"] * 12
        T_ = np.frombuffer(data, "<u4", r["ntri"] * 3, off).reshape(-1, 3)
        off += r["ntri"] * 12
        out[r["id"]] = (P_, T_)
    return out


def pad_contacts(fp: kicad.Footprint, info: dict, B, side: str, rows_kept, lift: float, fill_gap: float,
                 custom: bool = True):
    """For each pad on the part's side: the lowest kept solid above it (by
    vertical rays at a few points of the pad against the placed viewer
    tessellation). -> [dict(pad, w, h, gap_mm, solid, contact, filled)]"""
    import numpy as np
    layer = "F.Cu" if side == "top" else "B.Cu"
    sgn = 1 if side == "top" else -1
    M = np.array([[B[0], B[1], B[2]], [B[4], B[5], B[6]], [B[8], B[9], B[10]]])
    t = np.array([B[3], B[7], B[11]])
    meshes = _row_meshes(info)
    placed = {}
    for r in rows_kept:
        P_, T_ = meshes.get(r["id"], (None, None))
        if P_ is None or not len(T_):
            continue
        Q = P_ @ M.T + t
        Q[:, 2] *= sgn                                  # height away from the board
        placed[r["id"]] = Q[T_]                         # (m, 3, 3)
    names = {r["id"]: r["name"] for r in rows_kept}
    out = []
    for i, p in enumerate(fp.pads):
        if layer not in p.layers or not kicad.pad_solderable(p):     # a non-plated hole takes no solder
            continue
        polys = [q for q in kicad.pad_polygons(p, custom) if abs(kicad.poly_area(q)) > 1e-6]
        if not polys:                       # no real shape (e.g. a custom pad with its outline not read)
            continue
        samples = []
        for poly in polys:                  # centre and points half-way to the outline, per shape
            cxp = sum(x for x, _ in poly) / len(poly)
            cyp = sum(y for _, y in poly) / len(poly)
            step = max(1, len(poly) // 8)
            samples += [(cxp, cyp)] + [(cxp + 0.5 * (x - cxp), cyp + 0.5 * (y - cyp)) for x, y in poly[::step]]
        xs = [x for q in polys for x, _ in q]
        ys = [y for q in polys for _, y in q]
        cxp, cyp = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        best, who = math.inf, None
        for rid, tri in placed.items():
            a, b_, c = tri[:, 0], tri[:, 1], tri[:, 2]
            d = (b_[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b_[:, 0]) * (a[:, 1] - c[:, 1])
            ok = np.abs(d) > 1e-12
            for sx, sy in samples:
                l1 = ((b_[:, 1] - c[:, 1]) * (sx - c[:, 0]) + (c[:, 0] - b_[:, 0]) * (sy - c[:, 1])) / np.where(ok, d, 1)
                l2 = ((c[:, 1] - a[:, 1]) * (sx - c[:, 0]) + (a[:, 0] - c[:, 0]) * (sy - c[:, 1])) / np.where(ok, d, 1)
                l3 = 1 - l1 - l2
                hit = ok & (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
                if hit.any():
                    z = (l1 * a[:, 2] + l2 * b_[:, 2] + l3 * c[:, 2])[hit].min()
                    if z < best:
                        best, who = float(z), rid
        reach = 2 * lift
        gap = None if best == math.inf else max(0.0, best)
        contact = gap is not None and gap <= reach + 1e-3
        filled = (not contact) and gap is not None and fill_gap > 0 and gap <= reach + fill_gap
        pw, ph = (p.w, p.h) if p.shape != "custom" else (max(xs) - min(xs), max(ys) - min(ys))
        out.append(dict(pad=p.number, i=i, x=round(cxp if p.shape == "custom" else p.x, 4),
                        y=round(cyp if p.shape == "custom" else p.y, 4), w=round(pw, 3), h=round(ph, 3),
                        area=round(sum(abs(kicad.poly_area(q)) for q in polys), 3),
                        gap_mm=None if gap is None else round(gap, 4), solid=names.get(who), solid_id=who,
                        contact=contact, filled=filled, reach_mm=round(reach, 4)))
    return out


def main(argv=None):
    """python -m kitherm part-inspect project.thermal.json REF [--file F] [--split JSON] [--heal T]"""
    import argparse
    ap = argparse.ArgumentParser(prog="kitherm part-inspect")
    ap.add_argument("project")
    ap.add_argument("ref")
    ap.add_argument("--file")
    ap.add_argument("--split")
    ap.add_argument("--heal", type=float)
    a = ap.parse_args(argv)
    proj = P.load(a.project)
    try:
        r = part_info(proj, a.ref, a.file, json.loads(a.split) if a.split else None, a.heal,
                      log=lambda s: print(s, file=sys.stderr))
    except ValueError as e:         # a model or die that cannot be built: the message is for the user
        print(str(e), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(r))


if __name__ == "__main__":
    main()
