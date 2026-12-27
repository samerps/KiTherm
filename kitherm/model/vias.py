"""Vias and plated holes: the conductivity of a via prism (plating and fill)
and of a dense via array taken as one block.
"""
from __future__ import annotations


def via_k_eff(drill, plating, k_cu, k_fill=0.0):
    """Conductivity of a solid drill-sized cylinder that carries the same
    axial heat as the plated barrel (and the fill, if any)."""
    r = drill / 2
    if r <= 0:
        return k_cu
    t = min(plating, r)
    a_barrel = r * r - (r - t) ** 2
    a_core = (r - t) ** 2
    return (k_cu * a_barrel + k_fill * a_core) / (r * r)


def _convex_hull(pts):
    """Convex hull (monotone chain), counter-clockwise, no repeated point."""
    p = sorted(set((round(x, 6), round(y, 6)) for x, y in pts))
    if len(p) <= 2:
        return p

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    for q in reversed(p):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], q) <= 0:
            hi.pop()
        hi.append(q)
    return lo[:-1] + hi[:-1]


def _via_blocks(holes, min_count=4, link=1.5):
    """Dense via arrays for via_mode "blocks": holes (x, y, drill, la, lb) of
    the same drill and span, linked when closer than `link` x that group's
    median nearest-neighbour spacing. -> {(drill, la, lb, pitch, i): [holes]}
    for clusters of at least `min_count` holes."""
    import numpy as np
    out = {}
    by = {}
    for h in holes:
        by.setdefault((round(h[2], 4), h[3], h[4]), []).append(h)
    for key, hs in by.items():
        if len(hs) < min_count:
            continue
        xy = np.array([(h[0], h[1]) for h in hs])
        dist = np.sqrt(((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1))
        np.fill_diagonal(dist, np.inf)
        nn = dist.min(axis=1)
        pitch = float(np.median(nn))
        par = list(range(len(hs)))

        def find(i):
            while par[i] != i:
                par[i] = par[par[i]]
                i = par[i]
            return i
        for i, j in zip(*np.nonzero(dist < link * pitch)):
            par[find(i)] = find(j)
        cl = {}
        for i in range(len(hs)):
            cl.setdefault(find(i), []).append(hs[i])
        for n, members in enumerate(m for m in cl.values() if len(m) >= min_count):
            out[key + (pitch, n)] = members
    return out


def via_block_k(drill, plating, k_cu, k_d, phi, k_fill=0.0, k_via=None, kz=None, k_d_xy=None):
    """(k_xy, k_xy, k_z) of a block standing for a via array (via_mode "blocks").
    k_z: parallel (Voigt) mix of the via's k (k_via, default the area formula)
    and the resin, or `kz` given (e.g. calibrated on a 2D via cell). k_xy: the
    barrel ring around its core as a coated-cylinder inclusion (exact in 2D),
    mixed into the resin (k_d_xy in-plane, default k_d) with the 2D Maxwell-Garnett formula."""
    kv = via_k_eff(drill, plating, k_cu, k_fill) if k_via is None else k_via
    z = kz if kz is not None else phi * kv + (1 - phi) * k_d
    r = drill / 2
    lam = (max(r - plating, 0.0) / r) ** 2 if r > 0 else 0.0
    kc = k_fill if k_fill > 0 else 0.026
    k_inc = k_cu * ((kc + k_cu) + (kc - k_cu) * lam) / ((kc + k_cu) - (kc - k_cu) * lam)
    k_d = k_d if k_d_xy is None else k_d_xy
    xy = k_d * ((k_inc + k_d) + phi * (k_inc - k_d)) / ((k_inc + k_d) - phi * (k_inc - k_d))
    return xy, xy, z
