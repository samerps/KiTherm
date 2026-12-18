"""KiCad 9 and older store the net of a zone, via or track as a code, (net 1),
named in the board's net table, (net 1 "GND"); KiCad 10 writes the name. The
reader gives the name either way.

    python -m pytest tests/test_kicad9_nets.py -v
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from synthetic_board import write_board  # noqa: E402

from kitherm import kicad  # noqa: E402

SEG = '\t(segment (start 101 101) (end 105 101) (width 0.25) (layer "F.Cu") (net {}) (uuid "a"))\n'


def _nets(b):
    return {z.net for z in b.zones}, {v.net for v in b.vias}, {t[1] for t in b.tracks}


def test_kicad10_names(tmp_path):
    f = write_board(tmp_path / "b.kicad_pcb", {"F.Cu": 110, "B.Cu": 110})
    f.write_text(f.read_text().replace("\t(embedded_fonts no)", SEG.format('"GND"') + "\t(embedded_fonts no)"))
    assert _nets(kicad.load_board(f)) == ({"GND"}, {"GND"}, {"GND"})


def test_kicad9_net_codes_become_names(tmp_path):
    f = write_board(tmp_path / "b.kicad_pcb", {"F.Cu": 110, "B.Cu": 110})
    k10 = f.read_text()
    assert k10.count('(net "GND")') == 3          # two zones and the via
    # the same board as KiCad 9 writes it: a net table, codes on zones (with
    # net_name), vias and tracks
    k9 = (k10.replace("(version 20260206)", "(version 20241229)")
          .replace("\t(gr_rect", '\t(net 0 "")\n\t(net 1 "GND")\n\t(gr_rect', 1)
          .replace('(zone\n\t\t(net "GND")', '(zone\n\t\t(net 1)\n\t\t(net_name "GND")')
          .replace('(net "GND")', "(net 1)")
          .replace("\t(embedded_fonts no)", SEG.format("1") + "\t(embedded_fonts no)"))
    assert '(net "GND")' not in k9 and '(net_name "GND")' in k9
    f.write_text(k9)
    assert _nets(kicad.load_board(f)) == ({"GND"}, {"GND"}, {"GND"})
