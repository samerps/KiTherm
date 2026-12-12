"""Generate the TO-247 and DPAK test boards and their kitherm projects.

    python case_studies/power_packages/make_boards.py

The same test as case_studies/to220_vertical, for two more power packages:
a TO-247 standing upright and a DPAK (TO-252) lying on its pad. Each sits on
a 50 x 50 mm, 1.6 mm, two-layer FR4 board (1 oz copper both sides, solder
mask), 1 W in the part, still air and radiation, the board flat. The KiCad
library footprints and 3D models (TO-247-3_Vertical, TO-252-2), embedded in
each board.

Boards:
  to247_plain     the TO-247's pads only
  to247_pour      plus a 24 x 14 mm drain (centre pad) pour on both sides
  to247_plain_edited / to247_pour_edited
                  the same with tools/TO-247-3_Vertical_edited.step: tab
                  joined to the centre lead, leads trimmed 2 mm below the
                  board (tools/join_tab.py)
  dpak_min        the DPAK's footprint only (the datasheets' "minimum pad")
  dpak_1in2       the drain tab's pad grown to one square inch (25.4 x
                  25.4 mm) on top (the datasheets' "1 in square PCB")

Projects (VARIANTS below): the tool's own suggestion, the moulding making
the heat, and a die (on the tab's side for the TO-247, on the tab for the
DPAK).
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
POWER = 1.0                      # W
T_AMB = 25.0
CLEAR = 0.3
METAL = "d2d1c7"                 # the library models' tab and lead colour

PKGS = {
    "to247": dict(
        mod="TO-247-3_Vertical", lib="${KICAD10_3DMODEL_DIR}/Package_TO_SOT_THT.3dshapes/TO-247-3_Vertical.step",
        pads={"1": (0.0, "G"), "2": (5.45, "D"), "3": (10.9, "S")}, pad_wh=(2.5, 4.5), centre="2",
        split={"1": [METAL]},                       # one solid: split its metal off by colour
        die=dict(on="tab", w=6.0, l=6.0, t=0.25),   # a large power MOSFET / IGBT die
    ),
    "dpak": dict(
        mod="TO-252-2", lib="${KICAD10_3DMODEL_DIR}/Package_TO_SOT_SMD.3dshapes/TO-252-2.step",
        pads={"1": (-5.04, "G"), "2": (1.26, "D"), "3": (-5.04, "S")}, pad_wh=(6.4, 5.8), centre="2",
        split={},                                   # the model's tab and leads are solids of their own
        die=dict(on="pad", w=3.0, l=3.0, t=0.25),
    ),
}
BOARDS = {
    "to247_plain": dict(pkg="to247", pour=None),
    "to247_pour": dict(pkg="to247", pour=(24.0, 14.0)),
    "to247_plain_edited": dict(pkg="to247", pour=None, step="TO-247-3_Vertical_edited.step"),
    "to247_pour_edited": dict(pkg="to247", pour=(24.0, 14.0), step="TO-247-3_Vertical_edited.step"),
    "dpak_min": dict(pkg="dpak", pour=None),
    "dpak_1in2": dict(pkg="dpak", pour=(25.4, 25.4)),
}
# the DPAK model's solids are named by UUIDs
NAMES = {"dpak": {"s1": "body (moulding)", "s2": "tab", "s3": "lead 1", "s4": "lead 2 (cut)", "s5": "lead 3"},
         "to247_edited": {"s1": "body (moulding)", "s2": "outer lead 3", "s3": "outer lead 1", "s4": "clip 1",
                          "s5": "clip 2", "s6": "tab + centre lead"}}       # join_tab.py's write order
# name: (board, setup) — "whole" (the tool's suggestion), "split" (the
# moulding makes the heat), "die" (a die on the tab). The DPAK model's tab
# and leads are solids of their own, so its "whole" is already a split.
VARIANTS = {
    "to247_plain_whole": ("to247_plain", "whole"),
    "to247_plain_split": ("to247_plain", "split"),
    "to247_plain_die": ("to247_plain", "die"),
    "to247_pour_die": ("to247_pour", "die"),
    "to247_plain_edited_die": ("to247_plain_edited", "die"),
    "to247_pour_edited_die": ("to247_pour_edited", "die"),
    "dpak_min_whole": ("dpak_min", "whole"),
    "dpak_min_die": ("dpak_min", "die"),
    "dpak_1in2_die": ("dpak_1in2", "die"),
}


def u():
    return str(uuid.uuid4())


def footprint(pkg, x, y, step_name):
    k = PKGS[pkg]
    t = (HERE / "tools" / f"{k['mod']}.kicad_mod").read_text()
    lib = "Package_TO_SOT_THT" if "THT" in k["lib"] else "Package_TO_SOT_SMD"
    t = t.replace(f'(footprint "{k["mod"]}"', f'(footprint "{lib}:{k["mod"]}"', 1)
    t = re.sub(r'\n\t\(version \d+\)\n\t\(generator "[^"]*"\)', "", t, count=1)
    t = t.replace('\t(layer "F.Cu")\n', f'\t(layer "F.Cu")\n\t(uuid "{u()}")\n\t(at {x:.4f} {y:.4f})\n', 1)
    t = t.replace('(property "Reference" "REF**"', '(property "Reference" "Q1"', 1)
    t = t.replace(f'(property "Value" "{k["mod"]}"', '(property "Value" "MOSFET"', 1)
    assert k["lib"] in t, "footprint model path changed"
    t = t.replace(k["lib"], "kicad-embed://" + step_name, 1)
    pads = k["pads"]

    def addnet(m):
        num, body = m.group(1), m.group(0)
        if num in pads:
            body = body.replace("(layers", f'(net "{pads[num][1]}")\n\t\t(layers', 1)
        return body
    t = re.sub(r'\(pad "(\w*)" (?:thru_hole|smd)[^\n]*\n(?:\t\t[^\n]*\n)*?\t\t\(layers', addnet, t)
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


HEAD = """(kicad_pcb
	(version 20260206)
	(generator "kitherm_power_packages")
	(generator_version "10.0")
	(general
		(thickness {THICK})
		(legacy_teardrops no)
	)
	(paper "A4")
	(title_block
		(title "Power package test board: {name}")
		(comment 1 "KiTherm case study (case_studies/power_packages)")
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
"""


def board_text(name, pkg, pour, step_file=None):
    k = PKGS[pkg]
    pads, (pw, ph) = k["pads"], k["pad_wh"]
    ox, oy = ORIGIN
    cx, cy = ox + SIZE / 2, oy + SIZE / 2
    if pkg == "dpak" and pour:
        # the 1 in2 pad: the tab pad's left edge stays put, the copper grows
        # right, up and down; the pour is centred on the board
        left = pads["2"][0] - pw / 2
        fx, fy = cx - pour[0] / 2 - left, cy
    else:
        fx, fy = cx - pads[k["centre"]][0], cy        # the drain pad at the board centre
    step = HERE / "tools" / (step_file or f"{k['mod']}.step")
    parts = [HEAD.format(THICK=THICK, CU=CU, diel=THICK - 2 * CU, name=name), footprint(pkg, fx, fy, step.name),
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
        if pkg == "dpak":
            x0 = fx + pads["2"][0] - pw / 2
            poly = box(x0, cy - pour[1] / 2, x0 + pour[0], cy + pour[1] / 2)
            layers = ("F.Cu",)                       # an SMD pad: the copper on its own side
        else:
            poly = box(cx - pour[0] / 2, cy - pour[1] / 2, cx + pour[0] / 2, cy + pour[1] / 2)
            # gate and source keep clear by slots open to the pour's edge
            keep = unary_union([box(fx + pads[n][0] - pw / 2 - CLEAR, fy - ph / 2 - CLEAR,
                                    fx + pads[n][0] + pw / 2 + CLEAR, cy + pour[1]) for n in ("1", "3")])
            poly = poly.difference(keep)
            layers = ("F.Cu", "B.Cu")
        assert poly.geom_type == "Polygon" and not poly.interiors
        for layer in layers:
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
            out.append(dict(id=r["id"], name=NAMES.get(info.get("_pkg"), {}).get(r["id"], r["name"]), rgb=r["rgb"], volume_mm3=round(r["volume"], 4),
                            role=s["role"], material=mat, k=P.MATERIALS.get(mat, 1.0),
                            power=round(POWER * r["volume"] / vt, 6) if s["role"] == "source" else 0))
        return out
    body = max((r for r in rows if not r.get("added")), key=lambda r: r["volume"])
    out = []
    names = dict(NAMES.get(info.get("_pkg"), {}))
    for r in rows:
        if r.get("added") == "die":
            role, mat, pw = "source", "Silicon", POWER
        elif r.get("added") == "attach":
            role, mat, pw = "conductor", "SnPb solder", 0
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


def project(name, board_file, pkg, setup, edited=False):
    from kitherm import parts3d
    from kitherm import project as P
    proj = P.default_project(board_file)
    proj["case"] = "baseline"
    proj["output_dir"] = f"thermal_sim/{name}"
    proj["materials"]["dielectric_k"] = {"dielectric 1": 0.3}
    proj["_path"] = str(HERE / f"{name}.thermal.json")
    B = P.load_board(proj)
    fp = B.footprint("Q1")
    src = P.new_source(fp, "smd_package", POWER)
    split = {} if setup == "whole" or edited else dict(PKGS[pkg]["split"])
    if setup == "die":
        split["die"] = dict(PKGS[pkg]["die"])
    info = parts3d.part_info(proj, "Q1", split=split, log=lambda m: None)
    if not info.get("ok"):
        raise SystemExit(f"{name}: 3D model not readable: {info.get('note')}")
    info["_pkg"] = pkg + ("_edited" if edited else "")
    b = info["box"]
    src["body"].update({k: round(b[k], 4) for k in ("w", "h", "cx", "cy", "t")})
    src["contact"], src["attach"] = "pads", {"t": 0.05, "k": 58.0}
    src["body_model"] = dict(enabled=True, file="", split=split, key=info["key"], path=info["path"],
                             solids=solids_for(info, setup))
    src["power"] = POWER
    proj["sources"] = [src]
    proj["boundaries"] = [dict(name="Natural convection + radiation", type="convection", h_mode="natural", h=10,
                               emissivity=0.9, T=T_AMB,
                               surfaces=["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges",
                                         "sources_top", "sources_sides"])]
    proj["ambient_C"] = T_AMB
    proj["mesh"] = {"fine": 0.2, "copper": 0.5, "max": 3.0}
    return proj, info


def main():
    from kitherm import project as P
    for name, spec in BOARDS.items():
        (HERE / f"{name}.kicad_pcb").write_text(board_text(name, spec["pkg"], spec["pour"], spec.get("step")))
    for name, (bname, setup) in VARIANTS.items():
        bf = HERE / f"{bname}.kicad_pcb"
        proj, info = project(name, bf, BOARDS[bname]["pkg"], setup, bool(BOARDS[bname].get("step")))
        P.save(proj, HERE / f"{name}.thermal.json")
        die = [r.get("place") for r in info["rows"] if r.get("added") == "die"]
        roles = {s["name"]: (s["role"], s["material"], s["power"]) for s in proj["sources"][0]["body_model"]["solids"]}
        print(name, bname, json.dumps(roles), *die)


if __name__ == "__main__":
    main()
