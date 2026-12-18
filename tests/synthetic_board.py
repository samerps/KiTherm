"""A tiny 4-layer KiCad 10 board for tests: 20 x 20 mm at (100, 100), one
filled zone per copper layer on net GND and a through via at (104, 110).
Each zone's right edge is chosen by the test, so it can lie exactly on, or a
hair off, a region edge (tests/test_region_edge.py)."""
import uuid
from pathlib import Path

CU = 0.035
STACK = [("F.Cu", "copper", CU), ("dielectric 1", "prepreg", 0.2), ("In1.Cu", "copper", CU),
         ("dielectric 2", "core", 1.06), ("In2.Cu", "copper", CU), ("dielectric 3", "prepreg", 0.2),
         ("B.Cu", "copper", CU)]
THICK = sum(t for _, _, t in STACK)


def _u():
    return str(uuid.uuid4())


def _zone(layer, x0, y0, x1, y1):
    xy = " ".join(f"(xy {x:.6f} {y:.6f})" for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
    return f"""	(zone
		(net "GND")
		(layer "{layer}")
		(uuid "{_u()}")
		(hatch edge 0.5)
		(connect_pads yes (clearance 0.2))
		(min_thickness 0.2)
		(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3))
		(polygon (pts {xy}))
		(filled_polygon (layer "{layer}") (pts {xy}))
	)
"""


def write_board(path: Path, right_edges: dict) -> Path:
    """right_edges: {copper layer: right edge x (mm) of its zone}; each zone
    spans x 102..edge, y 102..118 (KiCad mm)."""
    stack = "\n".join(f'\t\t\t(layer "{n}" (type "{t}") (thickness {th})'
                      + (' (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))' if t != "copper" else ")")
                      for n, t, th in STACK)
    zones = "".join(_zone(l, 102, 102, x1, 118) for l, x1 in right_edges.items())
    path.write_text(f"""(kicad_pcb
	(version 20260206)
	(generator "kitherm_test")
	(generator_version "10.0")
	(general (thickness {THICK:.3f}) (legacy_teardrops no))
	(paper "A4")
	(layers
		(0 "F.Cu" signal)
		(4 "In1.Cu" signal)
		(6 "In2.Cu" signal)
		(2 "B.Cu" signal)
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(25 "Edge.Cuts" user)
	)
	(setup
		(stackup
{stack}
			(copper_finish "None")
			(dielectric_constraints no)
		)
		(pad_to_mask_clearance 0)
	)
	(gr_rect
		(start 100 100)
		(end 120 120)
		(stroke (width 0.05) (type solid))
		(fill no)
		(layer "Edge.Cuts")
		(uuid "{_u()}")
	)
{zones}	(via
		(at 104 110)
		(size 0.6)
		(drill 0.3)
		(layers "F.Cu" "B.Cu")
		(net "GND")
		(uuid "{_u()}")
	)
	(embedded_fonts no)
)
""")
    return path
