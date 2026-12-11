"""A new project starts with the sizes Auto all sizes would pick, per part
(each heat source its own near / inside size from its dimensions), not one
0.1 mm size around every part; a new heat source starts at 1 W."""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kitherm import kicad  # noqa: E402
from kitherm import project as P  # noqa: E402
from synthetic_board import write_board  # noqa: E402


def test_default_mesh_is_auto_all_sizes(tmp_path):
    bf = write_board(tmp_path / "b.kicad_pcb", {"F.Cu": 110, "In1.Cu": 110, "In2.Cu": 110, "B.Cu": 110})
    proj = P.default_project(bf)
    m = proj["mesh"]
    assert m["per_part"] is True
    auto = P.auto_mesh(proj, kicad.load_board(bf))
    for k in ("fine", "copper", "max", "copper_far", "grade_mm"):
        assert m[k] == auto[k]["value"], k
    assert m["copper_far"] >= m["copper"] and m["grade_mm"][1] > m["grade_mm"][0]


def test_new_source_is_one_watt():
    fp = SimpleNamespace(ref="U1", body_box=lambda outline: (0.0, 0.0, 5.0, 4.0))
    assert P.new_source(fp)["power"] == 1.0
