"""A solved case as OpenVDB grids (.vdb) for Blender's Volume objects and
Geometry Nodes (Get Named Grid, Sample Grid, Grid to Mesh, Volume to Mesh ...).

    python -m kitherm vdb-export project.thermal.json [--case NAME] [--voxel MM] [--frame kicad|centred]

Writes <output>/blender/<case>.vdb and <case>.vdb.json (what is in it). The
result, mesh or voxel, is sampled at the centres of a uniform grid of cubes
(the voxel size: --voxel, else automatic, the finer of a 16th of the board's
thickness and what keeps the box under max_voxels); a voxel is active where
it lies inside material. Grids (float unless said):

  temperature          °C        trilinear (voxel case: from its node values) / linear in the tet (mesh)
  density              1         1 inside material: Blender's volume shader, Volume to Mesh at 0.5
  material             int32     index into the names in the .json (and the grid's "names" metadata)
  heat_source          W/m³      the heat sources' power density, 0 elsewhere
  conductivity         W/(m·K)   in-plane; a voxel cell's own kx, ky averaged (copper and laminate mixed)
  conductivity_z       W/(m·K)   voxel cases: the through-plane kz
  heat_flux            vec3      W/m², -k grad T (constant per tet / per cell)
  air_temperature      °C        voxel cases solved with the air (Still air, Fan), on a grid of its own
  air_velocity         vec3      m/s, same

Frames (world units: metres, Blender's own):
  kicad    x and y as in KiCad with y pointing up (x, -y), z = 0 at the board's
           bottom face: lines up with KiCad's own 3D export imported at real scale
  centred  the board (or region) centre at the origin, as the Blender viewer's view.npz

Voxel cases solved before 0.4.1 saved no conductivity: they have no
conductivity or heat_flux grid (solve again for them).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from . import project as P
from . import vdb

FRAMES = ("kicad", "centred")
MAX_VOXELS = 20e6                  # in the sampling box (solid); the active ones are fewer
CHUNK = 1_500_000                  # points sampled at a time


# ---------------------------------------------------------------- samplers
class MeshSampler:
    """A mesh case (results.Case): the tet holding each point."""
    method = "mesh"
    SUB = 100_000                  # points located at a time (memory: ~12 kB a point while located)

    def __init__(self, out, case):
        from .results import Case, Locator
        self.c = c = Case(out, case)
        self.cx, self.cy = c.cx, c.cy
        self.lo, self.hi = c.X.min(axis=0), c.X.max(axis=0)
        self.loc = Locator(c.X[c.T])
        bodies = list(np.unique(c.body))
        self.names = bodies
        self.kinds = [_kind(b) for b in bodies]
        self.tet_body = np.searchsorted(bodies, c.body).astype(np.int32)
        k_body = np.array([float(c.meta["conductivity"].get(b, 0.0)) for b in bodies])
        q_body = np.array([float((c.meta.get("heat_sources") or {}).get(b, {}).get("q_W_m3", 0.0)) for b in bodies])
        self.k_tet = k_body[self.tet_body]
        self.q_tet = q_body[self.tet_body]
        self._flux = {}
        self.has_k = True
        self.thickness = float(c.model.get("thickness") or 0.0)

    def flux(self, tets):
        """-k grad T (W/m²) of the given tets."""
        c = self.c
        P4 = c.X[c.T[tets]]
        D = np.stack([P4[:, 1] - P4[:, 0], P4[:, 2] - P4[:, 0], P4[:, 3] - P4[:, 0]], axis=1)
        tt = c.temp[c.T[tets]]
        dT = np.stack([tt[:, 1] - tt[:, 0], tt[:, 2] - tt[:, 0], tt[:, 3] - tt[:, 0]], axis=1)
        ok = np.abs(np.linalg.det(D)) > 1e-30
        g = np.zeros((len(tets), 3))
        g[ok] = np.linalg.solve(D[ok], dT[ok][..., None])[..., 0] * 1e3        # K/mm -> K/m
        return -self.k_tet[tets, None] * g

    def sample(self, pts):
        """pts (n, 3) model frame mm -> dict of arrays, inside mask."""
        c = self.c
        tet = np.full(len(pts), -1, np.int64)
        w = np.zeros((len(pts), 4))
        for a in range(0, len(pts), self.SUB):            # the candidates of a point: ~60 tets, so in parts
            tet[a:a + self.SUB], w[a:a + self.SUB] = self.loc.find(pts[a:a + self.SUB])
        ins = tet >= 0
        t = tet[ins]
        T = np.einsum("ij,ij->i", c.temp[c.T[t]], w[ins])
        return ins, dict(temperature=T, material=self.tet_body[t], heat_source=self.q_tet[t],
                         conductivity=self.k_tet[t], heat_flux=self.flux(t))


class VoxelSampler:
    """A voxel case (voxel.case.VoxelCase): the cell holding each point."""
    method = "voxel"

    def __init__(self, proj, out, case):
        from .voxel.case import VoxelCase
        from .voxel.blender import cell_labels, cell_flux, node_temperatures
        self.c = c = VoxelCase(out, case)
        self.cx, self.cy = c.cx, c.cy
        lab, names, kinds, levels, zb0 = cell_labels(proj, c)
        self.lab, self.names, self.kinds, self.zb0 = lab, names, kinds, zb0
        self.thickness = float(levels[-1]["z1"] - levels[0]["z0"]) if levels else 0.0
        act = np.isfinite(c.Tc)
        K, J, I = np.nonzero(act)
        self.lo = np.array([c.xf[I.min()], c.yf[J.min()], c.zf[K.min()] - zb0])
        self.hi = np.array([c.xf[I.max() + 1], c.yf[J.max() + 1], c.zf[K.max() + 1] - zb0])
        self.Tn = node_temperatures(c.Tc.astype(float))
        self.fl = cell_flux(c)
        self.has_k = self.fl is not None
        self.k, self.q = (c.k, c.q) if self.has_k else (None, None)
        if self.q is None:              # an older case: the sources' power over their cells
            self.q = self._q_from_sources()

    def _q_from_sources(self):
        c = self.c
        q = np.zeros(c.Tc.shape, np.float32)
        try:
            pw = {s.get("ref"): float(s.get("power_W", s.get("power", 0.0)))
                  for s in (c.analyse().get("sources") or []) if isinstance(s, dict)}
        except Exception:                                       # noqa: BLE001
            pw = {}
        vol = (np.diff(c.zf)[:, None, None] * np.diff(c.yf)[None, :, None] * np.diff(c.xf)[None, None, :]) * 1e-9
        for i, ref in enumerate(c.src_refs):
            m = c.src == i
            if m.any() and pw.get(ref):
                q[m] = pw[ref] / float(vol[m].sum())
        return q

    def _cell(self, pts, z_grid):
        c = self.c
        nz, ny, nx = c.Tc.shape
        i = np.searchsorted(c.xf, pts[:, 0], "right") - 1
        j = np.searchsorted(c.yf, pts[:, 1], "right") - 1
        k = np.searchsorted(c.zf, z_grid, "right") - 1
        ok = (i >= 0) & (i < nx) & (j >= 0) & (j < ny) & (k >= 0) & (k < nz)
        return i, j, k, ok

    def sample(self, pts):
        c = self.c
        zg = pts[:, 2] + self.zb0
        i, j, k, ok = self._cell(pts, zg)
        ins = ok.copy()
        ins[ok] = np.isfinite(c.Tc[k[ok], j[ok], i[ok]])
        i, j, k = i[ins], j[ins], k[ins]
        p = pts[ins]
        fx = (p[:, 0] - c.xf[i]) / (c.xf[i + 1] - c.xf[i])
        fy = (p[:, 1] - c.yf[j]) / (c.yf[j + 1] - c.yf[j])
        fz = (zg[ins] - c.zf[k]) / (c.zf[k + 1] - c.zf[k])
        T = np.zeros(len(i))
        for a in (0, 1):
            for b in (0, 1):
                for e in (0, 1):
                    w = (fx if a else 1 - fx) * (fy if b else 1 - fy) * (fz if e else 1 - fz)
                    T += w * self.Tn[k + e, j + b, i + a]
        d = dict(temperature=T, material=self.lab[k, j, i], heat_source=self.q[k, j, i])
        if self.has_k:
            d["conductivity"] = 0.5 * (self.k[0][k, j, i] + self.k[1][k, j, i])
            d["conductivity_z"] = self.k[2][k, j, i]
            d["heat_flux"] = self.fl[k, j, i]
        return ins, d

    # ---------------------------------------------------------- the air
    def air(self):
        """(lo, hi, cell size, sample) of the air (cases solved with it), else None."""
        c = self.c
        if not c.has_air():
            return None
        z = np.load(c.air_file)
        Ta = z["T"]
        U = np.stack([z["ux"], z["uy"], z["uz"]], axis=-1)
        fl = np.isfinite(Ta)
        if not fl.any():
            return None
        K, J, I = np.nonzero(fl)
        lo = np.array([c.xf[I.min()], c.yf[J.min()], c.zf[K.min()] - self.zb0])
        hi = np.array([c.xf[I.max() + 1], c.yf[J.max() + 1], c.zf[K.max() + 1] - self.zb0])
        h0 = float(np.median(np.diff(c.xf)))

        def sample(pts):
            zg = pts[:, 2] + self.zb0
            i, j, k, ok = self._cell(pts, zg)
            ins = ok.copy()
            ins[ok] = fl[k[ok], j[ok], i[ok]]
            i, j, k = i[ins], j[ins], k[ins]
            return ins, dict(air_temperature=Ta[k, j, i], air_velocity=U[k, j, i])
        return lo, hi, h0, sample


def _kind(name: str) -> str:
    for pre, k in (("cu_", "copper"), ("via_", "via"), ("att_", "attach"), ("src_", "source"), ("diel_", "dielectric")):
        if name.startswith(pre):
            return k
    return "dielectric"


# ---------------------------------------------------------------- sampling onto a uniform grid
def voxel_size(lo, hi, thickness_mm, max_voxels=MAX_VOXELS) -> float:
    """The automatic voxel size (mm): a 16th of the board's thickness, or
    coarser if the box would hold more than max_voxels."""
    span = np.maximum(np.asarray(hi) - np.asarray(lo), 1e-6)
    h = (thickness_mm or float(span[2])) / 16.0
    return float(max(h, (float(np.prod(span)) / max_voxels) ** (1 / 3)))


def sample_grid(lo, hi, h, sample, log=print, max_voxels=MAX_VOXELS * 2.5):
    """Sample at the voxel centres h * (i + 1/2, j + 1/2, k + 1/2) (model frame
    mm) in the box lo..hi: half a voxel off the origin, so that no centre lies
    on the board's faces (z = 0, the region's edges), where locating a point is
    a coin toss. -> (ijk0, active [nx, ny, nz], {name: values [nx, ny, nz(, 3)]})."""
    i0 = np.floor(np.asarray(lo) / h).astype(np.int64)
    i1 = np.ceil(np.asarray(hi) / h - 1).astype(np.int64)
    n = np.maximum(i1 - i0 + 1, 1)
    if float(np.prod(n.astype(float))) > max_voxels:
        raise ValueError(f"{int(np.prod(n.astype(float))):,} voxels at {h:g} mm: choose a larger voxel size")
    xs, ys, zs = ((i0[a] + np.arange(n[a]) + 0.5) * h for a in range(3))
    active = np.zeros(n, bool)
    vals = {}
    per = max(1, CHUNK // int(n[0] * n[1]))               # z planes per chunk
    t0 = time.time()
    for k0 in range(0, n[2], per):
        kk = slice(k0, min(int(n[2]), k0 + per))
        X, Y, Z = np.meshgrid(xs, ys, zs[kk], indexing="ij")
        pts = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
        ins, d = sample(pts)
        active[:, :, kk] = ins.reshape(X.shape)
        for name, v in d.items():
            v = np.asarray(v)
            if name not in vals:
                shape = tuple(n) + v.shape[1:]
                vals[name] = np.zeros(shape, np.int32 if np.issubdtype(v.dtype, np.integer) else np.float32)
            full = np.zeros((len(pts),) + vals[name].shape[3:], vals[name].dtype)
            full[ins] = v
            vals[name][:, :, kk] = full.reshape(X.shape + vals[name].shape[3:])
    log(f"  {int(np.prod(n)):,} points sampled ({n[0]} x {n[1]} x {n[2]} at {h:g} mm), "
        f"{int(active.sum()):,} inside, {time.time() - t0:.1f} s")
    return i0, active, vals


def _halo(active, width):
    """Each voxel's nearest active voxel (an index for v[...]), and the voxels
    within `width` of the material: their values are written (inactive), so
    that Sample Grid at the surface reads the material's value rather than a
    blend with the background."""
    from scipy import ndimage
    d, idx = ndimage.distance_transform_edt(~active, return_indices=True)
    return tuple(idx), d <= width


# ---------------------------------------------------------------- export
HALO = 2                           # voxels of halo around the material
UNITS = dict(temperature="degC", density="1", material="index", heat_source="W/m^3", conductivity="W/(m K)",
             conductivity_z="W/(m K)", heat_flux="W/m^2", air_temperature="degC", air_velocity="m/s")


def export(proj: dict, case: str | None = None, voxel_mm: float | None = None, frame: str = "kicad",
           log=print, max_voxels: float = MAX_VOXELS) -> Path:
    from .voxel.case import is_voxel
    out = P.output_dir(proj)
    case = P.safe(case or proj.get("case") or "baseline")
    if frame not in FRAMES:
        raise ValueError(f"frame {frame!r}: one of {', '.join(FRAMES)}")
    if not (out / case).exists():
        raise FileNotFoundError(f"no case '{case}' yet: solve it first")
    t0 = time.time()
    if is_voxel(out / case):
        S = VoxelSampler(proj, out, case)
    else:
        log("locating the mesh's tetrahedra ...")
        S = MeshSampler(out, case)
    h = float(voxel_mm) if voxel_mm else voxel_size(S.lo, S.hi, S.thickness, max_voxels)
    log(f"OpenVDB export of {S.method} case '{case}': voxel {h:g} mm, frame {frame}")
    pad = HALO * h                                           # room for the halo around the material
    ijk0, act, vals = sample_grid(S.lo - pad, S.hi + pad, h, S.sample, log=log, max_voxels=max(max_voxels, 1) * 2.5)
    if not act.any():
        raise ValueError("no voxel centre falls inside the material: choose a smaller voxel size")
    halo, stored = _halo(act, HALO)
    # model frame mm -> world m
    off = np.array([S.cx, -S.cy, 0.0]) if frame == "kicad" else np.zeros(3)
    origin = off * 1e-3 + 0.5 * h * 1e-3                   # world position of index (0, 0, 0)'s centre
    hm = h * 1e-3
    common = dict(voxel_size=hm, origin=origin, ijk0=ijk0)
    held = dict(common, stored=stored)                     # values carried into the halo (sampling at the surface)
    names_meta = ";".join(f"{i}:{n}" for i, n in enumerate(S.names))
    grids = []

    def add(name, v, a, extra=None, **kw):
        m = {"units": UNITS[name], "kitherm_case": case, "kitherm_method": S.method}
        m.update(extra or {})
        grids.append(vdb.Grid(name, v, a, meta=m, **kw))
    ext = lambda v: v[halo]                                  # noqa: E731  (each voxel's nearest material voxel)
    add("temperature", ext(vals["temperature"]), act, **held)
    add("density", act.astype(np.float32), act, grid_class="fog volume", **common)
    add("material", ext(vals["material"]), act, extra={"names": names_meta}, background=-1, **held)
    add("heat_source", ext(vals["heat_source"]), act, **held)
    if "conductivity" in vals:
        add("conductivity", ext(vals["conductivity"]), act, **held)
    if "conductivity_z" in vals:
        add("conductivity_z", ext(vals["conductivity_z"]), act, **held)
    if "heat_flux" in vals:
        add("heat_flux", ext(vals["heat_flux"]), act, vector_type="contravariant_relative", **held)
    air = S.air() if isinstance(S, VoxelSampler) else None
    air_info = None
    if air is not None:
        alo, ahi, ah0, asample = air
        ha = max(h, ah0 * 0.5, voxel_size(alo, ahi, 0, max_voxels))
        log(f"  the air: voxel {ha:g} mm")
        aijk0, aact, avals = sample_grid(alo - HALO * ha, ahi + HALO * ha, ha, asample, log=log,
                                         max_voxels=max(max_voxels, 1) * 2.5)
        ahalo, astored = _halo(aact, HALO)
        acommon = dict(voxel_size=ha * 1e-3, origin=off * 1e-3 + 0.5 * ha * 1e-3, ijk0=aijk0, stored=astored)
        add("air_temperature", avals["air_temperature"][ahalo], aact, **acommon)
        add("air_velocity", avals["air_velocity"][ahalo], aact, vector_type="contravariant_relative", **acommon)
        air_info = dict(voxel_mm=ha, voxels=int(aact.sum()))
    f = out / "blender" / f"{case}.vdb"
    f.parent.mkdir(exist_ok=True)
    vdb.write(f, grids, meta={"creator": "KiTherm", "kitherm_case": case, "kitherm_frame": frame,
                              "kitherm_units": "m"})
    ranges = {}
    for g in grids:
        v = g.values[g.active]
        if g.nc == 3:
            v = np.linalg.norm(v, axis=1)
        ranges[g.name] = [float(v.min()), float(v.max())] if len(v) else None
    info = dict(file=f.name, case=case, method=S.method, frame=frame, units="m",
                frame_offset_m=(off * 1e-3).tolist(), voxel_mm=h, voxels=int(act.sum()), air=air_info,
                grids={g.name: dict(type=g.kind, units=UNITS[g.name], range=ranges[g.name],
                                    **({"magnitude": True} if g.nc == 3 else {})) for g in grids},
                materials=[dict(index=i, name=n, kind=k) for i, (n, k) in enumerate(zip(S.names, S.kinds))],
                note=None if S.has_k else "solved before 0.4.1: no conductivity / heat flux (solve again)")
    (out / "blender" / f"{case}.vdb.json").write_text(json.dumps(info, indent=1))
    log(f"{len(grids)} grids ({', '.join(g.name for g in grids)}) -> {f} ({f.stat().st_size / 1e6:.1f} MB, "
        f"{time.time() - t0:.0f} s)")
    if not S.has_k:
        log("note: " + info["note"])
    return f
