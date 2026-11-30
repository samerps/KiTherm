"""Generate the Nexperia AN50019 test boards (LFPAK33 / LFPAK56 / LFPAK88 on
FR4 1-, 2-, 4-layer and IMS) and their kitherm projects, and write
reference.json.

    python case_studies/nexperia_an50019/make_boards.py

From AN50019 Rev. 3.0, section 3.1: standard FR4 PCB 70 x 50 x 1.6 mm;
1" square copper on the top layer and on every layer of multi-layer boards;
2 oz (70 um) copper; 25 um plated thermal vias in a 1.2 mm x 1.2 mm array
across the copper planes. The drill size is not given: 0.3 mm assumed.
IMS: 70 um copper on a thermally conductive dielectric over aluminium (not
specified: 0.1 mm at k 2.2 W/mK on 1.36 mm aluminium at k 205 W/mK assumed).

Footprints: KiCad library LFPAK33 / LFPAK56 / LFPAK88 (CC-BY-SA 4.0 with the
KiCad library exception), copied from KiCad's footprint library. Source and
gate pins (1-4) leave through a channel in the top copper; the drain tab
(pad 5) sits on the square.

Heat source: a box over the drain pad (pad 5 copper bounding box), 1 mm
thick, with k set so that, heated uniformly, its top-to-pad resistance equals
a representative R_th(j-mb): LFPAK33 1.49 K/W (typical LFPAK33 datasheet
value), LFPAK56 0.56 K/W (PSMN1R0-30YLD, AN90019 Table 1), LFPAK88 0.35 K/W
(PSMN1R0-40SSH). The note does not name the devices measured.

The base project is the cold plate case: carbon paper onto a liquid-cooled
plate as h = 30,000 W/m2K to 25 C on the whole board bottom (not specified:
about 0.33 C cm2/W assumed). study.py derives the still-air (JESD51-2) case.
"""
import json
import re
import sys
import uuid
from pathlib import Path

from shapely.geometry import box
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

ORIGIN = (135.0, 100.0)
BOARD = (-35.0, -25.0, 35.0, 25.0)
SQ = 25.4
CU = 0.07
PITCH, DRILL, VIA_SIZE = 1.2, 0.3, 0.5
CLEAR = 0.3
POWER = 1.0
T_REF = 25.0
H_COLD = 30000.0
BODY_T = 1.0
PACKAGES = {"LFPAK33": 1.49, "LFPAK56": 0.56, "LFPAK88": 0.35}       # R_th(j-mb), K/W
SUBSTRATES = {
    "fr4_1l": dict(layers=["F.Cu", "B.Cu"], cu=["F.Cu"], diel=[("dielectric 1", 1.46, 0.3, "FR4")], vias=False),
    "fr4_2l": dict(layers=["F.Cu", "B.Cu"], cu=["F.Cu", "B.Cu"], diel=[("dielectric 1", 1.46, 0.3, "FR4")], vias=True),
    "fr4_4l": dict(layers=["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"], cu=["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"],
                   diel=[("dielectric 1", 0.44, 0.3, "FR4"), ("dielectric 2", 0.44, 0.3, "FR4"),
                         ("dielectric 3", 0.44, 0.3, "FR4")], vias=True),
    "ims": dict(layers=["F.Cu", "B.Cu"], cu=["F.Cu"],
                diel=[("dielectric 1", 0.10, 2.2, "IMS dielectric"), ("dielectric 2", 1.36, 205.0, "Aluminium")],
                vias=False),
}
SUB_NAMES = {"fr4_1l": "FR4 1-layer", "fr4_2l": "FR4 2-layer", "fr4_4l": "FR4 4-layer", "ims": "IMS"}
# AN50019 Table 1 (cold plate) and Table 2 (still air), measured R_th(j-amb) in K/W
MEASURED = {
    "coldplate": {"LFPAK33": [21.2, 13.1, 9.7, 6.0], "LFPAK56D": [25.0, 10.1, 9.9, 6.4], "LFPAK56": [16.7, 7.4, 5.6, 3.5],
                  "LFPAK88": [9.8, 4.8, 3.9, 2.1], "CCPAK1212": [8.3, 3.7, 2.6, 1.5]},
    "stillair": {"LFPAK33": [48, 41, 36, 16], "LFPAK56D": [49, 37, 36, 16], "LFPAK56": [42, 36, 34, 13],
                 "LFPAK88": [36, 32, 30, 12], "CCPAK1212": [32, 30, 28, 10]},
}
SUB_ORDER = ["fr4_1l", "fr4_2l", "fr4_4l", "ims"]
LAYER_ID = {"F.Cu": 0, "In1.Cu": 4, "In2.Cu": 6, "B.Cu": 2}


def u():
    return str(uuid.uuid4())


def footprint_text(pkg):
    t = (HERE / "tools" / f"{pkg}.kicad_mod").read_text()
    t = t.replace(f'(footprint "{pkg}"', f'(footprint "Package_TO_SOT_SMD:{pkg}"', 1)
    t = re.sub(r'\n\t\(version \d+\)\n\t\(generator "[^"]*"\)\n\t\(generator_version "[^"]*"\)', "", t, count=1)
    t = t.replace('\t(layer "F.Cu")\n', f'\t(layer "F.Cu")\n\t(uuid "{u()}")\n\t(at {ORIGIN[0]:.4f} {ORIGIN[1]:.4f})\n', 1)
    t = t.replace('(property "Reference" "REF**"', '(property "Reference" "Q1"', 1)
    nets = {"1": "SOURCE", "2": "SOURCE", "3": "SOURCE", "4": "GATE", "5": "DRAIN"}

    def addnet(m):
        body = m.group(0)
        num = m.group(1)
        if num in nets and '"F.Cu"' in body:
            body = body.replace("(layers", f'(net "{nets[num]}")\n\t\t(layers', 1)
        return body
    t = re.sub(r'\(pad "(\w*)" smd[^\n]*\n(?:\t\t[^\n]*\n)*?\t\t\(layers[^\n]*', addnet, t)
    return "\t" + t.strip().replace("\n", "\n\t") + "\n"


def pin_geometry(pkg):
    """Pin pads (1-4) and drain pad (5) copper in footprint coordinates, from the tool's own pad reader."""
    from kitherm import kicad
    tmp = HERE / "thermal_sim" / f"_fp_{pkg}.kicad_pcb"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(board_text(pkg, "fr4_2l", None, [], probe=True))
    B = kicad.load_board(tmp)
    fp = B.footprint("Q1")
    pins, drain = [], []
    for p in fp.pads:
        if "F.Cu" not in p.layers:
            continue
        polys = [box(*_bb(q)) if len(q) < 3 else _poly(q) for q in kicad.pad_polygons(p)]
        (drain if p.number == "5" else pins).extend(polys)
    tmp.unlink()
    off = lambda g: _shift(g, -ORIGIN[0], -ORIGIN[1])
    return off(unary_union(pins)), off(unary_union(drain))


def _bb(q):
    xs, ys = [a for a, _ in q], [b for _, b in q]
    return min(xs), min(ys), max(xs), max(ys)


def _poly(q):
    from shapely.geometry import Polygon
    return Polygon(q).buffer(0)


def _shift(g, dx, dy):
    from shapely.affinity import translate
    return translate(g, dx, dy)


def copper_and_vias(pkg, sub, pins, keepout=None):
    sq = box(-SQ / 2, -SQ / 2, SQ / 2, SQ / 2)
    px0, py0, px1, py1 = pins.bounds
    channel = box(-SQ / 2 - 1, py0 - CLEAR, px1 + CLEAR, py1 + CLEAR)    # source/gate pins route out to the left
    top = sq.difference(channel)
    if top.geom_type != "Polygon":
        top = max(top.geoms, key=lambda g: g.area)
    inner = sq
    vias = []
    if SUBSTRATES[sub]["vias"]:
        n = int((SQ / 2) // PITCH)
        for i in range(-n, n + 1):
            for j in range(-n, n + 1):
                x, y = i * PITCH, j * PITCH
                pt = box(x - 0.01, y - 0.01, x + 0.01, y + 0.01)
                if keepout is not None and keepout.intersects(pt):
                    continue
                if top.buffer(-VIA_SIZE / 2).contains(pt):
                    vias.append((round(x, 4), round(y, 4)))
    return top, inner, vias


def zone(layer, poly, net="DRAIN"):
    ox, oy = ORIGIN
    xy = " ".join(f"(xy {x + ox:.4f} {y + oy:.4f})" for x, y in list(poly.exterior.coords)[:-1])
    return f"""	(zone (net "{net}") (layer "{layer}") (uuid "{u()}") (hatch edge 0.5)
		(connect_pads yes (clearance 0.2)) (min_thickness 0.2)
		(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3))
		(polygon (pts {xy}))
		(filled_polygon (layer "{layer}") (pts {xy}))
	)
"""


def board_text(pkg, sub, copper, vias, probe=False):
    ox, oy = ORIGIN
    S = SUBSTRATES[sub]
    x0, y0, x1, y1 = BOARD
    stack = ['\t\t\t(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))']
    cl = S["layers"]
    for i, l in enumerate(cl):
        stack.append(f'\t\t\t(layer "{l}" (type "copper") (thickness {CU}))')
        if i < len(S["diel"]):
            name, t, k, mat = S["diel"][i]
            stack.append(f'\t\t\t(layer "{name}" (type "core") (thickness {t}) (material "{mat}") '
                         f'(epsilon_r 4.5) (loss_tangent 0.02))')
    stack.append('\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))')
    layers = "\n".join(f'\t\t({LAYER_ID[l]} "{l}" signal)' for l in cl)
    zones = ""
    if copper:
        top, inner = copper
        zones = zone("F.Cu", top) + "".join(zone(l, inner) for l in S["cu"] if l != "F.Cu")
    vtxt = "".join(f"""	(via (at {x + ox:.4f} {y + oy:.4f}) (size {VIA_SIZE}) (drill {DRILL}) (layers "F.Cu" "B.Cu")
		(net "DRAIN") (uuid "{u()}"))
""" for x, y in vias)
    thick = len(cl) * CU + sum(d[1] for d in S["diel"])
    return f"""(kicad_pcb
	(version 20260206)
	(generator "kicad_thermal_nexperia_example")
	(generator_version "10.0")
	(general (thickness {thick:.4f}) (legacy_teardrops no))
	(paper "A4")
	(title_block
		(title "AN50019 test board: {pkg} on {SUB_NAMES[sub]}")
		(comment 1 "Nexperia AN50019 Rev. 3.0 section 3.1: 70 x 50 x 1.6 mm, 1 inch square 2 oz copper, vias 1.2 mm array")
	)
	(layers
{layers}
		(13 "F.Paste" user)
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(5 "F.SilkS" user "F.Silkscreen")
		(25 "Edge.Cuts" user)
		(31 "F.CrtYd" user "F.Courtyard")
		(35 "F.Fab" user)
	)
	(setup
		(stackup
{chr(10).join(stack)}
			(copper_finish "None")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
	)
{footprint_text(pkg)}	(gr_rect (start {x0 + ox:.4f} {y0 + oy:.4f}) (end {x1 + ox:.4f} {y1 + oy:.4f})
		(stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "{u()}"))
{zones}{vtxt}	(embedded_fonts no)
)
"""


def project(pkg, sub, bf, drain):
    from kitherm import project as P
    proj = P.default_project(bf)
    proj["_path"] = str(bf.with_suffix(".thermal.json"))
    proj["case"] = "coldplate"
    proj["output_dir"] = f"thermal_sim/{pkg}_{sub}"
    proj["materials"].update({"dielectric_k": {d[0]: d[2] for d in SUBSTRATES[sub]["diel"]},
                              "via_plating": 0.025, "via_fill_k": 0.0})
    proj["geometry"]["copper_source"] = "builtin"
    B = P.load_board(proj)
    src = P.new_source(B.footprint("Q1"), "custom", POWER)
    x0, y0, x1, y1 = drain.bounds
    area = drain.area
    k = round(BODY_T * 1e-3 / (2 * PACKAGES[pkg] * area * 1e-6), 3)
    src["body"].update(w=round(x1 - x0, 4), h=round(y1 - y0, 4), cx=round((x0 + x1) / 2, 4),
                       cy=round((y0 + y1) / 2, 4), t=BODY_T, k=k)
    src["contact"] = "pads"
    src["attach"] = {"t": 0.05, "k": 58.0}
    proj["sources"] = [src]
    proj["boundaries"] = [
        dict(name="Carbon paper onto the liquid-cooled cold plate", type="convection", h=H_COLD, T=T_REF,
             emissivity=0.0, surfaces=["bottom_cu", "bottom_bare"]),
        dict(name="Still air above the board", type="convection", h=5.0, T=T_REF, emissivity=0.9,
             surfaces=["top_cu", "top_bare", "edges", "sources_top", "sources_sides"]),
    ]
    proj["ambient_C"] = T_REF
    proj["mesh"] = {"fine": 0.15, "copper": 0.5, "max": 3.0}
    i = SUB_ORDER.index(sub)
    proj["reference"] = dict(package=pkg, substrate=sub, substrate_name=SUB_NAMES[sub], rth_jmb=PACKAGES[pkg],
                             body_k=k, drain_area_mm2=round(area, 3),
                             measured_coldplate=MEASURED["coldplate"][pkg][i],
                             measured_stillair=MEASURED["stillair"][pkg][i], power_W=POWER)
    return proj


def main():
    from kitherm import project as P
    ref = dict(source="Nexperia AN50019 Rev. 3.0 (2025-09-09) 'Thermal boundary condition study on MOSFET packages "
                      "and PCB substrates': section 3.1 (board, Table 1 cold plate), section 3.2 (Table 2 still air, "
                      "JESD51-2 enclosure). R_th(j-mb): AN90019 Table 1 (PSMN1R0-30YLD, LFPAK56); typical LFPAK33 "
                      "and LFPAK88 (PSMN1R0-40SSH) datasheet values.",
               measured=MEASURED, rth_jmb=PACKAGES, assumptions=dict(
                   drill_mm=DRILL, h_coldplate=H_COLD, ims_dielectric="0.1 mm, k 2.2 W/mK",
                   ims_base="1.36 mm aluminium, k 205 W/mK", fr4_4l_dielectrics="3 x 0.44 mm",
                   copper_square="25.4 mm on every copper layer; top cut by a channel for the source/gate pins"),
               boards={})
    for pkg in PACKAGES:
        pins, drain = pin_geometry(pkg)
        for sub in SUB_ORDER:
            top, inner, vias = copper_and_vias(pkg, sub, pins)
            bf = HERE / f"an50019_{pkg}_{sub}.kicad_pcb"
            bf.write_text(board_text(pkg, sub, (top, inner), vias))
            proj = project(pkg, sub, bf, drain)
            P.save(proj, bf.with_suffix(".thermal.json"))
            ref["boards"][f"{pkg}_{sub}"] = dict(vias=len(vias), top_cu_mm2=round(top.area, 1),
                                                 drain_mm2=round(drain.area, 2), body_k=proj["reference"]["body_k"])
            print(f"{pkg} {sub:7s}: {len(vias):3d} vias, top copper {top.area:6.1f} mm2, drain pad "
                  f"{drain.area:5.2f} mm2, body k {proj['reference']['body_k']}")
    # diagnostic: no vias under the drain tab (the note only says "across copper planes")
    for pkg, sub in [(p_, s_) for p_ in PACKAGES for s_ in ("fr4_2l", "fr4_4l")]:
        pins, drain = pin_geometry(pkg)
        top, inner, vias = copper_and_vias(pkg, sub, pins, keepout=box(*drain.bounds).buffer(VIA_SIZE / 2 + CLEAR))
        bf = HERE / f"an50019_{pkg}_{sub}_tabfree.kicad_pcb"
        bf.write_text(board_text(pkg, sub, (top, inner), vias))
        proj = project(pkg, sub, bf, drain)
        proj["output_dir"] += "_tabfree"
        P.save(proj, bf.with_suffix(".thermal.json"))
        ref["boards"][f"{pkg}_{sub}_tabfree"] = dict(vias=len(vias), note="no vias under the drain tab")
        print(f"{pkg} {sub:7s} tab-free: {len(vias):3d} vias")
    (HERE / "reference.json").write_text(json.dumps(ref, indent=1))


if __name__ == "__main__":
    main()
