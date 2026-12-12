"""A voxel case on disk, and the views the app's Results step shows.

<output>/<case>/ holds, for the voxel method:
    case.json     what was solved (method "voxel", boundary parts, project)
    results.json  the summary, in the mesh method's shape (results.Case.analyse)
    voxel.npz     grid lines (mm, model frame), cell temperatures, heat-source
                  cells, and the boundary faces with their surface group
    grid.vtr      the same field as a rectilinear VTK file (ParaView etc.)

VoxelCase answers the calls the server makes on a mesh case (results.Case):
surface3d, surface_view, slice_view, probe, probe_surface, analyse. The grid is
rectilinear, so a section is exact: one rectangle per cell, no interpolation.
"""
import json
import struct
from pathlib import Path

import numpy as np

DIRS = ("-x", "+x", "-y", "+y", "-z", "+z")
FILE = "voxel.npz"


def is_voxel(case_dir: Path) -> bool:
    return (Path(case_dir) / FILE).exists()


# ---------------------------------------------------------------- writing
def write(case_dir: Path, proj: dict, res: dict, r, theta, recs, prts, results: dict, log=print):
    """Write the case folder (see the module doc)."""
    import shutil
    case_dir = Path(case_dir)
    if case_dir.exists():
        shutil.rmtree(case_dir)
    case_dir.mkdir(parents=True)
    ta = float(proj.get("ambient_C", 25.0))
    m = r.model
    g = m.grid
    act = m.active
    T = np.where(act, theta + ta, np.nan).astype(np.float32)
    refs = [ref for ref, s in r.sources.items() if s["body"].any()]
    src = np.full(g.shape, -1, np.int16)
    for i, ref in enumerate(refs):
        src[r.sources[ref]["body"]] = i
    from .solve import face_theta
    names, cell, dirs, grp, tf = [], [], [], [], []
    for f, kind, p, G in recs:
        drawn = f.dirs >= 0                      # copper walls inside a cell: not drawn
        if not drawn.any():
            continue
        if p["name"] not in names:
            names.append(p["name"])
        t = (face_theta(f, theta, p) if kind == "conv" else
             theta.ravel()[f.cell] if kind == "flux" else np.full(len(f.cell), float(p["theta"]))) + ta
        cell.append(f.cell[drawn])
        dirs.append(f.dirs[drawn])
        grp.append(np.full(int(drawn.sum()), names.index(p["name"]), np.int16))
        tf.append(t[drawn].astype(np.float32))
    # faces with no boundary condition (insulated): drawn with the cell's temperature
    from .fv import boundary_faces
    have = (np.concatenate([c.astype(np.int64) * 8 + d for c, d in zip(cell, dirs)]) if cell
            else np.zeros(0, np.int64))
    for d, f in boundary_faces(m).items():
        key = f.cell.astype(np.int64) * 8 + DIRS.index(d)
        new = ~np.isin(key, have)
        if new.any():
            if "insulated" not in names:
                names.append("insulated")
            cell.append(f.cell[new])
            dirs.append(np.full(int(new.sum()), DIRS.index(d), np.int8))
            grp.append(np.full(int(new.sum()), names.index("insulated"), np.int16))
            tf.append(T.ravel()[f.cell[new]])
    cat = (lambda a, dt: np.concatenate(a).astype(dt) if a else np.zeros(0, dt))
    fr = r.frame["frame"]
    np.savez_compressed(case_dir / FILE, xf=g.xf * 1e3, yf=g.yf * 1e3, zf=g.zf * 1e3, T=T, src=src,
                        src_refs=np.array(refs), face_cell=cat(cell, np.int64), face_dir=cat(dirs, np.int8),
                        face_group=cat(grp, np.int16), face_T=cat(tf, np.float32), groups=np.array(names),
                        cx=fr["cx_mm"], cy=fr["cy_mm"])
    write_vtr(case_dir / "grid.vtr", g.xf * 1e3, g.yf * 1e3, g.zf * 1e3, T, src)
    meta = dict(case=case_dir.name, method="voxel", engine="voxel", bcs=prts, ambient_C=ta,
                natural_h=res.get("nat_h"), grid=res["grid"], voxel=res["settings"], timing=res["timing"],
                gpu=results.get("gpu"), frame=dict(cx=fr["cx_mm"], cy=fr["cy_mm"]),
                project={k: v for k, v in proj.items() if not k.startswith("_")})
    (case_dir / "case.json").write_text(json.dumps(meta, indent=1, default=_json))
    (case_dir / "results.json").write_text(json.dumps(results, indent=1, default=_json))
    return case_dir


def _json(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def write_vtr(path, xf, yf, zf, T, src):
    """Rectilinear grid, cell data Temperature (C; NaN where no material) and
    Source (heat-source index, -1 elsewhere). Coordinates in mm, model frame
    (x right, y up, z up; origin at the board centre). Binary, uncompressed."""
    import base64

    def arr(a, typ, name=None):
        raw = np.ascontiguousarray(a).tobytes()
        data = base64.b64encode(struct.pack("<I", len(raw)) + raw).decode()
        nm = f' Name="{name}"' if name else ""
        return f'<DataArray type="{typ}"{nm} format="binary">{data}</DataArray>'
    nx, ny, nz = len(xf) - 1, len(yf) - 1, len(zf) - 1
    ext = f"0 {nx} 0 {ny} 0 {nz}"
    body = (f'<?xml version="1.0"?>\n<VTKFile type="RectilinearGrid" version="0.1" byte_order="LittleEndian">'
            f'<RectilinearGrid WholeExtent="{ext}"><Piece Extent="{ext}">'
            f'<CellData Scalars="Temperature">{arr(T.astype(np.float32).ravel(), "Float32", "Temperature")}'
            f'{arr(src.astype(np.int16).ravel(), "Int16", "Source")}</CellData>'
            f'<Coordinates>{arr(np.asarray(xf, np.float64), "Float64")}{arr(np.asarray(yf, np.float64), "Float64")}'
            f'{arr(np.asarray(zf, np.float64), "Float64")}</Coordinates></Piece></RectilinearGrid></VTKFile>\n')
    Path(path).write_text(body)


# ---------------------------------------------------------------- reading
class VoxelCase:
    def __init__(self, out_dir: Path, case: str):
        self.out = Path(out_dir)
        self.dir = self.out / case
        self.name = case
        self.meta = json.loads((self.dir / "case.json").read_text())
        z = np.load(self.dir / FILE)
        self.xf, self.yf, self.zf = z["xf"], z["yf"], z["zf"]
        self.Tc = z["T"]
        self.src = z["src"]
        self.src_refs = [str(s) for s in z["src_refs"]]
        self.fcell, self.fdir, self.fgroup, self.fT = z["face_cell"], z["face_dir"], z["face_group"], z["face_T"]
        self.groups = [str(s) for s in z["groups"]]
        self.cx, self.cy = float(z["cx"]), float(z["cy"])
        fin = np.isfinite(self.Tc)
        self.T_min, self.T_max = float(self.Tc[fin].min()), float(self.Tc[fin].max())
        self.vtu = self.dir / FILE                  # what the server stamps results with

    def analyse(self) -> dict:
        return json.loads((self.dir / "results.json").read_text())

    def to_board(self, x, y):
        return np.asarray(x) + self.cx, self.cy - np.asarray(y)

    def to_model(self, bx, by):
        return np.asarray(bx) - self.cx, self.cy - np.asarray(by)

    # ---------------------------------------------------------- geometry
    def _ijk(self, cell):
        nz, ny, nx = self.Tc.shape
        return cell // (nx * ny), (cell // nx) % ny, cell % nx

    def _quads(self, sel=None):
        """The 4 corners (model mm) of the boundary faces in sel, counter-clockwise seen from outside."""
        cell, d = (self.fcell, self.fdir) if sel is None else (self.fcell[sel], self.fdir[sel])
        k, j, i = self._ijk(cell)
        x0, x1 = self.xf[i], self.xf[i + 1]
        y0, y1 = self.yf[j], self.yf[j + 1]
        z0, z1 = self.zf[k], self.zf[k + 1]
        n = len(cell)
        Q = np.zeros((n, 4, 3))
        for code in range(6):
            m = d == code
            if not m.any():
                continue
            a, b, c0, c1, e0, e1 = x0[m], x1[m], y0[m], y1[m], z0[m], z1[m]
            if code in (0, 1):                     # x faces
                xv = a if code == 0 else b
                P = [(xv, c0, e0), (xv, c1, e0), (xv, c1, e1), (xv, c0, e1)]
            elif code in (2, 3):
                yv = c0 if code == 2 else c1
                P = [(a, yv, e0), (b, yv, e0), (b, yv, e1), (a, yv, e1)]
            else:
                zv = e0 if code == 4 else e1
                P = [(a, c0, zv), (b, c0, zv), (b, c1, zv), (a, c1, zv)]
            Q[m] = np.stack([np.stack(p, axis=1) for p in P], axis=1)
        return Q

    # ---------------------------------------------------------- views
    def surface3d(self, max_tris=1_500_000, field: str = "T") -> bytes:
        """The app's 3D surface payload (results.Case.surface3d): one flat value per face."""
        sel = np.ones(len(self.fcell), bool)
        note = ""
        if 2 * sel.sum() > max_tris:                 # keep up / down faces and the parts
            keep = (self.fdir >= 4) | np.char.startswith(np.array(self.groups)[self.fgroup].astype(str), "src_")
            sel &= keep
            note = f"large model: showing {2 * int(sel.sum())} of {2 * len(sel)} surface triangles"
        Q = self._quads(sel)
        n = len(Q)
        bx, by = self.to_board(Q[:, :, 0], Q[:, :, 1])
        pos = np.stack([bx, by, Q[:, :, 2]], axis=2).reshape(-1, 3).astype(np.float32)
        base = (np.arange(n, dtype=np.uint32) * 4)[:, None]
        idx = np.concatenate([base + np.array([0, 1, 2], np.uint32), base + np.array([0, 2, 3], np.uint32)], axis=1)
        idx = idx.reshape(-1, 3)
        extra = {}
        if field == "h":
            res = self.analyse()
            hg = {str(g): v.get("h_W_m2K") for g, v in (res.get("surfaces") or {}).items()}
            hv = np.array([hg.get(g) if hg.get(g) is not None else np.nan for g in self.groups], np.float32)
            V = np.repeat(hv[self.fgroup[sel]], 4).astype(np.float32)
            fin = hv[np.isfinite(hv)]
            hmax = float(fin.max()) if len(fin) else 1.0
            fixed = [b["name"] for b in self.meta.get("bcs") or [] if b["type"] == "fixed"]
            extra = dict(field="h", unit="W/m²K", h_max=hmax, contact={}, fixed=sorted(set(fixed)),
                         groups={g: h for g, h in hg.items() if h is not None}, faces={}, forced=False, rounds=None)
            lo, hi = 0.0, hmax
        else:
            V = np.repeat(self.fT[sel], 4).astype(np.float32)
            lo, hi = float(V.min()), float(V.max())
        head = json.dumps(dict(nodes=int(len(pos)), triangles=int(len(idx)), T_min=lo, T_max=hi, note=note,
                               cx=self.cx, cy=self.cy, **extra)).encode()
        head += b" " * ((4 - len(head) % 4) % 4)
        return struct.pack("<I", len(head)) + head + pos.tobytes() + V.tobytes() + idx.tobytes()

    def surface_view(self, side="top"):
        sel = self.fdir == (5 if side == "top" else 4)
        Q = self._quads(sel)
        zc = Q[:, 0, 2]
        order = np.argsort(zc if side == "top" else -zc)
        Q, t = Q[order], self.fT[sel][order]
        tri = np.concatenate([Q[:, [0, 1, 2]], Q[:, [0, 2, 3]]])
        tt = np.concatenate([t, t])
        bx, by = self.to_board(tri[:, :, 0], tri[:, :, 1])
        xy = np.stack([bx, by], axis=2).reshape(-1)
        return dict(side=side, xy=np.round(xy, 4).tolist(), T=np.round(np.repeat(tt, 3), 3).tolist(),
                    T_min=self.T_min, T_max=self.T_max)

    def slice_view(self, axis="x", pos=None):
        """Vertical section, as results.Case.slice_view: axis 'x' is the plane at
        board y = pos, shown in (x, z); axis 'y' the plane at board x = pos, in (y, z)."""
        if axis == "x":
            val = self.cy - pos if pos is not None else 0.0
            j = int(np.clip(np.searchsorted(self.yf, val, side="right") - 1, 0, len(self.yf) - 2))
            sec = self.Tc[:, j, :]                            # [nz, nx]
            h0, h1 = self.xf[:-1] + self.cx, self.xf[1:] + self.cx
        else:
            val = (pos - self.cx) if pos is not None else 0.0
            i = int(np.clip(np.searchsorted(self.xf, val, side="right") - 1, 0, len(self.xf) - 2))
            sec = self.Tc[:, :, i]                            # [nz, ny]
            h0, h1 = self.cy - self.yf[1:], self.cy - self.yf[:-1]
        kk, hh = np.nonzero(np.isfinite(sec))
        a, b = h0[hh], h1[hh]
        z0, z1 = self.zf[kk], self.zf[kk + 1]
        polys = np.round(np.stack([a, z0, b, z0, b, z1, a, z1], axis=1), 4).tolist()
        t = np.round(sec[kk, hh].astype(float), 3)
        temps = np.repeat(t[:, None], 4, axis=1).tolist()
        return dict(axis=axis, pos=pos, polys=polys, T=temps, T_min=self.T_min, T_max=self.T_max)

    # ---------------------------------------------------------- probes
    def _locate(self, lines, v):
        i = np.searchsorted(lines, v, side="right") - 1
        ok = (i >= 0) & (i < len(lines) - 1)
        return np.clip(i, 0, len(lines) - 2), ok

    def probe(self, pts_board):
        """Temperature of the cell holding each board-frame point (x, y, z mm); NaN outside."""
        p = np.asarray(pts_board, float).reshape(-1, 3)
        mx, my = self.to_model(p[:, 0], p[:, 1])
        i, oi = self._locate(self.xf, mx)
        j, oj = self._locate(self.yf, my)
        k, ok_ = self._locate(self.zf, p[:, 2])
        T = self.Tc[k, j, i].astype(float)
        T[~(oi & oj & ok_)] = np.nan
        return T

    def probe_surface(self, side, xy_board):
        """Temperature on the top / bottom map at board (x, y): the uppermost
        (top) or lowest (bottom) material over that point. -> (T, z)"""
        p = np.asarray(xy_board, float).reshape(-1, 2)
        mx, my = self.to_model(p[:, 0], p[:, 1])
        i, oi = self._locate(self.xf, mx)
        j, oj = self._locate(self.yf, my)
        col = np.isfinite(self.Tc[:, j, i])                   # [nz, n]
        has = col.any(axis=0) & oi & oj
        nz = self.Tc.shape[0]
        k = (nz - 1 - np.argmax(col[::-1], axis=0)) if side == "top" else np.argmax(col, axis=0)
        T = self.Tc[k, j, i].astype(float)
        z = np.where(side == "top", self.zf[k + 1], self.zf[k]).astype(float)
        T[~has] = np.nan
        z[~has] = np.nan
        return T, z
