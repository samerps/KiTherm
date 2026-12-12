"""The wall distance for LVEL on the voxel grid (the eddy viscosity itself is a GPU kernel,
msl_flow.lvel_nut; flowsolve.Turbulence drives it). From the study's voxel/turb.py.

LVEL (KiTherm parity: flow.lvel_nut, wake-only LVEL).

nu_t per air cell from its speed and its distance to the nearest no-slip wall
(the solid cells; the domain's faces only where they are walls), through
Spalding's law of the wall (kitherm.flow.lvel_nut). Wake-only LVEL keeps the
eddy viscosity out of the laminar boundary layers: nu_t * clip(L / delta - 1, 0, 1),
delta = WAKE_C * 5 sqrt(nu L_board / U) (kitherm.airbox.bl_thickness).
The wall distance comes from a Euclidean distance transform of the solid mask
(nearest solid cell by index, then measured between the real cell centres, less
half the solid cell): KiTherm's cKDTree over wall nodes does the same on tets.
"""
import numpy as np


def wall_distance(g, fluid, kinds):
    from scipy.ndimage import distance_transform_edt
    solid = ~fluid
    pad = [(0, 0)] * 3
    order = {"x": 2, "y": 1, "z": 0}
    for d, k in kinds.items():
        if k == "wall":
            a = order[d[1]]
            lo, hi = pad[a]
            pad[a] = (1, hi) if d[0] == "-" else (lo, 1)
    sp = np.pad(solid, pad, constant_values=True) if any(p != (0, 0) for p in pad) else solid
    if not sp.any():
        return np.full(g.shape, np.inf)
    _, ind = distance_transform_edt(~sp, return_indices=True)
    # coordinates of the padded grid's cell centres (walls: half a cell outside)
    def coords(c, f, p):
        cc = 0.5 * (f[1:] + f[:-1]); w = np.diff(f)
        if p[0]:
            cc = np.concatenate([[f[0] - 0.0], cc]); w = np.concatenate([[0.0], w])
        if p[1]:
            cc = np.concatenate([cc, [f[-1] + 0.0]]); w = np.concatenate([w, [0.0]])
        return cc, w
    zc, wz = coords(None, g.zf, pad[0]); yc, wy = coords(None, g.yf, pad[1]); xc, wx = coords(None, g.xf, pad[2])
    sl = tuple(slice(p[0], p[0] + n) for p, n in zip(pad, g.shape))
    K, J, I = (ind[0][sl], ind[1][sl], ind[2][sl])
    Zc, Yc, Xc = np.meshgrid(g.zc, g.yc, g.xc, indexing="ij")
    dz, dy, dx = Zc - zc[K], Yc - yc[J], Xc - xc[I]
    dist = np.sqrt(dx ** 2 + dy ** 2 + dz ** 2)
    # less half the solid cell along the dominant direction
    a = np.argmax(np.stack([np.abs(dz), np.abs(dy), np.abs(dx)]), axis=0)
    half = 0.5 * np.choose(a, [wz[K], wy[J], wx[I]])
    L = np.maximum(dist - half, 0.0)
    L[solid] = 0.0
    return L
