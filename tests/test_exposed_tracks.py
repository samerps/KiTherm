"""KiCad 10 saves a track with a solder-mask opening (an exposed track) with
two layers, (layers "F.Cu" "F.Mask"), instead of (layer "F.Cu"). The reader
takes the copper layer from either form, for segments and for arcs.

    python -m pytest tests/test_exposed_tracks.py -v
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from synthetic_board import write_board  # noqa: E402

from kitherm import kicad  # noqa: E402

TRACKS = (
    '\t(segment (start 101 101) (end 105 101) (width 0.25) (layer "F.Cu") (net "GND") (uuid "a"))\n'
    '\t(segment (start 101 103) (end 105 103) (width 0.25) (layers "F.Cu" "F.Mask") (net "GND") (uuid "b"))\n'
    '\t(arc (start 101 105) (mid 103 104) (end 105 105) (width 0.25) (layers "B.Cu" "B.Mask") (net "GND") (uuid "c"))\n'
)


def test_exposed_tracks_load(tmp_path):
    f = write_board(tmp_path / "b.kicad_pcb", {"F.Cu": 110, "B.Cu": 110})
    f.write_text(f.read_text().replace("\t(embedded_fonts no)", TRACKS + "\t(embedded_fonts no)"))
    b = kicad.load_board(f)
    layers = [t[0] for t in b.tracks]
    assert layers[:2] == ["F.Cu", "F.Cu"]
    assert len(layers) > 3 and set(layers[2:]) == {"B.Cu"}   # the arc, in pieces
    assert {t[1] for t in b.tracks} == {"GND"}
