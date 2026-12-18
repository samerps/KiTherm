"""Placing a part model on the board: KiCad's model offset, rotation and
scale, the footprint's position and side.
"""
from __future__ import annotations

import math

from .. import kicad


# ---------------------------------------------------------------- placement
def _rot3(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    if axis == 0:
        return [[1, 0, 0], [0, c, -s], [0, s, c]]
    if axis == 1:
        return [[c, 0, s], [0, 1, 0], [-s, 0, c]]
    return [[c, -s, 0], [s, c, 0], [0, 0, 1]]


def _mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def model_local(model: dict, side: str):
    """3x3 matrix + offset: model frame -> footprint frame with x right,
    y UP (KiCad 3D viewer convention, footprint not yet rotated) and z away
    from the board (negative for bottom-side parts)."""
    sx, sy, sz = model.get("scale", (1, 1, 1))
    rx, ry, rz = model.get("rotate", (0, 0, 0))
    ox, oy, oz = model.get("offset", (0, 0, 0))
    M = [[sx, 0, 0], [0, sy, 0], [0, 0, sz]]
    for axis, ang in ((0, -rx), (1, -ry), (2, -rz)):
        M = _mm(_rot3(axis, ang), M)
    off = [ox, oy, oz]
    if side == "bottom":         # flipped through the board (180 deg about x)
        F = [[1, 0, 0], [0, -1, 0], [0, 0, -1]]
        M = _mm(F, M)
        off = [off[0], -off[1], -off[2]]
    return M, off


def _affine(f):
    o = f([0, 0, 0])
    cols = [[a - b for a, b in zip(f(e), o)] for e in ([1, 0, 0], [0, 1, 0], [0, 0, 1])]
    return [cols[0][0], cols[1][0], cols[2][0], o[0],
            cols[0][1], cols[1][1], cols[2][1], o[1],
            cols[0][2], cols[1][2], cols[2][2], o[2]]


def board_placement(fp: kicad.Footprint, model: dict, lift: float):
    """STEP model coordinates -> (board x, board y (down), height above the
    board surface; negative below a bottom-side part's surface)."""
    M, off = model_local(model, fp.side)
    sgn = 1 if fp.side == "top" else -1

    def f(p):
        q = [sum(M[i][k] * p[k] for k in range(3)) + off[i] for i in range(3)]
        bx, by = fp.to_board(q[0], -q[1])           # footprint-local: y down
        return [bx, by, q[2] + sgn * lift]
    return _affine(f)


def placement(fp: kicad.Footprint, model: dict, cx: float, cy: float, z_top: float, lift: float):
    """12 numbers for gmsh occ.affineTransform: STEP model coordinates (mm)
    -> board model frame (x - cx, cy - y, z from the board bottom)."""
    B = board_placement(fp, model, lift)
    z_surf = z_top if fp.side == "top" else 0.0

    def f(p):
        bx, by, h = apply(B, p)
        return [bx - cx, cy - by, z_surf + h]
    o = f([0, 0, 0])
    cols = [[a - b for a, b in zip(f(e), o)] for e in ([1, 0, 0], [0, 1, 0], [0, 0, 1])]
    return [cols[0][0], cols[1][0], cols[2][0], o[0],
            cols[0][1], cols[1][1], cols[2][1], o[1],
            cols[0][2], cols[1][2], cols[2][2], o[2]]


def transform(gmsh, dts, T, log=None):
    """Move solids by the 3x4 map T. A similarity (rotation, uniform scale,
    translation: always the case for KiCad placements without odd scales) is
    applied with dilate/rotate/translate, which keep the exact geometry; a
    general affine map turns every face into an approximated B-spline, which
    the booleans then often fail on."""
    occ = gmsh.model.occ
    M = [[T[4 * i + j] for j in range(3)] for i in range(3)]
    t = [T[3], T[7], T[11]]
    MtM = [[sum(M[k][i] * M[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    s2 = MtM[0][0]
    det = (M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1]) - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0])
           + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0]))
    similar = s2 > 0 and det > 0 and all(abs(MtM[i][j] - (s2 if i == j else 0.0)) < 1e-9 * max(1.0, s2)
                                         for i in range(3) for j in range(3))
    if not similar:
        if log:
            log("note: the model's scale is not uniform (or mirrors it); using a general transform")
        occ.affineTransform(dts, T)
        return
    sc = math.sqrt(s2)
    R = [[M[i][j] / sc for j in range(3)] for i in range(3)]
    if abs(sc - 1) > 1e-12:
        occ.dilate(dts, 0, 0, 0, sc, sc, sc)
    tr = R[0][0] + R[1][1] + R[2][2]
    ang = math.acos(max(-1.0, min(1.0, (tr - 1) / 2)))
    if ang > 1e-12:
        if math.pi - ang > 1e-6:
            ax = [R[2][1] - R[1][2], R[0][2] - R[2][0], R[1][0] - R[0][1]]
        else:                                   # 180 degrees: axis from R + I
            k = max(range(3), key=lambda i: R[i][i])
            ax = [(R[i][k] + (1.0 if i == k else 0.0)) for i in range(3)]
        n = math.sqrt(sum(a * a for a in ax))
        occ.rotate(dts, 0, 0, 0, ax[0] / n, ax[1] / n, ax[2] / n, ang)
    if any(abs(x) > 0 for x in t):
        occ.translate(dts, t[0], t[1], t[2])


def apply(T, p):
    return [T[4 * i] * p[0] + T[4 * i + 1] * p[1] + T[4 * i + 2] * p[2] + T[4 * i + 3] for i in range(3)]
