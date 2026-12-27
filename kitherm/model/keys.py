"""Fingerprints of a project's model: geometry_hash (the mesh) and
geometry_key (the merged geometry only, for the geometry cache).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .. import project as P
from ..current import spec
from .solder import fillet_height

# Bump when the geometry code changes, so existing meshes are rebuilt.
MODEL_VERSION = 20          # 12: box-source attach reaches the laminate where no copper lies under it; 13: finer mesh along pad edges; 14: box attach on pads merged in 2D (_pad_attach); 15: region edges moved off copper that would leave a sliver (_clear_region_edges); 16: hole loops of merged pad outlines snapped onto the copper; 17: KiCad copper faces rebuilt without booleans (_kicad_copper); 18: no copper or solder on non-plated holes, KiCad's bottom copper read on its laminate side (plated holes joined to it); 19: isolated via lands kept on the outer layers; 20: components' plated holes in their own groups (via_pth_*, solder fill), solder fillets on the far side of through-hole STEP parts, near-side solder 50 um inside through-hole pads


def geometry_hash(proj: dict, board_file: Path) -> str:
    """Fingerprint of everything the mesh depends on (mesh sizes included)."""
    return _fingerprint(proj, board_file, with_mesh=True)


def geometry_key(proj: dict, board_file: Path) -> str:
    """Fingerprint of the merged geometry only (no mesh sizes): a build whose
    key matches the cached geometry.brep re-meshes it without rebuilding and
    re-merging the board."""
    return _fingerprint(proj, board_file, with_mesh=False)


def _fingerprint(proj: dict, board_file: Path, with_mesh: bool) -> str:
    keys = {k: proj.get(k) for k in ("materials", "geometry", "sources", "mesh")}
    # powers and conductivities do not change the mesh
    keys = json.loads(json.dumps(keys))
    geo_ = keys.get("geometry") or {}
    if (geo_.get("nets") or {}).get("mode", "all") == "all":
        geo_.pop("nets", None)            # "all nets" = no setting: older meshes stay valid
    elif geo_["nets"].get("mode") != "custom":
        geo_["nets"].pop("list", None)    # sources / power follow the heat sources (hashed already)
    if not geo_.get("layer_thickness"):
        geo_.pop("layer_thickness", None)  # no overrides (the Board step writes {}): older meshes stay valid
    geo_.pop("solder_mask", None)          # applied per case on the finished mesh (mask.split_case_mesh)
    geo_.pop("orientation", None)          # only natural-convection h (boundaries)
    for s in keys.get("sources") or []:
        if not with_mesh:
            s.pop("mesh_size", None)
        s.pop("power", None)
        s["body"].pop("k", None)
        s["attach"].pop("k", None)
        s.pop("preset", None)
        bm = s.pop("body_model", None)
        if bm and bm.get("enabled", True) and bm.get("solids"):
            # only what changes the geometry: the file, the split, which
            # solids are left out and the mesh size (not powers, k, materials)
            s["body_model"] = dict(file=bm.get("file") or "", key=bm.get("key") or "", split=bm.get("split") or {},
                                   fill_gap=bm.get("fill_gap", 0.2) if bm.get("fill_gap") is not None else 0.2,
                                   heal=bm.get("heal") or 0, mesh_size=bm.get("mesh_size") or 0,
                                   fillet=fillet_height(bm),
                                   kept=sorted(r["id"] for r in bm["solids"] if r.get("role") in ("source", "conductor")))
            if not with_mesh:
                # a floating solid is kept only if it makes heat (_drop_floating)
                s["body_model"].pop("mesh_size")
                s["body_model"]["powered"] = sorted(r["id"] for r in bm["solids"]
                                                    if r.get("role") == "source" and float(r.get("power") or 0) > 0)
            s.pop("body", None)
    keys.pop("materials", None)
    if not with_mesh:
        keys.pop("mesh", None)
        keys["_geometry_cache"] = 1
    else:
        # surface groups are classified after the cached geometry is loaded:
        # 2 = top split into top_cu / top_bare (meshes rebuild, geometry caches stay)
        keys["_surface_groups"] = 3          # 3: part tops by face direction (_faces_away)

    def norm(v):              # 1 and 1.0 must hash the same (the browser writes 1)
        if isinstance(v, bool) or v is None or isinstance(v, str):
            return v
        if isinstance(v, (int, float)):
            return round(float(v), 9)
        if isinstance(v, dict):
            return {k: norm(x) for k, x in v.items()}
        return [norm(x) for x in v]
    keys["_model_version"] = MODEL_VERSION
    if with_mesh and proj.get("currents") and (proj.get("mesh") or {}).get("track_edges") is not False:
        nets = spec.track_nets(proj, P.load_board(proj))
        if nets:                             # finer along these tracks (sizes._track_edge_fields); the amps don't matter
            keys["_track_edges"] = [1, sorted(nets)]
    if (proj.get("geometry") or {}).get("copper_source", "kicad") == "kicad":
        # the copper comes from kicad-cli when it is there (else the built-in reader)
        from .. import kicad_step
        keys["_kicad_cli"] = kicad_step.version_key()
    keys["_via_sides"] = os.environ.get("KT_VIA_SIDES", "8")
    # the Gmsh nightly (experimental) meshes differently: its meshes are its own
    # (only while it is on, so the fingerprints of everyone else's meshes stay)
    from .. import fetch
    if fetch.gmsh_nightly():
        keys["_gmsh_nightly"] = True
    data = board_file.read_bytes()
    # custom pads are read from their outlines (when on): only boards that have
    # them get a new fingerprint, so other meshes stay valid
    n_custom = len(re.findall(rb'\(pad\s+"[^"]*"\s+\w+\s+custom', data))
    if n_custom and (proj.get("geometry") or {}).get("custom_pads", True):
        keys["_custom_pads"] = n_custom
    h = hashlib.sha1(json.dumps(norm(keys), sort_keys=True).encode())
    h.update(data)
    return h.hexdigest()[:16]
