"""The frame every build stage shares: the region, board mm -> model mm,
the stack-up levels, the nets modelled, and the face/extrude helpers.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

from .. import kicad, project as P
from .copper import _clear_region_edges, stack_levels


@dataclasses.dataclass
class Frame:
    """What the build stages share: the Gmsh session, the project, the board,
    its stack-up and the model frame (model mm, centred on the board or the
    region, y up; `local` maps board mm to it)."""
    gmsh: object
    proj: dict
    board: object
    board_file: Path
    out: Path
    geo: dict
    mesh: dict
    per_part: dict
    log: object
    t_start: float
    region: object
    rx0: float
    ry0: float
    rx1: float
    ry1: float
    cx: float
    cy: float
    local: object
    in_region: object
    on_net: object
    keep_nets: object
    left_out: list
    skip_refs: set
    levels: list
    copper_names: list
    z_of: dict
    z_top: float
    z_mid: float
    top_cu: str
    bot_cu: str

    @property
    def occ(self):
        return self.gmsh.model.occ


def _frame(gmsh, proj, board, board_file, out, geo, mesh, per_part, log, t_start) -> Frame:
    """The region, the board -> model frame, the stack-up levels and the nets
    modelled; heat sources outside the region are left out."""
    region = geo.get("region")
    if region:
        # (proj keeps the region as set; model.json records the one modelled)
        region = _clear_region_edges(board, region, log)
        rx0, ry0, rx1, ry1 = region
    else:
        rx0, ry0, rx1, ry1 = board.bbox
    cx, cy = (rx0 + rx1) / 2, (ry0 + ry1) / 2
    margin = 0.5

    def in_region(pts):
        if not region:
            return True
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return not (max(xs) < rx0 - margin or min(xs) > rx1 + margin or
                    max(ys) < ry0 - margin or min(ys) > ry1 + margin)

    # heat sources wholly outside the region are left out (not meshed, no heat):
    # their body outline on the board, as the UI draws it
    left_out = []
    if region:
        for src in proj.get("sources", []):
            fp_ = board.footprint(src["ref"])
            b_ = src.get("body") or {}
            if fp_ is None or not (b_.get("w", 0) > 0 and b_.get("h", 0) > 0):
                continue
            ol = fp_.box_board((b_["cx"] - b_["w"] / 2, b_["cy"] - b_["h"] / 2, b_["cx"] + b_["w"] / 2, b_["cy"] + b_["h"] / 2))
            if not in_region(ol):
                left_out.append(dict(ref=src["ref"], power_W=P.source_power(src), why="outside the region simulated"))
        if left_out:
            log("note: outside the region simulated, left out (not meshed, their heat is not in the model): "
                + ", ".join(f"{d['ref']} ({d['power_W']:.3g} W)" for d in left_out))
    skip_refs = {d["ref"] for d in left_out}

    bx0, by0, bx1, by1 = board.bbox
    snap_x = [v - cx for v in (bx0, bx1)] + ([rx0 - cx, rx1 - cx] if region else [])
    snap_y = [cy - v for v in (by0, by1)] + ([cy - ry0, cy - ry1] if region else [])

    def local(x, y, grid=1e-5, snap=2e-3):
        """Board mm -> model mm on a 10 nm grid. Points within 2 um of the
        board (or region) edge are snapped onto it, which avoids sliver
        volumes where copper meets the edge."""
        u, v = round((x - cx) / grid) * grid, round((cy - y) / grid) * grid
        for s in snap_x:
            if abs(u - s) < snap:
                u = s
        for s in snap_y:
            if abs(v - s) < snap:
                v = s
        return u, v

    levels = stack_levels(board)
    # copper nets to model (Materials & geometry > Copper nets): None = all
    keep_nets = P.selected_nets(proj, board)

    def on_net(n):
        return keep_nets is None or n in keep_nets
    if keep_nets is not None:
        st_ = kicad.net_stats(board)
        tot = sum(v["zone_total_mm2"] for v in st_.values()) or 1.0
        kept = sum(v["zone_total_mm2"] for k, v in st_.items() if k in keep_nets)
        log(f"copper nets: {len(keep_nets & set(st_))} of {len(st_)} nets ({100 * kept / tot:.0f} % of the zone area), "
            f"{sum(1 for v in board.vias if on_net(v.net))} of {len(board.vias)} vias: {', '.join(sorted(keep_nets))}")
    copper_names = [l["name"] for l in levels if l["type"] == "copper"]
    z_of = {l["name"]: (l["z0"], l["z1"]) for l in levels}
    z_top = levels[-1]["z1"]
    z_mid = z_top / 2
    top_cu, bot_cu = "F.Cu", "B.Cu"
    if top_cu not in z_of:
        top_cu = copper_names[-1]
    if bot_cu not in z_of:
        bot_cu = copper_names[0]

    log(f"board: {kicad.summary(board)}")
    log("stack-up (bottom -> top): " + ", ".join(
        f"{l['name']} {1000 * (l['z1'] - l['z0']):.0f} um" for l in levels))
    return Frame(gmsh=gmsh, proj=proj, board=board, board_file=board_file, out=out, geo=geo, mesh=mesh,
                 per_part=per_part, log=log, t_start=t_start, region=region, rx0=rx0, ry0=ry0, rx1=rx1, ry1=ry1,
                 cx=cx, cy=cy, local=local, in_region=in_region, on_net=on_net, keep_nets=keep_nets,
                 left_out=left_out, skip_refs=skip_refs, levels=levels, copper_names=copper_names, z_of=z_of,
                 z_top=z_top, z_mid=z_mid, top_cu=top_cu, bot_cu=bot_cu)


def _shape_tools(fr: Frame):
    """poly_surface (a planar face from board-mm loops) and extrude (a face to
    solids, clipped to the region first), and the list of shapes that failed."""
    occ, local, region = fr.occ, fr.local, fr.region
    rx0, ry0, rx1, ry1 = fr.rx0, fr.ry0, fr.rx1, fr.ry1
    skipped: list[str] = []

    def poly_surface(pts, z, holes=(), snap=None):
        pts = [local(*p) for p in pts]
        if snap is not None:
            pts = [snap(p) for p in pts]
        pts = kicad.simplify_loop(kicad.clean_loop(pts, 2e-4))
        if len(pts) < 3 or abs(kicad.poly_area(pts)) < 1e-6:
            return None

        def loop(ps):
            pp = [occ.addPoint(x, y, z) for x, y in ps]
            ll = [occ.addLine(pp[i], pp[(i + 1) % len(pp)]) for i in range(len(pp))]
            return occ.addCurveLoop(ll)
        try:
            loops = [loop(pts)]
            for h in holes:
                hp = [local(*p) for p in h]
                if snap is not None:     # holes of merged pad outlines (_pad_attach) snap like the outer loop
                    hp = [snap(p) for p in hp]
                hp = kicad.simplify_loop(kicad.clean_loop(hp, 2e-4))
                if len(hp) >= 3 and abs(kicad.poly_area(hp)) > 1e-6:
                    # Gmsh wants hole loops wound the same way as the outer
                    # loop (it reverses them itself); KiCad winds them opposite
                    if (kicad.poly_area(hp) > 0) != (kicad.poly_area(pts) > 0):
                        hp = hp[::-1]
                    loops.append(loop(hp))
            return occ.addPlaneSurface(loops)
        except Exception as e:      # noqa: BLE001
            skipped.append(str(e))
            return None

    if region:
        cu0, cv1 = local(rx0, ry0)
        cu1, cv0 = local(rx1, ry1)

    def crop2d(faces):
        """Clip planar faces to the region rectangle (2D booleans are fast)."""
        if not region or not faces:
            return faces
        z = occ.getBoundingBox(*faces[0])[2]
        rect = occ.addRectangle(cu0, cv0, z, cu1 - cu0, cv1 - cv0)
        try:
            res, _ = occ.intersect(faces, [(2, rect)], removeObject=True, removeTool=True)
        except Exception:          # noqa: BLE001  (nothing left inside the region)
            return []
        return [f for f in res if f[0] == 2]

    def extrude(surf, dz):
        out_ = []
        for f in crop2d([(2, surf)]):
            out_ += [e for e in occ.extrude([f], 0, 0, dz) if e[0] == 3]
        return out_

    return poly_surface, extrude, skipped
