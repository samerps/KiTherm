"""Views of the forced-air box: the air mesh (Mesh step) and the air's
temperature and speed (Results), as binary payloads for the 3D viewer.

Payload: uint32 header length, JSON header (padded to 4 bytes), then float32
xyz per vertex, float32 value per vertex (when the header has "values"),
uint32 triangle indices, float32 line segments (2 points each), float32
arrow segments (2 points each). Coordinates in "model" mm (the mesh
preview's frame) or "board" mm (x, y as KiCad, z up: the results frame).
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

from . import mesh_io

_E = np.array([(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)])
_CACHE: dict = {}          # (path, mtime) -> loaded arrays


def plane_slice(X, tet, axis, val, fields=()):
    """Cut a linear tet mesh by the plane X[axis] = val (vectorised): the cut
    polygons as triangles (a quad becomes two), the fields interpolated
    linearly along the cut edges, and each polygon's outline as line
    segments. Returns (points (n, 3), triangles (m, 3), [field values (n,)],
    outline (k, 2, 3))."""
    X = np.asarray(X, float)
    d = X[:, axis] - val
    dt = d[tet]
    cut = (dt.min(axis=1) < 0) & (dt.max(axis=1) > 0)
    T = tet[cut]
    dt = dt[cut]
    if not len(T):
        return np.zeros((0, 3)), np.zeros((0, 3), int), [np.zeros(0) for _ in fields], np.zeros((0, 2, 3))
    a, b = T[:, _E[:, 0]], T[:, _E[:, 1]]                       # (n, 6)
    da, db = dt[:, _E[:, 0]], dt[:, _E[:, 1]]
    cross = (da < 0) != (db < 0)
    den = np.where(cross, da - db, 1.0)
    w = np.where(cross, da / den, 0.0)
    order = np.argsort(~cross, axis=1, kind="stable")            # crossing edges first
    nc = cross.sum(axis=1)
    sel = order[:, :4]
    aa = np.take_along_axis(a, sel, 1)
    bb = np.take_along_axis(b, sel, 1)
    ww = np.take_along_axis(w, sel, 1)
    P = X[aa] + ww[..., None] * (X[bb] - X[aa])                  # (n, 4, 3); the 4th is junk for triangles
    q = [k for k in range(3) if k != axis]
    quad = nc == 4
    # order each quad's 4 points around its centre
    c = P[quad].mean(axis=1)
    ang = np.arctan2(P[quad][:, :, q[1]] - c[:, None, q[1]], P[quad][:, :, q[0]] - c[:, None, q[0]])
    ro = np.argsort(ang, axis=1)
    for arr in (aa, bb, ww):
        arr[quad] = np.take_along_axis(arr[quad], ro, 1)
    P[quad] = np.take_along_axis(P[quad], ro[..., None], 1)
    tri_t = ~quad
    nt, nq = int(tri_t.sum()), int(quad.sum())
    pts = np.concatenate([P[tri_t][:, :3].reshape(-1, 3), P[quad].reshape(-1, 3)])
    i0 = 3 * nt
    tris = np.concatenate([np.arange(3 * nt).reshape(-1, 3),
                           (i0 + 4 * np.arange(nq))[:, None] + np.array([0, 1, 2]),
                           (i0 + 4 * np.arange(nq))[:, None] + np.array([0, 2, 3])]).astype(np.int64)
    vals = []
    for f in fields:
        f = np.asarray(f, float)
        v = f[aa] + ww * (f[bb] - f[aa])
        vals.append(np.concatenate([v[tri_t][:, :3].reshape(-1), v[quad].reshape(-1)]))
    lt = P[tri_t][:, :3]
    lq = P[quad]
    lines = np.concatenate([np.stack([lt, np.roll(lt, -1, axis=1)], axis=2).reshape(-1, 2, 3),
                            np.stack([lq, np.roll(lq, -1, axis=1)], axis=2).reshape(-1, 2, 3)])
    return pts, tris, vals, lines


def _load(path: Path, loader):
    key = (str(path), path.stat().st_mtime)
    if key not in _CACHE:
        if len(_CACHE) > 6:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = loader(path)
    return _CACHE[key]


def air_mesh(out: Path, key: str) -> tuple[dict, dict]:
    d = Path(out) / "air" / key
    return _load(d / "mesh.npz", mesh_io.load_npz), json.loads((d / "meta.json").read_text())


def velocity(flow_dir: Path, bnd_id=None) -> np.ndarray:
    """The flow's velocity per air node (m/s), cached as velocity.npy next to
    the flow (the ASCII VTU takes seconds to parse)."""
    f = Path(flow_dir) / "velocity.npy"
    if not f.exists():
        from . import airflow as A
        v = A.read_vtu(Path(flow_dir) / "mesh" / "flow_t0001.vtu", bnd_id)["fields"]["velocity"]
        np.save(f, np.asarray(v, np.float32))
    return _load(f, np.load)


def save_field(case_dir: Path, T_C, key: str, flow_dir: Path, out: Path, T_in: float):
    """The air's temperature per air node (C) for Results (the loop's last
    round, or the saved-h case's air solve)."""
    rel = str(Path(flow_dir).resolve().relative_to(Path(out).resolve()))
    np.savez_compressed(Path(case_dir) / "air_field.npz", T=np.asarray(T_C, np.float32),
                        meta=json.dumps(dict(key=key, flow_dir=rel, T_in_C=float(T_in))))


def load_field(case_dir: Path):
    f = Path(case_dir) / "air_field.npz"
    if not f.exists():
        return None, None
    with np.load(f) as z:
        return z["T"], json.loads(str(z["meta"]))


def _frame(model: dict, P: np.ndarray, frame: str) -> np.ndarray:
    if frame != "board":
        return P
    cx, cy = model["frame"]["cx"], model["frame"]["cy"]
    return np.stack([P[:, 0] + cx, cy - P[:, 1], P[:, 2]], axis=1)


def _pack(head: dict, pos=None, vals=None, tris=None, lines=None, arrows=None) -> bytes:
    pos = np.zeros((0, 3), np.float32) if pos is None else np.asarray(pos, np.float32)
    tris = np.zeros((0, 3), np.uint32) if tris is None else np.asarray(tris, np.uint32)
    lines = np.zeros((0, 2, 3), np.float32) if lines is None else np.asarray(lines, np.float32)
    arrows = np.zeros((0, 2, 3), np.float32) if arrows is None else np.asarray(arrows, np.float32)
    head = dict(head, nodes=int(len(pos)), triangles=int(len(tris)), lines=int(len(lines)), arrows=int(len(arrows)),
                values=vals is not None)
    h = json.dumps(head).encode()
    h += b" " * ((4 - len(h) % 4) % 4)
    body = pos.tobytes() + (np.asarray(vals, np.float32).tobytes() if vals is not None else b"") + tris.tobytes() \
        + lines.tobytes() + arrows.tobytes()
    return struct.pack("<I", len(h)) + h + body


def plane_of(meta: dict, model: dict, plane: str, pos):
    """(axis, value in model mm, label) of a section plane. along: vertical,
    containing the flow direction (cuts across the other horizontal axis);
    across: vertical, normal to the flow; level: horizontal at height pos
    above the board's top face."""
    ax = meta["axis"]
    o = 1 - ax
    bb = meta["board_bbox"]
    t = float(meta["thickness"])
    if plane in ("x", "y", "z"):                # an absolute plane (the Mesh step's section control)
        k = "xyz".index(plane)
        return k, float(pos), f"{plane} = {float(pos):.2f} mm"
    if plane == "level":
        z = t + (float(pos) if pos not in (None, "") else 1.0)
        return 2, z, f"level, {z - t:.2f} mm above the board"
    if plane == "across":
        v = float(pos) if pos not in (None, "") else 0.5 * (bb[ax] + bb[ax + 2])
        return ax, v, f"across the flow, {'xy'[ax]} = {v:.2f} mm"
    v = float(pos) if pos not in (None, "") else 0.5 * (bb[o] + bb[o + 2])
    return o, v, f"along the flow, {'xy'[o]} = {v:.2f} mm"


def mesh_payload(out: Path, key: str, model: dict, plane: str, pos, frame="model") -> bytes:
    """The air mesh cut by a plane: each cut cell's outline (Mesh step)."""
    m, meta = air_mesh(out, key)
    axis, val, label = plane_of(meta, model, plane, pos)
    pts, tris, _, lines = plane_slice(m["X"], m["bulk"], axis, val)
    if len(lines) > 400_000:
        lines = lines[np.linspace(0, len(lines) - 1, 400_000).astype(int)]
    L = _frame(model, lines.reshape(-1, 3), frame).reshape(-1, 2, 3)
    return _pack(dict(kind="air-mesh-cut", label=label, axis=int(axis), value=float(val), cells=int(len(tris))),
                 lines=L)


def shell_payload(out: Path, key: str, model: dict, frame="model") -> bytes:
    """The air mesh's boundary triangles as edges: the box (walls, inlet,
    outlet) and the faces it shares with the board and the parts. Header
    "groups": the edge range of each kind (walls / board / parts)."""
    m, meta = air_mesh(out, key)
    names = {v: k for k, v in m["boundaries"].items()}
    kind = np.array([("walls" if names.get(int(i), "") in ("inlet", "outlet", "x0", "x1", "y0", "y1", "top", "bottom")
                      else "parts" if names.get(int(i), "").startswith("part") else "board") for i in m["bnd_id"]])
    X = m["X"]
    lines, groups, n0 = [], {}, 0
    for k in ("walls", "board", "parts"):
        tri = m["bnd"][kind == k]
        if not len(tri):
            continue
        e = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
        e.sort(axis=1)
        e = np.unique(e, axis=0)
        if len(e) > 300_000:
            e = e[np.linspace(0, len(e) - 1, 300_000).astype(int)]
        L = _frame(model, X[e.reshape(-1)], frame).reshape(-1, 2, 3)
        lines.append(L)
        groups[k] = [n0, n0 + len(L)]
        n0 += len(L)
    return _pack(dict(kind="air-shell", groups=groups, nodes_air=int(len(X)), tets=int(len(m["bulk"]))),
                 lines=np.concatenate(lines) if lines else None)


def field_payload(out: Path, case: str, model: dict, plane: str, pos, field="T", frame="board",
                  arrows_n=(26, 12)) -> bytes:
    """The air's temperature (C) or speed (m/s) on a section, with in-plane
    velocity arrows (Results)."""
    case_dir = Path(out) / case
    T, fm = load_field(case_dir)
    if T is None:
        raise FileNotFoundError("no air field for this case: run it with the airflow simulation (or saved h)")
    m, meta = air_mesh(out, fm["key"])
    U = velocity(Path(out) / fm["flow_dir"], m.get("bnd_id"))
    if len(U) != len(m["X"]) or len(T) != len(m["X"]):
        raise RuntimeError("the air field does not match the air mesh (rebuilt since?): run the case again")
    axis, val, label = plane_of(meta, model, plane, pos)
    sp = np.linalg.norm(U, axis=1)
    pts, tris, (vT, vS, ux, uy, uz), _ = plane_slice(m["X"], m["bulk"], axis, val, [T, sp, U[:, 0], U[:, 1], U[:, 2]])
    vals = vT if field == "T" else vS
    # arrows: the in-plane velocity at the vertex nearest each cell of a coarse grid
    q = [k for k in range(3) if k != axis]
    arrows = np.zeros((0, 2, 3))
    if len(pts):
        lo, hi = pts[:, q].min(axis=0), pts[:, q].max(axis=0)
        n0, n1 = arrows_n
        g0 = np.clip(((pts[:, q[0]] - lo[0]) / max(hi[0] - lo[0], 1e-9) * n0).astype(int), 0, n0 - 1)
        g1 = np.clip(((pts[:, q[1]] - lo[1]) / max(hi[1] - lo[1], 1e-9) * n1).astype(int), 0, n1 - 1)
        cell = g0 * n1 + g1
        _, first = np.unique(cell, return_index=True)
        V = np.stack([ux, uy, uz], axis=1)[first]
        V[:, axis] = 0.0
        vmax = float(np.linalg.norm(V, axis=1).max()) or 1.0
        Lmax = 0.8 * min((hi[0] - lo[0]) / n0, (hi[1] - lo[1]) / n1)
        A0 = pts[first]
        A1 = A0 + V / vmax * Lmax
        keep = np.linalg.norm(V, axis=1) > 0.02 * vmax
        arrows = np.stack([A0[keep], A1[keep]], axis=1)
    P = _frame(model, pts, frame)
    Ar = _frame(model, arrows.reshape(-1, 3), frame).reshape(-1, 2, 3) if len(arrows) else None
    Tin = float(fm.get("T_in_C") or 25.0)
    allT = np.asarray(T, float)
    # the stabilised P1 air solve dips below the inlet temperature in thin
    # layers (the 4-layer buck DC-DC board: 0.6 % of the nodes by more than 0.5 K, 2.5 K at worst);
    # the heat balance is exact. The view's colours start at the inlet.
    under = dict(min_C=float(allT.min()), below_K=float(max(Tin - allT.min(), 0.0)),
                 below_half_K_pct=float(100 * np.mean(allT < Tin - 0.5)))
    head = dict(kind="air-field", field=field, unit="°C" if field == "T" else "m/s", label=label, axis=int(axis),
                undershoot=under,
                value=float(val), T_min=(max(float(vals.min()), Tin) if field == "T" else float(vals.min())) if len(vals) else 0.0,
                T_max=float(vals.max()) if len(vals) else 1.0, T_in_C=fm.get("T_in_C"),
                air_T_max=float(vT.max()) if len(vT) else None, speed_max=float(vS.max()) if len(vS) else None,
                speed_scale_m_s=float(np.linalg.norm(U, axis=1).max()))
    return _pack(head, P, vals, tris, arrows=Ar)
