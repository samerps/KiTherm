"""Generate the eight GN005 Figure 4 test boards (GS66508P on a 2-layer
1.6 mm board, 2 oz copper) and their kitherm projects from
reference.json (see tools/extract_layouts.py).

    python case_studies/gn005_gs66508p/make_boards.py

Per layout: the same board outline (30 x 26 mm), a GS66508P footprint written
from GN005 Figure 11 / Figure 4 (drain and source bars, thermal pad, gate,
source sense), the heat-spreading copper of Figure 4 as a filled zone on
both layers, and thermal vias (0.3 mm drill, 25 um plating, unfilled) at
the drawn positions. The die is a 0.3 mm silicon box over the package
thermal pad, soldered to the PCB thermal pad, dissipating 10 W. The TIM
(0.25 mm, k 3 W/mK) onto a 25 C heatsink surface is a heat transfer
coefficient k/L = 12,000 W/m2K on the whole bottom; everything else is
insulated, as in GN005 section 3.
"""
import json
import sys
import uuid
from pathlib import Path

from shapely.geometry import box
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

ORIGIN = (115.0, 100.0)          # thermal-pad centre in KiCad coordinates (mm)
BOARD = (-15.0, -13.0, 15.0, 13.0)
THICK, CU = 1.6, 0.07            # 1.6 mm FR4, 2 oz
DRILL, VIA_SIZE = 0.3, 0.5
POWER = 10.0
T_HS = 25.0
H_TIM = 3.0 / 0.25e-3            # W/m2K
TP_PCB = (7.5, 2.2)              # PCB thermal pad (Figure 11, pad B)


def u():
    return str(uuid.uuid4())


def pad(num, net, x, y, w, h):
    return f"""		(pad "{num}" smd rect
			(at {x:.4f} {y:.4f})
			(size {w:.4f} {h:.4f})
			(layers "F.Cu" "F.Mask" "F.Paste")
			(net "{net}")
			(uuid "{u()}")
		)
"""


def footprint(L, tp_net):
    """GS66508P land pattern, origin at the thermal pad centre."""
    ox, oy = ORIGIN
    out = [f"""	(footprint "GN005:GS66508P"
		(layer "F.Cu")
		(uuid "{u()}")
		(at {ox:.4f} {oy:.4f})
		(descr "GaN Systems GS66508P GaNPX land pattern, from GN005 Figure 11 and Figure 4")
		(property "Reference" "Q1"
			(at 0 -6.2 0)
			(layer "F.SilkS")
			(effects (font (size 1 1) (thickness 0.15)))
		)
		(property "Value" "GS66508P"
			(at 0 6.6 0)
			(layer "F.Fab")
			(effects (font (size 1 1) (thickness 0.15)))
		)
		(attr smd)
"""]
    for num, net, r in (("D", "DRAIN", L["drain"]), ("S", "SOURCE", L["source"]),
                        ("G", "GATE", L["gate"]), ("SS", "SSENSE", L["source_sense"])):
        x0, y0, x1, y1 = r
        out.append(pad(num, net, (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0))
    out.append(pad("TP", tp_net, 0, 0, *TP_PCB))
    out.append(f"""		(fp_rect
			(start {L['drain'][0]:.4f} {L['drain'][1]:.4f})
			(end {L['source'][2]:.4f} {L['source'][3]:.4f})
			(stroke (width 0.1) (type solid))
			(fill no)
			(layer "F.Fab")
			(uuid "{u()}")
		)
	)
""")
    return "".join(out)


def zone(net, layer, poly):
    ox, oy = ORIGIN
    xy = " ".join(f"(xy {x + ox:.4f} {y + oy:.4f})" for x, y in list(poly.exterior.coords)[:-1])
    return f"""	(zone
		(net "{net}")
		(layer "{layer}")
		(uuid "{u()}")
		(hatch edge 0.5)
		(connect_pads yes (clearance 0.2))
		(min_thickness 0.2)
		(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3))
		(polygon (pts {xy}))
		(filled_polygon (layer "{layer}") (pts {xy}))
	)
"""


def board_text(n, L):
    ox, oy = ORIGIN
    tp_net = "SOURCE" if n >= 5 else "TPAD"        # GN005: from layout 5 the copper joins thermal and source pads
    cu = unary_union([box(*r) for r in L["copper_rects"]])
    if cu.geom_type != "Polygon":
        raise SystemExit(f"layout {n}: copper is not one polygon")
    vias = "".join(f"""	(via
		(at {x + ox:.4f} {y + oy:.4f})
		(size {VIA_SIZE})
		(drill {DRILL})
		(layers "F.Cu" "B.Cu")
		(net "{tp_net}")
		(uuid "{u()}")
	)
""" for x, y in L["vias"])
    x0, y0, x1, y1 = BOARD
    diel = THICK - 2 * CU
    return f"""(kicad_pcb
	(version 20260206)
	(generator "kicad_thermal_gn005_example")
	(generator_version "10.0")
	(general (thickness {THICK}) (legacy_teardrops no))
	(paper "A4")
	(title_block
		(title "GN005 Figure 4 layout #{n}: GS66508P, {len(L['vias'])} thermal vias")
		(comment 1 "From GaN Systems GN005 rev 150318, Figure 4 / Figure 11 / section 3.1")
	)
	(layers
		(0 "F.Cu" signal)
		(2 "B.Cu" signal)
		(13 "F.Paste" user)
		(15 "B.Paste" user)
		(5 "F.SilkS" user "F.Silkscreen")
		(7 "B.SilkS" user "B.Silkscreen")
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(25 "Edge.Cuts" user)
		(31 "F.CrtYd" user "F.Courtyard")
		(29 "B.CrtYd" user "B.Courtyard")
		(35 "F.Fab" user)
		(33 "B.Fab" user)
	)
	(setup
		(stackup
			(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
			(layer "F.Cu" (type "copper") (thickness {CU}))
			(layer "dielectric 1" (type "core") (thickness {diel:.4f}) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "B.Cu" (type "copper") (thickness {CU}))
			(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
			(copper_finish "None")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
	)
{footprint(L, tp_net)}	(gr_rect
		(start {x0 + ox:.4f} {y0 + oy:.4f})
		(end {x1 + ox:.4f} {y1 + oy:.4f})
		(stroke (width 0.05) (type solid))
		(fill no)
		(layer "Edge.Cuts")
		(uuid "{u()}")
	)
{zone(tp_net, "F.Cu", cu)}{zone(tp_net, "B.Cu", cu)}{vias}	(embedded_fonts no)
)
"""


def project(n, L, board_file):
    from kitherm import project as P
    proj = P.default_project(board_file)
    proj["_path"] = str(board_file.with_suffix(".thermal.json"))
    proj["case"] = "baseline"
    proj["output_dir"] = f"thermal_sim/L{n}"
    proj["materials"].update({"dielectric_k": {"dielectric 1": 0.3}, "via_plating": 0.025, "via_fill_k": 0.0})
    proj["geometry"]["copper_source"] = "builtin"
    B = P.load_board(proj)
    src = P.new_source(B.footprint("Q1"), "custom", POWER)
    tp = L["thermal_pad"]                         # package thermal pad = die footprint
    src["body"].update(w=round(tp[2] - tp[0], 4), h=round(tp[3] - tp[1], 4), cx=0.0, cy=0.0, t=0.3, k=150.0)
    src["contact"] = "pads"
    src["attach"] = {"t": 0.05, "k": 58.0}
    proj["sources"] = [src]
    proj["boundaries"] = [dict(name="TIM 0.25 mm, k 3 W/mK, onto a 25 C heatsink", type="convection", h=H_TIM,
                               T=T_HS, emissivity=0.0, surfaces=["bottom_cu", "bottom_bare"])]
    proj["ambient_C"] = T_HS
    proj["mesh"] = {"fine": 0.1, "copper": 0.3, "max": 2.0}
    proj["reference"] = dict(layout=n, vias_drawn=len(L["vias"]), vias_table=L["vias_table"], r_pcb=L["r_pcb"],
                             r_tim=L["r_tim"], r_jhs=L["r_jhs"], r_jc=0.5, power_W=POWER,
                             note="R_PCB = (T_max top copper - T_max bottom copper) / P (GN005 Eq. 2)")
    return proj


def main():
    from kitherm import project as P
    ref = json.loads((HERE / "reference.json").read_text())
    for k, L in ref["layouts"].items():
        n = int(k)
        bf = HERE / f"gn005_L{n}.kicad_pcb"
        bf.write_text(board_text(n, L))
        P.save(project(n, L, bf), bf.with_suffix(".thermal.json"))
        cu = unary_union([box(*r) for r in L["copper_rects"]]).area
        print(f"L{n}: {len(L['vias'])} vias (table {L['vias_table']}), copper {cu:.1f} mm2 per layer")


if __name__ == "__main__":
    main()
