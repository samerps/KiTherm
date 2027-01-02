"""The studies and post-processing tools on a voxel case: the voxel side of
kitherm.analysis (coupling matrix, thermal network, heat paths, component
temperatures, case comparison). analysis.py calls these for a case solved on
the voxel grid and stores what they return in the same shape as for a mesh
case, so the Results step, the report and the CLI read both alike.

Unit solves (coupling, network). The case is made linear at its own
temperatures, as the mesh method does: natural-convection h frozen at the
case's values (case.json natural_h), radiation linearised with the secant
h_rad = eps sigma (Tf^2 + Ta^2)(Tf + Ta) at each face's solved temperature
(solve.solve_project(rad_lin=...)). One grid, one operator, one multigrid
set-up on the GPU, then one right-hand side per source at 1 W plus one with
no power and only the boundaries (T0). Superposed at the case's powers they
give the case back (the check in coupling.json), exact up to the solver's
tolerance.

The finite volumes are conservative face by face, so the heat between two
sets of cells (a part and its solder, the solder and the board) is the sum of
G (theta_a - theta_b) over the faces between them, exactly; the mesh method
has to take it from element gradients.
"""
from __future__ import annotations

import copy
import time

import numpy as np

from .. import project as P

# ---------------------------------------------------------------- the grid
def build_raster(proj: dict, log=print):
    """The project's raster with its voxel settings (as solve.solve_project builds it)."""
    from . import raster as RA, solve as S
    g = S.settings(proj)
    if hasattr(S, "build_args"):            # local refinement (phases 4-5)
        return RA.build(proj, log=log, **S.build_args(g))
    return RA.build(proj, h=g["cell_mm"] * 1e-3, dz_diel=g["dz_dielectric_mm"] * 1e-3,
                    dz_body=g["dz_part_mm"] * 1e-3, log=log)


def _air(proj: dict) -> bool:
    return bool((proj.get("airflow") or {}).get("enabled"))


def _no_air(proj: dict, what: str):
    if _air(proj):
        raise RuntimeError(f"{what}: on the voxel grid this works on cases without the airflow simulation only "
                           "(board, parts and air solved together are not linear in the powers)")


def case_grid(proj: dict, c) -> dict:
    """proj with the voxel settings the case was solved with (a grid check refines them)."""
    v = (c.meta.get("project") or {}).get("voxel")
    used = c.meta.get("voxel") or {}
    if used.get("auto") and isinstance(used.get("cell_mm"), (int, float)):
        v = dict(v or {}, cell_mm=used["cell_mm"])     # the automatic size it was solved with, not today's
    return dict(proj, voxel=v) if v is not None else proj


def _base(proj: dict, case: str):
    from .case import VoxelCase
    from ..results import check
    c = VoxelCase(P.output_dir(proj), case)
    res = c.analyse()
    check(res)                         # not from a non-physical solve
    return c, res


def face_lookup(c):
    """callable(Faces) -> each face's temperature (K) in the solved VoxelCase c:
    its stored face temperature, else (a copper wall inside a cell, not
    stored) the cell's."""
    key = c.fcell.astype(np.int64) * 8 + c.fdir.astype(np.int64)
    order = np.argsort(key)
    ks, ts = key[order], c.fT[order].astype(float)
    Tcell = np.nan_to_num(c.Tc.ravel().astype(float), nan=float(c.meta.get("ambient_C", 25.0)))

    def look(f):
        q = f.cell.astype(np.int64) * 8 + f.dirs.astype(np.int64)
        i = np.clip(np.searchsorted(ks, q), 0, max(len(ks) - 1, 0))
        hit = (f.dirs >= 0) & (len(ks) > 0) & (ks[i] == q) if len(ks) else np.zeros(len(q), bool)
        out = Tcell[f.cell].copy()
        out[hit] = ts[i[hit]]
        return out + 273.15
    return look


# ---------------------------------------------------------------- unit solves
class Units:
    """The case linearised at its temperatures, with one field per source at 1 W.

    theta0     the field with no power, only the boundaries (K above ambient)
    copper     the field of the loss of the case's currents alone, frozen (K; 0.0 without)
    unit[ref]  the field of ref alone at 1 W, boundaries at zero (K per W)
    field(powers) = theta0 + copper + sum P_j unit[j]
    """

    def __init__(self, proj: dict, case: str, refs=None, log=print, solver=None):
        from . import solve as S
        from ..current.heat import read_load
        from .fv import assemble, face_conductances
        t0 = time.perf_counter()
        self.proj = proj
        self.base, self.res = _base(proj, case)
        meta = self.base.meta
        self.ta = float(proj.get("ambient_C", 25.0))
        q = copy.deepcopy(case_grid(proj, self.base))
        for s in q["sources"]:
            P.set_source_power(s, 1.0)
        q["currents"] = []                      # (their loss as the case has it: copper_W, below)
        self.radiation = any(b["type"] == "convection" and float(b.get("emissivity") or 0) > 0
                             for b in P.boundaries(proj))
        self.natural = any(b["type"] == "convection" and b.get("h_mode") == "natural"
                           for b in proj.get("boundaries", []))
        if solver is None or isinstance(solver, str):
            from .native import backend
            solver = backend(solver if isinstance(solver, str) else (proj.get("voxel") or {}).get("backend", "auto"),
                         opencl_device=(proj.get("voxel") or {}).get("opencl_device"))
        self.solver = solver
        log("voxel: the case linearised at its temperatures (natural h frozen, radiation h frozen per face)")
        copper_W = read_load(self.base.dir, self.base.Tc.size)
        _, r, _, recs, prts = S.solve_project(q, solver=solver, log=log, frozen_h=meta.get("natural_h"),
                                              rad_lin=face_lookup(self.base) if self.radiation else None,
                                              copper_W=copper_W)
        if r.model.grid.shape != self.base.Tc.shape:
            raise RuntimeError("the grid is not the one this case was solved on (the project changed): "
                               "solve the case again first")
        self.r, self.recs, self.prts = r, recs, prts
        m = r.model
        op, b, _ = assemble(m, [(f, k, p) for f, k, p, G in recs])
        self.op = op
        act = m.active
        q_all = m.q.astype(np.float64)
        q_cu = copper_W.reshape(q_all.shape) if copper_W is not None else None
        b_bc = b - q_all
        b_bc[~act] = 0.0
        if q_cu is not None:
            q_all -= q_cu
        refs = [s["ref"] for s in proj["sources"]] if refs is None else list(refs)
        self.refs = [x for x in refs if x in r.sources and r.sources[x]["body"].any()]
        self.qj = {x: np.where(r.sources[x]["body"], q_all, 0.0) for x in self.refs}
        for x in self.refs:
            pw = float(self.qj[x].sum())
            if abs(pw - 1.0) > 1e-6:
                raise RuntimeError(f"{x}: its heat cells hold {pw:.6g} W at 1 W (parts overlapping on the grid?)")
        self.G = face_conductances(m)
        self.vol = m.grid.volumes()
        self._gmg = None
        log(f"=== unit solves: no power, then {len(self.refs)} source(s) at 1 W, on one operator ===")
        self.theta0 = self._solve(b_bc)
        self.copper = self._solve(q_cu.copy()) if q_cu is not None else 0.0
        self.unit = {}
        for n, x in enumerate(self.refs, 1):
            log(f"=== {x} at 1 W, the others off ({n} of {len(self.refs)}) ===")
            self.unit[x] = self._solve(self.qj[x].copy())
        self.powers = {s["ref"]: P.source_power(s) for s in proj["sources"]}
        theta_case = np.nan_to_num(self.base.Tc.astype(float) - self.ta, nan=0.0)
        rec = self.field(self.powers)
        self.check_K = float(np.abs(rec - theta_case)[act].max()) if act.any() else 0.0
        self.seconds = time.perf_counter() - t0
        log(f"unit solves done in {self.seconds:.1f} s; the case rebuilt from them within {self.check_K:.4f} K "
            "(float32 case file)")

    def _solve(self, rhs):
        if callable(self.solver) and not hasattr(self.solver, "dispatch"):      # tests: a reference solver
            x, _ = self.solver(self.op, rhs, np.zeros_like(rhs), 1e-10)
            return x
        from .native import NativeGMG, solve_refined_native
        if self._gmg is None:
            self._gmg = NativeGMG(self.op, backend=self.solver, pre=2, post=2)
        x, _ = solve_refined_native(self.op, rhs, gmg=self._gmg, tol=1e-9)
        return x

    def field(self, powers: dict):
        th = self.theta0 + self.copper
        for x in self.refs:
            th += float(powers.get(x, 0) or 0) * self.unit[x]
        return th

    def boundary_heat(self, theta):
        """{boundary name: heat out (W)} of a field, with the linear boundaries."""
        from .solve import face_heat
        out = {}
        for f, kind, p, G in self.recs:
            name = self.prts[p["part"]]["name"] if "part" in p else p.get("name")
            q, _, _ = face_heat(f, kind, p, G, theta)
            out[name] = out.get(name, 0.0) + float(q.sum())
        return out


# ---------------------------------------------------------------- coupling
def coupling(proj: dict, case: str, log=print, units: Units | None = None, solver=None) -> dict:
    """Thermal coupling matrix on the voxel grid (analysis.coupling's data)."""
    from .. import analysis as A
    t0 = time.time()
    _no_air(proj, "coupling matrix")
    U = units or Units(proj, case, log=log, solver=solver)
    refs = U.refs
    ta = U.ta
    t_ref = float(U.res["T_ref_C"])
    arrays, theta = {}, {i: {} for i in refs}
    heat = {}
    for i in refs:
        arrays["T0|" + i] = (U.theta0 + U.copper + ta)[U.r.sources[i]["body"]]
    for j in refs:
        for i in refs:
            f = U.unit[j][U.r.sources[i]["body"]]
            arrays[f"{j}|{i}"] = f
            theta[i][j] = float(f.max())
        heat[j] = U.boundary_heat(U.theta0 + U.unit[j])
    np.savez_compressed(A.adir(proj, case) / "coupling.npz", **arrays)
    powers = {s["ref"]: P.source_power(s) for s in proj["sources"] if s["ref"] in refs}
    solved = {s["ref"]: s["T_max_C"] for s in U.res["sources"]}
    data = dict(refs=refs, theta=theta, T_ref_C=t_ref, radiation=U.radiation, rad_linearised=U.radiation,
                zero_solved=not A._uniform_boundaries(proj, t_ref), natural=U.natural, powers=powers,
                solved_T_max_C=solved, heat_out_per_W=heat, method="voxel",
                # with the unit solves handed in (the network), their time counts too
                seconds=round(time.time() - t0 + (getattr(U, "seconds", 0.0) if units is not None else 0.0), 1))
    data["check"] = A.whatif(proj, case, powers, data=data)
    log(f"coupling matrix done in {data['seconds']} s; check against the case: "
        f"max difference {data['check']['max_diff_K']:.4f} K")
    return A.save(proj, case, "coupling", data)


# ---------------------------------------------------------------- thermal network
def _axes(G, theta, A, B, k3, widths):
    """Heat from cell set A into cell set B across the faces between them
    (W, per face), and each face's temperature (theta units)."""
    qs, Ts = [], []
    for ax, Gax in zip((2, 1, 0), G):            # Gx [nz, ny, nx-1], Gy, Gz
        lo = [slice(None)] * 3
        hi = [slice(None)] * 3
        lo[ax], hi[ax] = slice(0, -1), slice(1, None)
        lo, hi = tuple(lo), tuple(hi)
        a_lo_b_hi = A[lo] & B[hi]
        b_lo_a_hi = B[lo] & A[hi]
        sel = a_lo_b_hi | b_lo_a_hi
        if not sel.any():
            continue
        t0, t1 = theta[lo][sel], theta[hi][sel]
        g = Gax[sel]
        sgn = np.where(a_lo_b_hi[sel], 1.0, -1.0)
        qs.append(sgn * g * (t0 - t1))
        k = k3[2 - ax]                            # kx for x faces (ax 2), ky, kz
        w = widths[ax]
        shp = [1, 1, 1]
        shp[ax] = -1
        wb = np.broadcast_to(w.reshape(shp), A.shape)
        with np.errstate(divide="ignore", invalid="ignore"):
            r0 = wb[lo][sel] / (2 * k[lo][sel])
            r1 = wb[hi][sel] / (2 * k[hi][sel])
            tf = np.where(np.isfinite(r0 + r1) & (r0 + r1 > 0), (t0 * r1 + t1 * r0) / (r0 + r1), 0.5 * (t0 + t1))
        Ts.append(tf)
    if not qs:
        return np.zeros(0), np.zeros(0)
    return np.concatenate(qs), np.concatenate(Ts)


def _wmean(q, T):
    w = np.maximum(q, 0)
    return float((w * T).sum() / w.sum()) if w.sum() > 0 else (float(T.mean()) if len(T) else None)


def network_of(U: Units, theta, ref: str, t_ref: float, power: float = 1.0) -> dict:
    """analysis.network_of on the grid: junction, case, board top, board exit
    temperatures and the heat paths of one source in one field."""
    from .solve import face_heat, face_theta
    r = U.r
    m = r.model
    ta = U.ta
    act = m.active
    src = r.sources[ref]
    part, att = src["body"], src["attach"] & ~src["body"]
    others = np.zeros(m.grid.shape, bool)
    for s in r.sources.values():
        others |= s["body"] | s["attach"]
    board = act & ~others
    heat = (U.qj[ref] > 0) if ref in U.qj else part
    k3 = (m.kx, m.ky, m.kz)
    g = m.grid
    widths = {2: g.dx, 1: g.dy, 0: g.dz}
    Tj = float(theta[heat].max()) + ta
    Tj_mean = float((theta[heat] * U.vol[heat]).sum() / U.vol[heat].sum()) + ta
    q_pa, T_pa = _axes(U.G, theta, part, att, k3, widths)
    q_pb, T_pb = _axes(U.G, theta, part, board, k3, widths)
    q_case, T_case = np.concatenate([q_pa, q_pb]), np.concatenate([T_pa, T_pb])
    Tc = _wmean(q_case, T_case)
    has_att = bool(att.any())
    if has_att:
        q_ab, T_ab = _axes(U.G, theta, att, board, k3, widths)
        Tb = _wmean(np.concatenate([q_ab, q_pb]), np.concatenate([T_ab, T_pb]))
    else:
        Tb = Tc
    on_part_q, on_part_T, on_b_q, on_b_T = [], [], [], []
    pa = (part | att).ravel()
    bd = board.ravel()
    for f, kind, p, G in U.recs:
        q, _, _ = face_heat(f, kind, p, G, theta)
        tf = (face_theta(f, theta, p) if kind == "conv" else
              theta.ravel()[f.cell] if kind == "flux" else np.full(len(f.cell), float(p["theta"])))
        sp, sb = pa[f.cell], bd[f.cell]
        on_part_q.append(q[sp]); on_part_T.append(tf[sp])
        on_b_q.append(q[sb]); on_b_T.append(tf[sb])
    cat = lambda a: np.concatenate(a) if a else np.zeros(0)
    qp, Tp, qb, Tbx = cat(on_part_q), cat(on_part_T), cat(on_b_q), cat(on_b_T)
    Q_top = float(qp.sum())
    T_ps = _wmean(qp, Tp)
    Tx = _wmean(qb, Tbx)
    plus = lambda v: None if v is None else v + ta
    return dict(ref=ref, Tj=Tj, Tj_mean=Tj_mean, Tc=plus(Tc), Tb=plus(Tb), Tx=plus(Tx), Ta=t_ref,
                T_part_surface=plus(T_ps), Q_down=power - Q_top, Q_top=Q_top, Q_board_out=float(qb.sum()),
                attach=has_att, Q_case_faces=float(q_case.sum()), n_case_faces=int(len(q_case)))


def network(proj: dict, case: str, log=print, solver=None) -> dict:
    """Thermal network of every heat source on the voxel grid (analysis.network's data);
    the same unit solves give the coupling matrix, stored too."""
    from .. import analysis as A
    t0 = time.time()
    _no_air(proj, "thermal network")
    U = Units(proj, case, log=log, solver=solver)
    t_ref = float(U.res["T_ref_C"])
    cp = coupling(proj, case, log=log, units=U)
    refs = U.refs
    powers = U.powers
    log("=== thermal network: interfaces on the grid (exact face heat) ===")
    case_field = U.field(powers)
    out = {}
    for x in refs:
        unit = network_of(U, U.theta0 + U.unit[x], x, t_ref, 1.0)
        insitu = network_of(U, case_field, x, t_ref, powers.get(x, 0.0))
        el = A._elements(unit, 1.0)
        others = {i: cp["theta"][x][i] * powers.get(i, 0) for i in refs if i != x}
        out[x] = dict(unit=unit, elements=el, insitu=insitu, power_W=powers.get(x, 0), from_others_K=others)
    data = dict(refs=refs, sources=out, T_ref_C=t_ref, radiation=U.radiation, natural=U.natural, method="voxel",
                boundaries=[dict(name=b["name"], type=b["type"]) for b in proj["boundaries"]],
                seconds=round(time.time() - t0, 1))
    for x in refs:
        e = out[x]["elements"]
        log(f"{x}: Rth ja {e['R_ja']:.2f} K/W = " + " + ".join(f"{y['key']} {y['R']:.2f}" for y in e["series"])
            + (f" (series path, {100 * e['Q_down_share']:.0f} % of the heat)" if e["Q_down_share"] is not None else "")
            + (f"; parallel via the part surface {e['parallel']['R']:.1f} K/W" if e["parallel"] else ""))
    return A.save(proj, case, "network", data)


# ---------------------------------------------------------------- heat paths
def heatpaths(proj: dict, case: str, log=print) -> dict:
    """Heat down through each dielectric layer on the grid, split into vias
    and resin, and the heat out of every boundary and surface. The z faces
    are exact (finite volumes); the layer's figure is the mean over its
    planes (its bottom and top faces and those between its cells). A cell
    holding part of a via splits its heat by conductance: the via's share
    (kz - k_resin) / kz, within about k_resin / k_via (under 1 %) of the
    exact share."""
    from .. import analysis as A
    from .fv import face_conductances
    c, res = _base(proj, case)
    if res.get("airflow"):
        raise RuntimeError("heat paths: not on a voxel case solved with the air yet (its grid holds the air box "
                           "too); solve a case without the airflow to see them")
    r = build_raster(case_grid(proj, c), log=lambda *a: None)
    if r.model.grid.shape != c.Tc.shape:
        raise RuntimeError("the grid is not the one this case was solved on (the project changed): "
                           "solve the case again first")
    m = r.model
    ta = float(proj.get("ambient_C", 25.0))
    theta = np.nan_to_num(c.Tc.astype(float) - ta, nan=0.0)
    _, _, Gz = face_conductances(m)
    via = r.frame.get("via_cells")
    kd_map = {k: float(v) for k, v in ((proj.get("materials") or {}).get("dielectric_k") or {}).items()}
    nz = m.grid.shape[0]
    layers = []
    for L in r.levels:
        if L.get("type") != "dielectric":
            continue
        k0, k1 = int(L["k0"]), int(L["k1"])
        kd = kd_map.get(L["name"], 0.3)
        by: dict[str, float] = {}
        planes = [kk for kk in range(k0, k1 + 1) if 1 <= kk <= nz - 1]       # face between kk-1 and kk
        for kk in planes:
            down = Gz[kk - 1] * (theta[kk] - theta[kk - 1])                    # W, heat downward
            cell = min(max(kk, k0), k1 - 1)                                    # the layer's cell at this plane
            kz = m.kz[cell]
            share = np.zeros_like(kz)
            if via is not None:
                vm = via[cell] & (kz > kd)
                share[vm] = np.clip((kz[vm] - kd) / kz[vm], 0.0, 1.0)
            v = float((down * share).sum())
            by["vias / plated holes"] = by.get("vias / plated holes", 0.0) + v / len(planes)
            by["resin (dielectric)"] = by.get("resin (dielectric)", 0.0) + (float(down.sum()) - v) / len(planes)
        by = {k: v for k, v in by.items() if abs(v) > 1e-12}
        layers.append(dict(name=L["name"], z0=float(L["z0"]), z1=float(L["z1"]), down_W=sum(by.values()), by=by))
    out_bc = [dict(name=b["name"], type=b["type"], heat_out_W=b["heat_out_W"]) for b in res["boundaries"]]
    out_surf = {g: d["heat_out_W"] for g, d in res["surfaces"].items() if abs(d.get("heat_out_W", 0)) > 1e-6}
    return A.save(proj, case, "heatpaths", dict(layers=layers, boundaries=out_bc, surfaces=out_surf,
                                                power_in_W=res["power_in_W"], method="voxel"))


# ---------------------------------------------------------------- surfaces
def _board_z(c):
    if c.board_z:
        return c.board_z
    g = np.array(c.groups)[c.fgroup]
    top = (c.fdir == 5) & np.char.startswith(g.astype(str), "top_")
    bot = (c.fdir == 4) & np.char.startswith(g.astype(str), "bottom_")
    k, _, _ = c._ijk(c.fcell)
    zt = float(np.median(c.zf[k[top] + 1])) if top.any() else float(c.zf[-1])
    zb = float(np.median(c.zf[k[bot]])) if bot.any() else float(c.zf[0])
    return zb, zt


def surface_cells(c, side: str) -> dict:
    """The faces looking up (top) or down (bottom) of a VoxelCase, for
    analysis.components: board-frame centres, temperature, area (mm2), and
    whether each lies on the board's own face (not on a part)."""
    sel = c.fdir == (5 if side == "top" else 4)
    Q = c._quads(sel)
    zb0, zb1 = _board_z(c)
    zc = Q[:, 0, 2]
    # the board's own face: the outer copper's or, where there is none, the laminate's
    # just under it (up to 0.11 mm: 3 oz copper), never a part's or its solder's
    zs = zb1 - zc if side == "top" else zc - zb0
    on = (zs > -0.005) & (zs < 0.11)
    cx, cy = Q[:, :, 0].mean(axis=1), Q[:, :, 1].mean(axis=1)
    bx, by = c.to_board(cx, cy)
    A = (Q[:, 1, 0] - Q[:, 0, 0]) * (Q[:, 2, 1] - Q[:, 1, 1])
    T = c.fT[sel].astype(float)
    return dict(x=bx, y=by, on=on, Tm=T, Tx=T, A=np.abs(A))


def face_map(c, side: str, vals) -> dict:
    """{side, xy, T} (as surface_view) with one value per face of that side."""
    sel = c.fdir == (5 if side == "top" else 4)
    Q = c._quads(sel)
    zc = Q[:, 0, 2]
    order = np.argsort(zc if side == "top" else -zc)
    Q, t = Q[order], np.asarray(vals, float)[order]
    tri = np.concatenate([Q[:, [0, 1, 2]], Q[:, [0, 2, 3]]])
    tt = np.concatenate([t, t])
    bx, by = c.to_board(tri[:, :, 0], tri[:, :, 1])
    xy = np.stack([bx, by], axis=2).reshape(-1)
    return dict(side=side, xy=np.round(xy, 4).tolist(),
                T=[None if not np.isfinite(v) else round(float(v), 4) for v in np.repeat(tt, 3)])


def compare_faces(a, b, side: str):
    """b's temperature minus a's on a's faces of one side (a: VoxelCase; b:
    a VoxelCase or a mesh results.Case). The same grid: face by face; else b
    probed just inside each face of a."""
    sel = a.fdir == (5 if side == "top" else 4)
    same = (hasattr(b, "fcell") and len(a.fcell) == len(b.fcell) and np.array_equal(a.fcell, b.fcell)
            and np.array_equal(a.fdir, b.fdir))
    if same:
        return (b.fT[sel].astype(float) - a.fT[sel].astype(float)), True
    Q = a._quads(sel)
    ctr = Q.mean(axis=1)
    ctr[:, 2] += (-1e-3 if side == "top" else 1e-3)            # into the material
    bx, by = a.to_board(ctr[:, 0], ctr[:, 1])
    Tb = b.probe(np.stack([bx, by, ctr[:, 2]], axis=1))
    return Tb - a.fT[sel].astype(float), False
