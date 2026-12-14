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
- a fixed temperature (cold plate, heatsink; through its interface layers
  and, on masked faces, the mask, as elmer.bc_parts gives it) or a heat flux
  keeps its faces: the air does not touch them (their solid-air face
  conductance is cut) and they do not radiate; the fixed faces get the
  conductance A / (r_half + R'') to their temperature, the flux faces q A.
  The mesh method does the same ("fixed-temperature boundaries keep their
  faces; only the convection faces get the air", airbox.air_groups).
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


def _face_index(f, g, fluid=None):
    """The grid faces of Faces f (per face, from f.dirs: a group can hold several directions): a list of
    (array 0 x / 1 y / 2 z, positions in f, index tuple into Gx / Gy / Gz), each face with a cell across it
    inside the grid; with fluid, only the faces with air across them. Copper walls inside a cell
    (dirs -1) have no grid face."""
    nz, ny, nx = g.shape
    k = f.cell // (nx * ny); j = (f.cell // nx) % ny; i = f.cell % nx
    fl = None if fluid is None else fluid.ravel()
    out = []
    for code in range(6):
        sel = np.nonzero(f.dirs == code)[0]
        if not len(sel):
            continue
        ax = code // 2                                # 0 x, 1 y, 2 z (DIRS: -x +x -y +y -z +z); array axis 2 - ax
        up = code % 2                                 # + side
        kk, jj, ii = k[sel], j[sel], i[sel]
        lo = [kk, jj, ii]
        n_ax = (nz, ny, nx)[2 - ax]
        pos = lo[2 - ax]
        lo[2 - ax] = pos if up else pos - 1           # the face's index in G (between lo and lo + 1)
        ok = (lo[2 - ax] >= 0) & (lo[2 - ax] < n_ax - 1)
        if fl is not None:
            acr = [kk.copy(), jj.copy(), ii.copy()]
            acr[2 - ax] = pos + (1 if up else -1)
            c = np.where(ok, (acr[0] * ny + acr[1]) * nx + acr[2], 0)
            ok &= fl[c]
        out.append((ax, sel[ok], (lo[0][ok], lo[1][ok], lo[2][ok])))
    return out


def insulate(G, faces, g, fluid):
    """Cut the solid-air conductance of the faces a fixed temperature or a heat flux holds (in place).
    Only faces with air across them: a face exposed by a partly filled cell (fv.boundary_faces' fill
    rule) has solid across it, whose conduction stays."""
    for f in faces:
        for ax, _, idx in _face_index(f, g, fluid):
            G[ax][idx] = 0.0


def held_faces(prts, groups, T_in):
    """The boundary parts the air does not replace (fixed temperatures, through any layers, and heat
    fluxes), per surface group: [dict(name, part, group, kind "fixed" | "flux", faces, R, theta | q)].
    theta: the fixed temperature above T_in; R: the layers' (and mask's) R'' in m2K/W, 0 for a bare
    contact."""
    out = []
    for p in prts:
        if p["type"] == "flux":
            kind = "flux"
        elif p["type"] == "fixed" or p.get("via_interface"):
            kind = "fixed"
        else:
            continue
        for gname in p["groups"]:
            f = groups.get(gname)
            if f is None or not len(f.cell):
                continue
            d = dict(name=p["name"], part=p.get("part"), group=gname, kind=kind, faces=f)
            if kind == "flux":
                d["q"] = float(p.get("q") or 0.0)
            else:
                d["R"] = float(p.get("R_interface") or 0.0) if p.get("via_interface") else 0.0
                d["theta"] = float(p.get("T", T_in)) - T_in
            out.append(d)
    return out


def held_terms(held, shape):
    """(diag, rhs, per-part conductances) of the held faces for the energy equation in theta = T - T_in."""
    n = int(np.prod(shape))
    diag, rhs = np.zeros(n), np.zeros(n)
    for d in held:
        f = d["faces"]
        if d["kind"] == "flux":
            np.add.at(rhs, f.cell, d["q"] * f.area)
            d["G"] = None
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            G = f.area / (f.rhalf + d["R"])
        G = np.where(np.isfinite(G), G, 0.0)
        d["G"] = G
        np.add.at(diag, f.cell, G)
        np.add.at(rhs, f.cell, G * d["theta"])
    return diag.reshape(shape), rhs.reshape(shape)


def held_heat(held, theta):
    """Heat out through each held part's faces (W; a heat flux in is negative) and its faces' temperature."""
    th = np.asarray(theta).ravel()
    out = []
    for d in held:
        f = d["faces"]
        tc = th[f.cell]
        if d["kind"] == "flux":
            q = -d["q"] * f.area
            tf = tc + d["q"] * np.where(np.isfinite(f.rhalf), f.rhalf, 0.0)
        else:
            q = d["G"] * (tc - d["theta"])
            # the board's face: the cell's temperature less the drop over its half cell
            with np.errstate(divide="ignore", invalid="ignore"):
                tf = np.where(f.area > 0, tc - q * np.where(np.isfinite(f.rhalf), f.rhalf, 0.0) / f.area, tc)
        out.append((d, q, tf))
    return out


def conductances(g, k3, masked, over=None, solid=None, insulated=None, fluid=None):
    """Face conductances of the conjugate grid, with each masked solid-air face's
    mask t/k in series. masked: [(group, Faces, R_mask m2K/W)].
    over, solid: the raster's sub-row face conductances of the copper layers (Model.G_over), used
    between two solid cells; without them a partly covered cell's copper spreads heat too poorly.
    insulated: Faces a fixed temperature or heat flux holds; their solid-air conductance is cut
    (insulate) once the rest is set."""
    from .fv import Model
    kx, ky, kz = k3
    mm = Model(g, kx, ky, kz, np.zeros(g.shape))
    Gx, Gy, Gz = face_conductances(mm)
    for k, (Gxl, Gyl) in (over or {}).items():
        sx, sy = solid[k][:, 1:] & solid[k][:, :-1], solid[k][1:] & solid[k][:-1]
        Gx[k] = np.where(sx, Gxl, Gx[k]); Gy[k] = np.where(sy, Gyl, Gy[k])
    n_masked = 0
    fl = fluid if fluid is not None else (~solid if solid is not None else None)
    for gname, f, rm in masked:
        # the mask in series on each masked face with air across it (not on a face exposed by a partly
        # filled cell, which has solid across it); per face, as a group can hold several directions
        for ax, sel, idx in _face_index(f, g, fl):
            Garr = (Gx, Gy, Gz)[ax]
            G0 = Garr[idx]
            A = f.area[sel]
            with np.errstate(divide="ignore"):
                R = np.where(G0 > 0, A / np.where(G0 > 0, G0, 1.0), np.inf) + rm
            Garr[idx] = np.where(np.isfinite(R), A / R, 0.0)
            n_masked += len(sel)
    if insulated:
        insulate((Gx, Gy, Gz), insulated, g, fl)
    return (Gx, Gy, Gz), n_masked


def obstacle_boxes(proj, board, st):
    """KiTherm's obstacles (airbox.obstacle_boxes' rules: parts with a 3D model that are no heat source
    and stand taller than min_height_mm) as [(ref, height mm, (x0, y0, z0, x1, y1, z1))], mm from the board's
    centre and bottom."""
    from .. import airbox
    if not (st.get("obstacles") or {}).get("enabled", True):
        return []
    bx0, by0, bx1, by1, _ = RA.extent(proj, board)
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


def part_heights(proj, board, left_out=()):
    """The heat sources' heights above the top side and below the bottom side (mm), those left out by
    the region excepted."""
    tops, bots = [], []
    for s in proj.get("sources", []):
        fp = board.footprint(s["ref"])
        if fp is None or s["ref"] in left_out:
            continue
        (tops if fp.side == "top" else bots).append(s["body"]["t"] + s["attach"].get("t", 0))
    return tops, bots


def air_raster(proj, h=0.4e-3, far=4e-3, ratio=1.15, dz_wall=None, obstacles=True, **raster_kw):
    """The board and its parts rasterised on the grid of the air box (the grid build() solves on, and
    the one the app's Voxel grid step shows with the air simulated: kitherm.voxel.gridview).
    -> dict(raster, settings (airbox.settings), box (x0 x1 y0 y1 z0 z1, m), axis, sign,
    obstacles (obstacle_boxes, [] without them))."""
    from .. import airbox, project as P
    st = airbox.settings(proj)
    board = P.load_board(proj)
    bx0, by0, bx1, by1, out_ = RA.extent(proj, board)          # the board's box, or the region in it
    t_mm = board.thickness
    tops, bots = part_heights(proj, board, out_)
    obst = obstacle_boxes(proj, board, st) if obstacles else []
    tops += [o[2][5] - t_mm for o in obst if o[2][2] > 0]
    bots += [-o[2][2] for o in obst if o[2][2] < 0]
    box, ax, sg = air_box(proj, (bx1 - bx0, by1 - by0), st, t_mm + max(tops or [0]), -max(bots or [0]), t_mm)
    air = dict(x0=box[0], x1=box[1], y0=box[2], y1=box[3], zb=box[4], zt=box[5], far=far, ratio=ratio,
               dz_wall=dz_wall or min(h, 0.2e-3))
    r = RA.build(proj, h=h, air=air, **raster_kw)
    return dict(raster=r, settings=st, box=box, axis=ax, sign=sg, obstacles=obst)


def build(proj, h=0.4e-3, far=4e-3, ratio=1.15, dz_wall=None, log=print, obstacles=True, **raster_kw):
    """obstacles: put KiTherm's obstacles in the air (blocked, no heat; the board under them is insulated),
    as the project's airflow settings ask (airbox.settings: obstacles.enabled, min_height_mm, exclude)."""
    from .. import airbox
    ar = air_raster(proj, h=h, far=far, ratio=ratio, dz_wall=dz_wall, obstacles=obstacles, **raster_kw)
    r, st, box, ax, sg, obst = ar["raster"], ar["settings"], ar["box"], ar["axis"], ar["sign"], ar["obstacles"]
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
    # fixed temperatures and heat fluxes keep their faces (no air, no radiation there)
    held = held_faces(prts, groups, float(st["T_in"]))
    held_groups = {d["group"] for d in held}
    if held:
        log("fixed temperatures and heat fluxes keep their faces; only the convection faces get the air: "
            + ", ".join(sorted({d["name"] for d in held})))
    # emissivity and mask resistance per group (from the first boundary covering it)
    eps, rmask = {}, {}
    for p in prts:
        for gname in p["groups"]:
            if gname in held_groups:
                continue
            eps.setdefault(gname, float(p.get("emissivity") or 0.0))
            rmask.setdefault(gname, float(p.get("R_mask") or 0.0))
    masked = [(gname, f, rmask.get(gname, 0.0)) for gname, f in groups.items()
              if rmask.get(gname, 0.0) > 0 and f.dir != "wall"]
    insulated = [d["faces"] for d in held]
    (Gx, Gy, Gz), n_masked = conductances(m.grid, (kx, ky, kz), masked, m.G_over, solid, insulated, fluid)
    bc_diag, bc_rhs = held_terms(held, m.grid.shape)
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
    rad = [(f, eps.get(gn, 0.0), gn) for gn, f in groups.items() if eps.get(gn, 0.0) > 0 and gn not in held_groups]
    if obst:
        rad = [(SU._sub(f, open_faces(f, g, blocked)), e, gn) for f, e, gn in rad]
    return dict(raster=r, grid=g, fluid=fluid, k=(kx, ky, kz), G=(Gx, Gy, Gz), q=m.q, kinds=kinds, U=U, masked=masked,
                T_in=float(st["T_in"]), ambient=float(proj.get("ambient_C", 25.0)), gravity=grav,
                buoyancy=bool(st.get("buoyancy")), groups=groups, rad_faces=rad, n_masked=n_masked,
                box=box, settings=st, blocked=blocked, G_over=m.G_over, solid=solid,
                held=held, insulated=insulated, bc_diag=bc_diag, bc_rhs=bc_rhs,
                obstacles=[dict(ref=o[0], height_mm=o[1], grid_height_mm=got[o[0]], box=o[2]) for o in obst])
