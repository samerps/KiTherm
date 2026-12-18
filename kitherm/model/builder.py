"""build(): the board model from a project, meshed (model.msh, model.json)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .. import project as P, sysmem
from .cache import _load_geometry
from .construct import _construct
from .frame import _frame
from .keys import geometry_hash, geometry_key
from .meshing import _fix_flat_tets, _mesh, _meshed_volumes
from .parts import _part_size
from .sizes import _size_fields
from .surfaces import _classify_surfaces, _physical_volumes


def build(proj: dict, out_dir: Path | None = None, log=print, mesh_override: dict | None = None,
          size_map: dict | None = None, adapt: dict | None = None, _use_cache: bool = True) -> dict:
    """Build the board model and mesh it. mesh_override replaces the
    project's element sizes (the fingerprint stays the project's: used by
    the adaptive passes); size_map = dict(X, T, h) is a background size field
    on an earlier mesh (nodal sizes, mm), used in place of the board sizes."""
    from ..gmsh_loader import import_gmsh
    gmsh = import_gmsh()

    t_start = time.time()
    _log = log

    def log(msg):                     # prefix every line with the elapsed time
        _log(f"[{time.time() - t_start:6.0f} s] {msg}")
    board_file = P.board_path(proj)
    from .. import fetch as _fetch, gmsh_loader
    if _fetch.gmsh_nightly():                  # the Gmsh nightly (experimental): say which Gmsh meshes
        log(f"Gmsh {gmsh.__version__} from {gmsh_loader.source().get('source') or '?'}")
        for n in gmsh_loader.nightly_notes():
            log(n)
    board = P.load_board(proj, board_file)      # with the stack-up thickness overrides
    for w in board.warnings:
        log("warning: " + w)
    out = Path(out_dir) if out_dir else P.output_dir(proj)
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.json").unlink(missing_ok=True)   # never leave a stale model behind
    geo = proj.get("geometry", {})
    mesh = mesh_override or proj["mesh"]
    # "auto (per part)": each heat source's own sizes (P.part_sizes)
    per_part = P.part_sizes(proj, mesh) if mesh.get("per_part") else {}
    if per_part:
        mesh = dict(mesh, _near={r: v["near"] for r, v in per_part.items()})


    # ---- frame -----------------------------------------------------------
    fr = _frame(gmsh, proj, board, board_file, out, geo, mesh, per_part, log, t_start)
    skip_refs, levels, z_top = fr.skip_refs, fr.levels, fr.z_top

    # analyse each STEP part on its own first (own Gmsh session, cached): the
    # board model then reuses how its solids touch
    for src in proj.get("sources", []):
        bm = P.step_model(src)
        fp = board.footprint(src["ref"])
        if not bm or fp is None or src["ref"] in skip_refs:
            continue
        from .. import parts3d
        mm = parts3d.find_model(board, board_file.parent, fp, bm.get("file") or None)
        if mm["file"] is not None:
            t0 = time.time()
            parts3d.inspect(mm["file"], mm["key"], bm.get("split") or {}, float(bm.get("heal") or 0), log=lambda *a: None)
            if time.time() - t0 > 2:
                log(f"{src['ref']}: 3D model analysed in {time.time() - t0:.0f} s")
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 1)
    gmsh.option.setNumber("General.Verbosity", 1 if os.environ.get("KITHERM_QUIET") else 2)
    gmsh.model.add("board")
    # faces closer than 1 um are treated as touching in the booleans, so
    # nearly coincident copper edges become shared faces, not overlaps
    gmsh.option.setNumber("Geometry.ToleranceBoolean", float(os.environ.get("KT_TOL", "0")))

    gkey = geometry_key(proj, board_file)

    def user_size(ref):            # a STEP part's own element size (0 = auto)
        s_ = next((x for x in proj.get("sources", []) if x["ref"] == ref), None)
        bm_ = P.step_model(s_) if s_ else None
        return float(bm_.get("mesh_size") or 0) if bm_ else 0.0

    cache = _load_geometry(gmsh, out, gkey, log) if _use_cache else None
    if cache is not None:
        owner, kinds, sources_meta, via_meta = cache
        part_size = {k: _part_size(kd, user_size(kd["ref"]), mesh) for k, kd in kinds.items()
                     if kd.get("auto_size") is not None}
        log(f"geometry from cache ({len(owner)} volumes): board construction and fragment skipped")
    else:
        cache = _construct(fr, gkey, _use_cache)
        if cache is None:
            return build(proj, out_dir, _log, mesh_override, size_map, adapt, _use_cache=False)
        owner, kinds, sources_meta, via_meta, part_size = cache
    if part_size:
        # tight bounding boxes for curved STEP faces (the default ones are
        # loose). Only now: with this on, affineTransform crashes (Gmsh 4.15).
        gmsh.option.setNumber("Geometry.OCCBoundsUseStl", 1)
    vol_groups, volumes = _physical_volumes(fr, owner, kinds)

    # ---- classify exposed surfaces ----------------------------------------------
    surfaces, edge_loops = _classify_surfaces(fr, owner, kinds, sources_meta)

    # ---- mesh sizes ---------------------------------------------------------------
    _size_fields(fr, owner, kinds, sources_meta, part_size, size_map)
    log(f"geometry ready in {time.time() - t_start:.0f} s; meshing surfaces ...")
    used_algo = _mesh(fr, owner, kinds)

    # flat (zero-volume) tetrahedra sometimes survive where coplanar faces
    # meet; Elmer reports them as 'Degenerate 3D element'. Try harder to
    # remove them, then report what is left.
    _fix_flat_tets(fr, owner, used_algo)

    # volume of each body as meshed: curved STEP faces are approximated by
    # flat facets, so the meshed volume is a little smaller than the CAD one.
    # Heat sources use it, so the power Elmer integrates is exactly P.
    _meshed_volumes(fr, owner, vol_groups, volumes)

    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.option.setNumber("Mesh.Binary", 0)
    gmsh.option.setNumber("Mesh.SaveAll", 0)
    gmsh.write(str(out / "model.msh"))
    ntet = sum(len(t) for t in gmsh.model.mesh.getElements(3)[1])
    if part_size:
        per = {}
        for t, k in owner.items():
            if k in part_size:
                r = kinds[k]["ref"]
                per[r] = per.get(r, 0) + sum(len(x) for x in gmsh.model.mesh.getElements(3, t)[1])
        log("elements in 3D models: " + ", ".join(f"{r} {n}" for r, n in per.items()))
    nnode = len(gmsh.model.mesh.getNodes()[0])
    gmsh.finalize()

    info = dict(
        board=str(board_file), hash=geometry_hash(proj, board_file),
        frame=dict(cx=fr.cx, cy=fr.cy), thickness=z_top, levels=levels,
        top_layer=fr.top_cu, bottom_layer=fr.bot_cu,
        volumes=volumes, surfaces=surfaces, sources=sources_meta,
        nodes=nnode, elements=ntet, mesh={k: v for k, v in mesh.items() if not k.startswith("_")}, region=fr.region,
        part_sizes=per_part or None,
        outline=edge_loops, vias=via_meta, left_out=fr.left_out,
        seconds=round(time.time() - t_start, 1), peak_mem=sysmem.peak_self(),
        adapt=adapt,
    )
    (out / "model.json").write_text(json.dumps(info, indent=1))
    log(f"mesh: {nnode} nodes, {ntet} tetrahedra in {info['seconds']} s, peak memory {sysmem.fmt(info['peak_mem'])} "
        f"-> {out / 'model.msh'}")
    return info
