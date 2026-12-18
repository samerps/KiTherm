"""The board's own case mesh cut into tiles, and the summaries of a case."""
from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np

from .. import airflow as A, mesh_io
from .box import inlet_speed


# ------------------------------------------------------------------ phase 3: the loop on the board's own mesh
def _read_case_mesh(mesh_dir: Path) -> tuple[dict, str]:
    """The case's mesh (npz of the own solver, or Elmer's text files) as
    arrays: X (mm), bulk, bnd (0-based), bnd_id, parents (1-based), names."""
    mesh_dir = Path(mesh_dir)
    if (mesh_dir / "mesh.npz").exists():
        return mesh_io.load_npz(mesh_dir / "mesh.npz"), "npz"
    from ..elmer import read_names

    def ints(f, ncol):
        return np.array((mesh_dir / f).read_text().split(), dtype=np.float64 if f == "mesh.nodes" else np.int64)\
            .reshape(-1, ncol)
    nodes = ints("mesh.nodes", 5)
    el = ints("mesh.elements", 7)
    bd = ints("mesh.boundary", 8)
    bodies, bcs = read_names(mesh_dir)
    return dict(X=nodes[:, 2:5], bulk=el[:, 3:7] - 1, body=el[:, 1], bnd=bd[:, 5:8] - 1, bnd_id=bd[:, 1],
                parents=bd[:, 2:4], bodies=bodies, boundaries=bcs, _rows=bd), "text"


def _atomic_write(path: Path, text: str):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)                     # the case's files may be hard links to the shared mesh


def tile_mask_r(proj: dict, bt: dict, mask_op: dict | None) -> dict:
    """The solder mask's t/k (m2K/W) for each board tile on a masked board
    face, with the mask read from the board (mask.mode "board"): the same
    faces elmer.bc_parts puts the mask on (top/bottom copper and laminate, not
    their "_open" openings, part bodies or edges). {} without a mask."""
    from .. import mask as _mask
    if _mask.mode(proj) != "board":
        return {}
    r = {}
    for t, rec in bt.items():
        side = _mask.SPLIT.get(rec[1])
        if side:
            r[t] = _mask.mask_resistance(proj, side, mask_op)
    return r


def tile_case_mesh(case_dir: Path, meta: dict, tile: float, groups: list[str]) -> dict:
    """Split the board case's boundary groups `groups` into tiles, named as
    the air's (bt_/bb_/be_i_j on the grid, p_<REF>_<dir> by the outward
    normal) plus "@<group>", so each keeps its own emissivity. Rewrites the
    case mesh's boundary ids and names (atomically). Returns {board tile:
    (air tile, original group, area mm2, centroid)}."""
    mesh_dir = Path(case_dir) / "mesh"
    m, fmt = _read_case_mesh(mesh_dir)
    inv = {v: k for k, v in m["boundaries"].items()}
    names = np.array([inv.get(int(i), "?") for i in m["bnd_id"]], dtype=object)
    sel = np.isin(names, groups)
    P = m["X"][m["bnd"][sel]]
    c = P.mean(axis=1)
    nrm = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    area = 0.5 * np.linalg.norm(nrm, axis=1)
    nrm /= np.maximum(2 * area, 1e-300)[:, None]
    par = m["bulk"][m["parents"][sel, 0] - 1]                 # the solid element each face bounds
    opp = np.array([[n for n in p if n not in t][0] for p, t in zip(par, m["bnd"][sel])])
    flip = np.einsum("ij,ij->i", nrm, c - m["X"][opp]) < 0
    nrm[flip] *= -1
    g = names[sel].astype(str)
    ox, oy = meta["board_bbox"][0], meta["board_bbox"][1]
    i, j = A.grid_tile(c, tile, (ox, oy))
    grid = np.array([f"{x:03d}_{y:03d}" for x, y in zip(i, j)], dtype=object)
    air = np.full(len(g), "", dtype=object)
    air[np.char.startswith(g, "top")] = "bt_" + grid[np.char.startswith(g, "top")]
    air[np.char.startswith(g, "bottom")] = "bb_" + grid[np.char.startswith(g, "bottom")]
    air[np.char.startswith(g, "edges")] = "be_" + grid[np.char.startswith(g, "edges")]
    for r in sorted((b["ref"] for b in meta["parts"]), key=len, reverse=True):
        s = np.char.startswith(g, f"src_{r}_") & (air == "")
        if s.any():
            nz = nrm[s, 2]
            d = np.where(nz > 0.7, "top", np.where(nz < -0.7, "bottom",
                         np.where(np.abs(nrm[s, 0]) >= np.abs(nrm[s, 1]), np.where(nrm[s, 0] > 0, "+x", "-x"),
                                  np.where(nrm[s, 1] > 0, "+y", "-y"))))
            air[s] = np.array([f"p_{r}_{x}" for x in d], dtype=object)
    left = air == ""
    if left.any():                                            # any other exposed group: by position
        air[left] = "bt_" + grid[left]
    board = np.array([f"{a}@{gg}" for a, gg in zip(air, g)], dtype=object)
    # new boundary ids: keep the others, append the tiles
    keep = {k: v for k, v in m["boundaries"].items() if k not in set(groups)}
    nxt = max(m["boundaries"].values()) + 1
    tiles = sorted(set(board.tolist()))
    ids = dict(keep, **{t: nxt + k for k, t in enumerate(tiles)})
    new_id = m["bnd_id"].copy()
    new_id[sel] = np.array([ids[t] for t in board], np.int64)
    out = {}
    for t in tiles:
        s = board == t
        out[t] = (t.split("@")[0], t.split("@")[1], float(area[s].sum()),
                  (c[s] * area[s, None]).sum(axis=0) / area[s].sum())
    # the solve saved each boundary triangle's surface id (boundary.npz), which
    # results.Case prefers over the mesh: replace it with the tiled ids, or the
    # tiles would read as their original groups
    np.savez_compressed(Path(case_dir) / "boundary.npz", surface=new_id.astype(np.int32))
    if fmt == "npz":
        m2 = dict(m, bnd_id=new_id, boundaries=ids)
        mesh_io.save_npz(m2, mesh_dir / "mesh.npz")
        mesh_io.write_names(m2, mesh_dir)
    else:
        rows = m["_rows"].copy()
        rows[:, 1] = new_id
        _atomic_write(mesh_dir / "mesh.boundary", "\n".join(" ".join(map(str, r)) for r in rows) + "\n")
        L = ["! ----- names for bodies -----"] + [f"$ {k} = {v}" for k, v in m["bodies"].items()]
        L += ["! ----- names for boundaries -----"] + [f"$ {k} = {v}" for k, v in ids.items()]
        _atomic_write(mesh_dir / "mesh.names", "\n".join(L) + "\n")
    return out


TILE_GROUPS = {"bt": "board top", "bb": "board bottom", "be": "board edges"}


def tile_group(name: str) -> str:
    """The face a tile belongs to: board top / bottom / edges, or the part
    (p_<REF>_<face> -> <REF>). Board tiles in the board mesh are named
    <air tile>@<group>."""
    a = name.split("@")[0]
    pre = a.split("_")[0]
    if pre == "p":
        return a[2:].rsplit("_", 1)[0]
    return TILE_GROUPS.get(pre, a)


def finite(o):
    """o with inf / NaN as None (JSON for the browser: the first round's
    Tmax change is inf, which JSON.parse rejects)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [finite(v) for v in o]
    return o


def case_summary(summary: dict, st: dict, meta: dict) -> dict:
    """The loop's summary as stored with the case (<case>/airflow.json): no
    per-tile data, the heat into the air per face, the outlet air rise."""
    box = meta["box"]
    ax = meta["axis"]
    o = 1 - ax
    U = inlet_speed(st, box)
    inlet_area = (box[o + 3] - box[o]) * (box[5] - box[2]) * 1e-6        # m2
    Q = U * inlet_area
    q_out = summary.get("air_heat_out_W")
    rise = (q_out / (A.AIR["rho"] * A.AIR["cp"] * Q)) if q_out is not None and Q > 0 else None
    by = {}
    for t, q in (summary.get("q_tiles") or {}).items():
        g = tile_group(t)
        by[g] = by.get(g, 0.0) + float(q)
    hist = [{k: v for k, v in h.items() if not k.startswith("Tmax_")} for h in summary.get("history") or []]
    return finite(dict(settings=dict(inlet=st["inlet"], speed_m_s=U, cfm=st.get("cfm"), T_in_C=float(st["T_in"]),
                              walls=st["walls"], tile_mm=st["tile_mm"], buoyancy=bool(st.get("buoyancy")),
                              gravity=list(st.get("_gravity") or (0, 0, -1))),
                box_mm=list(box), volume_flow_m3_s=Q, outlet_rise_K=rise, L_mm=float(meta.get("L") or 0.0),
                converged=summary["converged"], rounds=summary["rounds"], history=hist,
                engine=summary.get("engine"), air_solver=summary.get("air_solver"),
                flow=summary.get("flow"), times=summary.get("times"),
                air_heat_in_W=summary.get("air_heat_in_W"), air_heat_out_W=q_out,
                power_in_W=summary.get("power_in_W"), heat_to_air_W=by, tiles=summary.get("tiles"),
                mask=summary.get("mask"), key=meta["key"]))


def covered_tiles(bt: dict, meta: dict, have_air=None) -> set:
    """Board tiles the air cannot reach: centroid under an obstacle's
    footprint, on its side of the board, and (when have_air is given) no air
    tile of that name (partly covered tiles keep theirs; the area scaling
    then accounts for the cover)."""
    obs = meta.get("obstacles") or []
    if not obs:
        return set()
    t = float(meta["thickness"])
    out = set()
    for name, (a, g, A_, c) in bt.items():
        if have_air is not None and a in have_air:
            continue
        for b in obs:
            x0, y0, z0, x1, y1, z1 = b["box"]
            top = z0 >= t - 1e-6
            if x0 <= c[0] <= x1 and y0 <= c[1] <= y1 and ((top and c[2] > t - 0.05) or (not top and c[2] < 0.05)):
                out.add(name)
                break
    return out
