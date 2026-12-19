"""A project's part models: part_info for the Part models step, the pads a
part's solids rest on, and the command line (python -m kitherm part-inspect).
"""
from __future__ import annotations

import json
import math
import sys

from .. import kicad, models3d, project as P
from .analyse import _cache_name, inspect
from .find import CACHE, find_model
from .place import apply, board_placement, model_local
from .suggestions import part_family, suggest
from .touching import floating, resolve_conflicts


# ---------------------------------------------------------------- project helpers
def active(src: dict) -> bool:
    bm = src.get("body_model")
    return bool(bm and bm.get("enabled", True) and bm.get("solids"))


class NeedsInspect(Exception):
    """The model has not been read yet (needs a Gmsh session)."""


def is_cached(key: str, split: dict | None, heal: float) -> bool:
    name = _cache_name(key, split, heal)
    return (CACHE / f"{name}.json").exists() and (CACHE / f"{name}.bin").exists()


def part_info(proj: dict, ref: str, override: str | None = None, split: dict | None = None,
              heal: float | None = None, log=print, cached_only: bool = False) -> dict:
    board_file = P.board_path(proj)
    board = P.load_board(proj, board_file)
    fp = board.footprint(ref)
    if fp is None:
        raise KeyError(f"{ref} is not on the board")
    src = next((s for s in proj.get("sources", []) if s["ref"] == ref), {})
    bm = src.get("body_model") or {}
    if override is None:
        override = bm.get("file") or None
    if split is None:
        split = bm.get("split") or {}
    if heal is None:
        heal = float(bm.get("heal", 0.0) or 0.0)
    m = find_model(board, board_file.parent, fp, override)
    out = dict(ref=ref, side=fp.side, path=m["path"], note=m["note"], file=str(m["file"] or ""),
               key=m["key"], model=dict(m["model"]))
    out["model"].pop("path", None)
    if m["file"] is None:
        out["ok"] = False
        return out
    if cached_only and not is_cached(m["key"], split, heal):
        raise NeedsInspect(ref)
    info = inspect(m["file"], m["key"], split, heal, log)
    out["place"] = board_placement(fp, m["model"], 0.0)      # the solder lift is added by the viewer
    # the part on its own, upright as KiCad places it on the footprint (model
    # scale/rotate/offset; y up, z up from the board), for the "Part alone" view
    M, off = model_local(m["model"], "top")
    out["local"] = dict(M=M, off=off)
    # its measured footprint-local box: the heat source's outline
    if info.get("bbox"):
        out["box"] = models3d.place(info["bbox"], m["model"], fp.side)
    # which solids can reach the board: placed bbox bottom within the solder fillet
    lift = float((src.get("attach") or {}).get("t", 0.05)) if src else 0.05
    B = board_placement(fp, m["model"], lift)
    sgn = 1 if fp.side == "top" else -1
    pairs = info.get("conflicts", [])
    areas = {(a, b): (math.inf if ar < 0 else ar) for a, b, ar in info.get("areas", [])}
    roles0 = {k: v["role"] for k, v in suggest(info["rows"]).items()}
    drop_c, _ = resolve_conflicts(pairs, roles0)
    live = [r for r in info["rows"] if r["id"] not in drop_c]
    grounded, hmin, hmax = set(), {}, {}
    for r in info["rows"]:
        b = r["bbox"]
        hs = [apply(B, (x, y, z))[2] * sgn for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])]
        hmin[r["id"]], hmax[r["id"]] = min(hs), max(hs)
        if r in live and min(hs) <= 2 * lift + 0.02:
            grounded.add(r["id"])
    float_ids = floating(live, areas, grounded)
    family = part_family(fp, m["path"] or str(m["file"]))
    ctx = dict(family=family, hmin=hmin, hmax=hmax, reach=2 * lift + 0.02)
    sg = suggest(info["rows"], pairs, float_ids, ctx)
    out["family"] = family
    # does every pad have something to solder to? Use the user's roles when
    # set up, else the suggestions
    roles = {r["id"]: r.get("role") for r in bm.get("solids") or []} or {k: v["role"] for k, v in sg.items()}
    kept = [r for r in live if roles.get(r["id"], sg.get(r["id"], {}).get("role")) in ("source", "conductor")
            and r["id"] not in float_ids]
    fill = float(bm.get("fill_gap", 0.2) if bm.get("fill_gap") is not None else 0.2)
    try:
        pads = pad_contacts(fp, info, B, fp.side, kept, lift, fill,
                            (proj.get("geometry") or {}).get("custom_pads", True))
    except Exception as e:          # noqa: BLE001  (a hint only)
        log(f"note: pad contact check failed ({e})")
        pads = []
    out.update(pads=pads, fill_gap=fill)
    out.update(ok=True, rows=info["rows"], solids=info["solids"], bbox=info["bbox"], floating=float_ids,
               suggest=sg, split=info["split"], cache=info["cache"],
               conflicts=pairs)
    return out


def _row_meshes(info: dict):
    """{row id: (points (n, 3), triangles (m, 3))} from the viewer tessellation."""
    import numpy as np
    data = (CACHE / f"{info['cache']}.bin").read_bytes()
    out, off = {}, 0
    for r in info["rows"]:
        P_ = np.frombuffer(data, "<f4", r["npts"] * 3, off).reshape(-1, 3).astype(float)
        off += r["npts"] * 12
        T_ = np.frombuffer(data, "<u4", r["ntri"] * 3, off).reshape(-1, 3)
        off += r["ntri"] * 12
        out[r["id"]] = (P_, T_)
    return out


def pad_contacts(fp: kicad.Footprint, info: dict, B, side: str, rows_kept, lift: float, fill_gap: float,
                 custom: bool = True):
    """For each pad on the part's side: the lowest kept solid above it (by
    vertical rays at a few points of the pad against the placed viewer
    tessellation). -> [dict(pad, w, h, gap_mm, solid, contact, filled)]"""
    import numpy as np
    layer = "F.Cu" if side == "top" else "B.Cu"
    sgn = 1 if side == "top" else -1
    M = np.array([[B[0], B[1], B[2]], [B[4], B[5], B[6]], [B[8], B[9], B[10]]])
    t = np.array([B[3], B[7], B[11]])
    meshes = _row_meshes(info)
    placed = {}
    for r in rows_kept:
        P_, T_ = meshes.get(r["id"], (None, None))
        if P_ is None or not len(T_):
            continue
        Q = P_ @ M.T + t
        Q[:, 2] *= sgn                                  # height away from the board
        placed[r["id"]] = Q[T_]                         # (m, 3, 3)
    names = {r["id"]: r["name"] for r in rows_kept}
    out = []
    for i, p in enumerate(fp.pads):
        if layer not in p.layers or not kicad.pad_solderable(p):     # a non-plated hole takes no solder
            continue
        polys = [q for q in kicad.pad_polygons(p, custom) if abs(kicad.poly_area(q)) > 1e-6]
        if not polys:                       # no real shape (e.g. a custom pad with its outline not read)
            continue
        samples = []
        for poly in polys:                  # centre and points half-way to the outline, per shape
            cxp = sum(x for x, _ in poly) / len(poly)
            cyp = sum(y for _, y in poly) / len(poly)
            step = max(1, len(poly) // 8)
            samples += [(cxp, cyp)] + [(cxp + 0.5 * (x - cxp), cyp + 0.5 * (y - cyp)) for x, y in poly[::step]]
        xs = [x for q in polys for x, _ in q]
        ys = [y for q in polys for _, y in q]
        cxp, cyp = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        best, who = math.inf, None
        for rid, tri in placed.items():
            a, b_, c = tri[:, 0], tri[:, 1], tri[:, 2]
            d = (b_[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b_[:, 0]) * (a[:, 1] - c[:, 1])
            ok = np.abs(d) > 1e-12
            for sx, sy in samples:
                l1 = ((b_[:, 1] - c[:, 1]) * (sx - c[:, 0]) + (c[:, 0] - b_[:, 0]) * (sy - c[:, 1])) / np.where(ok, d, 1)
                l2 = ((c[:, 1] - a[:, 1]) * (sx - c[:, 0]) + (a[:, 0] - c[:, 0]) * (sy - c[:, 1])) / np.where(ok, d, 1)
                l3 = 1 - l1 - l2
                hit = ok & (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
                if hit.any():
                    z = (l1 * a[:, 2] + l2 * b_[:, 2] + l3 * c[:, 2])[hit].min()
                    if z < best:
                        best, who = float(z), rid
        reach = 2 * lift
        gap = None if best == math.inf else max(0.0, best)
        contact = gap is not None and gap <= reach + 1e-3
        filled = (not contact) and gap is not None and fill_gap > 0 and gap <= reach + fill_gap
        pw, ph = (p.w, p.h) if p.shape != "custom" else (max(xs) - min(xs), max(ys) - min(ys))
        out.append(dict(pad=p.number, i=i, x=round(cxp if p.shape == "custom" else p.x, 4),
                        y=round(cyp if p.shape == "custom" else p.y, 4), w=round(pw, 3), h=round(ph, 3),
                        area=round(sum(abs(kicad.poly_area(q)) for q in polys), 3),
                        gap_mm=None if gap is None else round(gap, 4), solid=names.get(who), solid_id=who,
                        contact=contact, filled=filled, reach_mm=round(reach, 4)))
    return out


def main(argv=None):
    """python -m kitherm part-inspect project.thermal.json REF [--file F] [--split JSON] [--heal T]"""
    import argparse
    ap = argparse.ArgumentParser(prog="kitherm part-inspect")
    ap.add_argument("project")
    ap.add_argument("ref")
    ap.add_argument("--file")
    ap.add_argument("--split")
    ap.add_argument("--heal", type=float)
    a = ap.parse_args(argv)
    proj = P.load(a.project)
    try:
        r = part_info(proj, a.ref, a.file, json.loads(a.split) if a.split else None, a.heal,
                      log=lambda s: print(s, file=sys.stderr))
    except ValueError as e:         # a model or die that cannot be built: the message is for the user
        print(str(e), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(r))
