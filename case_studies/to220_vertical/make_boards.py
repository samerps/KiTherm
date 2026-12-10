"""Generate the TO-220 vertical test boards and their kitherm projects.

    python case_studies/to220_vertical/make_boards.py

A TO-220 standing upright on a 50 x 50 mm, 1.6 mm, two-layer FR4 board
(1 oz copper both sides, solder mask), 1 W in the part, still air and
radiation, the board flat. The KiCad library footprint TO-220-3_Vertical and
3D model, embedded in each board.

Boards:
  to220_plain        the footprint's pads only (the nearest a board gets to a
                     datasheet's free-standing part)
  to220_pour         plus a 20 x 12 mm drain (centre pad) pour on both sides
  to220_plain_edited / to220_pour_edited
                     the same with tools/TO-220-3_Vertical_edited.step: tab
                     joined to the centre lead, leads trimmed 2 mm below the
                     board (tools/join_tab.py)

Projects (one output folder each, VARIANTS below): how the part is set up,
from the tool's default suggestion to a die on the tab.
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

ORIGIN = (100.0, 100.0)          # board top-left (KiCad mm)
SIZE = 50.0                      # board side (mm)
THICK = 1.6
CU = 0.035                       # 1 oz
POWER = 1.0                      # W: the rise is then about 75 K (Tj near 100 °C, the datasheets measure at Tj ~90 °C)
T_AMB = 25.0
POUR = (20.0, 12.0)              # drain pour, centred on the centre pad
CLEAR = 0.3
PADS = {"1": (0.0, "G"), "2": (2.54, "D"), "3": (5.08, "S")}   # footprint x, net
PAD_WH = (1.905, 2.0)
LIB = "${KICAD10_3DMODEL_DIR}/Package_TO_SOT_THT.3dshapes/TO-220-3_Vertical.step"
STEP_LIB = HERE / "tools" / "TO-220-3_Vertical.step"
STEP_EDITED = HERE / "tools" / "TO-220-3_Vertical_edited.step"
METAL = "d2d1c7"                 # the library model's tab and lead colour (split off the body)
DIE = dict(on="tab", w=4.0, l=4.0, t=0.25)   # a die about 4 x 4 mm, typical of a TO-220 MOSFET

BOARDS = {
    "to220_plain": dict(pour=False, step=STEP_LIB),
    "to220_pour": dict(pour=True, step=STEP_LIB),
    "to220_plain_edited": dict(pour=False, step=STEP_EDITED),
    "to220_pour_edited": dict(pour=True, step=STEP_EDITED),
}
# name: (board, setup, extra) — setup: "whole" (the tool's suggestion for the
# unsplit model), "split" (metal split off; the body makes the heat), "die"
# (metal split off, a die on the tab), "die_noholefill" (as die, with the
# plated holes empty and no fillet: the tool before the hole fill)
VARIANTS = {
    "plain_whole": ("to220_plain", "whole", {}),
    "plain_split": ("to220_plain", "split", {}),
    "plain_die": ("to220_plain", "die", {}),
    "plain_die_nofill": ("to220_plain", "die", dict(pth_fill_k=0.0, fillet=0.0)),
    "pour_die": ("to220_pour", "die", {}),
    "plain_edited_die": ("to220_plain_edited", "die", {}),
    "pour_edited_die": ("to220_pour_edited", "die", {}),
    "pour_edited_die_nofill": ("to220_pour_edited", "die", dict(pth_fill_k=0.0, fillet=0.0)),
    "pour_edited_die_nofillet": ("to220_pour_edited", "die", dict(fillet=0.0)),
}


def u():
    return str(uuid.uuid4())


def footprint(x, y, step_name):
    t = (HERE / "tools" / "TO-220-3_Vertical.kicad_mod").read_text()
    t = t.replace('(footprint "TO-220-3_Vertical"', '(footprint "Package_TO_SOT_THT:TO-220-3_Vertical"', 1)
    t = re.sub(r'\n\t\(version \d+\)\n\t\(generator "[^"]*"\)', "", t, count=1)
    t = t.replace('\t(layer "F.Cu")\n', f'\t(layer "F.Cu")\n\t(uuid "{u()}")\n\t(at {x:.4f} {y:.4f})\n', 1)
    t = t.replace('(property "Reference" "REF**"', '(property "Reference" "Q1"', 1)
    t = t.replace('(property "Value" "TO-220-3_Vertical"', '(property "Value" "MOSFET"', 1)
    assert LIB in t, "footprint model path changed"
    t = t.replace(LIB, "kicad-embed://" + step_name, 1)

    def addnet(m):
        num, body = m.group(1), m.group(0)
        if num in PADS:
            body = body.replace("(layers", f'(net "{PADS[num][1]}")\n\t\t(layers', 1)
        return body
    t = re.sub(r'\(pad "(\w*)" thru_hole[^\n]*\n(?:\t\t[^\n]*\n)*?\t\t\(layers', addnet, t)
    return "\t" + t.strip().replace("\n", "\n\t") + "\n"


def zone(net, layer, poly):
    pts = list(poly.exterior.coords)[:-1]
    xy = " ".join(f"(xy {x:.4f} {y:.4f})" for x, y in pts)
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


def board_text(name, pour, step):
    ox, oy = ORIGIN
    fx, fy = ox + SIZE / 2 - PADS["2"][0], oy + SIZE / 2       # centre pad at the board centre
    diel = THICK - 2 * CU
    parts = [f"""(kicad_pcb
	(version 20260206)
	(generator "kitherm_to220_vertical")
	(generator_version "10.0")
	(general
		(thickness {THICK})
		(legacy_teardrops no)
	)
	(paper "A4")
	(title_block
		(title "TO-220 vertical test board: {name}")
		(comment 1 "KiTherm case study (case_studies/to220_vertical)")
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
""", footprint(fx, fy, step.name),
        f"""	(gr_rect
		(start {ox:.4f} {oy:.4f})
		(end {ox + SIZE:.4f} {oy + SIZE:.4f})
		(stroke
			(width 0.05)
			(type solid)
		)
		(fill no)
		(layer "Edge.Cuts")
		(uuid "{u()}")
	)
"""]
    if pour:
        cx, cy = ox + SIZE / 2, oy + SIZE / 2
        poly = box(cx - POUR[0] / 2, cy - POUR[1] / 2, cx + POUR[0] / 2, cy + POUR[1] / 2)
        # the gate and source pads keep clear, by slots open to the pour's
        # edge (where their tracks would leave), so the pour stays one polygon
        keep = unary_union([box(fx + PADS[n][0] - PAD_WH[0] / 2 - CLEAR, fy - PAD_WH[1] / 2 - CLEAR,
                                fx + PADS[n][0] + PAD_WH[0] / 2 + CLEAR, cy + POUR[1]) for n in ("1", "3")])
        poly = poly.difference(keep)
        assert poly.geom_type == "Polygon" and not poly.interiors
        for layer in ("F.Cu", "B.Cu"):
            parts.append(zone("D", layer, poly))
    from kitherm import models3d
    parts.append("\t(embedded_fonts no)\n")
    parts.append(models3d.embedded_files_block({step.name: step.read_bytes()}))
    parts.append(")\n")
    return "".join(parts)


def solids_for(info, setup):
    """body_model solids: roles and materials per setup."""
    from kitherm import project as P
    rows = info["rows"]
    if setup == "whole":                       # the tool's own suggestion
        sg = info["suggest"]
        src = [r for r in rows if sg[r["id"]]["role"] == "source"]
        vt = sum(r["volume"] for r in src) or 1.0
        out = []
        for r in rows:
            s = sg[r["id"]]
            mat = s.get("material") or ""
            out.append(dict(id=r["id"], name=r["name"], rgb=r["rgb"], volume_mm3=round(r["volume"], 4),
                            role=s["role"], material=mat, k=P.MATERIALS.get(mat, 1.0),
                            power=round(POWER * r["volume"] / vt, 6) if s["role"] == "source" else 0))
        return out
    body = max((r for r in rows if not r.get("added")), key=lambda r: r["volume"])
    names = {}
    if all(r["name"].startswith("Open CASCADE") for r in rows if not r.get("added")):   # the edited model
        metal = sorted((r for r in rows if not r.get("added") and r is not body), key=lambda r: -r["volume"])
        names = {body["id"]: "body (moulding)", metal[0]["id"]: "tab + centre lead"}
        names.update({r["id"]: f"outer lead {i + 1}" for i, r in enumerate(metal[1:])})
    out = []
    for r in rows:
        if r.get("added") == "die":
            role, mat, pw = "source", "Silicon", POWER
        elif r.get("added") == "attach":
            role, mat, pw = "conductor", "SnPb solder", 0          # soft-solder die attach (power packages)
        elif r["id"] == body["id"]:
            if setup == "split":
                role, mat, pw = "source", "IC package body (effective)", POWER
            else:
                role, mat, pw = "conductor", "Mold compound (package)", 0
        else:
            role, mat, pw = "conductor", "Copper alloy leadframe (C194)", 0
        out.append(dict(id=r["id"], name=names.get(r["id"], r["name"]), rgb=r["rgb"], volume_mm3=round(r["volume"], 4),
                        role=role, material=mat, k=P.MATERIALS.get(mat, 1.0), power=pw))
    return out


def project(name, board_file, setup, extra, edited):
    from kitherm import parts3d
    from kitherm import project as P
    proj = P.default_project(board_file)
    proj["case"] = "baseline"
    proj["output_dir"] = f"thermal_sim/{name}"
    proj["materials"]["dielectric_k"] = {"dielectric 1": 0.3}
    if "pth_fill_k" in extra:
        proj["materials"]["pth_fill_k"] = extra["pth_fill_k"]
    proj["_path"] = str(HERE / f"{name}.thermal.json")
    B = P.load_board(proj)
    fp = B.footprint("Q1")
    src = P.new_source(fp, "smd_package", POWER)
    split = {}
    if setup != "whole" and not edited:
        split["1"] = [METAL]
    if setup == "die":
        split["die"] = dict(DIE)
    info = parts3d.part_info(proj, "Q1", split=split, log=lambda m: None)
    if not info.get("ok"):
        raise SystemExit(f"{name}: 3D model not readable: {info.get('note')}")
    b = info["box"]
    src["body"].update({k: round(b[k], 4) for k in ("w", "h", "cx", "cy", "t")})
    src["contact"], src["attach"] = "pads", {"t": 0.05, "k": 58.0}
    src["body_model"] = dict(enabled=True, file="", split=split, key=info["key"], path=info["path"],
                             solids=solids_for(info, setup))
    if "fillet" in extra:
        src["body_model"]["fillet"] = extra["fillet"]
    src["power"] = POWER
    proj["sources"] = [src]
    proj["boundaries"] = [dict(name="Natural convection + radiation", type="convection", h_mode="natural", h=10,
                               emissivity=0.9, T=T_AMB,
                               surfaces=["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges",
                                         "sources_top", "sources_sides"])]
    proj["ambient_C"] = T_AMB
    proj["mesh"] = {"fine": 0.2, "copper": 0.5, "max": 3.0}
    return proj


def main():
    from kitherm import project as P
    for name, spec in BOARDS.items():
        (HERE / f"{name}.kicad_pcb").write_text(board_text(name, spec["pour"], spec["step"]))
    for name, (bname, setup, extra) in VARIANTS.items():
        bf = HERE / f"{bname}.kicad_pcb"
        proj = project(name, bf, setup, extra, BOARDS[bname]["step"] is STEP_EDITED)
        P.save(proj, HERE / f"{name}.thermal.json")
        roles = {s["name"]: (s["role"], s["material"], s["power"]) for s in proj["sources"][0]["body_model"]["solids"]}
        print(name, bname, json.dumps(roles))


if __name__ == "__main__":
    main()
