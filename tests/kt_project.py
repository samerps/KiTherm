"""A small, fast project for the smoke tests (CLI, HTTP API, adapt, mesh
preview, forced air): the 20 x 20 mm 4-layer test board (synthetic_board.py)
with a TOLL MOSFET Q1 on top as a 1 W heat source, KiTherm's own copper
reader (no kicad-cli), a coarse mesh (about 9,000 nodes, meshed and solved
in a few seconds), a cold plate under the board.

Each caller passes its own folder (pytest's tmp_path / tmp_path_factory),
so parallel workers (pytest-xdist) never share output folders.
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kitherm import kicad  # noqa: E402
from kitherm import project as P  # noqa: E402
from synthetic_board import write_board  # noqa: E402

TOLL = """	(footprint "Lib:TOLL"
		(layer "F.Cu")
		(uuid "00000000-0000-0000-0000-000000000001")
		(at 110 110 90)
		(property "Reference" "Q1" (at 0 0 90) (layer "F.SilkS"))
		(property "Value" "FET" (at 0 0 90) (layer "F.Fab"))
		(fp_rect (start -5.1875 -4.95) (end 5.1875 4.95) (stroke (width 0.1) (type solid)) (fill no) (layer "F.Fab"))
		(fp_rect (start -6.9 -5.3) (end 6.9 5.3) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))
		(pad "1" smd rect (at -4 0 90) (size 9 2) (layers "F.Cu") (net "GND"))
		(pad "2" smd rect (at 4 0 90) (size 9 2) (layers "F.Cu"))
	)
"""

# coarse sizes: a mesh of about 9,000 nodes (fine enough for a smoke test)
COARSE = dict(fine=0.5, copper=0.8, max=2.0, copper_far=1.5, per_part=False)

# forced air for the airflow tests: a small box, coarse air cells, 5 mm tiles
# (at 2 m/s the loop agrees in 6 rounds; with near 2.0 / part 1.5 a tile's h
# kept flipping and it stopped at 12 rounds unconverged)
AIR = {"enabled": True, "speed_m_s": 2.0, "tile_mm": 5.0,
       "mesh": {"near": 1.5, "part": 1.0, "far": 8.0, "wall": 0.8, "wall_d": 1.6},
       "margins": {"up": 10, "down": 20, "side": 5, "above": 8, "below": 5}}


def write_test_board(folder: Path) -> Path:
    """The test board with Q1 on it, in folder; returns the .kicad_pcb."""
    folder.mkdir(parents=True, exist_ok=True)
    bf = write_board(folder / "smoke.kicad_pcb", {"F.Cu": 118, "B.Cu": 118})
    bf.write_text(bf.read_text().replace("\t(embedded_fonts no)", TOLL + "\t(embedded_fonts no)"))
    return bf


def make_project(folder: Path, power=1.0, source=True, airflow=None, **extra) -> Path:
    """Write the board and its project in folder; returns the project file.

    airflow: None (off), True (AIR) or a dict merged over AIR. With airflow,
    the board's own faces get a convection boundary (the loop replaces it on
    the tiles the air touches)."""
    bf = write_test_board(Path(folder))
    proj = P.default_project(bf)
    proj["geometry"]["copper_source"] = "builtin"
    proj["mesh"].update(COARSE)
    if source:
        proj["sources"] = [P.new_source(kicad.load_board(bf).footprint("Q1"), "smd_package", power)]
    if airflow:
        a = copy.deepcopy(AIR)
        if isinstance(airflow, dict):
            a.update(airflow)
        proj["airflow"] = a
        proj["boundaries"] = [dict(name="Air", type="convection", h=10.0, T=25.0,
                                   surfaces=["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges"])]
    proj.update(extra)
    pp = P.project_path_for(bf)
    P.save(proj, pp)
    return pp


def load(pp) -> dict:
    return P.load(pp)


def results(pp, case="baseline") -> dict:
    proj = P.load(pp)
    return json.loads((P.output_dir(proj) / case / "results.json").read_text())
