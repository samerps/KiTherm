"""Via tenting and the solder-mask openings (mask.openings).

A via is tented (masked) unless its own (tenting ...) or, failing that, the
board's setup says otherwise; an untented via gets an opening of its land,
grown by the pad-to-mask clearance, on each outer side it reaches. Under a
cold plate an untented via's land then touches the plate directly (through
any interface layer only), not through the mask."""
from kitherm import kicad as K
from kitherm import mask as M

T = {"F": True, "B": True}


def test_tenting_node_forms():
    assert M.via_tenting(None, T) == T
    assert M.via_tenting(["tenting", ["front", "no"], ["back", "no"]], T) == {"F": False, "B": False}
    assert M.via_tenting(["tenting", ["front", "no"]], T) == {"F": False, "B": True}      # back: the default
    assert M.via_tenting(["tenting", "front"], None) == {"F": True, "B": False}           # KiCad 8: sides listed
    assert M.via_tenting(["tenting"], None) == {"F": False, "B": False}


def _board(setup_tenting: str, vias: str) -> str:
    return f"""(kicad_pcb (version 20241229) (generator "pcbnew")
  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal)
          (1 "F.Mask" user) (3 "B.Mask" user) (25 "Edge.Cuts" user))
  (setup (pad_to_mask_clearance 0.05) {setup_tenting})
  (net 0 "")
  (gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts") (fill no))
  {vias}
)"""


VIAS = """
  (via (at 5 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (tenting (front no) (back no)) (net 0))
  (via (at 10 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 0))
  (via blind (at 15 5) (size 0.6) (drill 0.3) (layers "F.Cu" "In1.Cu") (tenting (front no) (back no)) (net 0))
  (via (at 5 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (tenting (front yes) (back no)) (net 0))
"""


def test_openings_follow_tenting(tmp_path):
    f = tmp_path / "b.kicad_pcb"
    f.write_text(_board("(tenting (front yes) (back yes))", VIAS))
    op = M.openings(f)
    # front: the untented through via and the blind via; back: both through vias untented on the back
    assert op["count"]["F"]["vias"] == 2 and op["count"]["B"]["vias"] == 2
    r = max(abs(x - 5) for x, y in op["B"][0])
    assert abs(r - 0.35) < 1e-6                                     # land 0.6 + 2 x 0.05 clearance


def test_board_default_untented(tmp_path):
    f = tmp_path / "b.kicad_pcb"
    f.write_text(_board("(tenting (front no) (back no))", VIAS))
    op = M.openings(f)
    assert op["count"]["F"]["vias"] == 3 and op["count"]["B"]["vias"] == 3   # the (front yes) via stays tented on F


def test_no_setting_is_tented(tmp_path):
    f = tmp_path / "b.kicad_pcb"
    f.write_text(_board("", VIAS.replace("(tenting (front no) (back no))", "").replace("(tenting (front yes) (back no))", "")))
    op = M.openings(f)
    assert op["count"]["F"]["vias"] == 0 and op["count"]["B"]["vias"] == 0


def test_buck_board():
    op = M.openings("examples/buck_dcdc/buck_dcdc.kicad_pcb")
    assert op["count"]["B"]["vias"] == 19 and op["count"]["F"]["vias"] == 19
