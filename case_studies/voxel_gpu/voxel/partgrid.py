"""A part from its STEP model on the voxel grid.

KiTherm already turns every solid of a part (the colour split and an added die
included) into a closed triangle surface for its viewer (parts3d.inspect). Each
cell layer of the grid slices these surfaces at its mid-height; the same
scanline that rasterises the copper then gives each solid's share of every
cell. A cell takes the conductivity of the solid with the largest share when
the solids fill at least half of it.

Solder follows KiTherm's rules for STEP parts (model._solder): the part stands
one solder thickness above the board; under flat-bottomed leads the solder ends
at their underside, elsewhere it rises one thickness more, and pads the solder
cannot reach are filled up to the model within fill_gap. The model wins over
the solder.
"""
import numpy as np


def slice_edges(tri, z):
    """Outline of a closed triangle surface at height z: edges (x0, y0, x1, y1)."""
    lo, hi = tri[..., 2].min(1), tri[..., 2].max(1)
    t = tri[(lo < z) & (hi > z)]
    if not len(t):
        return np.zeros((0, 4))
    up = t[..., 2] > z
    alone = np.where(up.sum(1) == 1, up.argmax(1), (~up).argmax(1))     # the corner on its own side
    n = np.arange(len(t))
    a, b, c = t[n, alone], t[n, (alone + 1) % 3], t[n, (alone + 2) % 3]
    cut = lambda p, q: p[:, :2] + ((z - p[:, 2]) / (q[:, 2] - p[:, 2]))[:, None] * (q[:, :2] - p[:, :2])
    return np.concatenate([cut(a, b), cut(a, c)], axis=1)


def _plan_area(t):
    """Area of each triangle seen from above."""
    u, v = t[:, 1, :2] - t[:, 0, :2], t[:, 2, :2] - t[:, 0, :2]
    return 0.5 * np.abs(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0])


def flat_levels(tri, min_area=1e-9, tol=1e-8):
    """Heights of a surface's horizontal faces (m), where a grid plane should lie."""
    flat = np.ptp(tri[..., 2], axis=1) < tol
    t = tri[flat]
    if not len(t):
        return []
    ar = _plan_area(t)
    z = np.round(t[:, 0, 2], 8)
    return [float(v) for v in np.unique(z) if ar[z == v].sum() > min_area]


def read_part(proj, board, src, cx, cy, z_top):
    """The kept solids (triangles in the board model's frame, metres; z from the board's
    bottom), their k and power, and the solder columns, for one source with a body_model."""
    from kitherm import kicad, parts3d as X, project as P
    bm = src["body_model"]
    fp = board.footprint(src["ref"])
    try:
        info = X.part_info(proj, src["ref"], cached_only=True)
    except X.NeedsInspect:
        info = X.part_info(proj, src["ref"], log=lambda *a: None)
    if not info.get("ok"):
        raise ValueError(f"{src['ref']}: its 3D model cannot be read ({info['note']})")
    ta = max(0.0, float(src["attach"].get("t", 0.0)))
    T = np.array(X.placement(fp, info["model"], cx, cy, z_top, ta)).reshape(3, 4)
    mesh = X._row_meshes(info)
    solids = []
    for w in bm["solids"]:
        if w.get("role") not in ("source", "conductor"):
            continue
        p, t = mesh[w["id"]]
        q = (p @ T[:, :3].T + T[:, 3]) * 1e-3
        solids.append(dict(id=w["id"], name=w["name"], k=float(w["k"]), tri=q[t],
                           power=float(w.get("power") or 0) if w["role"] == "source" else 0.0))
    side = fp.side
    sgn = 1 if side == "top" else -1
    base = z_top * 1e-3 if side == "top" else 0.0
    layer = "F.Cu" if side == "top" else "B.Cu"
    custom = (proj.get("geometry") or {}).get("custom_pads", True)
    fill = 0.2 if bm.get("fill_gap") is None else float(bm["fill_gap"])
    rows = [r for r in info["rows"] if r["id"] in {s["id"] for s in solids}]
    gaps = {d["i"]: d["gap_mm"] for d in X.pad_contacts(fp, info, X.board_placement(fp, info["model"], ta), side, rows, ta,
                                                       fill, custom)}
    under = []                                     # flat undersides resting on the solder
    for s in solids:
        z = s["tri"][..., 2]
        t = s["tri"][np.abs(z - (base + sgn * ta * 1e-3)).max(1) < 2e-7]
        if len(t):
            under.append(t)
    under = np.concatenate(under) if under else np.zeros((0, 3, 3))
    cen = under.mean(1)[:, :2] if len(under) else np.zeros((0, 2))
    ar = _plan_area(under)
    solder = []
    for i, p in enumerate(fp.pads):
        if layer not in p.layers or not kicad.pad_solderable(p):
            continue
        for pts in kicad.pad_polygons(p, custom):
            q = np.asarray(pts, float)
            q = np.column_stack([(q[:, 0] - cx) * 1e-3, (cy - q[:, 1]) * 1e-3])
            lo, hi = q.min(0), q.max(0)
            flat = False
            if len(under):                       # triangles reach past a pad: test their boxes' overlap by area
                b0, b1 = under[..., :2].min(1), under[..., :2].max(1)
                ov = np.clip(np.minimum(b1, hi) - np.maximum(b0, lo), 0, None).prod(1)
                box = np.maximum((b1 - b0).prod(1), 1e-18)
                flat = float((ar * ov / box).sum()) > 0.3 * min(float(ar.sum()), float((hi - lo).prod()))
            h = ta if flat else 2 * ta
            g = gaps.get(i)
            if fill > 0 and g is not None and 2 * ta - 1e-6 < g <= 2 * ta + fill + 1e-6:
                h = g + ta
            solder.append((q, h * 1e-3))
    levels = sorted({z for s in solids for z in flat_levels(s["tri"])} | {base + sgn * h for _, h in solder})
    ext = np.concatenate([s["tri"].reshape(-1, 3) for s in solids])
    die = next((s for s in solids if s["id"] == "die"), None)
    box = (ext.min(0), ext.max(0))
    lines = ([], [])
    for ax in (0, 1):
        lines[ax].extend([box[0][ax], box[1][ax]])
        if die is not None:
            lines[ax].extend([die["tri"][..., ax].min(), die["tri"][..., ax].max()])
    return dict(ref=src["ref"], side=side, solids=solids, solder=solder, ks=float(src["attach"].get("k", 58)), levels=levels,
                box=box, lines=lines)


def merge_levels(levels, tol=5e-6):
    """Heights closer than tol become one grid plane."""
    out = []
    for z in sorted(levels):
        if not out or z - out[-1] > tol:
            out.append(z)
    return out


def fill_part(part, g, zc, xf, yf, s, kx, ky, kz, q, fill, coverage):
    """Write one part into the grid. zc: cell mid-heights from the board's bottom (m).
    Returns the masks {solid id: cells} and the solder's cells."""
    nz, ny, nx = kx.shape
    vol = g.volumes()
    own = {sd["id"]: np.zeros(kx.shape, bool) for sd in part["solids"]}
    att = np.zeros(kx.shape, bool)
    base_side = part["side"] == "top"
    z0, z1 = part["box"][0][2], part["box"][1][2]
    zs = [h for _, h in part["solder"]]
    reach = max(zs) if zs else 0.0
    zb = part["zb"]
    for k in range(nz):
        z = zc[k]
        h = (z - zb) if base_side else (zb - z)
        if h <= 0 or (h > reach and not (z0 < z < z1)):
            continue
        shares = []
        for sd in part["solids"]:
            e = slice_edges(sd["tri"], z)
            if len(e):
                Lx, _ = coverage([e], xf, yf, s)
                shares.append(np.clip(Lx / g.dx[None, :], 0, 1).reshape(ny, s, nx).mean(axis=1))
            else:
                shares.append(np.zeros((ny, nx)))
        F = np.stack(shares)
        tot = F.sum(0)
        solid = tot >= 0.5
        who = F.argmax(0)
        for n, sd in enumerate(part["solids"]):
            m = solid & (who == n)
            own[sd["id"]][k] = m
            kx[k][m] = ky[k][m] = kz[k][m] = sd["k"]
            fill[k][m] = 1.0
        here = [[p] for p, top in part["solder"] if h < top]
        if here:
            Lx, _ = coverage(here, xf, yf, s)
            f = np.clip(Lx / g.dx[None, :], 0, 1).reshape(ny, s, nx).mean(axis=1)
            m = (f >= 0.5) & ~solid
            att[k] = m
            kx[k][m] = ky[k][m] = kz[k][m] = part["ks"]
            fill[k][m] = 1.0
    for sd in part["solids"]:
        if sd["power"] > 0:
            v = vol * own[sd["id"]]
            if v.sum() <= 0:
                raise ValueError(f"{part['ref']}: '{sd['name']}' makes heat but fills no cell; use smaller cells")
            q += sd["power"] * v / v.sum()
    return own, att
