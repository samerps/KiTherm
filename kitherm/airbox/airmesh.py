"""The air box's own mesh (Gmsh): the board and parts as holes in the air,
its tiles, its key.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from .. import mesh_io
from .box import board_shape, domain, flow_axis, part_boxes
from .config import AIRBOX_VERSION


def mesh_key(model: dict, st: dict) -> str:
    """The air mesh depends only on what the air sees: the board's outline,
    thickness and region, the parts' boxes, and the airflow settings (not the
    copper, vias or materials: boards that differ only inside share one air
    mesh and one flow)."""
    outer, holes, region = board_shape(model)
    rnd = lambda v: round(float(v), 4)      # noqa: E731
    geom = dict(outer=[(rnd(x), rnd(y)) for x, y in outer], holes=[[(rnd(x), rnd(y)) for x, y in h] for h in holes],
                region=[rnd(x) for x in region] if region else None, t=rnd(model["thickness"]),
                parts=[(b["ref"], [rnd(x) for x in b["box"]]) for b in part_boxes(model)])
    keys = dict(v=AIRBOX_VERSION, geom=geom, inlet=st["inlet"], walls=st["walls"],
                margins=st["margins"], mesh=st["mesh"])
    if st.get("_obstacles"):
        keys["obstacles"] = [(b["ref"], [rnd(x) for x in b["box"]]) for b in st["_obstacles"]]
        keys["obstacle_mesh"] = 2           # 2: the near size on obstacles (1 used the 0.2 mm surface cells)
    if st.get("buoyancy"):                  # a larger box (domain); gravity sets it
        keys["buoyancy"] = list(st.get("_gravity") or (0, 0, -1))
    return hashlib.sha1(json.dumps(keys, sort_keys=True).encode()).hexdigest()[:12]


def _poly_face(occ, loop, z):
    pts = [occ.addPoint(x, y, z) for x, y in loop]
    lines = [occ.addLine(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    return occ.addPlaneSurface([occ.addCurveLoop(lines)])


def build_air(model: dict, st: dict, out: Path, log=print) -> tuple[dict, dict]:
    """The air mesh (mesh_io.to_elmer dict) and its meta (groups, box, parts,
    flow axis). Cached in out/<key>/."""
    from ..gmsh_loader import import_gmsh
    gmsh = import_gmsh()
    key = mesh_key(model, st)
    d = Path(out) / key
    if (d / "mesh.npz").exists() and (d / "meta.json").exists():
        log(f"air mesh: cached ({d.name})")
        return mesh_io.load_npz(d / "mesh.npz"), json.loads((d / "meta.json").read_text())
    d.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    t = float(model["thickness"])
    boxes = part_boxes(model)
    box, bbx, L, W = domain(model, st, boxes)
    outer, holes, region = board_shape(model)
    ax, sg = flow_axis(st)
    ms = st["mesh"]
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("air")
        occ = gmsh.model.occ
        slab = occ.extrude([(2, _poly_face(occ, outer, 0.0))], 0, 0, t)
        slab = [x for x in slab if x[0] == 3]
        if holes:
            cut = []
            for h in holes:
                cut += [x for x in occ.extrude([(2, _poly_face(occ, h, -1.0))], 0, 0, t + 2) if x[0] == 3]
            slab, _ = occ.cut(slab, cut)
        if region:
            rb = occ.addBox(region[0], region[1], -1.0, region[2] - region[0], region[3] - region[1], t + 2)
            slab, _ = occ.intersect(slab, [(3, rb)])
        solids = list(slab)
        obst = list(st.get("_obstacles") or [])
        for b in boxes + obst:
            x0, y0, z0, x1, y1, z1 = b["box"]
            solids.append((3, occ.addBox(x0, y0, z0, x1 - x0, y1 - y0, z1 - z0)))
        air_box = occ.addBox(box[0], box[1], box[2], box[3] - box[0], box[4] - box[1], box[5] - box[2])
        air, _ = occ.cut([(3, air_box)], solids)
        occ.synchronize()
        vols = [tg for dm, tg in air if dm == 3]
        if len(vols) != 1:
            log(f"air mesh: {len(vols)} air volumes (expected 1); a part may cut the air in two")
        faces = sorted({tg for _, tg in gmsh.model.getBoundary([(3, v) for v in vols], oriented=False)})
        groups: dict[str, list] = {}
        names = {0: ("x0", "x1"), 1: ("y0", "y1"), 2: ("bottom", "top")}
        tol = 1e-6
        for f in faces:
            bb = gmsh.model.getBoundingBox(2, f)
            g = None
            for k in range(3):
                if abs(bb[k] - box[k]) < tol and abs(bb[k + 3] - box[k]) < tol:
                    g = names[k][0]
                elif abs(bb[k] - box[k + 3]) < tol and abs(bb[k + 3] - box[k + 3]) < tol:
                    g = names[k][1]
            if g is None:
                for b in obst:
                    x0, y0, z0, x1, y1, z1 = b["box"]
                    if x0 - tol <= bb[0] and bb[3] <= x1 + tol and y0 - tol <= bb[1] and bb[4] <= y1 + tol \
                            and z0 - tol <= bb[2] and bb[5] <= z1 + tol and not (abs(bb[2] - bb[5]) < tol and
                                                                               abs(bb[2] - (t if z0 >= t - tol else 0.0)) < tol):
                        g = f"obst_{b['ref']}"
                        break
                for b in ([] if g else boxes):
                    x0, y0, z0, x1, y1, z1 = b["box"]
                    if x0 - tol <= bb[0] and bb[3] <= x1 + tol and y0 - tol <= bb[1] and bb[4] <= y1 + tol \
                            and z0 - tol <= bb[2] and bb[5] <= z1 + tol:
                        g = f"part_{b['ref']}"
                        break
                if g is None:
                    if abs(bb[2] - t) < tol and abs(bb[5] - t) < tol:
                        g = "board_top"
                    elif abs(bb[2]) < tol and abs(bb[5]) < tol:
                        g = "board_bottom"
                    else:
                        g = "board_edge"
            groups.setdefault(g, []).append(f)
        # inlet / outlet / walls by the flow axis
        lo, hi = names[ax]
        inlet, outlet = (lo, hi) if sg > 0 else (hi, lo)
        rename = {inlet: "inlet", outlet: "outlet"}
        groups = {rename.get(k, k): v for k, v in groups.items()}
        gmsh.model.addPhysicalGroup(3, vols, name="air")
        for k, v in groups.items():
            gmsh.model.addPhysicalGroup(2, v, name=k)
        # sizes: near at the board, finer at the parts, surface cells, wakes
        # obstacles take no heat: the near size bends the flow around them; the
        # finer part size and the 0.2 mm surface cells are for the heat sources
        # (with them on the obstacles the 4-layer buck DC-DC board's air went from 0.86 to 2.3 M tets)
        solid_faces = [f for k, v in groups.items() if k.startswith(("board_", "part_", "obst_")) for f in v]
        part_faces = [f for k, v in groups.items() if k.startswith("part_") for f in v]
        fld = gmsh.model.mesh.field
        fields = []

        def thresh(faces_, smin, smax, d0, d1, stop=False):
            fd = fld.add("Distance")
            fld.setNumbers(fd, "SurfacesList", faces_)
            fld.setNumber(fd, "Sampling", 200)
            th = fld.add("Threshold")
            for kk, vv in dict(InField=fd, SizeMin=smin, SizeMax=smax, DistMin=d0, DistMax=d1,
                               StopAtDistMax=1 if stop else 0).items():
                fld.setNumber(th, kk, vv)
            return th
        fields.append(thresh(solid_faces, ms["near"], ms["far"], 1.5, 15.0))
        if part_faces and ms["part"] < ms["near"]:
            fields.append(thresh(part_faces, ms["part"], ms["far"], 1.0, 12.0))
        if ms.get("wall") and part_faces:
            fields.append(thresh(part_faces, ms["wall"], ms["near"], ms.get("wall_d", 0.6),
                                 ms.get("wall_d", 0.6) + 2.0, stop=True))     # only near the faces
        for b in boxes + obst:                # the wake behind each part and obstacle (near size)
            x0, y0, z0, x1, y1, z1 = b["box"]
            bxf = fld.add("Box")
            lo_, hi_ = [x0, y0, z0], [x1, y1, z1]
            lng = max(15.0, 3 * (z1 - z0))
            if sg > 0:
                hi_[ax] += lng
            else:
                lo_[ax] -= lng
            lo_[1 - ax] -= 2
            hi_[1 - ax] += 2
            hi_[2] += 3
            for kk, vv in dict(VIn=1.5 * ms["near"], VOut=ms["far"], XMin=lo_[0], XMax=hi_[0], YMin=lo_[1],
                               YMax=hi_[1], ZMin=lo_[2], ZMax=hi_[2], Thickness=5).items():
                fld.setNumber(bxf, kk, vv)
            fields.append(bxf)
        mn = fld.add("Min")
        fld.setNumbers(mn, "FieldsList", fields)
        fld.setAsBackgroundMesh(mn)
        for o_, v_ in (("Mesh.MeshSizeExtendFromBoundary", 0), ("Mesh.MeshSizeFromPoints", 0),
                       ("Mesh.MeshSizeFromCurvature", 0), ("Mesh.MeshSizeMax", ms["far"]),
                       ("Mesh.MshFileVersion", 2.2), ("Mesh.Binary", 0)):
            gmsh.option.setNumber(o_, v_)
        gmsh.model.mesh.generate(3)
        gmsh.model.mesh.optimize("Netgen")
        gmsh.write(str(d / "air.msh"))
    finally:
        gmsh.finalize()
    m = mesh_io.to_elmer(mesh_io.read_msh(d / "air.msh"))
    meta = dict(key=key, box=box, board_bbox=bbx, L=L, W=W, thickness=t, parts=boxes, obstacles=obst, axis=ax, sign=sg,
                groups=sorted(m["boundaries"]), mesh_s=round(time.time() - t0, 1),
                nodes=len(m["X"]), tets=len(m["bulk"]))
    mesh_io.save_npz(m, d / "mesh.npz")
    (d / "meta.json").write_text(json.dumps(meta, indent=1))
    log(f"air mesh: {meta['nodes']:,} nodes, {meta['tets']:,} tets ({meta['mesh_s']:.0f} s)")
    return m, meta
