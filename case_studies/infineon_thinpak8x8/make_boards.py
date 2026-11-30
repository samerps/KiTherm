"""Generate the ten ThinPAK 8x8 via variants of Infineon AN_201708_PL52_023
(section 5.1, Figure 16, Table 3) as KiCad boards and kitherm projects,
and write reference.json.

    python case_studies/infineon_thinpak8x8/make_boards.py

Device IPL65R230C7 (PG-VSON-4-1): footprint from its datasheet (Rev. 2.1,
Figure 1, page 12): drain land 7.20 x 4.75 mm (F1 x F2), four 1 x 1 mm pin
lands (F3 x F4) at 2.00 mm pitch below it. Body 8 x 8 x 1 mm; exposed drain
pad 0.4 mm (E3) from the top edge, so the pin lands sit 2.85 mm below the
drain land (package edge) -- the datasheet's F5/F6/F7 reference marks are
not used.

Board (not given in the application note; chosen with the user): 4 layers,
1.6 mm FR4, 1 oz copper; 40 x 40 mm, the same for every variant. Vias 0.3 mm
drill, 25 um plating, unfilled. Inner matrix 3 x 5 at 1.5 mm centred on the
drain land; outer matrix rows x columns at the outer pitch, centred
horizontally, bottom row on the inner block's bottom row, growing away from
the pins (Figure 16). Copper: the via box plus 0.65 mm on every side (this
reproduces Table 3's covered areas), joined with the drain land, on all four
layers.

Heat source: a box over the drain land (7.2 x 4.75 x 1 mm) with k chosen so
that, heated uniformly, its top-to-pad resistance equals the datasheet
R_thJC = 1.87 K/W: k = t / (2 R A) = 7.8 W/mK. The note measures the top of
the mould compound with a thermal camera; in this thin package that is
close to the junction temperature. Power 1 W (the model is linear).
TIM Sil-Pad K-10: 0.41 C in2/W at 50 psi (Bergquist datasheet) ->
h = 3,780 W/m2K to the 25 C heatsink on the whole board bottom; still air
(h 5, emissivity 0.9) elsewhere.
"""
import json
import sys
import uuid
from pathlib import Path

from shapely.geometry import box
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

ORIGIN = (120.0, 100.0)               # drain-land centre in KiCad coordinates
BOARD = (-20.0, -22.0, 20.0, 18.0)
CU = 0.035
DIEL = [0.50, 0.46, 0.50]             # 4 x 0.035 + 1.46 = 1.6 mm
DRILL, VIA_SIZE = 0.3, 0.5
POWER = 1.0
T_HS = 25.0
H_TIM = 1.0 / (0.41 * 645.16e-6)      # W/m2K, Sil-Pad K-10 at 50 psi
MARGIN = 0.65                         # copper beyond the outermost via centres
DRAIN = (7.20, 4.75)                  # F1 x F2
PIN, PIN_PITCH = 1.0, 2.0
PIN_Y = DRAIN[1] / 2 + 2.85           # pin-land centre below the drain-land centre
RTHJC, BODY_T = 1.87, 1.0
BODY_K = round(BODY_T * 1e-3 / (2 * RTHJC * DRAIN[0] * DRAIN[1] * 1e-6), 2)

TABLE3 = {  # variant: (outer rows, outer cols, outer pitch, covered mm2, covered %)
    1: (3, 5, 1.5, 31.7, 100), 2: (4, 7, 1.5, 61.3, 193), 3: (5, 9, 1.5, 99.1, 313), 4: (6, 11, 1.5, 145.9, 460),
    5: (7, 13, 1.5, 201.7, 636), 6: (8, 15, 1.5, 266.5, 841), 7: (9, 17, 0.75, 99.1, 313),
    8: (11, 21, 0.75, 145.9, 460), 9: (13, 25, 0.75, 201.7, 460), 10: (15, 29, 0.75, 266.5, 636)}
# measured R_th (K/W) and error bar half-width, read from the bars of Figures 17 and 18
MEASURED = {1: (10.8, 1.4), 2: (10.7, 0.7), 3: (6.9, 1.0), 4: (8.0, 1.0), 5: (6.3, 1.3), 6: (5.7, 1.5),
            7: (7.4, 0.7), 8: (8.2, 1.5), 9: (6.4, 0.9), 10: (6.2, 0.3)}


def grid(rows, cols, p, y_bottom):
    x0 = -(cols - 1) * p / 2
    return [(round(x0 + c * p, 4), round(y_bottom - r * p, 4)) for r in range(rows) for c in range(cols)]


def layout(n):
    rows, cols, p, area, _ = TABLE3[n]
    inner = grid(3, 5, 1.5, 1.5)
    outer = grid(rows, cols, p, 1.5)
    vias = list(inner)
    for v in outer:
        if all(abs(v[0] - w[0]) > 0.1 or abs(v[1] - w[1]) > 0.1 for w in vias):
            vias.append(v)
    xs, ys = [v[0] for v in outer + inner], [v[1] for v in outer + inner]
    rect = (min(xs) - MARGIN, min(ys) - MARGIN, max(xs) + MARGIN, max(ys) + MARGIN)
    cu = unary_union([box(*rect), box(-DRAIN[0] / 2, -DRAIN[1] / 2, DRAIN[0] / 2, DRAIN[1] / 2)])
    return dict(vias=vias, copper=list(cu.exterior.coords)[:-1], via_box=rect,
                via_box_area=round((rect[2] - rect[0]) * (rect[3] - rect[1]), 1), table_area=area)


def u():
    return str(uuid.uuid4())


def pad(num, net, x, y, w, h):
    return f"""		(pad "{num}" smd rect (at {x:.4f} {y:.4f}) (size {w:.4f} {h:.4f})
			(layers "F.Cu" "F.Mask" "F.Paste") (net "{net}") (uuid "{u()}"))
"""


def footprint():
    ox, oy = ORIGIN
    s = [f"""	(footprint "AN_PL52_023:PG-VSON-4-1_ThinPAK8x8"
		(layer "F.Cu")
		(uuid "{u()}")
		(at {ox:.4f} {oy:.4f})
		(descr "Infineon ThinPAK 8x8 (PG-VSON-4-1), IPL65R230C7 datasheet Figure 1")
		(property "Reference" "U1" (at 0 -6 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
		(property "Value" "IPL65R230C7" (at 0 7.5 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))
		(attr smd)
"""]
    s.append(pad("D", "DRAIN", 0, 0, *DRAIN))
    for i, (num, net) in enumerate((("1", "GATE"), ("2", "KSOURCE"), ("3", "SOURCE"), ("4", "SOURCE"))):
        s.append(pad(num, net, -3 + i * PIN_PITCH, PIN_Y, PIN, PIN))
    top = -DRAIN[1] / 2 - 0.4                 # package outline: E3 above the drain pad
    s.append(f"""		(fp_rect (start -4 {top:.3f}) (end 4 {top + 8:.3f}) (stroke (width 0.1) (type solid)) (fill no)
			(layer "F.Fab") (uuid "{u()}"))
	)
""")
    return "".join(s)


def zone(layer, pts):
    ox, oy = ORIGIN
    xy = " ".join(f"(xy {x + ox:.4f} {y + oy:.4f})" for x, y in pts)
    return f"""	(zone (net "DRAIN") (layer "{layer}") (uuid "{u()}") (hatch edge 0.5)
		(connect_pads yes (clearance 0.2)) (min_thickness 0.2)
		(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3))
		(polygon (pts {xy}))
		(filled_polygon (layer "{layer}") (pts {xy}))
	)
"""


def board_text(n, L):
    ox, oy = ORIGIN
    x0, y0, x1, y1 = BOARD
    rows, cols, p = TABLE3[n][:3]
    vias = "".join(f"""	(via (at {x + ox:.4f} {y + oy:.4f}) (size {VIA_SIZE}) (drill {DRILL}) (layers "F.Cu" "B.Cu")
		(net "DRAIN") (uuid "{u()}"))
""" for x, y in L["vias"])
    layers = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    return f"""(kicad_pcb
	(version 20260206)
	(generator "kicad_thermal_infineon_example")
	(generator_version "10.0")
	(general (thickness 1.6) (legacy_teardrops no))
	(paper "A4")
	(title_block
		(title "ThinPAK 8x8 via variant {n}: inner 3x5 @1.5 mm, outer {rows}x{cols} @{p} mm")
		(comment 1 "From Infineon AN_201708_PL52_023 Table 3 / Figure 16; IPL65R230C7 datasheet Figure 1")
	)
	(layers
		(0 "F.Cu" signal)
		(4 "In1.Cu" signal)
		(6 "In2.Cu" signal)
		(2 "B.Cu" signal)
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
			(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
			(layer "F.Cu" (type "copper") (thickness {CU}))
			(layer "dielectric 1" (type "prepreg") (thickness {DIEL[0]}) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "In1.Cu" (type "copper") (thickness {CU}))
			(layer "dielectric 2" (type "core") (thickness {DIEL[1]}) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "In2.Cu" (type "copper") (thickness {CU}))
			(layer "dielectric 3" (type "prepreg") (thickness {DIEL[2]}) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "B.Cu" (type "copper") (thickness {CU}))
			(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
			(copper_finish "None")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
	)
{footprint()}	(gr_rect (start {x0 + ox:.4f} {y0 + oy:.4f}) (end {x1 + ox:.4f} {y1 + oy:.4f})
		(stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "{u()}"))
{"".join(zone(l, L["copper"]) for l in layers)}{vias}	(embedded_fonts no)
)
"""


def project(n, L, bf):
    from kitherm import project as P
    proj = P.default_project(bf)
    proj["_path"] = str(bf.with_suffix(".thermal.json"))
    proj["case"] = "baseline"
    proj["output_dir"] = f"thermal_sim/V{n}"
    proj["materials"].update({"dielectric_k": {f"dielectric {i}": 0.3 for i in (1, 2, 3)},
                              "via_plating": 0.025, "via_fill_k": 0.0})
    proj["geometry"]["copper_source"] = "builtin"
    B = P.load_board(proj)
    src = P.new_source(B.footprint("U1"), "custom", POWER)
    src["body"].update(w=DRAIN[0], h=DRAIN[1], cx=0.0, cy=0.0, t=BODY_T, k=BODY_K)
    src["contact"] = "pads"
    src["attach"] = {"t": 0.05, "k": 58.0}
    proj["sources"] = [src]
    proj["boundaries"] = [
        dict(name="Sil-Pad K-10 onto the 25 C heatsink", type="convection", h=round(H_TIM, 1), T=T_HS,
             emissivity=0.0, surfaces=["bottom_cu", "bottom_bare"]),
        dict(name="Still air", type="convection", h=5.0, T=T_HS, emissivity=0.9,
             surfaces=["top_cu", "top_bare", "edges", "sources_top", "sources_sides"]),
    ]
    proj["ambient_C"] = T_HS
    proj["mesh"] = {"fine": 0.15, "copper": 0.4, "max": 2.5}
    rows, cols, p, area, pct = TABLE3[n]
    proj["reference"] = dict(variant=n, outer=f"{rows}x{cols}", pitch_outer=p, vias=len(L["vias"]),
                             covered_mm2=area, rth_measured=MEASURED[n][0], rth_err=MEASURED[n][1],
                             power_W=POWER, note="R_th = (T_max package top - T_heatsink) / P, as measured")
    return proj


def main():
    from kitherm import project as P
    ref = dict(source="Infineon AN_201708_PL52_023 'Thermal performance of surface mount semiconductor packages' "
                      "V1.0 2018-03-07: section 4 (set-up: body-diode power, thermal camera on the mould compound, "
                      "heatsink temperature next to the DUT, Sil-Pad K-10), section 5.1 (Figure 16, Table 3, "
                      "Figures 17 and 18; vias 0.3 mm). IPL65R230C7 datasheet Rev. 2.1: Figure 1 (PG-VSON-4 outline "
                      "and footprint), Table 3 (R_thJC 1.87 K/W max).",
               measured_note="R_th and error bars read from the bars of Figures 17 (V1-V6) and 18 (V1, V7-V10)",
               body_k=BODY_K, h_tim=round(H_TIM, 1), variants={})
    for n in TABLE3:
        L = layout(n)
        bf = HERE / f"thinpak8x8_V{n}.kicad_pcb"
        bf.write_text(board_text(n, L))
        P.save(project(n, L, bf), bf.with_suffix(".thermal.json"))
        rows, cols, p, area, pct = TABLE3[n]
        ref["variants"][str(n)] = dict(outer=[rows, cols], pitch=p, vias=len(L["vias"]), via_box=L["via_box"],
                                       via_box_area=L["via_box_area"], table_area=area, table_pct=pct,
                                       rth_measured=MEASURED[n][0], rth_err=MEASURED[n][1], vias_xy=L["vias"])
        print(f"V{n:2d}: {len(L['vias']):3d} vias, covered {L['via_box_area']:6.1f} mm2 (Table 3 {area}), "
              f"measured {MEASURED[n][0]} K/W")
    (HERE / "reference.json").write_text(json.dumps(ref, indent=1))
    print(f"body k {BODY_K} W/mK, TIM h {H_TIM:.0f} W/m2K")


if __name__ == "__main__":
    main()
