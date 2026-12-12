"""Two small boards with fine copper features, for the local refinement check
(plan phase 5: "QFN thermal pad and thermal-relief spoke cases converge within
1 % of the Gmsh path").

    python case_studies/voxel_parts/make_fine_boards.py

Both: 30 x 30 mm, 1.6 mm FR4, two layers of 1 oz copper, solder mask, flat,
still air at 25 C (natural convection + radiation, emissivity 0.9 on every
surface). Copper from KiTherm's own reader (geometry.copper_source
"builtin"), so both methods see the same copper.

  spokes  a 4 x 4 mm part (box model, 0.5 W) on a 3 x 3 mm pad that a
          thermal relief joins to a 20 x 20 mm top pour: 0.4 mm clearance,
          four 0.4 mm spokes; no copper on the bottom. All the heat into the
          pour crosses the spokes.
  qfn     a 5 x 5 mm QFN-32 (0.5 mm pitch, 0.25 x 0.7 mm pins; box model,
          1 W) whose 3.3 x 3.3 mm thermal pad carries nine 0.3 mm vias to a
          25 x 25 mm bottom pour; each pin has a 0.2 mm track 3 mm long.

Writes <name>.kicad_pcb and <name>.thermal.json here.
"""
import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

O = (100.0, 100.0)            # board top-left (KiCad mm)
SIZE = 30.0
THICK, CU = 1.6, 0.035
C = (O[0] + SIZE / 2, O[1] + SIZE / 2)


def u():
    return str(uuid.uuid4())


HEAD = """(kicad_pcb
	(version 20260206)
	(generator "kitherm_voxel_parts")
	(generator_version "10.0")
	(general
		(thickness {THICK})
		(legacy_teardrops no)
	)
	(paper "A4")
	(layers
		(0 "F.Cu" signal)
		(2 "B.Cu" signal)
		(13 "F.Paste" user)
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(25 "Edge.Cuts" user)
		(31 "F.CrtYd" user "F.Courtyard")
		(35 "F.Fab" user)
	)
	(setup
		(stackup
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
			(copper_finish "None")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
		(allow_soldermask_bridges_in_footprints no)
	)
	(net 0 "")
	(net 1 "GND")
	(net 2 "SIG")
"""


def rect_pts(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def zone(layer, pts, net="GND"):
    xy = " ".join(f"(xy {x:.4f} {y:.4f})" for x, y in pts)
    return f"""	(zone
		(net "{net}")
		(layer "{layer}")
		(uuid "{u()}")
		(hatch edge 0.5)
		(connect_pads yes (clearance 0.4))
		(min_thickness 0.2)
		(fill yes (thermal_gap 0.4) (thermal_bridge_width 0.4))
		(polygon (pts {xy}))
		(filled_polygon (layer "{layer}") (pts {xy}))
	)
"""


def segment(x0, y0, x1, y1, w, layer="F.Cu", net="GND"):
    return f"""	(segment (start {x0:.4f} {y0:.4f}) (end {x1:.4f} {y1:.4f}) (width {w}) (layer "{layer}") (net "{net}") (uuid "{u()}"))
"""


def via(x, y, size=0.6, drill=0.3, net="GND"):
    return f"""	(via (at {x:.4f} {y:.4f}) (size {size}) (drill {drill}) (layers "F.Cu" "B.Cu") (net "{net}") (uuid "{u()}"))
"""


def footprint(ref, name, pads, body):
    """pads: [(number, dx, dy, w, h, net)], body: (w, h) of the F.Fab outline."""
    bw, bh = body
    ps = "".join(f"""		(pad "{n}" smd rect (at {dx:.4f} {dy:.4f}) (size {w:.4f} {h:.4f}) (layers "F.Cu" "F.Mask" "F.Paste") (net "{net}") (uuid "{u()}"))
""" for n, dx, dy, w, h, net in pads)
    return f"""	(footprint "KiTherm:{name}"
		(layer "F.Cu")
		(uuid "{u()}")
		(at {C[0]:.4f} {C[1]:.4f})
		(property "Reference" "{ref}" (at 0 -4 0) (layer "F.SilkS") (uuid "{u()}"))
		(property "Value" "{name}" (at 0 4 0) (layer "F.Fab") (uuid "{u()}"))
		(attr smd)
		(fp_rect (start {-bw / 2:.4f} {-bh / 2:.4f}) (end {bw / 2:.4f} {bh / 2:.4f}) (stroke (width 0.1) (type solid)) (fill no) (layer "F.Fab") (uuid "{u()}"))
		(fp_rect (start {-bw / 2 - 0.25:.4f} {-bh / 2 - 0.25:.4f}) (end {bw / 2 + 0.25:.4f} {bh / 2 + 0.25:.4f}) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd") (uuid "{u()}"))
{ps}	)
"""


def outline():
    return f"""	(gr_rect (start {O[0]:.4f} {O[1]:.4f}) (end {O[0] + SIZE:.4f} {O[1] + SIZE:.4f}) (stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "{u()}"))
"""


def spokes_board():
    cx, cy = C
    pad, gap, sw, pour = 3.0, 0.4, 0.4, 20.0
    a = pad / 2 + gap                     # the hole's half-size
    P = pour / 2
    parts = [HEAD.format(THICK=THICK, CU=CU, diel=THICK - 2 * CU), outline(),
             footprint("U1", "Pad3x3", [("1", 0, 0, pad, pad, "GND")], (4.0, 4.0))]
    # the pour with a square hole, as four zones (left, right, bottom, top)
    for x0, y0, x1, y1 in ((cx - P, cy - P, cx - a, cy + P), (cx + a, cy - P, cx + P, cy + P),
                           (cx - a, cy - P, cx + a, cy - a), (cx - a, cy + a, cx + a, cy + P)):
        parts.append(zone("F.Cu", rect_pts(x0, y0, x1, y1)))
    # four spokes, from the pad's centre lines across the gap into the pour
    r = pad / 2 - 0.2
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        parts.append(segment(cx + dx * r, cy + dy * r, cx + dx * (a + 0.3), cy + dy * (a + 0.3), sw))
    parts.append(")\n")
    return "".join(parts)


def qfn_board():
    cx, cy = C
    body, pitch, n, pw, pl, ep = 5.0, 0.5, 8, 0.25, 0.7, 3.3
    pads = [("33", 0.0, 0.0, ep, ep, "GND")]
    tracks = []
    e = body / 2 - pl / 2 + 0.1           # pin centre from the part's centre
    k = 1
    for side in range(4):
        for i in range(n):
            t = (i - (n - 1) / 2) * pitch
            if side == 0:
                x, y, w, h, d = t, e, pw, pl, (0, 1)
            elif side == 1:
                x, y, w, h, d = e, -t, pl, pw, (1, 0)
            elif side == 2:
                x, y, w, h, d = -t, -e, pw, pl, (0, -1)
            else:
                x, y, w, h, d = -e, t, pl, pw, (-1, 0)
            pads.append((str(k), x, y, w, h, "SIG"))
            # KiCad y runs down: footprint dy is board +y
            tracks.append(segment(cx + x, cy + y, cx + x + 3.0 * d[0], cy + y + 3.0 * d[1], 0.2, net="SIG"))
            k += 1
    parts = [HEAD.format(THICK=THICK, CU=CU, diel=THICK - 2 * CU), outline(),
             footprint("U1", "QFN-32_5x5_P0.5", pads, (body, body))]
    parts += tracks
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            parts.append(via(cx + i * 1.1, cy + j * 1.1))
    parts.append(zone("B.Cu", rect_pts(cx - 12.5, cy - 12.5, cx + 12.5, cy + 12.5)))
    parts.append(")\n")
    return "".join(parts)


def project(name, power):
    from kitherm import project as P
    pcb = HERE / f"{name}.kicad_pcb"
    proj = P.default_project(pcb)
    proj["output_dir"] = f"thermal_sim/{name}"
    proj["geometry"]["copper_source"] = "builtin"
    proj["materials"]["dielectric_k"] = {"dielectric 1": 0.3}
    proj["boundaries"] = [{"name": "Natural convection + radiation", "type": "convection", "h_mode": "natural",
                           "h": 10, "emissivity": 0.9,
                           "surfaces": ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges",
                                        "sources_top", "sources_sides"]}]
    proj["_path"] = str(HERE / f"{name}.thermal.json")
    B = P.load_board(proj)
    src = P.new_source(B.footprint("U1"), "smd_package", power)
    src["contact"] = "pads"
    proj["sources"] = [src]
    proj.pop("_path")
    (HERE / f"{name}.thermal.json").write_text(json.dumps(proj, indent=1) + "\n")
    return proj


def main():
    for name, text, power in (("spokes", spokes_board(), 0.5), ("qfn", qfn_board(), 1.0)):
        (HERE / f"{name}.kicad_pcb").write_text(text)
        p = project(name, power)
        s = p["sources"][0]
        print(f"{name}: body {s['body']['w']} x {s['body']['h']} x {s['body']['t']} mm, k {s['body']['k']}, "
              f"{s['power']} W, mesh {p['mesh']}")


if __name__ == "__main__":
    main()
