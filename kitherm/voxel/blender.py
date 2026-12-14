"""A voxel case for the Blender GPU viewer (kitherm/blender): the same
view.npz as kitherm.blender_export writes for a mesh.

Each material cell becomes 5 tetrahedra (the two mirror-image splits
alternate from cell to cell, so neighbouring cells share their face
diagonals and the viewer's sections come out whole); node temperatures are
the mean of the material cells around each grid node; the boundary faces
are the case's own, two triangles each, in its surface groups. Cells are
named by what they hold: copper and dielectric by stack-up layer (z), heat
sources by reference, solder / attach for the cells between the board and a
part. Vias are drawn as lines, as for a mesh.

export_coilsim writes the same tetrahedra in the coilsim-view/1 layout (the
Coil EM add-on), as blender_export.export_coilsim does for a mesh.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .. import project as P

# cube corners (dx, dy, dz) -> 0..7; the two 5-tetrahedron splits
_C = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1)]
_EVEN = [(1, 2, 4, 7), (0, 1, 2, 4), (3, 1, 2, 7), (5, 1, 4, 7), (6, 2, 4, 7)]
_ODD = [(0, 3, 5, 6), (1, 0, 3, 5), (2, 0, 3, 6), (4, 0, 5, 6), (7, 3, 5, 6)]


def node_temperatures(Tc):
    """Mean of the finite cells around every grid node: [nz+1, ny+1, nx+1]."""
    nz, ny, nx = Tc.shape
    s = np.zeros((nz + 1, ny + 1, nx + 1))
    n = np.zeros_like(s)
    fin = np.isfinite(Tc)
    v = np.where(fin, Tc, 0.0)
    for a in (0, 1):
        for b in (0, 1):
            for c in (0, 1):
                s[a:a + nz, b:b + ny, c:c + nx] += v
                n[a:a + nz, b:b + ny, c:c + nx] += fin
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n > 0, s / np.maximum(n, 1), np.nan)


def cell_labels(proj: dict, c):
    """What each cell of a voxel case holds, by name: copper and dielectric by
    stack-up layer (z), heat sources by reference, "att_solder" for the cells
    between the board and a part. -> (labels [nz, ny, nx] int32, -1 where no
    material; names; kinds; the stack-up levels; the board's bottom z in mm)."""
    from .. import model as KM
    act = np.isfinite(c.Tc)
    board = P.load_board(proj)
    levels = KM.stack_levels(board)
    zb0 = c.board_z[0] if c.board_z else 0.0
    zc = 0.5 * (c.zf[:-1] + c.zf[1:]) - zb0                          # mm above the board's bottom
    names, kinds = [], []

    def name(nm, kd):
        if nm not in names:
            names.append(nm)
            kinds.append(kd)
        return names.index(nm)
    lab = np.full(c.Tc.shape, -1, np.int32)
    for L in levels:
        ks = np.nonzero((zc > L["z0"]) & (zc < L["z1"]))[0]
        if len(ks):
            kd = "copper" if L["type"] == "copper" else "dielectric"
            lab[ks] = name(("cu_" if kd == "copper" else "diel_") + P.safe(L["name"]), kd)
    lab[~act] = -1
    for i, ref in enumerate(c.src_refs):
        lab[c.src == i] = name("src_" + P.safe(ref), "source")
    outside = (lab < 0) & act
    if outside.any():
        lab[outside] = name("att_solder", "attach")
    return lab, names, kinds, levels, zb0


def cell_flux(c):
    """Heat flux density at the cell centres, -k grad T (W/m2) [nz, ny, nx, 3]:
    each face's flow from the two half-cell resistances (as the solve's face
    conductances, without the sub-row copper patterns of a layer), averaged
    over the cell's two faces along each axis that have material on both
    sides. None for a case solved before 0.4.1 (no k saved with it)."""
    k = c.k
    if k is None:
        return None
    T = c.Tc.astype(np.float64)
    act = np.isfinite(T)
    d = [np.diff(c.xf) * 1e-3, np.diff(c.yf) * 1e-3, np.diff(c.zf) * 1e-3]
    out = np.zeros(T.shape + (3,), np.float32)
    for a, ax in ((0, 2), (1, 1), (2, 0)):               # x, y, z -> array axis 2, 1, 0
        w = d[a].reshape([-1 if i == ax else 1 for i in range(3)])
        kk = k[a].astype(np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(act & (kk > 0), w / (2 * np.where(kk > 0, kk, 1.0)), np.inf)
        lo = [slice(None)] * 3
        hi = [slice(None)] * 3
        lo[ax], hi[ax] = slice(None, -1), slice(1, None)
        lo, hi = tuple(lo), tuple(hi)
        ok = np.isfinite(r[lo]) & np.isfinite(r[hi])
        with np.errstate(invalid="ignore"):
            qf = np.where(ok, -(T[hi] - T[lo]) / (r[lo] + r[hi]), 0.0)     # W/m2 across each inner face
        s = np.zeros(T.shape)
        n = np.zeros(T.shape)
        s[lo] += qf
        n[lo] += ok
        s[hi] += qf
        n[hi] += ok
        out[..., a] = np.where(n > 0, s / np.maximum(n, 1), 0.0)
    out[~act] = 0.0
    return out


def tet_mesh(proj: dict, c, max_cells: float = 3e6) -> dict:
    """The case's cells as tetrahedra (5 per cell): nodes (mm, model frame, z
    from the board's bottom), tets, the cell of each tet, labels, the boundary
    triangles in their surface groups and the node temperatures."""
    Tc = c.Tc.astype(float)
    nz, ny, nx = Tc.shape
    act = np.isfinite(Tc)
    n_act = int(act.sum())
    if n_act > max_cells:
        raise RuntimeError(f"{n_act:,} cells: more than the Blender export takes ({max_cells:,.0f}); "
                           "export a case solved on a coarser grid")
    lab, names, kinds, levels, zb0 = cell_labels(proj, c)
    # tetrahedra
    K, J, I = np.nonzero(act)
    nyx = (ny + 1) * (nx + 1)
    corner = np.stack([(K + dz) * nyx + (J + dy) * (nx + 1) + (I + dx) for dx, dy, dz in _C], axis=1)
    even = ((K + J + I) % 2) == 0
    tets = np.concatenate([np.where(even[:, None], corner[:, list(e)], corner[:, list(o)])
                           for e, o in zip(_EVEN, _ODD)])
    tet_cell = np.tile(np.ravel_multi_index((K, J, I), Tc.shape), 5)
    tet_body = np.tile(lab[K, J, I], 5).astype(np.int16)
    # boundary faces -> node indices
    Q = c._quads()
    qi = np.searchsorted(c.xf, Q[:, :, 0])
    qj = np.searchsorted(c.yf, Q[:, :, 1])
    qk = np.searchsorted(c.zf, Q[:, :, 2])
    qn = qk * nyx + qj * (nx + 1) + qi
    tris = np.concatenate([qn[:, [0, 1, 2]], qn[:, [0, 2, 3]]])
    tri_group = np.concatenate([c.fgroup, c.fgroup]).astype(np.int16)
    used = np.unique(np.concatenate([tets.ravel(), tris.ravel()]))
    remap = np.full((nz + 1) * nyx, -1, np.int64)
    remap[used] = np.arange(len(used))
    gk, gj, gi = used // nyx, (used // (nx + 1)) % (ny + 1), used % (nx + 1)
    nodes = np.stack([c.xf[gi], c.yf[gj], c.zf[gk] - zb0], axis=1)
    Tn = node_temperatures(Tc).ravel()[used]
    return dict(nodes=nodes, tets=remap[tets], tet_cell=tet_cell, tet_body=tet_body, names=names, kinds=kinds,
                levels=levels, tris=remap[tris], tri_group=tri_group, T=Tn, n_cells=n_act)


def export(proj: dict, case: str | None = None, log=print, max_cells: float = 3e6) -> Path:
    from .. import via_cell
    from .case import VoxelCase
    out = P.output_dir(proj)
    case = P.safe(case or proj.get("case") or "baseline")
    c = VoxelCase(out, case)
    M = tet_mesh(proj, c, max_cells)
    levels, nodes, tets, tris = M["levels"], M["nodes"].astype(np.float32), M["tets"], M["tris"]
    # vias (x, y model frame, drill, z0, z1 mm)
    _, holes = via_cell.board_levels_holes(proj, with_pth=True)
    vias = np.array([[x - c.cx, c.cy - y, d, z0, z1] for x, y, d, z0, z1, _ in holes], np.float32).reshape(-1, 5)
    data = dict(nodes=nodes, tets=tets.astype(np.int32), tet_body=M["tet_body"],
                body_names=np.array(M["names"]), body_kinds=np.array(M["kinds"]),
                tris=tris.astype(np.int32), tri_group=M["tri_group"], group_names=np.array(c.groups),
                level_names=np.array([L["name"] for L in levels]), level_types=np.array([L["type"] for L in levels]),
                level_z=np.array([[L["z0"], L["z1"]] for L in levels], np.float32).reshape(-1, 2),
                vias=vias, frame=np.array([c.cx, c.cy], np.float64), T=M["T"].astype(np.float32),
                T_case=np.array(case), method=np.array("voxel"))
    f = out / "blender" / "view.npz"
    f.parent.mkdir(exist_ok=True)
    np.savez_compressed(f, **data)
    log(f"voxel case '{case}': {M['n_cells']:,} cells -> {len(nodes):,} nodes, {len(tets):,} tetrahedra, "
        f"{len(tris):,} boundary triangles -> {f} ({f.stat().st_size / 1e6:.1f} MB)")
    return f


def export_coilsim(proj: dict, case: str | None = None, log=print, max_cells: float = 3e6) -> Path:
    """The voxel case in the coilsim-view/1 layout (see blender_export.export_coilsim):
    the cells as tetrahedra, SI units, node temperature, and per tet the cell's
    heat flux magnitude, heat and in-plane conductivity (cases solved since
    0.4.1; older ones: temperature only)."""
    from .case import VoxelCase
    out = P.output_dir(proj)
    case = P.safe(case or proj.get("case") or "baseline")
    c = VoxelCase(out, case)
    M = tet_mesh(proj, c, max_cells)
    nodes_mm, T4 = M["nodes"], M["tets"].astype(np.int64)
    P4 = nodes_mm[T4]
    vol = np.einsum("ij,ij->i", np.cross(P4[:, 1] - P4[:, 0], P4[:, 2] - P4[:, 0]), P4[:, 3] - P4[:, 0])
    neg = vol < 0
    T4[neg] = T4[neg][:, [0, 2, 1, 3]]
    names = M["names"]
    board = Path(P.board_path(proj)).stem
    data = dict(
        format=np.array("coilsim-view/1"), kind=np.array("thermal"),
        title=np.array(f"{board} – {case} (steady state, voxel)"),
        nodes=(nodes_mm * 1e-3).astype(np.float64), tets=T4.astype(np.int32),
        tet_body=(M["tet_body"].astype(np.int32) + 1),
        body_names=np.array([f"{i + 1}:{n}" for i, n in enumerate(names)]),
        tris=M["tris"].astype(np.int32), tri_bid=(M["tri_group"].astype(np.int32) + 1),
        boundary_names=np.array([f"{i + 1}:{g}" for i, g in enumerate(c.groups)]),
        scalar_T=M["T"].astype(np.float32))
    from ..blender_export import FIELDS
    fields = [FIELDS[0]]
    cell = M["tet_cell"]
    fl = cell_flux(c)
    if fl is not None:
        data["cell_qmag"] = np.linalg.norm(fl.reshape(-1, 3)[cell], axis=1).astype(np.float32)
        data["cell_Q"] = c.q.ravel()[cell].astype(np.float32)
        data["cell_k"] = (0.5 * (c.k[0] + c.k[1])).ravel()[cell].astype(np.float32)
        fields += FIELDS[1:]
    else:
        log("note: this case was solved before 0.4.1 (no conductivity saved): temperature only; solve it again "
            "for the heat flux, heat and conductivity")
    data["fields"] = np.array(fields)
    f = out / "blender" / "coilsim_view.npz"
    f.parent.mkdir(exist_ok=True)
    np.savez_compressed(f, **data)
    log(f"coilsim-view/1: {len(nodes_mm)} nodes, {len(T4)} tets ({int(neg.sum())} reoriented) -> {f} "
        f"({f.stat().st_size / 1e6:.1f} MB)")
    return f
