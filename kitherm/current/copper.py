"""One net's copper as flat OCC faces per layer, ready to mesh: the soldered
pads that carry a current and the drill holes are cut out of it (sheet.py
puts the pads' voltages and the barrels on their outlines).

Everything here is in KiCad's STEP frame: millimetres, x as on the board, y up.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from .. import kicad
from ..model.copper import _bbox, _covered, _overlap, _seg_dist
from ..model.kicad_copper import _kicad_copper_faces, _loop_chain, _chain_ring

PAD_EDGE = 2 * math.log(2) / math.pi    # x the copper's thickness: how far inside its outline a pad's contact is drawn.
#                       Solder feeds the copper from above, so near the pad's edge the current has to turn into the
#                       sheet: the resistance of this much more length (0.44 t; exact for a wide pad on thin copper)
PAD_STEP = 0.1        # mm: triangle size along a pad's contact, where the current crowds
HOLE_TOL = 2e-3       # mm: KiCad's drill holes sit this close to the board file's
SLOT_SAG = 2e-3       # mm: a slot's round ends are drawn to this
FILL_TOL = 2e-3       # mm: a zone fill's finely spaced points are thinned to this


@dataclass
class Barrel:
    """A via or a plated hole: its drill outline and the copper layers it spans."""
    x: float
    y: float
    drill: float
    layers: tuple[int, int]          # first and last copper layer (indices, top = 0)
    pad: object = None               # the kicad.Pad of a plated hole
    ring: list = field(default_factory=list)      # the drill's outline
    rim: float = 0.0                 # its length (mm)
    round: bool = True

    def __post_init__(self):
        if not self.ring:
            self.ring = kicad.circle_points(self.x, self.y, self.drill / 2, 16)
        self.rim = math.pi * self.drill

    def slot(self, ring):
        """Take a slot's outline (the board reader knows only its width)."""
        self.ring, self.round = ring, False
        self.rim = sum(math.dist(ring[i - 1], ring[i]) for i in range(len(ring)))

    def section(self, plating: float) -> float:
        """The barrel's copper cross-section (mm2): plating of this thickness
        on the inside of the drill. For a round hole pi (r^2 - (r - t)^2)."""
        return plating * (self.rim - math.pi * plating)


def flip(pts):
    """Board coordinates (y down) <-> this frame (y up)."""
    return [(x, -y) for x, y in pts]


def barrels(board: kicad.Board, net: str) -> list[Barrel]:
    cu = board.copper_layers()
    out = []
    for v in board.vias:
        if v.net == net and v.drill > 0:
            a, b = (cu.index(c) if c in cu else d for c, d in zip(v.layers, (0, len(cu) - 1)))
            out.append(Barrel(v.x, -v.y, v.drill, (min(a, b), max(a, b))))
    for fp in board.footprints:
        for p in fp.pads:
            if p.net == net and p.type == "thru_hole" and p.drill > 0:
                out.append(Barrel(p.x, -p.y, p.drill, (0, len(cu) - 1), pad=p))
    return out


def shrink(pts, d: float):
    """A polygon with every edge moved inwards by d (mitred corners), less
    where it is narrow."""
    pts = kicad.clean_loop(pts)
    if kicad.poly_area(pts) < 0:
        pts = pts[::-1]
    around = sum(math.dist(pts[i - 1], pts[i]) for i in range(len(pts)))
    d = -min(d, 0.5 * kicad.poly_area(pts) / around)          # (at most a quarter of a strip's width)
    n, out = len(pts), []
    for i in range(n):
        (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[(i + 1) % n]
        a, b = math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x1, y2 - y1)
        n0, n1 = ((y1 - y0) / a, (x0 - x1) / a), ((y2 - y1) / b, (x1 - x2) / b)
        c = max(0.25, 1 + n0[0] * n1[0] + n0[1] * n1[1])          # (spikes cut at 4 d)
        out.append((x1 + d * (n0[0] + n1[0]) / c, y1 + d * (n0[1] + n1[1]) / c))
    return out


def pad_contacts(p: kicad.Pad, thickness: float, custom: bool = True) -> list:
    """Where a soldered pad feeds copper of this thickness: its outlines,
    drawn PAD_EDGE x the thickness inwards."""
    if p.shape in ("circle", "oval") and abs(p.w - p.h) < 1e-6:
        polys = [kicad.circle_points(p.x, p.y, p.w / 2, 48)]
    else:
        polys = kicad.pad_polygons(p, custom)
    return [_split(shrink(flip(q), PAD_EDGE * thickness), PAD_STEP) for q in polys]


def _split(pts, step: float):
    """A polygon with points added so that no side is longer than step."""
    out = []
    for (x0, y0), (x1, y1) in zip(pts, [*pts[1:], pts[0]]):
        n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / step))
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n)]
    return out


def _polygon(occ, loops, z):
    """An OCC face from an outer loop and hole loops of points."""
    cl = []
    for pts in loops:
        pts = kicad.clean_loop(pts, 1e-6)
        if len(pts) < 3:
            continue
        if kicad.poly_area(pts) < 0:       # (all loops wound the same way, as Gmsh wants them)
            pts = pts[::-1]
        p = [occ.addPoint(x, y, z) for x, y in pts]
        cl.append(occ.addCurveLoop([occ.addLine(p[i], p[(i + 1) % len(p)]) for i in range(len(p))]))
    return (2, occ.addPlaneSurface(cl))


def layer_planes(board: kicad.Board) -> list[tuple[float, float]]:
    """(bottom, top) of each copper layer, top layer first, as KiCad's STEP
    export places them: z = 0 is the bottom of the laminate, and the board
    file's own thicknesses apply (not the project's overrides)."""
    out, z = [], 0.0
    for l in reversed(board.stackup):
        t = l.thickness if l.file_thickness is None else l.file_thickness
        if l.type == "copper":
            out.append((z, z + t))
        z += t
    base = out[0][1] if board.stackup[-1].type == "copper" else 0.0
    return [(a - base, b - base) for a, b in reversed(out)]


def from_kicad(gmsh, step: Path, board: kicad.Board, holes: list[Barrel], log=print) -> dict:
    """The faces of one net's STEP export (kicad_step.export with nets={net}),
    built in the current model. A drill is already a hole in them; a slot's
    outline goes into its Barrel.
    -> ({layer index: [(2, tag)]}, {(barrel index, layer index)} drilled)"""
    occ = gmsh.model.occ
    cur = gmsh.model.getCurrent()
    gmsh.model.add("_kt_net_read")
    try:
        occ.importShapes(str(step))
        occ.synchronize()
        planes = layer_planes(board)
        plan: dict = {}
        for _, f in gmsh.model.getEntities(2):
            q = gmsh.model.getBoundingBox(2, f)
            if q[5] - q[2] > 1e-5:
                continue
            # each layer in its plane towards the laminate, where its drill holes show (model.kicad_copper)
            k = next((k for k, (z0, z1) in enumerate(planes)
                      if abs(q[2] - (z1 if k == len(planes) - 1 and k else z0)) < 1e-4), None)
            if k is None:
                continue
            chains = [_loop_chain(gmsh, [abs(int(c)) for c in cs]) for cs in occ.getCurveLoops(f)[1]]
            if None in chains:
                raise RuntimeError("a copper outline has a curve other than lines and arcs")
            chains.sort(key=lambda c: -abs(c[2]))
            plan.setdefault(k, []).append((chains[0], chains[1:], occ.getMass(2, f)))
    finally:
        gmsh.model.remove()
        gmsh.model.setCurrent(cur)
    if not plan:
        raise RuntimeError("the export holds no copper of the net at the board's layer heights")
    at: dict = {}                     # (barrels by place, so that a net of many vias stays quick)
    for i, b in enumerate(holes):
        at.setdefault((round(b.x, 1), round(b.y, 1)), []).append(i)
    drilled = set()
    for k, todo in plan.items():
        for _, inner, _ in todo:
            for c in inner:
                x0, y0, x1, y1 = _bbox([*c[0], *(m for m in c[1] if m)])
                x, y, w = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0)
                for i in {i for dx in (-HOLE_TOL, HOLE_TOL) for dy in (-HOLE_TOL, HOLE_TOL)
                          for i in at.get((round(x + dx, 1), round(y + dy, 1)), [])}:
                    b = holes[i]
                    if math.dist((x, y), (b.x, b.y)) > HOLE_TOL:
                        continue
                    if abs(w - b.drill) < 2 * HOLE_TOL:
                        drilled.add((i, k))
                    elif b.pad is not None and b.drill < w < max(b.pad.w, b.pad.h):
                        b.slot(_chain_ring(c[0], c[1], sag=SLOT_SAG)[0])
                        drilled.add((i, k))
    return _kicad_copper_faces(gmsh, {k: float(k) for k in plan}, plan, log), drilled


def from_board(gmsh, board: kicad.Board, net: str, holes: list[Barrel], custom: bool = True) -> dict:
    """The same faces read from the board file: zone fills, copper graphics,
    pads, tracks and via lands, merged. -> {layer index: [(2, tag)]}"""
    occ = gmsh.model.occ
    out = {}
    for k, c in enumerate(board.copper_layers()):
        fills = [kicad.unfracture(z.pts) for z in [*board.zones, *board.graphics] if z.layer == c and z.net == net]
        polys = [(kicad.simplify_loop(o, FILL_TOL), [kicad.simplify_loop(x, FILL_TOL) for x in h]) for o, h in fills]
        zones = [(o, h, _bbox(o), [_bbox(x) for x in h]) for o, h in polys]
        small = [kicad.track_polygon(*t[2:7]) for t in board.tracks if t[0] == c and t[1] == net]
        small += [q for f in board.footprints for p in f.pads if p.net == net and c in p.layers and kicad.pad_has_copper(p)
                  for q in kicad.pad_polygons(p, custom)]
        for v in board.vias:
            if v.net == net and any(abs(b.x - v.x) + abs(b.y + v.y) < 1e-9 and b.layers[0] <= k <= b.layers[1] for b in holes):
                small.append(kicad.circle_points(v.x, v.y, v.size / 2, 16))
        polys += [(q, []) for q in small if not _covered(q, zones)]
        if not polys:
            continue
        faces = [_polygon(occ, [flip(o), *map(flip, h)], float(k)) for o, h in polys]
        if len(faces) > 1:
            faces = [e for e in occ.fuse(faces[:1], faces[1:])[0] if e[0] == 2]
        out[k] = faces
    return out


def touch(a, b) -> bool:
    """Do two polygons touch or overlap?"""
    if not _overlap(_bbox(a), _bbox(b)):
        return False
    if kicad.point_in_poly(a[0], b) or kicad.point_in_poly(b[0], a):
        return True
    def close(p, q):
        return any(_seg_dist(v, q[i], q[(i + 1) % len(q)]) < 1e-3 for v in p for i in range(len(q)))
    def cross(p, q, r, s):
        def o(u, v, w):
            return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
        return o(p, q, r) * o(p, q, s) < 0 and o(r, s, p) * o(r, s, q) < 0
    return close(a, b) or close(b, a) or any(
        cross(a[i - 1], a[i], b[j - 1], b[j]) for i in range(len(a)) for j in range(len(b)))


def cut(gmsh, faces: dict, outlines: dict) -> dict:
    """The faces with each layer's outlines cut out. Both by layer index:
    faces [(2, tag)], outlines [polygon]. -> {layer index: [(2, tag)]}"""
    occ = gmsh.model.occ
    out = {}
    for k, fs in faces.items():
        tools = [_polygon(occ, [q], float(k)) for q in outlines.get(k, [])]
        out[k] = [e for e in occ.cut(fs, tools)[0] if e[0] == 2] if tools else fs
    return out
