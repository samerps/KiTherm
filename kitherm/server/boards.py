"""The board as the app shows it: footprints, part heights, outlines."""
from __future__ import annotations

from .. import kicad


def part_height(f: kicad.Footprint) -> float:
    """Rough body height (mm) for drawing a component as a box: KiCad does
    not store heights outside the 3D models, so this is only an estimate."""
    import re
    lib = f.lib_id.lower()
    x0, y0, x1, y1 = f.local_box()
    w, h = abs(x1 - x0), abs(y1 - y0)
    if "mountinghole" in lib or "testpoint" in lib or "fiducial" in lib:
        return 0.0
    if "die" in lib:
        return 0.27
    if "wire_bond" in lib:
        return 0.02
    if "pinheader" in lib or "pinsocket" in lib:
        return 8.5
    if "terminalblock" in lib:
        return 10.0
    if "conn" in lib or "u.fl" in lib or "samtec" in lib or "keystone" in lib:
        return 3.0
    m = re.search(r"_(\d{4})_\d{4}metric", lib)
    if m:                          # chip passives by imperial size code
        return {"0201": 0.3, "0402": 0.35, "0603": 0.45, "0805": 0.6, "1206": 0.7,
                "1210": 1.0, "1812": 1.2, "2010": 0.6, "2512": 0.6}.get(m.group(1), 0.8)
    if lib.split(":")[-1].startswith("l_"):
        return round(min(10.0, max(1.0, 0.55 * min(w, h))), 2)
    if "sot" in lib or "tsot" in lib or "sod" in lib:
        return 1.0
    return round(min(5.0, max(0.4, 0.25 * min(w, h) + 0.3)), 2)


def estimate_height(f: kicad.Footprint) -> tuple[float, str]:
    """A body height before (or without) Read sizes from 3D models: the 3D
    model's name when it holds one (CP_Elec_10x10.5, ..._LxWxH), else
    part_height's estimate. The Board step and the air box's obstacles both
    use this, so they draw the same height."""
    from ..airbox import _name_height
    paths = [m.get("path", "") if isinstance(m, dict) else str(m) for m in (getattr(f, "models", None) or [])]
    nh = _name_height(paths) if paths else None
    return (nh, "model name") if nh else (part_height(f), "estimate")


def board_json(b: kicad.Board):
    flat = lambda pts: [round(c, 4) for p in pts for c in p]   # noqa: E731
    cu, cu3, cu_nets = {}, {}, {}
    area = {}
    for z in b.zones + b.graphics:
        cu.setdefault(z.layer, []).append(flat(z.pts))
        cu_nets.setdefault(z.layer, []).append(z.net)
        o, hs = kicad.unfracture(z.pts)
        o = kicad.simplify_loop(o, 2e-3)
        hs = [kicad.simplify_loop(h, 2e-3) for h in hs]
        cu3.setdefault(z.layer, []).append(dict(o=flat(o), h=[flat(h) for h in hs if len(h) >= 3], n=z.net))
        area[z.layer] = area.get(z.layer, 0.0) + abs(kicad.poly_area(o)) - sum(abs(kicad.poly_area(h)) for h in hs)
    tracks = {}
    for t in b.tracks:
        tracks.setdefault(t[0], []).append([round(v, 4) for v in t[2:]] + [t[1]])      # x0 y0 x1 y1 w net
    fps = []
    for f in b.footprints:
        box = f.local_box()
        eh = estimate_height(f)
        fps.append(dict(ref=f.ref, value=f.value, lib=f.lib_id, side=f.side, x=f.x, y=f.y, angle=f.angle,
                        box=flat(f.box_board(box)), local_box=box, body_box=f.body_box(), body_from=f.body_from(), local_from=f.body_from("courtyard"),
                        height=eh[0], height_src=eh[1],
                        pads=[dict(layers=p.layers, pts=flat(q), drill=p.drill, net=p.net, num=p.number)
                              for p in f.pads for q in kicad.pad_polygons(p)]))
    W, H = b.size
    board_area = abs(kicad.poly_area(b.outline[0])) - sum(abs(kicad.poly_area(l)) for l in b.outline[1:])
    layer_stats = []
    for c in b.copper_layers():
        pads = sum(1 for f in b.footprints for p in f.pads if c in p.layers)
        layer_stats.append(dict(name=c, zone_area_mm2=round(area.get(c, 0.0), 2),
                                zone_fill_pct=round(100 * area.get(c, 0.0) / board_area, 1) if board_area else 0,
                                zones=len(cu.get(c, [])), tracks=len(tracks.get(c, [])), pads=pads))
    return dict(path=str(b.path), name=b.path.name, bbox=b.bbox, size=b.size, thickness=b.thickness,
                outline=[flat(l) for l in b.outline], board_area_mm2=round(board_area, 2),
                stackup=[dict(name=l.name, type=l.type, thickness=l.thickness, material=l.material,
                              thickness_file=l.file_thickness if l.file_thickness is not None else l.thickness)
                         for l in b.stackup],
                layer_z={k: [round(v[0], 5), round(v[1], 5)] for k, v in b.layer_z().items()},
                copper_layers=b.copper_layers(), layer_stats=layer_stats,
                zones=cu, zone_nets=cu_nets, zones3=cu3, tracks=tracks,
                vias=[[v.x, v.y, v.size, v.drill, v.layers[0], v.layers[1], v.net] for v in b.vias],
                # plated holes of the footprints (modelled like through vias): x, y, drill, ref, net
                holes=[[p.x, p.y, p.drill, f.ref, p.net] for f in b.footprints for p in f.pads
                       if p.type == "thru_hole" and p.drill > 0],
                footprints=fps, warnings=b.warnings, summary=kicad.summary(b))
