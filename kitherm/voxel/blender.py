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


def export(proj: dict, case: str | None = None, log=print, max_cells: float = 3e6) -> Path:
    from .. import model as KM, via_cell
    from .case import VoxelCase
    out = P.output_dir(proj)
    case = P.safe(case or proj.get("case") or "baseline")
    c = VoxelCase(out, case)
    Tc = c.Tc.astype(float)
    nz, ny, nx = Tc.shape
    act = np.isfinite(Tc)
    n_act = int(act.sum())
    if n_act > max_cells:
        raise RuntimeError(f"{n_act:,} cells: more than the Blender export takes ({max_cells:,.0f}); "
                           "export a case solved on a coarser grid")
    board = P.load_board(proj)
    levels = KM.stack_levels(board)
    zb0, zb1 = c.board_z if c.board_z else (0.0, float(levels[-1]["z1"]))
    # cell names: what each cell holds
    zc = 0.5 * (c.zf[:-1] + c.zf[1:]) - zb0                          # mm above the board's bottom
    names, kinds = [], []

    def name(nm, kd):
        if nm not in names:
            names.append(nm)
            kinds.append(kd)
        return names.index(nm)
    lab = np.full(Tc.shape, -1, np.int32)
    for L in levels:
        ks = np.nonzero((zc > L["z0"]) & (zc < L["z1"]))[0]
        if len(ks):
            kd = "copper" if L["type"] == "copper" else "dielectric"
            lab[ks] = name(("cu_" if kd == "copper" else "diel_") + P.safe(L["name"]), kd)
    for i, ref in enumerate(c.src_refs):
        lab[c.src == i] = name("src_" + P.safe(ref), "source")
    outside = (lab < 0) & act
    if outside.any():
        lab[outside] = name("att_solder", "attach")
    # tetrahedra
    K, J, I = np.nonzero(act)
    nyx = (ny + 1) * (nx + 1)
    corner = np.stack([(K + dz) * nyx + (J + dy) * (nx + 1) + (I + dx) for dx, dy, dz in _C], axis=1)
    even = ((K + J + I) % 2) == 0
    tets = np.concatenate([np.where(even[:, None], corner[:, list(e)], corner[:, list(o)])
                           for e, o in zip(_EVEN, _ODD)])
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
    nodes = np.stack([c.xf[gi], c.yf[gj], c.zf[gk] - zb0], axis=1).astype(np.float32)
    Tn = node_temperatures(Tc).ravel()[used].astype(np.float32)
    # vias (x, y model frame, drill, z0, z1 mm)
    _, holes = via_cell.board_levels_holes(proj, with_pth=True)
    vias = np.array([[x - c.cx, c.cy - y, d, z0, z1] for x, y, d, z0, z1, _ in holes], np.float32).reshape(-1, 5)
    data = dict(nodes=nodes, tets=remap[tets].astype(np.int32), tet_body=tet_body,
                body_names=np.array(names), body_kinds=np.array(kinds),
                tris=remap[tris].astype(np.int32), tri_group=tri_group, group_names=np.array(c.groups),
                level_names=np.array([L["name"] for L in levels]), level_types=np.array([L["type"] for L in levels]),
                level_z=np.array([[L["z0"], L["z1"]] for L in levels], np.float32).reshape(-1, 2),
                vias=vias, frame=np.array([c.cx, c.cy], np.float64), T=Tn, T_case=np.array(case),
                method=np.array("voxel"))
    f = out / "blender" / "view.npz"
    f.parent.mkdir(exist_ok=True)
    np.savez_compressed(f, **data)
    log(f"voxel case '{case}': {n_act:,} cells -> {len(nodes):,} nodes, {len(tets):,} tetrahedra, "
        f"{len(tris):,} boundary triangles -> {f} ({f.stat().st_size / 1e6:.1f} MB)")
    return f
