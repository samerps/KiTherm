"""The geometry cache: the merged geometry saved as geometry.brep plus
geometry.json, and read back for a build with the same geometry key.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def _volume_signatures(gmsh, tags):
    """[centroid x, y, z, volume, bbox x0, y0, z0, x1, y1, z1] per volume."""
    occ = gmsh.model.occ
    return [[*occ.getCenterOfMass(3, t), occ.getMass(3, t), *occ.getBoundingBox(3, t)] for t in tags]


def _save_geometry(gmsh, out: Path, key: str, owner: dict, kinds: dict, sources_meta, via_meta, log):
    """Write the merged geometry (geometry.brep) and what each volume is
    (geometry.json), so a build that changes only mesh sizes skips the board
    construction and the fragment. Each volume is matched again by its
    centroid, volume and box on reading: tags are not kept by a BREP file."""
    try:
        tags = sorted(owner)
        sig = _volume_signatures(gmsh, tags)
        (out / "geometry.json").unlink(missing_ok=True)
        gmsh.write(str(out / "geometry.brep"))
        (out / "geometry.json").write_text(json.dumps(dict(
            key=key, vols=[s_ + [owner[t]] for s_, t in zip(sig, tags)], kinds=kinds, sources=sources_meta,
            vias=via_meta)))
    except Exception as e:     # noqa: BLE001  (a cache only)
        log(f"note: geometry cache not written ({e})")


def _load_geometry(gmsh, out: Path, key: str, log):
    """The cached merged geometry, if it was made from the same inputs:
    -> (owner, kinds, sources_meta, via_meta), or None (then build as usual)."""
    import numpy as np
    try:
        meta = json.loads((out / "geometry.json").read_text())
    except (OSError, ValueError):
        return None
    if meta.get("key") != key or not (out / "geometry.brep").exists():
        return None
    try:
        gmsh.model.occ.importShapes(str(out / "geometry.brep"))
        gmsh.model.occ.synchronize()
        vols = [t for _, t in gmsh.model.getEntities(3)]
        S = np.array([v[:10] for v in meta["vols"]], dtype=float)
        if len(vols) != len(S):
            raise ValueError(f"{len(vols)} volumes in the file, {len(S)} expected")
        used = np.zeros(len(S), dtype=bool)
        owner = {}
        for t, sig in zip(vols, _volume_signatures(gmsh, vols)):
            g = np.array(sig)
            ok = (~used) & (np.abs(S[:, :3] - g[:3]).max(axis=1) < 1e-5) \
                & (np.abs(S[:, 3] - g[3]) <= 1e-6 * max(g[3], 1e-9) + 1e-12) \
                & (np.abs(S[:, 4:] - g[4:]).max(axis=1) < 1e-3)
            idx = np.nonzero(ok)[0]
            if not len(idx):
                raise ValueError(f"volume {t} matches nothing in the cache")
            used[idx[0]] = True
            owner[t] = meta["vols"][idx[0]][10]
        return owner, meta["kinds"], meta["sources"], meta["vias"]
    except Exception as e:     # noqa: BLE001
        log(f"note: cached geometry not usable ({e}); building it again")
        gmsh.clear()
        gmsh.model.add("board")
        gmsh.option.setNumber("Geometry.ToleranceBoolean", float(os.environ.get("KT_TOL", "0")))
        return None
