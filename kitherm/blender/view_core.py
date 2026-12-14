"""Numpy core of the Blender thermal mesh viewer (no bpy; testable headless).

Adapted from the author's earlier Blender mesh viewer for coil EM results:
the vectorised marching-tetrahedra slice, flat shading and surface / edge
extraction carry over; the EM-specific parts are replaced by material and
temperature colouring, stack-up layer cuts and vias.

All positions are returned in Blender units = millimetres, with the board
thickness optionally exaggerated by `zs`.
"""
from __future__ import annotations

import numpy as np

_FACES = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])
_EDGES = np.array([[0, 1], [0, 2], [0, 3], [1, 2], [1, 3], [2, 3]])
_LIGHT = np.array([0.35, 0.45, 0.82])
_LIGHT /= np.linalg.norm(_LIGHT)

KIND_RGB = {
    "copper": (0.78, 0.51, 0.29), "via": (0.63, 0.39, 0.20), "dielectric": (0.37, 0.56, 0.42),
    "attach": (0.64, 0.64, 0.64), "source": (0.92, 0.35, 0.05),
}
_INFERNO = np.array([[0, 0, 4], [40, 11, 84], [101, 21, 110], [159, 42, 99], [212, 72, 66],
                     [245, 125, 21], [250, 193, 39], [252, 255, 164]], dtype=float) / 255


def load(path):
    z = np.load(path, allow_pickle=False)
    d = {k: z[k] for k in z.files}
    for k in ("body_names", "body_kinds", "group_names", "level_names", "level_types"):
        if k in d:
            d[k] = [str(x) for x in d[k]]
    d["has_T"] = "T" in d
    return d


def inferno(t):
    t = np.clip(np.asarray(t, dtype=float), 0, 1) * (len(_INFERNO) - 1)
    i = np.minimum(t.astype(int), len(_INFERNO) - 2)
    f = (t - i)[..., None]
    return _INFERNO[i] * (1 - f) + _INFERNO[i + 1] * f


def t_range(d, auto=True, lo=0.0, hi=1.0):
    if auto and d["has_T"]:
        v = d["T"][np.isfinite(d["T"])]
        lo, hi = (float(v.min()), float(v.max())) if len(v) else (0.0, 1.0)
    if hi <= lo:
        hi = lo + 1e-6
    return lo, hi


def _shade(tri_pts):
    n = np.cross(tri_pts[:, 1] - tri_pts[:, 0], tri_pts[:, 2] - tri_pts[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]
    return 0.55 + 0.45 * np.abs(n @ _LIGHT)


def _xyz(d, zs):
    P = d["nodes"].astype(np.float64).copy()
    P[:, 2] *= zs
    return P


def body_rgb(d):
    return np.array([KIND_RGB.get(k, KIND_RGB["dielectric"]) for k in d["body_kinds"]])


def surface(d, mode="MATERIAL", lo=0.0, hi=1.0, zs=1.0, alpha=1.0):
    """Boundary triangles: positions (3n, 3) and colours (3n, 4), float32.
    MATERIAL: coloured by surface group (heat sources orange, copper faces
    copper, the rest laminate); TEMP: smooth temperature colours."""
    P = _xyz(d, zs)
    tri = d["tris"]
    pts = P[tri]
    sh = _shade(pts)
    if mode == "TEMP" and d["has_T"]:
        col = inferno((d["T"][tri] - lo) / (hi - lo)) * sh[:, None, None]
    else:
        g = np.array(d["group_names"])[d["tri_group"]]
        base = np.where(np.char.startswith(g.astype(str), "src_")[:, None], KIND_RGB["source"],
                        np.where(np.isin(g, ["bottom_cu"])[:, None], KIND_RGB["copper"], KIND_RGB["dielectric"]))
        col = np.repeat((base * sh[:, None])[:, None, :], 3, axis=1)
    col = np.concatenate([col, np.full(col.shape[:2] + (1,), alpha)], axis=2)
    return pts.reshape(-1, 3).astype(np.float32), col.reshape(-1, 4).astype(np.float32)


def edges(d, zs=1.0):
    """Unique edges of the boundary triangles as segment points (2m, 3)."""
    tri = d["tris"]
    e = np.unique(np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1), axis=0)
    return _xyz(d, zs)[e].reshape(-1, 3).astype(np.float32)


def slice_tets(P, T, dist, nodal=None):
    """Flat slice of tets T (m, 4) by the plane dist = 0 (marching tetrahedra,
    vectorised; from coilsim). Returns (tri_pts (q, 3, 3), tri_tet (q,),
    tri_vals (q, 3) or None, wire (s, 2, 3))."""
    dd = np.where(dist == 0, 1e-30, dist).astype(np.float64)
    dt = dd[T]
    a, b = T[:, _EDGES[:, 0]], T[:, _EDGES[:, 1]]
    da, db = dt[:, _EDGES[:, 0]], dt[:, _EDGES[:, 1]]
    cut = (da * db) < 0
    t = np.where(cut, da / np.where(cut, da - db, 1.0), 0.0)
    Pa, Pb = P[a], P[b]
    X = Pa + t[..., None] * (Pb - Pa)
    V = None
    if nodal is not None:
        Va, Vb = nodal[a], nodal[b]
        V = Va + t * (Vb - Va)
    nc = cut.sum(1)
    tris, tets, vals, wire = [], [], [], []
    for k in (3, 4):
        sel = np.nonzero(nc == k)[0]
        if not len(sel):
            continue
        order = np.argsort(~cut[sel], axis=1, kind="stable")[:, :k]
        pts = np.take_along_axis(X[sel], order[..., None], axis=1)
        vv = np.take_along_axis(V[sel], order, axis=1) if V is not None else None
        if k == 4:
            c = pts.mean(1, keepdims=True)
            u = pts[:, 0] - c[:, 0]
            nrm = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
            w = np.cross(nrm, u)
            r = pts - c
            ang = np.arctan2((r * w[:, None]).sum(-1), (r * u[:, None]).sum(-1))
            o = np.argsort(ang, axis=1)
            pts = np.take_along_axis(pts, o[..., None], axis=1)
            if vv is not None:
                vv = np.take_along_axis(vv, o, axis=1)
            idx = [(0, 1, 2), (0, 2, 3)]
        else:
            idx = [(0, 1, 2)]
        for ti in idx:
            tris.append(pts[:, list(ti)])
            tets.append(sel)
            if vv is not None:
                vals.append(vv[:, list(ti)])
        for e in range(k):
            wire.append(pts[:, [e, (e + 1) % k]])
    if not tris:
        return np.zeros((0, 3, 3)), np.zeros(0, int), None, np.zeros((0, 2, 3))
    return (np.concatenate(tris), np.concatenate(tets), np.concatenate(vals) if vals else None,
            np.concatenate(wire))


def cut(d, point, normal, mode="MATERIAL", lo=0.0, hi=1.0, zs=1.0):
    """Section by a plane (point, normal in Blender units): coloured slice
    polygons (pos, col) and their edges (wire)."""
    P = _xyz(d, zs)
    dist = (P - np.asarray(point, float)) @ np.asarray(normal, float)
    td = dist[d["tets"]]
    ids = np.nonzero((td.min(1) < 0) & (td.max(1) > 0))[0]
    nodal = d["T"].astype(np.float64) if (mode == "TEMP" and d["has_T"]) else None
    tri, tet, tv, wire = slice_tets(P, d["tets"][ids], dist, nodal)
    if not len(tri):
        return np.zeros((0, 3), np.float32), np.zeros((0, 4), np.float32), np.zeros((0, 3), np.float32)
    sh = _shade(tri)
    if tv is not None:
        col = inferno((tv - lo) / (hi - lo)) * sh[:, None, None]
    else:
        col = np.repeat((body_rgb(d)[d["tet_body"][ids[tet]]] * sh[:, None])[:, None, :], 3, axis=1)
    col = np.concatenate([col, np.ones(col.shape[:2] + (1,))], axis=2)
    return (tri.reshape(-1, 3).astype(np.float32), col.reshape(-1, 4).astype(np.float32),
            wire.reshape(-1, 3).astype(np.float32))


def layer_cut(d, index, mode="MATERIAL", lo=0.0, hi=1.0, zs=1.0):
    """Horizontal cut through the middle of stack-up layer `index`."""
    z0, z1 = d["level_z"][index]
    # just off the middle: a voxel grid often has a node plane there, which a cut through nodes misses
    return cut(d, (0, 0, (0.5 * (z0 + z1) + 1e-3 * (z1 - z0)) * zs), (0, 0, 1), mode, lo, hi, zs)


def via_lines(d, zs=1.0, n=16):
    """Each via as a vertical line plus a ring at both ends: segment points (2m, 3)."""
    v = d.get("vias")
    if v is None or not len(v):
        return np.zeros((0, 3), np.float32)
    ang = np.linspace(0, 2 * np.pi, n + 1)
    seg = []
    for x, y, dr, z0, z1 in v:
        r = dr / 2
        seg += [(x, y, z0 * zs), (x, y, z1 * zs)]
        for z in (z0, z1):
            for i in range(n):
                seg += [(x + r * np.cos(ang[i]), y + r * np.sin(ang[i]), z * zs),
                        (x + r * np.cos(ang[i + 1]), y + r * np.sin(ang[i + 1]), z * zs)]
    return np.array(seg, dtype=np.float32)


def stats(d):
    s = f"{len(d['tets']) / 1e3:.0f}k tets, {len(d['nodes']) / 1e3:.0f}k nodes, {len(d.get('vias', []))} vias"
    if d["has_T"]:
        v = d["T"][np.isfinite(d["T"])]
        s += f", T {v.min():.2f} .. {v.max():.2f} C ({d.get('T_case', '')})"
    return s
