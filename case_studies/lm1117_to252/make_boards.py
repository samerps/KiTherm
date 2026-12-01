"""Generate the LM1117 TO-252 copper-area test boards and their kitherm
projects from reference.json (see tools/extract_pattern.py).

    python case_studies/lm1117_to252/make_boards.py            # boards + projects
    python case_studies/lm1117_to252/make_boards.py --no-step  # box source, no 3D model needed

One KiCad 10 board per test site: the site's cell from the datasheet panel is
the board outline, 1.6 mm FR4 (assumed), 2 oz copper on both sides
(Figure 8 / 10), the KiCad library TO-252-2 footprint centred on the
device land, and the copper of Figures 14 / 13 as filled zones on the
VOUT (tab) net. Each drawn copper shape is scaled about the tab centre so
its area equals Table 1 (the drawings come out 6-23 % larger than the
table). The regulator dissipates 1 W, so the rise in K is theta_JA in C/W.
"""
import argparse
import json
import math
import re
import sys
import uuid
from pathlib import Path

from shapely.affinity import scale as sh_scale
from shapely.geometry import box
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

LAYOUTS = [1, 3, 6, 9]          # pads only, 0.3 in2 top, 1 in2 top, 0.6 in2 bottom
ORIGIN = (100.0, 100.0)         # board top-left in KiCad coordinates (mm)
THICK = 1.6                     # board thickness (assumed: not stated in the datasheet)
CU = 0.07                       # 2 oz copper
POWER = 1.0                     # W
STEP = HERE / "tools" / "TO-252-2.step"   # KiCad library model, embedded in each board
MODEL_LIB = "${KICAD10_3DMODEL_DIR}/Package_TO_SOT_SMD.3dshapes/TO-252-2.step"
T_AMB = 25.0
TAB_DX = 1.26                   # TO-252-2: tab pad centre relative to the footprint origin
LEAD_PADS = [(-5.04, -2.28, 2.2, 1.2), (-5.04, 2.28, 2.2, 1.2)]   # pins 1 (ADJ) and 3 (VIN)
CLEAR = 0.3                     # zone clearance to the lead pads


def u():
    return str(uuid.uuid4())


def site_geometry(s):
    """-> (tab centre (x, y) in site mm, device-side polygon or None, other-side polygon or None)."""
    dev = unary_union([box(*r) for r in s["device_side_rects"]]) if s["device_side_rects"] else None
    oth = unary_union([box(*r) for r in s["other_side_rects"]]) if s["other_side_rects"] else None
    w, h = s["cell_mm"]
    if dev is None:
        tab = (w / 2 + 2.0, h / 2)              # layout 1: no drawn copper, footprint centred
        return tab, None, oth
    # device land: the notch (narrowest-left rectangle at mid height) and the
    # column it sticks out of; the tab sits on that column, leads to the left
    rs = s["device_side_rects"]
    notch = min(rs, key=lambda r: r[0] if (r[3] - r[1]) < 3.5 else 1e9)
    col = [r for r in rs if r is not notch and abs(r[2] - notch[2]) < 0.2 and (r[3] - r[1]) < 3.5]
    x1 = notch[2]
    x0 = min(r[0] for r in col) if col else notch[0]
    ys = [y for r in col + [notch] for y in (r[1], r[3])]
    tab = ((x0 + x1) / 2, (min(ys) + max(ys)) / 2)
    return tab, dev, oth


def scaled(poly, target_in2, centre):
    if poly is None or not target_in2:
        return poly
    f = math.sqrt(target_in2 * 645.16 / poly.area)
    return sh_scale(poly, f, f, origin=centre)


def zone(net, layer, poly, ox, oy):
    pts = list(poly.exterior.coords)[:-1]
    xy = " ".join(f"(xy {x + ox:.4f} {y + oy:.4f})" for x, y in pts)
    return f"""	(zone
		(net "{net}")
		(layer "{layer}")
		(uuid "{u()}")
		(hatch edge 0.5)
		(connect_pads yes
			(clearance {CLEAR})
		)
		(min_thickness 0.25)
		(fill yes
			(thermal_gap 0.5)
			(thermal_bridge_width 0.5)
		)
		(polygon
			(pts
				{xy}
			)
		)
		(filled_polygon
			(layer "{layer}")
			(pts
				{xy}
			)
		)
	)
"""


def footprint(x, y):
    t = (HERE / "tools" / "TO-252-2.kicad_mod").read_text()
    t = t.replace('(footprint "TO-252-2"', '(footprint "Package_TO_SOT_SMD:TO-252-2"', 1)
    t = re.sub(r'\n\t\(version \d+\)\n\t\(generator "[^"]*"\)', "", t, count=1)
    t = t.replace('\t(layer "F.Cu")\n', f'\t(layer "F.Cu")\n\t(uuid "{u()}")\n\t(at {x:.4f} {y:.4f})\n', 1)
    t = t.replace('(property "Reference" "REF**"', '(property "Reference" "U1"', 1)
    t = t.replace('(property "Value" "TO-252-2"', '(property "Value" "LM1117DT"', 1)
    assert MODEL_LIB in t, "footprint model path changed"
    t = t.replace(MODEL_LIB, "kicad-embed://" + STEP.name, 1)      # the model travels with the board
    nets = {"1": "ADJ", "2": "VOUT", "3": "VIN"}

    def addnet(m):
        num, body = m.group(1), m.group(0)
        if num in nets:
            body = body.replace("(layers", f'(net "{nets[num]}")\n\t\t(layers', 1)
        return body
    t = re.sub(r'\(pad "(\w*)" smd[^\n]*\n(?:\t\t[^\n]*\n)*?\t\t\(layers', addnet, t)
    return "\t" + t.strip().replace("\n", "\n\t") + "\n"


def board_text(n, s, top_poly, bot_poly, tab):
    ox, oy = ORIGIN
    w, h = s["cell_mm"]
    diel = THICK - 2 * CU
    fx, fy = tab[0] - TAB_DX + ox, tab[1] + oy
    parts = [f"""(kicad_pcb
	(version 20260206)
	(generator "kicad_thermal_lm1117_example")
	(generator_version "10.0")
	(general
		(thickness {THICK})
		(legacy_teardrops no)
	)
	(paper "A4")
	(title_block
		(title "LM1117 TO-252 thermal test site {n}")
		(comment 1 "From the LM1117 datasheet (National, Oct 2002) Table 1 and Figures 13/14")
	)
	(layers
		(0 "F.Cu" signal)
		(2 "B.Cu" signal)
		(9 "F.Adhes" user "F.Adhesive")
		(11 "B.Adhes" user "B.Adhesive")
		(13 "F.Paste" user)
		(15 "B.Paste" user)
		(5 "F.SilkS" user "F.Silkscreen")
		(7 "B.SilkS" user "B.Silkscreen")
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(17 "Dwgs.User" user "User.Drawings")
		(19 "Cmts.User" user "User.Comments")
		(25 "Edge.Cuts" user)
		(27 "Margin" user)
		(31 "F.CrtYd" user "F.Courtyard")
		(29 "B.CrtYd" user "B.Courtyard")
		(35 "F.Fab" user)
		(33 "B.Fab" user)
	)
	(setup
		(stackup
			(layer "F.SilkS"
				(type "Top Silk Screen")
			)
			(layer "F.Paste"
				(type "Top Solder Paste")
			)
			(layer "F.Mask"
				(type "Top Solder Mask")
				(thickness 0.01)
			)
			(layer "F.Cu"
				(type "copper")
				(thickness {CU})
			)
			(layer "dielectric 1"
				(type "core")
				(thickness {diel:.4f})
				(material "FR4")
				(epsilon_r 4.5)
				(loss_tangent 0.02)
			)
			(layer "B.Cu"
				(type "copper")
				(thickness {CU})
			)
			(layer "B.Mask"
				(type "Bottom Solder Mask")
				(thickness 0.01)
			)
			(layer "B.Paste"
				(type "Bottom Solder Paste")
			)
			(layer "B.SilkS"
				(type "Bottom Silk Screen")
			)
			(copper_finish "None")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
		(allow_soldermask_bridges_in_footprints no)
	)
""", footprint(fx, fy),
        f"""	(gr_rect
		(start {ox:.4f} {oy:.4f})
		(end {ox + w:.4f} {oy + h:.4f})
		(stroke
			(width 0.05)
			(type solid)
		)
		(fill no)
		(layer "Edge.Cuts")
		(uuid "{u()}")
	)
"""]
    if top_poly is not None:
        parts.append(zone("VOUT", "F.Cu", top_poly, ox, oy))
    if bot_poly is not None:
        parts.append(zone("VOUT", "B.Cu", bot_poly, ox, oy))
    from kitherm import models3d
    parts.append("\t(embedded_fonts no)\n")
    parts.append(models3d.embedded_files_block({STEP.name: STEP.read_bytes()}))
    parts.append(")\n")
    return "".join(parts)


def natural_h(w, h, dT):
    """Laminar natural convection on a small horizontal plate (air at the film
    temperature): up-facing 0.54 Ra^1/4, down-facing 0.27 Ra^1/4, with the
    characteristic length area / perimeter; edges as the up-facing value."""
    L = (w * h) / (2 * (w + h)) * 1e-3
    Tf = T_AMB + dT / 2 + 273.15
    k, nu, alpha = 0.0274, 1.8e-5, 2.55e-5
    ra = 9.81 * (1 / Tf) * dT * L ** 3 / (nu * alpha)
    return 0.54 * k / L * ra ** 0.25, 0.27 * k / L * ra ** 0.25


def project(n, s, board_file, use_step, h_up, h_dn, eps_cu, eps_board):
    from kitherm import parts3d
    from kitherm import project as P
    proj = P.default_project(board_file)
    proj["case"] = "baseline"
    proj["output_dir"] = f"thermal_sim/L{n}"         # one mesh per layout
    proj["materials"]["dielectric_k"] = {"dielectric 1": 0.3}
    proj["geometry"]["copper_source"] = "builtin"     # zones are pre-filled; no kicad-cli needed
    proj["_path"] = str(board_file.with_suffix(".thermal.json"))
    B = P.load_board(proj)
    fp = B.footprint("U1")
    src = P.new_source(fp, "exposed_pad", POWER, outline="courtyard")   # as the committed results were made
    src["body"]["t"] = 2.3                       # TO-252 body height
    if use_step:
        info = parts3d.part_info(proj, "U1", log=lambda m: None)
        if not info.get("ok"):
            raise SystemExit(f"layout {n}: 3D model not readable: {info.get('note')}")
        srcs = [r for r in info["rows"] if info["suggest"][r["id"]]["role"] == "source"]
        vt = sum(r["volume"] for r in srcs)
        solids = []
        for r in info["rows"]:
            sg = info["suggest"][r["id"]]
            mat = sg.get("material") or ""
            solids.append(dict(id=r["id"], name=r["name"], rgb=r["rgb"], volume_mm3=round(r["volume"], 4),
                               role=sg["role"], material=mat, k=P.MATERIALS.get(mat, 1.0),
                               power=round(POWER * r["volume"] / vt, 6) if sg["role"] == "source" else 0))
        b = info["box"]
        src["body"].update({k: round(b[k], 4) for k in ("w", "h", "cx", "cy", "t")})
        src["contact"], src["attach"] = "pads", {"t": 0.05, "k": 58.0}
        src["body_model"] = dict(enabled=True, file="", split=info.get("split", {}), key=info["key"],
                                 path=info["path"], solids=solids)
    proj["sources"] = [src]
    proj["boundaries"] = [
        dict(name="Up-facing: board, laminate", type="convection", h=round(h_up, 2), T=T_AMB,
             emissivity=eps_board, surfaces=["top_bare", "sources_top", "sources_sides"]),
        dict(name="Up-facing: copper", type="convection", h=round(h_up, 2), T=T_AMB,
             emissivity=eps_cu, surfaces=["top_cu"]),
        dict(name="Down-facing: laminate", type="convection", h=round(h_dn, 2), T=T_AMB,
             emissivity=eps_board, surfaces=["bottom_bare"]),
        dict(name="Down-facing: copper", type="convection", h=round(h_dn, 2), T=T_AMB,
             emissivity=eps_cu, surfaces=["bottom_cu"]),
        dict(name="Edges", type="convection", h=round(h_up, 2), T=T_AMB, emissivity=eps_board,
             surfaces=["edges"]),
    ]
    proj["ambient_C"] = T_AMB
    proj["mesh"] = {"fine": 0.15, "copper": 0.4, "max": 2.0}
    proj["reference"] = dict(layout=n, theta_ja_measured=s["theta_ja_to252"], top_in2=s["table_top_in2"],
                             bottom_in2=s["table_bottom_in2"], power_W=POWER,
                             note="theta_JA measured (junction); simulated: hottest point of the package")
    return proj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-step", action="store_true", help="box source instead of the KiCad TO-252-2 STEP model")
    ap.add_argument("--eps-cu", type=float, default=0.9, help="copper emissivity (0.9 = solder mask; bare ~0.1)")
    a = ap.parse_args()
    from kitherm import project as P
    ref = json.loads((HERE / "reference.json").read_text())
    summary = []
    for n in LAYOUTS:
        s = ref["sites"][str(n)]
        tab, dev, oth = site_geometry(s)
        if n == 9:
            # device land only on this side (the table counts 0 for it): scaled
            # like the layout 2 land, whose drawn 0.081 in2 is 0.066 in2 in the table
            l2 = ref["sites"]["2"]
            dev = scaled(dev, dev.area / 645.16 * l2["table_top_in2"] / l2["device_side_drawn_in2"], tab)
            oth = scaled(oth, s["table_bottom_in2"], tab)
        else:
            dev = scaled(dev, s["table_top_in2"], tab)
        fx = tab[0] - TAB_DX
        keep = unary_union([box(fx + x - w / 2 - CLEAR, tab[1] + y - h / 2 - CLEAR,
                                fx + x + w / 2 + CLEAR, tab[1] + y + h / 2 + CLEAR) for x, y, w, h in LEAD_PADS])
        if dev is not None:
            dev = dev.difference(keep)
            if dev.geom_type != "Polygon":
                dev = max(dev.geoms, key=lambda g: g.area)
        name = f"lm1117_to252_L{n}"
        bf = HERE / f"{name}.kicad_pcb"
        bf.write_text(board_text(n, s, dev, oth, tab))
        dT = s["theta_ja_to252"] * POWER
        h_up, h_dn = natural_h(*s["cell_mm"], dT)
        proj = project(n, s, bf, not a.no_step, h_up, h_dn, a.eps_cu, 0.9)
        P.save(proj, bf.with_suffix(".thermal.json"))
        summary.append((n, s["cell_mm"], dev.area / 645.16 if dev is not None else 0,
                        oth.area / 645.16 if oth is not None else 0, h_up, h_dn, s["theta_ja_to252"]))
    for n, cell, at, ab, hu, hd, th in summary:
        print(f"L{n}: board {cell[0]:.1f} x {cell[1]:.1f} mm, zone top {at:.3f} in2, bottom {ab:.3f} in2, "
              f"h up {hu:.1f} / down {hd:.1f} W/m2K, measured theta_JA {th} C/W")


if __name__ == "__main__":
    main()
