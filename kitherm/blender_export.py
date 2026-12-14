"""Export the mesh (and optionally a solved temperature field) for the Blender
GPU viewer in kitherm/blender/.

    python -m kitherm blender-export project.thermal.json [--case NAME]

Writes <output>/blender/view.npz (compressed numpy arrays):

  nodes (n, 3) float32, mm, model frame (centred on the board/region, y up)
  tets (m, 4) int32, tet_body (m,) int16      body index into body_names
  body_names, body_kinds (copper / dielectric / via / attach / source)
  tris (k, 3) int32, tri_group (k,) int16     boundary triangles, index into group_names
  group_names
  level_names, level_types, level_z (L, 2)    stack-up layers, z from the board bottom (mm)
  vias (v, 5) float32                         x, y (model frame), drill, z0, z1 (mm)
  T (n,) float32, T_case                      node temperature in C (if a case is solved)
  frame (2,)                                  board coordinates of the model origin (cx, cy)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import project as P
from .preview import MeshPreview, read_msh


def _kind(name: str) -> str:
    for pre, k in (("cu_", "copper"), ("via_", "via"), ("att_", "attach"), ("src_", "source"), ("diel_", "dielectric")):
        if name.startswith(pre):
            return k
    return "dielectric"


def _case_temps(c, xyz_model):
    """A case's temperature at the current mesh's nodes (model coordinates):
    node for node when the case was solved on this mesh, else interpolated
    (a case solved before the mesh was rebuilt)."""
    from .results import _match_nodes
    m2v = _match_nodes(xyz_model, c.X)
    T = np.full(len(xyz_model), np.nan)
    ok = m2v >= 0
    T[ok] = c.temp[m2v[ok]]
    if (~ok).any():
        bx, by = c.to_board(xyz_model[~ok, 0], xyz_model[~ok, 1])
        T[~ok] = c.probe(np.stack([bx, by, xyz_model[~ok, 2]], axis=1))
    return T


def export(proj: dict, case: str | None = None, log=print) -> Path:
    out = P.output_dir(proj)
    from .voxel.case import is_voxel
    cname = P.safe(case or proj.get("case") or "baseline")
    if is_voxel(out / cname) or P.method(proj) == "voxel":      # a voxel case: its grid, as tetrahedra
        from .voxel.blender import export as vexport
        if not is_voxel(out / cname):
            raise FileNotFoundError(f"no voxel case '{cname}' yet: solve it first")
        return vexport(proj, cname, log=log)
    if not (out / "model.msh").exists():
        raise FileNotFoundError("no mesh yet: build the mesh first")
    info = json.loads((out / "model.json").read_text())
    log("reading the mesh ...")
    names, xyz, tri, tag, tet, ttag = read_msh(out / "model.msh", tets=True)
    used = np.unique(np.concatenate([tet.reshape(-1), tri.reshape(-1)]))
    remap = np.full(int(used.max()) + 1, -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    nodes = xyz[used].astype(np.float32)
    bodies = sorted({int(t) for t in np.unique(ttag)})
    bname = [names.get(b, (3, f"body_{b}"))[1] for b in bodies]
    bidx = {b: i for i, b in enumerate(bodies)}
    groups = sorted({int(t) for t in np.unique(tag)})
    gname = [names.get(g, (2, f"surface_{g}"))[1] for g in groups]
    gidx = {g: i for i, g in enumerate(groups)}
    lev = info.get("levels", [])
    vias = MeshPreview(out).vias()
    cx, cy = info["frame"]["cx"], info["frame"]["cy"]
    vloc = np.stack([vias[:, 0] - cx, cy - vias[:, 1], vias[:, 2], vias[:, 3], vias[:, 4]], axis=1) if len(vias) else np.zeros((0, 5))
    data = dict(
        nodes=nodes, tets=remap[tet].astype(np.int32), tet_body=np.array([bidx[int(t)] for t in ttag], dtype=np.int16),
        body_names=np.array(bname), body_kinds=np.array([_kind(n) for n in bname]),
        tris=remap[tri].astype(np.int32), tri_group=np.array([gidx[int(t)] for t in tag], dtype=np.int16),
        group_names=np.array(gname),
        level_names=np.array([l["name"] for l in lev]), level_types=np.array([l["type"] for l in lev]),
        level_z=np.array([[l["z0"], l["z1"]] for l in lev], dtype=np.float32).reshape(-1, 2),
        vias=vloc.astype(np.float32), frame=np.array([cx, cy], dtype=np.float64),
    )
    case = case or proj.get("case")
    if case and (out / P.safe(case)).exists():
        try:
            from .results import Case
            c = Case(out, P.safe(case))
            T = _case_temps(c, nodes.astype(float)).astype(np.float32)
            data["T"] = T
            data["T_case"] = np.array(P.safe(case))
            log(f"temperatures from case '{case}': {np.nanmin(T):.2f} .. {np.nanmax(T):.2f} C")
        except Exception as e:      # noqa: BLE001  (the mesh alone is still useful)
            log(f"note: no temperatures exported ({e})")
    f = out / "blender" / "view.npz"
    f.parent.mkdir(exist_ok=True)
    np.savez_compressed(f, **data)
    log(f"{len(nodes)} nodes, {len(tet)} tetrahedra, {len(tri)} boundary triangles -> {f} "
        f"({f.stat().st_size / 1e6:.1f} MB)")
    return f


# ---------------------------------------------------------------- coilsim-view/1
FIELDS = ["T|Temperature|°C|1", "qmag|Heat flux magnitude|W/m²|1",
          "Q|Heat source|W/m³|1", "k|Thermal conductivity|W/mK|1"]


def export_coilsim(proj: dict, case: str | None = None, log=print) -> Path:
    """Write <output>/blender/coilsim_view.npz in the generic coilsim-view/1
    format of the author's coil EM Blender viewer: SI units, linear tets,
    "id:name" bodies and boundaries, nodal scalar_<key> and per-tet
    cell_<key> results. A voxel case: kitherm.voxel.blender.export_coilsim."""
    out = P.output_dir(proj)
    from .voxel.case import is_voxel
    cname = P.safe(case or proj.get("case") or "baseline")
    if is_voxel(out / cname) or P.method(proj) == "voxel":      # a voxel case: its grid, as tetrahedra
        from .voxel.blender import export_coilsim as vexport
        if not is_voxel(out / cname):
            raise FileNotFoundError(f"no voxel case '{cname}' yet: solve it first")
        return vexport(proj, cname, log=log)
    if not (out / "model.msh").exists():
        raise FileNotFoundError("no mesh yet: build the mesh first")
    names, xyz, tri, tag, tet, ttag = read_msh(out / "model.msh", tets=True)
    used = np.unique(np.concatenate([tet.reshape(-1), tri.reshape(-1)]))
    remap = np.full(int(used.max()) + 1, -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    nodes_mm = xyz[used]
    T4 = remap[tet]
    # orient every tet positively (some viewers compute quality from signed volume)
    P4 = nodes_mm[T4]
    vol = np.einsum("ij,ij->i", np.cross(P4[:, 1] - P4[:, 0], P4[:, 2] - P4[:, 0]), P4[:, 3] - P4[:, 0])
    neg = vol < 0
    T4[neg] = T4[neg][:, [0, 2, 1, 3]]
    bodies = sorted({int(t) for t in np.unique(ttag)})
    bname = {b: names.get(b, (3, f"body_{b}"))[1] for b in bodies}
    bid = {b: i + 1 for i, b in enumerate(bodies)}            # 1-based body ids
    groups = sorted({int(t) for t in np.unique(tag)})
    gname = {g: names.get(g, (2, f"surface_{g}"))[1] for g in groups}
    gid = {g: i + 1 for i, g in enumerate(groups)}
    tet_body = np.array([bid[int(t)] for t in ttag], dtype=np.int32)
    board = Path(P.board_path(proj)).stem
    data = dict(
        format=np.array("coilsim-view/1"), kind=np.array("thermal"),
        title=np.array(f"{board} (mesh only)"),
        nodes=(nodes_mm * 1e-3).astype(np.float64), tets=T4.astype(np.int32), tet_body=tet_body,
        body_names=np.array([f"{bid[b]}:{bname[b]}" for b in bodies]),
        tris=remap[tri].astype(np.int32), tri_bid=np.array([gid[int(t)] for t in tag], dtype=np.int32),
        boundary_names=np.array([f"{gid[g]}:{gname[g]}" for g in groups]),
    )
    case = case or proj.get("case")
    if case and (out / P.safe(case)).exists():
        from .results import Case
        c = Case(out, P.safe(case))
        T = _case_temps(c, nodes_mm.astype(float))
        meta = c.meta
        k_body = np.array([float(meta["conductivity"].get(bname[b], 0.0)) for b in bodies])
        q_body = np.array([float((meta.get("heat_sources") or {}).get(bname[b], {}).get("q_W_m3", 0.0)) for b in bodies])
        kt = k_body[tet_body - 1]
        # linear-tet gradient (K/mm -> K/m) in msh order
        P4 = nodes_mm[T4]
        D = np.stack([P4[:, 1] - P4[:, 0], P4[:, 2] - P4[:, 0], P4[:, 3] - P4[:, 0]], axis=1)
        tt = T[T4]
        dT = np.stack([tt[:, 1] - tt[:, 0], tt[:, 2] - tt[:, 0], tt[:, 3] - tt[:, 0]], axis=1)
        grad = np.linalg.solve(D, dT[..., None])[..., 0] * 1e3
        data.update(
            title=np.array(f"{board} – {P.safe(case)} (steady state)"),
            scalar_T=T.astype(np.float32),
            cell_qmag=(kt * np.linalg.norm(grad, axis=1)).astype(np.float32),
            cell_Q=q_body[tet_body - 1].astype(np.float32),
            cell_k=kt.astype(np.float32),
            fields=np.array(FIELDS),
        )
        log(f"coilsim-view: T {np.nanmin(T):.2f} .. {np.nanmax(T):.2f} C, case '{case}'")
    else:
        data["fields"] = np.array([], dtype="<U1")
    f = out / "blender" / "coilsim_view.npz"
    f.parent.mkdir(exist_ok=True)
    np.savez_compressed(f, **data)
    log(f"coilsim-view/1: {len(nodes_mm)} nodes, {len(T4)} tets ({int(neg.sum())} reoriented) -> {f} "
        f"({f.stat().st_size / 1e6:.1f} MB)")
    return f
