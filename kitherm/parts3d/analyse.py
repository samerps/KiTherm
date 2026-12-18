"""inspect(): a STEP model analysed in its own Gmsh session (solids, contacts,
suggestions, the viewer's tessellation), cached on disk.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from pathlib import Path

from .find import CACHE, INSPECT_VERSION
from .shapes import colour_groups, colour_name, load_shapes
from .suggestions import suggest
from .touching import contacts


# ---------------------------------------------------------------- inspect (own Gmsh session)
def _cache_name(key: str, split: dict | None, heal: float) -> str:
    s = json.dumps([key, split or {}, heal, INSPECT_VERSION], sort_keys=True)
    return hashlib.sha1(s.encode()).hexdigest()[:20]


def cached_inspect(key: str, split: dict | None = None, heal: float = 0.0) -> dict | None:
    """The cached inspect() result, or None (never starts Gmsh)."""
    name = _cache_name(key, split, heal)
    try:
        return json.loads((CACHE / f"{name}.json").read_text())
    except (OSError, ValueError):
        return None


def inspect(path: Path, key: str, split: dict | None = None, heal: float = 0.0, log=print) -> dict:
    """Rows (solids) with name, colour, volume, bbox, colour groups and a
    coarse surface tessellation; cached in ~/.cache/kicad_thermal/parts."""
    name = _cache_name(key, split, heal)
    fj, fb = CACHE / f"{name}.json", CACHE / f"{name}.bin"
    if fj.exists() and fb.exists():
        return json.loads(fj.read_text())
    from ..gmsh_loader import import_gmsh
    gmsh = import_gmsh()
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.Verbosity", 1)
        gmsh.option.setNumber("Geometry.OCCBoundsUseStl", 1)
        gmsh.model.add("part")
        rows = load_shapes(gmsh, path, split, heal, log)
        occ = gmsh.model.occ
        lo, hi = [math.inf] * 3, [-math.inf] * 3
        for r in rows:
            r["volume"] = sum(occ.getMass(3, v) for v in r["vols"])
            b = [math.inf] * 3 + [-math.inf] * 3
            for v in r["vols"]:
                bb = gmsh.model.getBoundingBox(3, v)
                b = [min(b[k], bb[k]) for k in range(3)] + [max(b[k + 3], bb[k + 3]) for k in range(3)]
            r["bbox"] = [round(x, 5) for x in b]
            lo = [min(lo[k], b[k]) for k in range(3)]
            hi = [max(hi[k], b[k + 3]) for k in range(3)]
            r["faces"] = sum(len(gmsh.model.getBoundary([(3, v)], oriented=False, combined=False)) for v in r["vols"])
            # colour groups of the original solid, for "split by colour"
        solids = {}
        die_host = next((r.get("host") for r in rows if r.get("added") == "die"), None)
        for r in rows:
            # (not the added die / attach, nor the solid the die is cut from: its cavity has no colour)
            if r["split_colour"] is None and len(r["vols"]) == 1 and r.get("src_solid") is not None \
                    and str(r["src_solid"]) not in (split or {}) and r["id"] != die_host:
                g = colour_groups(gmsh, r["vols"][0])
                solids[r["src_solid"]] = [dict(hex=h, rgb=v["rgb"], faces=len(v["faces"]), area=round(v["area"], 4),
                                               name=colour_name(v["rgb"]))
                                          for h, v in sorted(g.items(), key=lambda x: -x[1]["area"])]
        pairs, areas = contacts(gmsh, rows, log)
        # coarse surface mesh for the viewer
        diag = math.dist(lo, hi) or 1.0
        gmsh.option.setNumber("Mesh.MeshSizeMax", diag / 25)
        gmsh.option.setNumber("Mesh.MeshSizeMin", diag / 200)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 10)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        try:
            gmsh.model.mesh.generate(2)
        except Exception as e:      # noqa: BLE001
            log(f"note: surface mesh of {path.name} incomplete ({e})")
        blobs = []
        for r in rows:
            pts, tris, idx = [], [], {}
            for v in r["vols"]:
                for _, f in gmsh.model.getBoundary([(3, v)], oriented=False, combined=False):
                    types, _, nodes = gmsh.model.mesh.getElements(2, f)
                    ntag, xyz, _ = gmsh.model.mesh.getNodes(2, f, includeBoundary=True)
                    loc = {int(t): (xyz[3 * k], xyz[3 * k + 1], xyz[3 * k + 2]) for k, t in enumerate(ntag)}
                    for et, nd in zip(types, nodes):
                        if et != 2:
                            continue
                        for k in range(0, len(nd), 3):
                            tri = []
                            for n in nd[k:k + 3]:
                                n = int(n)
                                if n not in idx:
                                    if n not in loc:
                                        loc[n] = tuple(gmsh.model.mesh.getNode(n)[0])
                                    idx[n] = len(pts)
                                    pts.append(loc[n])
                                tri.append(idx[n])
                            tris.append(tri)
            r["ntri"], r["npts"] = len(tris), len(pts)
            blobs.append(struct.pack(f"<{3 * len(pts)}f", *[c for p in pts for c in p]) +
                         struct.pack(f"<{3 * len(tris)}I", *[i for t in tris for i in t]))
        for r in rows:
            r.pop("vols")
        res = dict(file=str(path), key=key, split=split or {}, rows=rows, solids=solids, conflicts=pairs,
                   areas=[[a, b, (ar if ar != math.inf else -1)] for (a, b), ar in areas.items()],
                   bbox=[round(x, 5) for x in lo + hi], suggest=suggest(rows, pairs), cache=name)
        CACHE.mkdir(parents=True, exist_ok=True)
        fb.write_bytes(b"".join(blobs))
        fj.write_text(json.dumps(res))
        return res
    finally:
        gmsh.finalize()


def mesh_blob(info: dict) -> bytes:
    """Binary payload for the part viewer: uint32 header length, JSON header
    (padded to 4 bytes), then per row float32 xyz (npts*3) + uint32 tris (ntri*3)."""
    data = (CACHE / f"{info['cache']}.bin").read_bytes()
    head = json.dumps(dict(rows=[dict(id=r["id"], npts=r["npts"], ntri=r["ntri"]) for r in info["rows"]],
                           bbox=info["bbox"])).encode()
    head += b" " * (-len(head) % 4)
    return struct.pack("<I", len(head)) + head + data
