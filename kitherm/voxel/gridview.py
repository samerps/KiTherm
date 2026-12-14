"""The voxel grid for the app's Grid step: grid lines and what fills each cell.

build(proj) rasterises the project as the solve will (same settings, same
reader) and keeps the last grid, so moving a plane slider only slices an
array. With the air simulated (airflow on) that is the air run's grid
(kitherm.voxel.air: the air box around the board, its cell sizes from the
Airflow card, the parts in the air's way blocked), not the board's.
Cell classes (CLASSES): 0 nothing, 1 laminate, 2 copper, 3 via,
4 solder / attach, 5 part, 6 air, 7 obstacle (a part in the air's way: no
air, no heat). Coordinates in mm, model frame: x right, y up (the board as
KiCad shows it), z up from the lowest cell.

The grid is keyed by the project as the browser sends it and the board
file's stamp (project.board_stamp), so a board saved again in KiCad gives a
new grid; describe() returns the key, and plane() given an older key says
the grid is stale (the browser then fetches the grid again) instead of
slicing a grid of another shape.
"""
from __future__ import annotations

import base64
import hashlib
import json
import time

import numpy as np

CLASSES = ["nothing", "laminate", "copper", "via", "solder / attach", "part", "air", "obstacle"]
BYTES_PER_CELL = 400      # GPU + host memory per cell: 1.2 GB peak for 3.15 M cells (buck, M4)

_CACHE: dict = {}


def air_on(proj: dict) -> bool:
    """Is the air simulated (the solve then runs on the air run's grid: kitherm.voxel.air)?"""
    return bool((proj.get("airflow") or {}).get("enabled"))


def key(proj: dict) -> str:
    """What the grid depends on: the project as the browser sends it (less what only the solve
    reads) and the board file's stamp."""
    from .. import project as P
    keep = {k: v for k, v in proj.items() if not k.startswith("_") and k not in ("boundaries", "case", "ambient_C", "study")}
    return hashlib.sha1((json.dumps(keep, sort_keys=True, default=str) + "|" + str(proj.get("_path"))
                         + "|" + P.board_stamp(proj)).encode()).hexdigest()


def build(proj: dict, log=lambda *_: None) -> dict:
    """The grid of the project as it is in the browser (cached by content)."""
    k_ = key(proj)
    if _CACHE.get("key") == k_:
        return _CACHE["grid"]
    from . import raster as RA
    from .solve import settings, build_args
    s = settings(proj)
    t0 = time.perf_counter()
    air = ar = None
    if air_on(proj):                  # the air run's grid (air.solve_air: airdomain.build), not the board's
        from . import air as A, airdomain as AD
        sa = A.settings(proj)
        ar = AD.air_raster(proj, obstacles=True, log=log, **A.grid_args(sa))
        r = ar["raster"]
    else:
        r = RA.build(proj, log=log, **build_args(s))
    m, g = r.model, r.model.grid
    act = m.active
    cls = np.zeros(g.shape, np.uint8)
    levels = []
    for i, L in enumerate(r.levels):
        k0, k1 = L["k0"], L["k1"]
        a = act[k0:k1]
        if L["type"] == "copper":
            f = r.frac.get(L["name"])
            outer = i == 0 or i == len(r.levels) - 1
            c = np.where(f >= 0.5, 2, 0 if outer else 1).astype(np.uint8)
            cls[k0:k1] = np.where(a, c[None], 0)
        else:
            cls[k0:k1][a] = 1
        levels.append(dict(name=L["name"], type=L["type"], k0=k0, k1=k1,
                           z0=float(g.zf[k0] * 1e3), z1=float(g.zf[k1] * 1e3)))
    vc = r.frame.get("via_cells")
    if vc is not None:
        cls[vc & (cls == 1)] = 3
    parts = []
    for ref, sd in r.sources.items():
        cls[sd["attach"] & act] = 4
        cls[sd["body"] & act] = 5
        b = sd["body"]
        if b.any():
            ks, js, is_ = (np.nonzero(b.any(axis=ax))[0] for ax in ((1, 2), (0, 2), (0, 1)))
            parts.append(dict(ref=ref, side=sd.get("side"), i=[int(is_[0]), int(is_[-1])],
                              j=[int(js[0]), int(js[-1])], k=[int(ks[0]), int(ks[-1])]))
    obstacles = []
    if ar is not None:
        # everything in the box that is no solid is air (airdomain.build: fluid = ~active); the parts in
        # the air's way take their cells out of it, as the air run blocks them (airdomain.block_obstacles)
        from . import airdomain as AD
        fluid = ~act
        blocked = AD.block_obstacles(r, fluid, ar["obstacles"])[0] if ar["obstacles"] else np.zeros(g.shape, bool)
        # an outer copper layer's cell less than half covered is still solid (its share of copper):
        # the air does not enter it, so it shows as copper here, not as the board grid's "nothing"
        cls[act & (cls == 0)] = 2
        cls[fluid] = 6
        cls[blocked] = 7
        obstacles = _obstacle_cells(g, r, ar["obstacles"], blocked)
        st_ = ar["settings"]
        still = not (st_.get("cfm") or float(st_.get("speed_m_s") or 0) > 0)
        air = dict(cell_mm=sa["air_cell_mm"], dz_part_mm=sa["air_dz_part_mm"], cells=int((fluid & ~blocked).sum()),
                   obstacle_cells=int(blocked.sum()), box=[round(v * 1e3, 3) for v in ar["box"]],
                   inlet=None if still else st_["inlet"], buoyancy=bool(st_.get("buoyancy")))
    dt = time.perf_counter() - t0
    n_act = int(act.sum())
    stats = dict(cells=int(g.size), active=n_act, nx=g.nx, ny=g.ny, nz=g.nz,
                 dx=[float(g.dx.min() * 1e3), float(g.dx.max() * 1e3)],
                 dy=[float(g.dy.min() * 1e3), float(g.dy.max() * 1e3)],
                 dz=[float(g.dz.min() * 1e3), float(g.dz.max() * 1e3)],
                 # the 400 B a cell is the board-only solve's (measured); the air run's is not measured
                 memory_MB=None if air else round(g.size * BYTES_PER_CELL / 1e6), seconds=round(dt, 2),
                 vias=r.frame.get("vias", 0))
    out = dict(xf=g.xf * 1e3, yf=g.yf * 1e3, zf=g.zf * 1e3, cls=cls, levels=levels, parts=parts,
               stats=stats, settings=s, via_types=r.frame.get("via_types") or [],
               frame=dict(cx=float(r.frame["frame"]["cx_mm"]), cy=float(r.frame["frame"]["cy_mm"])),
               auto=auto_info(proj, s), air=air, obstacles=obstacles, key=k_)
    _CACHE.update(key=k_, grid=out)
    return out


def _obstacle_cells(g, r, boxes, blocked) -> list:
    """Each obstacle's cell ranges (i, j, k: first and last) on the air grid, for the labels and the
    "go to" list; the cells airdomain.block_obstacles takes for it (centres inside its box, from the
    outer copper layer's inner side)."""
    zs = r.frame["z_shift"]
    lo, hi = r.levels[0]["z1"] * 1e-3, r.levels[-1]["z0"] * 1e-3
    out = []
    for ref, hgt, b in boxes:
        x0, y0, z0, x1, y1, z1 = (v * 1e-3 for v in b)
        za, zb = (hi, z1) if z0 > 0 else (z0, lo)
        ii = np.nonzero((g.xc > x0) & (g.xc < x1))[0]
        jj = np.nonzero((g.yc > y0) & (g.yc < y1))[0]
        kk = np.nonzero((g.zc - zs > za) & (g.zc - zs < zb))[0]
        if not (len(ii) and len(jj) and len(kk)) or not blocked[kk[0]:kk[-1] + 1, jj[0]:jj[-1] + 1, ii[0]:ii[-1] + 1].any():
            continue
        out.append(dict(ref=ref, height_mm=round(float(hgt), 3), side="top" if z0 > 0 else "bottom",
                        i=[int(ii[0]), int(ii[-1])], j=[int(jj[0]), int(jj[-1])], k=[int(kk[0]), int(kk[-1])]))
    return out


def auto_info(proj: dict, s: dict) -> dict | None:
    """What the automatic cell size picks for the project (also when the
    project sets its own size: the step shows both), with every feature
    looked at and the GPU's cell budget."""
    from . import autosize
    from .solve import settings
    try:
        base = settings(proj, resolve=False)
        a = autosize.choose(proj, settings={k: v for k, v in base.items() if k != "cell_mm"})
    except Exception as e:                    # noqa: BLE001  (the grid itself is still shown)
        return dict(error=str(e))
    feats = [dict(ref=f["ref"], kind=f["kind"], width_mm=f["width_mm"], cell_mm=round(f["cell_mm"], 4), why=f["why"])
             for f in a["features"]]
    return dict(on=bool(s.get("auto")), cell_mm=a["cell_mm"], wanted_mm=a["wanted_mm"], why=a["why"],
                cells=a["cells"], max_cells=a["max_cells"], max_cells_why=a["max_cells_why"],
                coarsened=a["coarsened"], over_budget=a["over_budget"], features=feats, rule=a["rule"],
                driver=(a.get("driver") or {}).get("ref"))


def describe(proj: dict) -> dict:
    """Grid lines, levels, parts and sizes (JSON)."""
    G = build(proj)
    r = lambda a: [round(float(v), 4) for v in a]
    return dict(xf=r(G["xf"]), yf=r(G["yf"]), zf=r(G["zf"]), levels=G["levels"], parts=G["parts"],
                stats=G["stats"], settings=G["settings"], classes=CLASSES, via_types=G["via_types"],
                frame=G["frame"], auto=G.get("auto"), air=G.get("air"), obstacles=G.get("obstacles") or [],
                key=G["key"], board_stamp=_board_stamp(proj))


def _board_stamp(proj: dict) -> str:
    from .. import project as P
    return P.board_stamp(proj)


def stamp(proj: dict) -> dict:
    """What the grid on show would need to be current (cheap: no grid is made): its key and the
    board file's stamp (the browser fetches the board again when that changed)."""
    return dict(key=key(proj), board_stamp=_board_stamp(proj))


def plane(proj: dict, ax: str, idx: int, grid_key: str | None = None) -> dict:
    """Cell classes on one plane of cells: ax "z" -> [ny, nx] at cell row k;
    "y" -> [nz, nx] at row j; "x" -> [nz, ny] at column i. Base64 uint8,
    row-major, first row at the lowest y / z. grid_key: the key of the grid the browser
    shows (describe); if the project or the board file has changed since, no plane but
    dict(stale=True, key=...): the browser fetches the grid again."""
    if grid_key is not None:
        k_ = key(proj)
        if k_ != grid_key:
            return dict(stale=True, key=k_)
    G = build(proj)
    c = G["cls"]
    n = {"z": c.shape[0], "y": c.shape[1], "x": c.shape[2]}[ax]
    idx = int(min(max(idx, 0), n - 1))
    a = c[idx] if ax == "z" else c[:, idx, :] if ax == "y" else c[:, :, idx]
    a = np.ascontiguousarray(a)
    return dict(ax=ax, index=idx, rows=a.shape[0], cols=a.shape[1],
                data=base64.b64encode(a.tobytes()).decode())
