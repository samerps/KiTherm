"""A KiTherm project's board, parts and air box on one rectilinear grid (the voxel method with air).

Ported from the feasibility study (case_studies/voxel_gpu/voxel/airdomain.py).

The air box follows airbox.domain (margins 1 L up, 2 L down, 0.5 W at the
sides, 20 mm above and 10 mm below; with buoyancy at least 0.8 / 0.4 of the
board's longer side above / below a flat board), with KiTherm's airflow
settings (airbox.settings: inlet face, speed or CFM, T_in, walls). Solid
cells come from voxel.raster (board layers, vias, attach, part bodies);
everything else in the box is air.

At the solid-air faces:
- the solder mask's t/k is put in series (masked board faces, KiTherm's
  mask.openings / mask_resistance, as elmer.bc_parts does);
- radiation to ambient with KiTherm's per-group emissivity (mask: the
  boundary's, exposed copper: the finish's) is a Newton-linearised sink on
  the solid cell, as in drive.py.
"""
import numpy as np

from . import raster as RA, surfaces as SU
from .fv import face_conductances

AIR = dict(rho=1.1614, mu=1.846e-5, k=0.0263, cp=1007.0, beta=1 / 300.0)


def air_box(proj, r_board_mm, st, parts_top_mm, parts_bot_mm, thickness_mm):
    """(x0, x1, y0, y1, z0, z1) in the voxel frame (m) and the inlet axis/sign; airbox.domain's rules."""
    W_mm, H_mm = r_board_mm
    ax = "xy".index(st["inlet"][1])
    sg = 1.0 if st["inlet"][0] == "-" else -1.0
    L = (W_mm, H_mm)[ax]; Wd = (H_mm, W_mm)[ax]
    mg = st["margins"]
    up = mg["up"] if mg["up"] is not None else max(L, 10.0)
    down = mg["down"] if mg["down"] is not None else max(2 * L, 20.0)
    side = mg["side"] if mg["side"] is not None else max(0.5 * Wd, 10.0)
    above, below = float(mg["above"]), float(mg["below"])
    if st.get("buoyancy"):
        Lm = max(L, Wd)
        vertical = ((proj.get("geometry") or {}).get("orientation") or "horizontal") == "vertical"
        if not vertical:
            above, below = max(above, 0.8 * Lm), max(below, 0.4 * Lm)
        else:
            above = below = max(above, below, 0.5 * Lm)
    lo, hi = (up, down) if sg > 0 else (down, up)
    half = [W_mm / 2, H_mm / 2]
    box = [0.0] * 4
    box[2 * ax], box[2 * ax + 1] = -half[ax] - lo, half[ax] + hi
    o = 1 - ax
    box[2 * o], box[2 * o + 1] = -half[o] - side, half[o] + side
    z0 = min(0.0, parts_bot_mm) - below
    z1 = max(thickness_mm + above, parts_top_mm + 0.5 * above)
    return [v * 1e-3 for v in box] + [z0 * 1e-3, z1 * 1e-3], ax, sg


def conductances(g, k3, masked, over=None, solid=None):
    """Face conductances of the conjugate grid, with each masked solid-air face's
    mask t/k in series. masked: [(group, Faces, R_mask m2K/W)].
    over, solid: the raster's sub-row face conductances of the copper layers (Model.G_over), used
    between two solid cells; without them a partly covered cell's copper spreads heat too poorly."""
    from .fv import Model
    kx, ky, kz = k3
    mm = Model(g, kx, ky, kz, np.zeros(g.shape))
    Gx, Gy, Gz = face_conductances(mm)
    for k, (Gxl, Gyl) in (over or {}).items():
        sx, sy = solid[k][:, 1:] & solid[k][:, :-1], solid[k][1:] & solid[k][:-1]
        Gx[k] = np.where(sx, Gxl, Gx[k]); Gy[k] = np.where(sy, Gyl, Gy[k])
    nz, ny, nx = g.shape
    n_masked = 0
    for gname, f, rm in masked:
        k = f.cell // (nx * ny); j = (f.cell // nx) % ny; i = f.cell % nx
        if f.dir in ("+z", "-z"):
            kk = k if f.dir == "+z" else k - 1
            ok = (kk >= 0) & (kk < nz - 1)
            Garr, idx = Gz, (kk[ok], j[ok], i[ok])
        elif f.dir in ("+x", "-x"):
            ii = i if f.dir == "+x" else i - 1
            ok = (ii >= 0) & (ii < nx - 1)
            Garr, idx = Gx, (k[ok], j[ok], ii[ok])
        else:
            jj = j if f.dir == "+y" else j - 1
            ok = (jj >= 0) & (jj < ny - 1)
            Garr, idx = Gy, (k[ok], jj[ok], i[ok])
        G0 = Garr[idx]
        A = f.area[ok]
        with np.errstate(divide="ignore"):
            R = np.where(G0 > 0, A / np.where(G0 > 0, G0, 1.0), np.inf) + rm
        Garr[idx] = np.where(np.isfinite(R), A / R, 0.0)
        n_masked += int(ok.sum())
    return (Gx, Gy, Gz), n_masked


def obstacle_boxes(proj, board, st):
    """KiTherm's obstacles (airbox.obstacle_boxes' rules: parts with a 3D model that are no heat source
    and stand taller than min_height_mm) as [(ref, height mm, (x0, y0, z0, x1, y1, z1))], mm from the board's
    centre and bottom."""
    from .. import airbox
    if not (st.get("obstacles") or {}).get("enabled", True):
        return []
    bx0, by0, bx1, by1 = board.bbox
    cx, cy, W, H, t = (bx0 + bx1) / 2, (by0 + by1) / 2, bx1 - bx0, by1 - by0, board.thickness
    out = []
    for f, hgt, _, lb in airbox._obstacle_heights(proj, st, board):
        pts = [(x - cx, cy - y) for x, y in f.box_board(lb)]
        x0, x1 = (max(-W / 2, min(p[0] for p in pts)), min(W / 2, max(p[0] for p in pts)))
        y0, y1 = (max(-H / 2, min(p[1] for p in pts)), min(H / 2, max(p[1] for p in pts)))
        if x1 > x0 and y1 > y0:
            z0, z1 = (t, t + hgt) if f.side == "top" else (-hgt, 0.0)
            out.append((f.ref, hgt, (x0, y0, z0, x1, y1, z1)))
    return out


def block_obstacles(r, fluid, boxes):
    """The air cells the obstacles take (bool array), and {ref: height on the grid, mm}. The gap between the
    copper under a part (outer copper layer) and pockets cut off from the open air are closed too."""
    from scipy.ndimage import label
    g, zs = r.model.grid, r.frame["z_shift"]
    X, Y, Z = np.broadcast_arrays(g.xc[None, None, :], g.yc[None, :, None], (g.zc - zs)[:, None, None])
    lo, hi = r.levels[0]["z1"] * 1e-3, r.levels[-1]["z0"] * 1e-3      # the outer copper layers' inner sides
    blocked, got = np.zeros(g.shape, bool), {}
    for ref, hgt, b in boxes:
        x0, y0, z0, x1, y1, z1 = (v * 1e-3 for v in b)
        top = z0 > 0
        za, zb = (hi, z1) if top else (z0, lo)
        m = (X > x0) & (X < x1) & (Y > y0) & (Y < y1) & (Z > za) & (Z < zb) & fluid
        k = np.nonzero(m.any(axis=(1, 2)))[0]
        got[ref] = float(((g.zf[k[-1] + 1] - zs - z0) if top else (z1 - g.zf[k[0]] + zs)) * 1e3) if len(k) else 0.0
        blocked |= m
    lab, n = label(fluid & ~blocked)
    if n > 1:
        size = np.bincount(lab.ravel()); size[0] = 0
        blocked |= fluid & (lab != size.argmax())
    return blocked, got


def close_blocked(G, blocked):
    """No conduction into or through the blocked cells (in place)."""
    if blocked is not None and blocked.any():
        G[0][blocked[:, :, 1:] | blocked[:, :, :-1]] = 0.0
        G[1][blocked[:, 1:] | blocked[:, :-1]] = 0.0
        G[2][blocked[1:] | blocked[:-1]] = 0.0


def open_faces(f, g, blocked):
    """The part of a solid's surface faces f that still sees air (an obstacle's footprint does not)."""
    nz, ny, nx = g.shape
    k = f.cell // (nx * ny); j = (f.cell // nx) % ny; i = f.cell % nx
    d = {"+x": (0, 0, 1), "-x": (0, 0, -1), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (1, 0, 0), "-z": (-1, 0, 0)}.get(f.dir)
    if d is None:                       # copper walls inside a cell: covered when the cell above or below is
        return ~(blocked[np.minimum(k + 1, nz - 1), j, i] | blocked[np.maximum(k - 1, 0), j, i])
    kk, jj, ii = (np.clip(a + s, 0, n - 1) for a, s, n in zip((k, j, i), d, g.shape))
    return ~blocked[kk, jj, ii]


def build(proj, h=0.4e-3, far=4e-3, ratio=1.15, dz_wall=None, log=print, obstacles=True, **raster_kw):
    """obstacles: put KiTherm's obstacles in the air (blocked, no heat; the board under them is insulated),
    as the project's airflow settings ask (airbox.settings: obstacles.enabled, min_height_mm, exclude)."""
    from .. import airbox, project as P
    st = airbox.settings(proj)
    board = P.load_board(proj)
    bx0, by0, bx1, by1 = board.bbox
    t_mm = board.thickness
    tops = [s["body"]["t"] + s["attach"].get("t", 0) for s in proj.get("sources", [])
            if board.footprint(s["ref"]) and board.footprint(s["ref"]).side == "top"]
    bots = [s["body"]["t"] + s["attach"].get("t", 0) for s in proj.get("sources", [])
            if board.footprint(s["ref"]) and board.footprint(s["ref"]).side != "top"]
    obst = obstacle_boxes(proj, board, st) if obstacles else []
    tops += [o[2][5] - t_mm for o in obst if o[2][2] > 0]
    bots += [-o[2][2] for o in obst if o[2][2] < 0]
    box, ax, sg = air_box(proj, (bx1 - bx0, by1 - by0), st, t_mm + max(tops or [0]), -max(bots or [0]), t_mm)
    air = dict(x0=box[0], x1=box[1], y0=box[2], y1=box[3], zb=box[4], zt=box[5], far=far, ratio=ratio,
               dz_wall=dz_wall or min(h, 0.2e-3))
    r = RA.build(proj, h=h, air=air, **raster_kw)
    m = r.model
    solid = m.active.copy()
    fluid = ~solid
    k_air = AIR["k"]
    kx, ky, kz = (np.where(fluid, k_air, a) for a in (m.kx, m.ky, m.kz))
    # faces of the solid exposed to air (classified like the conduction model: KiTherm's groups)
    groups = SU.classify(r)
    groups, split, op_mask = SU.split_mask(groups, proj, r.frame, log=log)
    info = SU.board_info(r, proj)
    prts = SU.parts(proj, groups, split, op_mask, info)
    # emissivity and mask resistance per group (from the first boundary covering it)
    eps, rmask = {}, {}
    for p in prts:
        for gname in p["groups"]:
            eps.setdefault(gname, float(p.get("emissivity") or 0.0))
            rmask.setdefault(gname, float(p.get("R_mask") or 0.0))
    masked = [(gname, f, rmask.get(gname, 0.0)) for gname, f in groups.items()
              if rmask.get(gname, 0.0) > 0 and f.dir != "wall"]
    (Gx, Gy, Gz), n_masked = conductances(m.grid, (kx, ky, kz), masked, m.G_over, solid)
    g = m.grid
    blocked, got = np.zeros(g.shape, bool), {}
    if obst:
        blocked, got = block_obstacles(r, fluid, obst)
        fluid &= ~blocked
        close_blocked((Gx, Gy, Gz), blocked)
    kinds = {"-x": "slip", "+x": "slip", "-y": "slip", "+y": "slip", "-z": "slip", "+z": "slip"}
    wall = "wall" if st.get("walls") == "wall" else "slip"
    for d in kinds:
        kinds[d] = wall
    U = float(airbox.inlet_speed(st, [v * 1e3 for v in (box[0], box[2], box[4], box[1], box[3], box[5])])) \
        if st.get("cfm") else float(st.get("speed_m_s") or 0.0)
    axn = "xy"[ax]
    if U > 0:
        kinds[("-" if sg > 0 else "+") + axn] = "inlet"
        kinds[("+" if sg > 0 else "-") + axn] = "outlet"
    else:                                   # still air: every far face open
        kinds = {d: "open" for d in kinds}
    grav = (0.0, 0.0, -9.81)
    if ((proj.get("geometry") or {}).get("orientation") or "horizontal") == "vertical":
        grav = (0.0, -9.81, 0.0)
    rad = [(f, eps.get(gn, 0.0), gn) for gn, f in groups.items() if eps.get(gn, 0.0) > 0]
    if obst:
        rad = [(SU._sub(f, open_faces(f, g, blocked)), e, gn) for f, e, gn in rad]
    return dict(raster=r, grid=g, fluid=fluid, k=(kx, ky, kz), G=(Gx, Gy, Gz), q=m.q, kinds=kinds, U=U, masked=masked,
                T_in=float(st["T_in"]), ambient=float(proj.get("ambient_C", 25.0)), gravity=grav,
                buoyancy=bool(st.get("buoyancy")), groups=groups, rad_faces=rad, n_masked=n_masked,
                box=box, settings=st, blocked=blocked, G_over=m.G_over, solid=solid,
                obstacles=[dict(ref=o[0], height_mm=o[1], grid_height_mm=got[o[0]], box=o[2]) for o in obst])
