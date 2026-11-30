"""Mesh preview images, painted on the server so the browser holds no mesh.

The mesh (model.msh) is rasterised with numpy into PNG images:

  top / bottom   the boundary triangles facing up / down (a top-down "x-ray"
                 in board coordinates), filled by what they are (copper,
                 laminate, heat source, ...) with every element edge drawn
  section        a vertical cut through the tetrahedra along x or y,
                 filled by material, element edges drawn, height exaggerated

Images are cached in <output>/preview/ and keyed to the mesh, so painting
happens once per mesh. Only numpy and the standard library are used (PNG via
zlib); filling uses dense point sampling, which is cheap and good enough
for a preview.
"""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import numpy as np

COLORS = {          # RGB
    "copper": (200, 131, 74), "via": (160, 100, 50), "dielectric": (95, 143, 107),
    "attach": (163, 163, 163), "source": (234, 88, 12), "laminate_top": (120, 165, 128),
    "bg": (255, 255, 255), "edge": (25, 30, 40), "via_mark": (236, 0, 140),
}


def write_png(path: Path, img: np.ndarray):
    """img: (h, w, 3) uint8."""
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[y].tobytes() for y in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    path.write_bytes(data)


def read_msh(path: Path, tets=True):
    """Gmsh 2.2 ASCII: names {tag: (dim, name)}, node xyz (indexed by node id),
    triangles + physical tag, tetrahedra + physical tag."""
    names, xyz = {}, None
    tri, tri_tag, tet, tet_tag = [], [], [], []
    with open(path) as fh:
        it = iter(fh)
        for line in it:
            s = line.strip()
            if s == "$PhysicalNames":
                for _ in range(int(next(it))):
                    d, tag, name = next(it).split(maxsplit=2)
                    names[int(tag)] = (int(d), name.strip().strip('"'))
            elif s == "$Nodes":
                n = int(next(it))
                rows = [next(it) for _ in range(n)]
                a = np.array(" ".join(rows).split(), dtype=float).reshape(n, 4)
                xyz = np.zeros((int(a[:, 0].max()) + 1, 3))
                xyz[a[:, 0].astype(int)] = a[:, 1:]
            elif s == "$Elements":
                for _ in range(int(next(it))):
                    p = next(it).split()
                    t = p[1]
                    if t == "2":
                        nt = int(p[2])
                        tri_tag.append(int(p[3]))
                        tri.append(p[3 + nt:6 + nt])
                    elif t == "4" and tets:
                        nt = int(p[2])
                        tet_tag.append(int(p[3]))
                        tet.append(p[3 + nt:7 + nt])
    return (names, xyz, np.array(tri, dtype=np.int64).reshape(-1, 3), np.array(tri_tag, dtype=int),
            np.array(tet, dtype=np.int64).reshape(-1, 4), np.array(tet_tag, dtype=int))


class Canvas:
    def __init__(self, x0, y0, x1, y1, max_px=1600, pad=12):
        span = max(x1 - x0, y1 - y0) or 1.0
        self.s = (max_px - 2 * pad) / span
        self.w = int((x1 - x0) * self.s) + 2 * pad
        self.h = int((y1 - y0) * self.s) + 2 * pad
        self.x0, self.y0, self.pad = x0, y0, pad
        self.img = np.full((self.h, self.w, 3), COLORS["bg"], dtype=np.uint8)

    def bounds(self):
        """World extent covered by the whole image (x0, y0, x1, y1)."""
        return (self.x0 - self.pad / self.s, self.y0 - self.pad / self.s,
                self.x0 + (self.w - self.pad) / self.s, self.y0 + (self.h - self.pad) / self.s)

    def px(self, x, y):
        return ((x - self.x0) * self.s + self.pad, (y - self.y0) * self.s + self.pad)

    def _put(self, X, Y, color):
        X = np.clip(np.round(X).astype(int), 0, self.w - 1)
        Y = np.clip(np.round(Y).astype(int), 0, self.h - 1)
        self.img[Y, X] = color

    def fill_tris(self, P, colors):
        """P: (n, 3, 2) pixel coords in drawing order; colors: (n, 3) uint8."""
        if not len(P):
            return
        a = 0.5 * np.abs((P[:, 1, 0] - P[:, 0, 0]) * (P[:, 2, 1] - P[:, 0, 1]) -
                         (P[:, 2, 0] - P[:, 0, 0]) * (P[:, 1, 1] - P[:, 0, 1]))
        n = np.minimum(np.ceil(a * 4).astype(int) + 3, 400_000)
        idx = np.repeat(np.arange(len(P)), n)
        r1, r2 = np.random.default_rng(1).random((2, len(idx)))
        s1 = np.sqrt(r1)
        u, v, w = 1 - s1, s1 * (1 - r2), s1 * r2
        T = P[idx]
        X = u * T[:, 0, 0] + v * T[:, 1, 0] + w * T[:, 2, 0]
        Y = u * T[:, 0, 1] + v * T[:, 1, 1] + w * T[:, 2, 1]
        self._put(X, Y, colors[idx])

    def lines(self, A, B, color, max_pts=8_000_000):
        """Segments A -> B ((n, 2) pixel coords each)."""
        if not len(A):
            return
        L = np.hypot(B[:, 0] - A[:, 0], B[:, 1] - A[:, 1])
        n = np.minimum(np.ceil(L).astype(int) + 1, 2000)
        if n.sum() > max_pts:            # very dense mesh: every pixel is an edge anyway
            n = np.maximum(1, (n * max_pts // n.sum()))
        idx = np.repeat(np.arange(len(A)), n)
        start = np.repeat(np.cumsum(n) - n, n)
        t = (np.arange(len(idx)) - start) / np.maximum(np.repeat(n - 1, n), 1)
        X = A[idx, 0] + t * (B[idx, 0] - A[idx, 0])
        Y = A[idx, 1] + t * (B[idx, 1] - A[idx, 1])
        self._put(X, Y, np.array(color, dtype=np.uint8))


class MeshPreview:
    def __init__(self, out_dir: Path):
        self.out = Path(out_dir)
        self.info = json.loads((self.out / "model.json").read_text())
        self.cx, self.cy = self.info["frame"]["cx"], self.info["frame"]["cy"]
        self.key = f"{self.info.get('hash', '')}_{self.info.get('elements', 0)}"
        self.cache = self.out / "preview"
        self.cache.mkdir(exist_ok=True)
        self._mesh = None
        self._vias = None

    def mesh(self, tets=True):
        if self._mesh is None or (tets and not len(self._mesh[4])):
            self._mesh = read_msh(self.out / "model.msh", tets=tets)
        return self._mesh

    def _vol_color(self, name):
        if name.startswith("cu_"):
            return COLORS["copper"]
        if name.startswith("via_"):
            return COLORS["via"]
        if name.startswith("att_"):
            return COLORS["attach"]
        if name.startswith("src_"):
            return COLORS["source"]
        return COLORS["dielectric"]

    # ---------------------------------------------------------------- 3D shells
    def shells(self, max_tris=3_000_000) -> bytes:
        """The full mesh as one shell per body (the faces on the outside or on
        an interface between two bodies) with its mesh edges, for the 3D
        painted view. Binary: uint32 header length, JSON header (padded to 4
        bytes), float32 xyz (model frame, mm), uint32 triangles, uint32 edge
        pairs. Triangles and edges are grouped per body (offsets in the
        header). Cached per mesh."""
        f = self.cache / f"shells_{self.key}_{max_tris}.bin"
        if f.exists():
            return f.read_bytes()
        names, xyz, _tri, _tag, tet, ttag = self.mesh(tets=True)
        bodies = sorted({int(t) for t in np.unique(ttag)})
        bpos = np.searchsorted(np.array(bodies), ttag)
        F = np.concatenate([tet[:, [1, 2, 3]], tet[:, [0, 2, 3]], tet[:, [0, 1, 3]], tet[:, [0, 1, 2]]])
        fb = np.tile(bpos, 4)
        S = np.sort(F, axis=1)
        order = np.lexsort((S[:, 2], S[:, 1], S[:, 0]))
        S, F, fb = S[order], F[order], fb[order]
        same = np.all(S[1:] == S[:-1], axis=1)
        first = np.append(same, False)            # face i pairs with i + 1
        second = np.insert(same, 0, False)        # face i pairs with i - 1
        partner = np.full(len(S), -1)
        partner[first] = fb[np.nonzero(first)[0] + 1]
        partner[second] = fb[np.nonzero(second)[0] - 1]
        paired = first | second
        keep = ~paired | (partner != fb)
        bname = [names.get(b, (3, f"body_{b}"))[1] for b in bodies]
        vols = self.info.get("volumes", {})

        def kind(n):
            v = vols.get(n, {})
            if n.startswith("src_"):
                return "part" if v.get("solid") else "source"
            for pre, k in (("cu_", "copper"), ("via_", "via"), ("att_", "attach")):
                if n.startswith(pre):
                    return k
            return "dielectric"
        kinds = np.array([kind(n) for n in bname])
        note = ""
        if keep.sum() > max_tris:                 # drop the laminate's inner faces first
            diel = kinds[fb] == "dielectric"
            keep &= ~(paired & diel)
            note = "large mesh: laminate faces inside the board are not shown"
            if keep.sum() > max_tris:
                keep &= ~(paired & (kinds[fb] == "copper") & (kinds[np.maximum(partner, 0)] == "dielectric"))
                note = "large mesh: only the outer surface, components, vias and copper surfaces are shown"
        F, fb = F[keep], fb[keep]
        o = np.argsort(fb, kind="stable")
        F, fb = F[o], fb[o]
        used, inv = np.unique(F.reshape(-1), return_inverse=True)
        T = inv.reshape(-1, 3).astype(np.uint32)
        X = xyz[used].astype(np.float32)
        tris, edges, meta = [], [], []
        t0 = e0 = 0
        for i, n in enumerate(bname):
            sel = T[fb == i]
            if not len(sel):
                continue
            E = np.sort(np.concatenate([sel[:, [0, 1]], sel[:, [1, 2]], sel[:, [2, 0]]]), axis=1)
            E = np.unique(E, axis=0).astype(np.uint32)
            z = X[sel.reshape(-1), 2]
            v = vols.get(n, {})
            meta.append(dict(name=n, kind=str(kinds[i]), ref=v.get("ref"), solid=v.get("solid"),
                             label=v.get("solid_name") or v.get("layer") or n, tri0=t0, ntri=int(len(sel)),
                             e0=e0, ne=int(len(E)), zmin=float(z.min()), zmax=float(z.max())))
            tris.append(sel)
            edges.append(E)
            t0 += len(sel)
            e0 += len(E)
        head = json.dumps(dict(nodes=int(len(X)), triangles=int(t0), edges=int(e0), bodies=meta, note=note,
                               cx=self.cx, cy=self.cy, thickness=self.info["thickness"],
                               levels=self.info.get("levels", []), colors=COLORS)).encode()
        head += b" " * (-len(head) % 4)
        data = (struct.pack("<I", len(head)) + head + X.tobytes() + np.concatenate(tris).tobytes()
                + np.concatenate(edges).tobytes())
        f.write_bytes(data)
        return data

    def _board_xy(self, X):
        return X[..., 0] + self.cx, self.cy - X[..., 1]

    # ---------------------------------------------------------------- vias
    def vias(self):
        """[(board x, board y, drill, z0, z1)] from model.json, else from the board file."""
        if self._vias is None:
            v = self.info.get("vias")
            if v is None:
                from . import kicad
                try:
                    b = kicad.load_board(self.info["board"])
                    t = self.info["thickness"]
                    v = [(p.x, p.y, p.drill, 0.0, t) for p in b.vias]
                    v += [(p.x, p.y, p.drill, 0.0, t) for f in b.footprints for p in f.pads
                          if p.type == "thru_hole" and p.drill > 0]
                except Exception:      # noqa: BLE001
                    v = []
            r = self.info.get("region")
            if r:
                v = [q for q in v if r[0] <= q[0] <= r[2] and r[1] <= q[1] <= r[3]]
            self._vias = np.array(v, dtype=float).reshape(-1, 5)
        return self._vias

    def _draw_via_rings(self, cv, vias):
        if not len(vias):
            return
        n = 24
        ang = np.linspace(0, 2 * np.pi, n + 1)
        for w in (0.0, 1.0):                  # two rings: a 2-px wide outline
            A, B = [], []
            for x, y, d, _, _ in vias:
                r = max(d / 2 * cv.s, 3.0) + w
                px, py = cv.px(x, y)
                xs, ys = px + r * np.cos(ang), py + r * np.sin(ang)
                A.append(np.stack([xs[:-1], ys[:-1]], 1))
                B.append(np.stack([xs[1:], ys[1:]], 1))
            cv.lines(np.concatenate(A), np.concatenate(B), COLORS["via_mark"])

    # ---------------------------------------------------------------- plane cut (vectorised)
    def _cut(self, axis, val):
        """Cut the tetrahedra by the plane coordinate[axis] = val (model mm).
        Returns (polys: list of (k, 3) points, body colours (m, 3))."""
        names, xyz, _, _, tet, ttag = self.mesh(tets=True)
        val = val + 1e-7                        # keep the plane off node layers
        D = xyz[:, axis] - val
        dt = D[tet]
        cross = (dt.min(axis=1) < 0) & (dt.max(axis=1) > 0)
        T, tg, dt = tet[cross], ttag[cross], dt[cross]
        E = np.array([[0, 1], [0, 2], [0, 3], [1, 2], [1, 3], [2, 3]])
        da, db = dt[:, E[:, 0]], dt[:, E[:, 1]]
        cut = (da * db) < 0
        t = np.where(cut, da / np.where(cut, da - db, 1.0), 0.0)
        Pa, Pb = xyz[T[:, E[:, 0]]], xyz[T[:, E[:, 1]]]
        X = Pa + t[..., None] * (Pb - Pa)       # (m, 6, 3)
        vname = {tag: nm for tag, (dim, nm) in names.items() if dim == 3}
        colour = {tag: self._vol_color(nm) for tag, nm in vname.items()}
        polys, cols = [], []
        nc = cut.sum(1)
        for k in (3, 4):
            sel = np.nonzero(nc == k)[0]
            if not len(sel):
                continue
            order = np.argsort(~cut[sel], axis=1, kind="stable")[:, :k]
            pts = np.take_along_axis(X[sel], order[..., None], axis=1)        # (s, k, 3)
            if k == 4:                          # order the quad around its centroid
                c = pts.mean(1, keepdims=True)
                u = pts[:, 0] - c[:, 0]
                nrm = np.zeros(3)
                nrm[axis] = 1.0
                w = np.cross(nrm, u)
                r = pts - c
                ang = np.arctan2((r * w[:, None]).sum(-1), (r * u[:, None]).sum(-1))
                pts = np.take_along_axis(pts, np.argsort(ang, axis=1)[..., None], axis=1)
            polys.append(pts)
            cols.append(np.array([colour.get(int(g), COLORS["dielectric"]) for g in tg[sel]], dtype=np.uint8))
        return polys, cols

    def _paint_polys(self, cv, polys2d, cols, edges=True):
        """polys2d: list of (s, k, 2) pixel arrays (k = 3 or 4)."""
        tris, tcol, A, B = [], [], [], []
        for q, c in zip(polys2d, cols):
            k = q.shape[1]
            tris.append(q[:, [0, 1, 2]])
            tcol.append(c)
            if k == 4:
                tris.append(q[:, [0, 2, 3]])
                tcol.append(c)
            for e in range(k):
                A.append(q[:, e])
                B.append(q[:, (e + 1) % k])
        if tris:
            cv.fill_tris(np.concatenate(tris), np.concatenate(tcol))
            if edges:
                cv.lines(np.concatenate(A), np.concatenate(B), COLORS["edge"])

    def _cached(self, name):
        f = self.cache / f"{name}_{self.key}.png"
        if f.exists() and f.with_suffix(".json").exists():
            return f, json.loads(f.with_suffix(".json").read_text())
        return f, None

    def _save(self, f, cv, meta):
        write_png(f, cv.img)
        f.with_suffix(".json").write_text(json.dumps(meta))
        return f, meta

    # ---------------------------------------------------------------- images
    def surface(self, side="top", vias=True):
        f, meta = self._cached(f"{side}_v{int(vias)}")
        if meta:
            return f, meta
        names, xyz, tri, tag, _, _ = self.mesh(tets=False)
        P3 = xyz[tri]                                     # (n, 3, 3) model mm
        n = np.cross(P3[:, 1] - P3[:, 0], P3[:, 2] - P3[:, 0])
        nz = n[:, 2] / np.maximum(np.linalg.norm(n, axis=1), 1e-30)
        zc = P3[:, :, 2].mean(axis=1)
        mid = self.info["thickness"] / 2
        horiz = np.abs(nz) > 0.9
        gname = np.array([names.get(t, (2, "?"))[1] for t in tag])
        sel = horiz & ((zc >= mid) if side == "top" else (zc < mid))
        P3, zc, gname = P3[sel], zc[sel], gname[sel]
        order = np.argsort(zc if side == "top" else -zc)
        P3, zc, gname = P3[order], zc[order], gname[order]
        bx, by = self._board_xy(P3)
        cv = Canvas(bx.min(), by.min(), bx.max(), by.max())
        px, py = cv.px(bx, by)
        P = np.stack([px, py], axis=2)
        lev = self.info["levels"]
        cu_z = [l["z1"] if side == "top" else l["z0"] for l in lev if l["type"] == "copper"]
        col = np.empty((len(P), 3), dtype=np.uint8)
        col[:] = COLORS["laminate_top"]
        on_cu = np.min(np.abs(zc[:, None] - np.array(cu_z)[None, :]), axis=1) < 1e-4 if cu_z else np.zeros(len(zc), bool)
        col[on_cu] = COLORS["copper"]
        col[np.char.startswith(gname.astype(str), "src_")] = COLORS["source"]
        cv.fill_tris(P, col)
        E = np.concatenate([P[:, [0, 1]], P[:, [1, 2]], P[:, [2, 0]]])
        cv.lines(E[:, 0], E[:, 1], COLORS["edge"])
        if vias:
            self._draw_via_rings(cv, self.vias())
        return self._save(f, cv, dict(side=side, kind=side, bounds=cv.bounds(), triangles=int(len(P)),
                                      z=float(self.info["thickness"]) if side == "top" else 0.0,
                                      vias=int(len(self.vias())) if vias else 0))

    def layer(self, name, vias=True):
        """Horizontal cut through the middle of a stack-up layer (copper or dielectric)."""
        lev = {l["name"]: l for l in self.info["levels"]}
        if name not in lev:
            raise ValueError(f"no layer {name} in this model")
        l = lev[name]
        z = (l["z0"] + l["z1"]) / 2
        safe = "".join(ch if ch.isalnum() else "_" for ch in name)
        f, meta = self._cached(f"layer_{safe}_v{int(vias)}")
        if meta:
            return f, meta
        polys, cols = self._cut(2, z)
        if not polys:
            raise ValueError(f"the mesh has no elements at layer {name}")
        allp = np.concatenate([p.reshape(-1, 3) for p in polys])
        bx, by = self._board_xy(allp)
        cv = Canvas(bx.min(), by.min(), bx.max(), by.max())
        p2 = []
        for p in polys:
            x, y = self._board_xy(p)
            px, py = cv.px(x, y)
            p2.append(np.stack([px, py], axis=2))
        self._paint_polys(cv, p2, cols)
        nv = 0
        if vias:
            v = self.vias()
            # a via is present on this layer if the layer lies within its span
            # (its lands extend it by the outer copper thickness)
            pad = max(l2["z1"] - l2["z0"] for l2 in self.info["levels"] if l2["type"] == "copper") if self.info["levels"] else 0
            on = v[(v[:, 3] - pad - 1e-6 <= z) & (z <= v[:, 4] + pad + 1e-6)] if len(v) else v
            self._draw_via_rings(cv, on)
            nv = int(len(on))
        return self._save(f, cv, dict(kind="layer", layer=name, type=l["type"], z=float(z), bounds=cv.bounds(),
                                      cells=int(sum(len(p) for p in polys)), vias=nv))

    def section(self, axis="x", pos=None, zscale=0.0, vias=True):
        """axis 'x': plane at board y = pos (section in x, z); 'y': plane at board x = pos."""
        if pos is None:
            pos = self.cy if axis == "x" else self.cx
        f, meta = self._cached(f"sec_{axis}_{pos:.3f}_{zscale:g}_v{int(vias)}")
        if meta:
            return f, meta
        c = 1 if axis == "x" else 0
        val = (self.cy - pos) if axis == "x" else (pos - self.cx)
        polys, cols = self._cut(c, val)
        if not polys:
            raise ValueError("the section plane does not cut the mesh")
        h = 1 - c
        allp = np.concatenate([p.reshape(-1, 3) for p in polys])
        hmin, hmax = allp[:, h].min(), allp[:, h].max()
        zmin, zmax = allp[:, 2].min(), allp[:, 2].max()
        zs = zscale if zscale > 0 else max(1.0, 0.3 * (hmax - hmin) / max(zmax - zmin, 1e-9))
        cv = Canvas(hmin, -zmax * zs, hmax, -zmin * zs, max_px=1800)
        p2 = []
        for p in polys:
            px, py = cv.px(p[..., h], -p[..., 2] * zs)
            p2.append(np.stack([px, py], axis=2))
        self._paint_polys(cv, p2, cols)
        nv = 0
        if vias and len(self.vias()):
            v = self.vias()
            # vias whose drill crosses the plane: a vertical marker over their span
            loc = (self.cy - v[:, 1]) if axis == "x" else (v[:, 0] - self.cx)
            hv = (v[:, 0] - self.cx) if axis == "x" else (self.cy - v[:, 1])
            hit = np.abs(loc - val) <= v[:, 2] / 2
            for x0, d, z0, z1 in zip(hv[hit], v[hit, 2], v[hit, 3], v[hit, 4]):
                for side in (-1, 1):
                    xa, ya = cv.px(x0 + side * d / 2, -z1 * zs)
                    xb, yb = cv.px(x0 + side * d / 2, -z0 * zs)
                    cv.lines(np.array([[xa, ya], [xa + 1, ya]]), np.array([[xb, yb], [xb + 1, yb]]), COLORS["via_mark"])
            nv = int(hit.sum())
        return self._save(f, cv, dict(kind="section", axis=axis, pos=float(pos), zscale=float(zs),
                                      cells=int(sum(len(p) for p in polys)), vias=nv))
