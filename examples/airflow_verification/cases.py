"""Geometry and meshes for the airflow verification study (mm).

plate: a heated flat plate on the floor of a thin slab of air (slip side
       walls, so the flow is 2D): the air side only, for check A.
block: a heat source on an FR-4 plate in a duct, air and solid in one
       conforming mesh. The coupled run uses it whole; the loop splits it
       into the solid and the air parts (airflow.submesh), so the loop and
       the coupled run see the same elements and differ only by the
       coupling (tiles).
"""
from __future__ import annotations

import sys
from pathlib import Path

import gmsh

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from kitherm import mesh_io  # noqa: E402

# ---- the plate (check A)
PLATE = dict(x0=-20.0, L=60.0, x1=140.0, W=2.0, H=30.0)

# ---- the block on a board (checks B-E). Half model: symmetry plane y = 0.
BOARD = dict(L=50.0, W=50.0, t=1.6)                      # board 50 x 50 x 1.6, leading edge x = 0
BLOCK = dict(x=20.0, l=10.0, w=10.0, h=3.0)              # 10 x 10 x 3 source, x 20..30, centred in y
DUCT = dict(up=50.0, down=100.0, side=25.0, above=20.0, below=10.0)   # plan defaults: 1 L, 2 L, 0.5 W
SOLIDS = {"board": dict(k=(10.0, 10.0, 0.4)),           # FR-4 with copper planes, smeared (in-plane, through)
          "block": dict(k=20.0)}                         # a package with a die
POWER_W = 0.5                                            # in the half model (1 W for the whole block)


def _start(name):
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add(name)


def _finish(path: Path):
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.option.setNumber("Mesh.Binary", 0)
    gmsh.model.mesh.generate(3)
    gmsh.model.mesh.optimize("Netgen")
    path.parent.mkdir(parents=True, exist_ok=True)
    gmsh.write(str(path))
    gmsh.finalize()
    return mesh_io.to_elmer(mesh_io.read_msh(path))


def _faces_at(dim_tags, ax, val, tol=1e-6, within=None):
    out = []
    for d, t in dim_tags:
        bb = gmsh.model.getBoundingBox(d, t)
        if abs(bb[ax] - val) < tol and abs(bb[ax + 3] - val) < tol:
            if within is None or within(bb):
                out.append(t)
    return out


def _size_field(surfaces, near, far, d0, d1, extra=()):
    occ = gmsh.model.mesh.field
    f = occ.add("Distance")
    occ.setNumbers(f, "SurfacesList", surfaces)
    occ.setNumber(f, "Sampling", 200)
    th = occ.add("Threshold")
    occ.setNumber(th, "InField", f)
    occ.setNumber(th, "SizeMin", near)
    occ.setNumber(th, "SizeMax", far)
    occ.setNumber(th, "DistMin", d0)
    occ.setNumber(th, "DistMax", d1)
    fields = [th, *extra]
    mn = occ.add("Min")
    occ.setNumbers(mn, "FieldsList", fields)
    occ.setAsBackgroundMesh(mn)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
    gmsh.option.setNumber("Mesh.MeshSizeMax", far)


def plate(path: Path, near=0.3, far=3.0):
    """Air above a plate x 0..L on the floor. Groups: air; inlet, outlet,
    top, sides, floor (slip), plate."""
    p = PLATE
    _start("plate")
    occ = gmsh.model.occ
    box = occ.addBox(p["x0"], 0, 0, p["x1"] - p["x0"], p["W"], p["H"])
    rect = occ.addRectangle(0, 0, 0, p["L"], p["W"])
    occ.fragment([(3, box)], [(2, rect)])
    occ.synchronize()
    vols = gmsh.model.getEntities(3)
    surfs = gmsh.model.getBoundary(vols, oriented=False)
    S = [(2, t) for _, t in surfs]
    on_plate = lambda bb: bb[0] > -1e-6 and bb[3] < p["L"] + 1e-6
    g = dict(
        inlet=_faces_at(S, 0, p["x0"]), outlet=_faces_at(S, 0, p["x1"]), top=_faces_at(S, 2, p["H"]),
        sides=_faces_at(S, 1, 0.0) + _faces_at(S, 1, p["W"]),
        plate=_faces_at(S, 2, 0.0, within=on_plate),
        floor=_faces_at(S, 2, 0.0, within=lambda bb: not on_plate(bb)))
    gmsh.model.addPhysicalGroup(3, [t for _, t in vols], name="air")
    for k, v in g.items():
        gmsh.model.addPhysicalGroup(2, v, name=k)
    _size_field(g["plate"], near, far, 1.5, 20.0)
    return _finish(path)


PLATE_FLOW = dict(inlet="inlet", outlet="outlet", top="slip-z", sides="slip-y", floor="slip-z", plate="wall")


def block(path: Path, near=0.5, far=4.0, near_block=None, wall=None, duct=None):
    """Board + block + air in one conforming mesh (half model, y >= 0).
    Bodies: air, board, block. Boundaries: inlet, outlet, top, bottom
    (slip), sym (y = 0, slip), side (y = max, slip); the solid's faces to
    the air: board_top, board_bottom, board_edge, block_faces; the
    block-board contact (inside the solid) is not a group.
    wall: surface cells, dict(h=size at the surface, d=distance it holds,
    where="block" | "near" (block + the board within 12 mm of it) | "all"),
    applied in the air only (a Restrict field: the board's inside keeps its
    size; only the solid elements touching the fine faces get smaller).
    duct: the air box's margins (default DUCT; still air needs more room
    above for the plume)."""
    b, k, d = BOARD, BLOCK, dict(DUCT, **(duct or {}))
    _start("block")
    occ = gmsh.model.occ
    x0, x1 = -d["up"], b["L"] + d["down"]
    y1 = b["W"] / 2 + d["side"]
    z0, z1 = -d["below"], b["t"] + d["above"]
    air = occ.addBox(x0, 0, z0, x1 - x0, y1, z1 - z0)
    brd = occ.addBox(0, 0, 0, b["L"], b["W"] / 2, b["t"])
    blk = occ.addBox(k["x"], 0, b["t"], k["l"], k["w"] / 2, k["h"])
    out, m = occ.fragment([(3, air)], [(3, brd), (3, blk)])
    occ.synchronize()
    brd_v = [t for _, t in m[1]]
    blk_v = [t for _, t in m[2]]
    air_v = [t for _, t in m[0] if t not in brd_v + blk_v]
    gmsh.model.addPhysicalGroup(3, air_v, name="air")
    gmsh.model.addPhysicalGroup(3, brd_v, name="board")
    gmsh.model.addPhysicalGroup(3, blk_v, name="block")
    air_b = set(t for _, t in gmsh.model.getBoundary([(3, t) for t in air_v], oriented=False))
    brd_b = set(t for _, t in gmsh.model.getBoundary([(3, t) for t in brd_v], oriented=False))
    blk_b = set(t for _, t in gmsh.model.getBoundary([(3, t) for t in blk_v], oriented=False))
    S = [(2, t) for t in air_b]
    g = dict(inlet=_faces_at(S, 0, x0), outlet=_faces_at(S, 0, x1), top=_faces_at(S, 2, z1),
             bottom=_faces_at(S, 2, z0), side=_faces_at(S, 1, y1))
    sym_all = _faces_at([(2, t) for t in air_b | brd_b | blk_b], 1, 0.0)
    g["sym_air"] = [t for t in sym_all if t in air_b]
    g["sym_solid"] = [t for t in sym_all if t not in air_b]
    iface = (air_b & (brd_b | blk_b)) - set(sym_all)
    g["block_faces"] = sorted(iface & blk_b)
    bb_ = lambda t: gmsh.model.getBoundingBox(2, t)
    rest = sorted(iface - blk_b)
    g["board_top"] = [t for t in rest if abs(bb_(t)[2] - b["t"]) < 1e-6 and abs(bb_(t)[5] - b["t"]) < 1e-6]
    g["board_bottom"] = [t for t in rest if abs(bb_(t)[2]) < 1e-6 and abs(bb_(t)[5]) < 1e-6]
    g["board_edge"] = [t for t in rest if t not in g["board_top"] + g["board_bottom"]]
    for kk, v in g.items():
        if v:
            gmsh.model.addPhysicalGroup(2, v, name=kk)
    solid_faces = g["block_faces"] + g["board_top"] + g["board_bottom"] + g["board_edge"]
    nb = near_block or near
    extra = []
    if nb < near:
        f = gmsh.model.mesh.field.add("Distance")
        gmsh.model.mesh.field.setNumbers(f, "SurfacesList", g["block_faces"])
        th = gmsh.model.mesh.field.add("Threshold")
        for kk, v in dict(InField=f, SizeMin=nb, SizeMax=far, DistMin=1.0, DistMax=12.0).items():
            gmsh.model.mesh.field.setNumber(th, kk, v)
        extra.append(th)
    # the wake behind the block: a box field at the near size x 1.5
    bx = gmsh.model.mesh.field.add("Box")
    for kk, v in dict(VIn=1.5 * near, VOut=far, XMin=k["x"] - 2, XMax=b["L"] + 15, YMin=0, YMax=k["w"] / 2 + 4,
                      ZMin=b["t"], ZMax=b["t"] + k["h"] + 4, Thickness=6).items():
        gmsh.model.mesh.field.setNumber(bx, kk, v)
    extra.append(bx)
    if wall:
        faces = list(g["block_faces"])
        if wall.get("where") == "all":
            faces = solid_faces
        elif wall.get("where") == "near":
            x0, x1 = k["x"] - 12, k["x"] + k["l"] + 12
            y1 = k["w"] / 2 + 12
            for t in g["board_top"]:
                bb = bb_(t)
                if bb[0] < x1 and bb[3] > x0 and bb[1] < y1:
                    faces.append(t)
        fd = gmsh.model.mesh.field.add("Distance")
        gmsh.model.mesh.field.setNumbers(fd, "SurfacesList", faces)
        gmsh.model.mesh.field.setNumber(fd, "Sampling", 300)
        tw = gmsh.model.mesh.field.add("Threshold")
        for kk, v in dict(InField=fd, SizeMin=wall["h"], SizeMax=near, DistMin=wall["d"],
                          DistMax=wall["d"] + wall.get("grow", 2.0), StopAtDistMax=1).items():
            gmsh.model.mesh.field.setNumber(tw, kk, v)
        rs = gmsh.model.mesh.field.add("Restrict")
        gmsh.model.mesh.field.setNumber(rs, "InField", tw)
        gmsh.model.mesh.field.setNumbers(rs, "VolumesList", air_v)
        gmsh.model.mesh.field.setNumbers(rs, "SurfacesList", faces)
        curves = sorted({abs(c) for _, c in gmsh.model.getBoundary([(2, f) for f in faces], combined=False,
                                                                   oriented=False)})
        gmsh.model.mesh.field.setNumbers(rs, "CurvesList", curves)
        extra.append(rs)
    _size_field(solid_faces, near, far, 1.5, 15.0, extra)
    return _finish(path)


BLOCK_FLOW = dict(inlet="inlet", outlet="outlet", top="slip-z", bottom="slip-z", side="slip-y", sym_air="slip-y")
SOLID_GROUPS = ["block_faces", "board_top", "board_bottom", "board_edge"]
SOURCE_BOX = (BLOCK["x"], 0.0, BOARD["t"], BLOCK["x"] + BLOCK["l"], BLOCK["w"] / 2, BOARD["t"] + BLOCK["h"])


# ---- the block without the symmetry plane, in Gmsh's built-in kernel, with an
# optional boundary layer (check I): thin prism layers extruded from the
# solid's faces into the air (geo.extrudeBoundaryLayer), split into tets by
# mesh_io. The symmetry plane is left out because the layers would have to
# end on it; the full model is the same flow, twice the size.
BLOCK_FULL_FLOW = dict(inlet="inlet", outlet="outlet", top="slip-z", bottom="slip-z", side="slip-y")
SOURCE_BOX_FULL = (BLOCK["x"], -BLOCK["w"] / 2, BOARD["t"], BLOCK["x"] + BLOCK["l"], BLOCK["w"] / 2,
                   BOARD["t"] + BLOCK["h"])


def block_full(path: Path, near=0.5, far=4.0, near_block=0.4, bl=None, solids=True):
    """bl: dict(n=layers, h1=first cell (mm), growth) or None. Groups as
    block(): air, board, block; inlet, outlet, top, bottom, side (both y
    walls); board_top, board_bottom, board_edge, block_faces.
    solids=False: the air only. Gmsh's boundary recovery fails ("PLC Error: a
    segment and a facet intersect") when the boundary layer and the solid
    volumes are meshed together, however thin the layer; the loop needs only
    the air with the layer (the board keeps its own mesh, as on a real board)."""
    b, k, d = BOARD, BLOCK, DUCT
    _start("block_full")
    geo = gmsh.model.geo
    T = b["t"]
    W2 = b["W"] / 2
    x0b, x1b, y0b, y1b = k["x"], k["x"] + k["l"], -k["w"] / 2, k["w"] / 2

    def rect(z, x0, x1, y0, y1, s):
        p = [geo.addPoint(x0, y0, z, s), geo.addPoint(x1, y0, z, s), geo.addPoint(x1, y1, z, s),
             geo.addPoint(x0, y1, z, s)]
        return p, [geo.addLine(p[i], p[(i + 1) % 4]) for i in range(4)]

    def sides(lo, hi, vl):
        return [geo.addPlaneSurface([geo.addCurveLoop([lo[i], vl[(i + 1) % 4], -hi[i], -vl[i]])]) for i in range(4)]
    pb, lb = rect(0, 0, b["L"], -W2, W2, near)
    pt, lt = rect(T, 0, b["L"], -W2, W2, near)
    pf, lf = rect(T, x0b, x1b, y0b, y1b, near_block)
    pk, lk = rect(T + k["h"], x0b, x1b, y0b, y1b, near_block)
    vb = [geo.addLine(pb[i], pt[i]) for i in range(4)]
    vk = [geo.addLine(pf[i], pk[i]) for i in range(4)]
    s_bot = geo.addPlaneSurface([geo.addCurveLoop(lb)])
    s_top = geo.addPlaneSurface([geo.addCurveLoop(lt), geo.addCurveLoop(lf)])
    s_foot = geo.addPlaneSurface([geo.addCurveLoop(lf)])
    s_edge = sides(lb, lt, vb)
    s_ktop = geo.addPlaneSurface([geo.addCurveLoop(lk)])
    s_kside = sides(lf, lk, vk)
    if solids:
        v_board = geo.addVolume([geo.addSurfaceLoop([s_bot, s_top, s_foot] + s_edge)])
        v_block = geo.addVolume([geo.addSurfaceLoop([s_foot, s_ktop] + s_kside)])
    exposed = [s_bot, s_top] + s_edge + [s_ktop] + s_kside
    geo.synchronize()
    bl_vols = []
    inner_faces = exposed
    if bl:
        hs, t_ = [], 0.0
        for i in range(bl["n"]):
            t_ += bl["h1"] * bl.get("growth", 1.3) ** i
            hs.append(t_)
        ext = geo.extrudeBoundaryLayer([(2, s) for s in exposed], [1] * bl["n"], hs, True)
        geo.synchronize()
        inner_faces = [abs(ext[i - 1][1]) for i in range(1, len(ext)) if ext[i][0] == 3]
        bl_vols = [e[1] for e in ext if e[0] == 3]
    X0, X1 = -d["up"], b["L"] + d["down"]
    Y0, Y1 = -(W2 + d["side"]), W2 + d["side"]
    Z0, Z1 = -d["below"], T + d["above"]
    pa, la = rect(Z0, X0, X1, Y0, Y1, far)
    pa2, la2 = rect(Z1, X0, X1, Y0, Y1, far)
    va = [geo.addLine(pa[i], pa2[i]) for i in range(4)]
    s_zlo = geo.addPlaneSurface([geo.addCurveLoop(la)])
    s_zhi = geo.addPlaneSurface([geo.addCurveLoop(la2)])
    s_box = sides(la, la2, va)                 # y = Y0, x = X1, y = Y1, x = X0
    v_air = geo.addVolume([geo.addSurfaceLoop([s_zlo, s_zhi] + s_box), geo.addSurfaceLoop(inner_faces)])
    geo.synchronize()
    gmsh.model.addPhysicalGroup(3, [v_air] + bl_vols, name="air")
    if solids:
        gmsh.model.addPhysicalGroup(3, [v_board], name="board")
        gmsh.model.addPhysicalGroup(3, [v_block], name="block")
    for name, tags in dict(inlet=[s_box[3]], outlet=[s_box[1]], side=[s_box[0], s_box[2]], bottom=[s_zlo],
                           top=[s_zhi], board_top=[s_top], board_bottom=[s_bot], board_edge=s_edge,
                           block_faces=[s_ktop] + s_kside).items():
        gmsh.model.addPhysicalGroup(2, tags, name=name)
    fld = gmsh.model.mesh.field
    fd = fld.add("Distance")
    fld.setNumbers(fd, "SurfacesList", exposed)       # the solid's faces (the layer's are discrete)
    fld.setNumber(fd, "Sampling", 100)
    th = fld.add("Threshold")
    for kk, v in dict(InField=fd, SizeMin=near, SizeMax=far, DistMin=1.5, DistMax=15.0).items():
        fld.setNumber(th, kk, v)
    fb = fld.add("Distance")
    fld.setNumbers(fb, "SurfacesList", [s_ktop] + s_kside)
    tb = fld.add("Threshold")
    for kk, v in dict(InField=fb, SizeMin=near_block, SizeMax=far, DistMin=1.0, DistMax=12.0).items():
        fld.setNumber(tb, kk, v)
    bx = fld.add("Box")
    for kk, v in dict(VIn=1.5 * near, VOut=far, XMin=k["x"] - 2, XMax=b["L"] + 15, YMin=y0b - 4, YMax=y1b + 4,
                      ZMin=T, ZMax=T + k["h"] + 4, Thickness=6).items():
        fld.setNumber(bx, kk, v)
    mn = fld.add("Min")
    fld.setNumbers(mn, "FieldsList", [th, tb, bx])
    fld.setAsBackgroundMesh(mn)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
    gmsh.option.setNumber("Mesh.MeshSizeMax", far)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.option.setNumber("Mesh.Binary", 0)
    gmsh.model.mesh.generate(3)
    path.parent.mkdir(parents=True, exist_ok=True)
    gmsh.write(str(path))
    gmsh.finalize()
    return mesh_io.to_elmer(mesh_io.read_msh(path))
