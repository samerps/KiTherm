"""A heat source's default body: the package outline on the fab layer, not
the courtyard (kicad.Footprint.body_box).

The courtyard adds the placement margin: a TOLL MOSFET's courtyard is
13.8 x 10.6 mm, its package 10.375 x 9.9 mm, and a body sized from the
courtyard put its attach over bare laminate. A fab layer holding only a
pin-1 mark or a stray fragment must not shrink the body.

    python -m pytest tests/test_body_box.py -v
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kitherm import kicad, project as P  # noqa: E402
from synthetic_board import write_board  # noqa: E402


def fp(fab=None, courtyard=None, pads=((-3.0, 0.0, 1.0, 2.0), (3.0, 0.0, 1.0, 2.0)), layer="F.Cu"):
    """A footprint at the origin with smd pads (lx, ly, w, h)."""
    ps = [kicad.Pad(str(i + 1), "smd", "rect", x, y, w, h, 0.0, [layer], "N", lx=x, ly=y)
          for i, (x, y, w, h) in enumerate(pads)]
    return kicad.Footprint("Lib:Part", "U1", "X", layer, 0.0, 0.0, 0.0, pads=ps, courtyard=courtyard, fab=fab)


def test_fab_preferred_over_courtyard():
    f = fp(fab=(-2.0, -1.5, 2.0, 1.5), courtyard=(-4.0, -2.0, 4.0, 2.0))
    assert f.body_box() == (-2.0, -1.5, 2.0, 1.5) and f.body_from() == "fab"
    assert f.local_box() == (-4.0, -2.0, 4.0, 2.0)          # keep-out outline unchanged


def test_pin1_mark_alone_is_not_a_package():
    f = fp(fab=(-1.9, -1.4, -1.7, -1.2), courtyard=(-4.0, -2.0, 4.0, 2.0))
    assert f.body_box() == (-4.0, -2.0, 4.0, 2.0) and f.body_from() == "courtyard"


def test_thin_fab_fragment_falls_back():
    # a stray 0.06 mm fragment on the fab layer (seen on a Wurth WE-PD inductor)
    f = fp(fab=(-6.18, 6.12, -6.12, 6.18), courtyard=(-7.05, -6.35, 7.05, 6.34),
           pads=((-5.0, 0.0, 3.8, 5.4), (5.0, 0.0, 3.8, 5.4)))
    assert f.body_from() == "courtyard"


def test_fab_outside_courtyard_falls_back():
    f = fp(fab=(-5.0, -1.5, 5.0, 1.5), courtyard=(-4.0, -2.0, 4.0, 2.0))
    assert f.body_from() == "courtyard"


def test_no_fab_no_courtyard_uses_pads():
    f = fp()
    assert f.body_box() == (-3.5, -1.0, 3.5, 1.0) and f.body_from() == "pads"
    assert kicad.Footprint("Lib:Logo", "G1", "", "F.Cu", 0, 0, 0).body_from() == "none"


def test_gull_wing_body_narrower_than_its_pads_is_kept():
    # SOT-363: body 1.25 mm across, pads spanning 2.6 mm (48 %)
    f = fp(fab=(-0.625, -1.0, 0.625, 1.0), courtyard=(-1.6, -1.35, 1.6, 1.35),
           pads=((-0.95, -0.65, 0.7, 0.4), (0.95, -0.65, 0.7, 0.4), (-0.95, 0.65, 0.7, 0.4), (0.95, 0.65, 0.7, 0.4)))
    assert f.body_from() == "fab"


def test_new_source_takes_the_fab_outline():
    f = fp(fab=(-5.1875, -4.95, 5.1875, 4.95), courtyard=(-6.9, -5.3, 6.9, 5.3),
           pads=((-4.0, 0.0, 2.0, 9.0), (4.0, 0.0, 2.0, 9.0)))
    b = P.new_source(f, "exposed_pad", 1.0)["body"]
    assert (b["w"], b["h"], b["cx"], b["cy"]) == (10.375, 9.9, 0.0, 0.0)


FOOTPRINTS = """	(footprint "Lib:TOLL"
		(layer "{side}.Cu")
		(uuid "00000000-0000-0000-0000-00000000000{n}")
		(at {x} 110 90)
		(property "Reference" "{ref}" (at 0 0 90) (layer "{side}.SilkS"))
		(property "Value" "FET" (at 0 0 90) (layer "{side}.Fab"))
		(fp_rect (start -5.1875 -4.95) (end 5.1875 4.95) (stroke (width 0.1) (type solid)) (fill no) (layer "{side}.Fab"))
		(fp_rect (start -6.9 -5.3) (end 6.9 5.3) (stroke (width 0.05) (type solid)) (fill no) (layer "{side}.CrtYd"))
		(pad "1" smd rect (at -4 0 90) (size 9 2) (layers "{side}.Cu"))
		(pad "2" smd rect (at 4 0 90) (size 9 2) (layers "{side}.Cu"))
	)
"""


def test_parsed_board_front_and_back_fab(tmp_path):
    bf = write_board(tmp_path / "b.kicad_pcb", {})
    text = bf.read_text()
    fps = (FOOTPRINTS.format(side="F", n=1, x=106, ref="Q1") + FOOTPRINTS.format(side="B", n=2, x=114, ref="Q2"))
    bf.write_text(text.replace("\t(embedded_fonts no)", fps + "\t(embedded_fonts no)"))
    b = kicad.load_board(bf)
    for ref in ("Q1", "Q2"):
        f = b.footprint(ref)
        assert f is not None and f.body_from() == "fab", ref
        x0, y0, x1, y1 = f.body_box()
        assert (round(x1 - x0, 4), round(y1 - y0, 4)) == (10.375, 9.9), ref
        cx0, cy0, cx1, cy1 = f.local_box()
        assert (round(cx1 - cx0, 4), round(cy1 - cy0, 4)) == (13.8, 10.6), ref


def test_courtyard_outline_option():
    """The project's body_outline "courtyard" sizes new bodies from the courtyard (local_box)."""
    f = fp(fab=(-5.1875, -4.95, 5.1875, 4.95), courtyard=(-6.9, -5.3, 6.9, 5.3),
           pads=((-4.0, 0.0, 2.0, 9.0), (4.0, 0.0, 2.0, 9.0)))
    assert f.body_box("courtyard") == (-6.9, -5.3, 6.9, 5.3) and f.body_from("courtyard") == "courtyard"
    b = P.new_source(f, "exposed_pad", 1.0, outline="courtyard")["body"]
    assert (b["w"], b["h"]) == (13.8, 10.6)
    # without a courtyard, "courtyard" takes what local_box takes: the fab outline, then the pads
    g = fp(fab=(-2.0, -1.5, 2.0, 1.5))
    assert g.body_box("courtyard") == (-2.0, -1.5, 2.0, 1.5) and g.body_from("courtyard") == "fab"
    assert fp().body_from("courtyard") == "pads"


def test_project_body_outline_setting():
    assert P.body_outline({}) == "fab"
    assert P.body_outline({"body_outline": "courtyard"}) == "courtyard"
    assert P.body_outline({"body_outline": "nonsense"}) == "fab"
