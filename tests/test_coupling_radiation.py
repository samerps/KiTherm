"""The coupling matrix reproduces its case at the case's own powers when the
boundaries radiate (radiation linearised at the case's temperatures).

    python -m pytest tests/test_coupling_radiation.py -v

Builds the small two-pad board of case_studies/coupling_radiation/check.py
(about 30 s with SPARTA) and checks coupling["check"]["max_diff_K"] < 0.1 K
for h + radiation and natural h + radiation. Needs Gmsh and SciPy (skipped
without them); KT_TEST_ENGINE=elmer runs it with Elmer instead.
"""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "case_studies" / "coupling_radiation"))

pytestmark = pytest.mark.skipif(not (importlib.util.find_spec("gmsh") and importlib.util.find_spec("scipy")),
                                reason="needs Gmsh and SciPy")


@pytest.fixture(scope="module")
def solved(tmp_path_factory):
    import check as C
    from kitherm import model
    from kitherm import project as P
    work = tmp_path_factory.mktemp("coupling_radiation")
    board = work / "check.kicad_pcb"
    board.write_text(C.board_text())
    proj = C.project(board, work, os.environ.get("KT_TEST_ENGINE", "own"))
    assert not P.validate(proj)
    model.build(proj, log=lambda m: None)
    return C, proj


@pytest.mark.parametrize("kind", ["rad", "natrad"])
def test_coupling_reproduces_case_with_radiation(solved, kind):
    C, proj = solved
    from kitherm import analysis, elmer
    q = dict(proj, boundaries=C.boundaries(kind))
    elmer.solve(q, kind, log=lambda m: None)
    cp = analysis.coupling(q, kind, log=lambda m: None)
    assert cp["radiation"] and cp["rad_linearised"]
    assert cp["check"]["max_diff_K"] < C.TOL_K
    # the unit solves' boundary heat follows the frozen law: 1 W in, 1 W out
    for j, out in cp["heat_out_per_W"].items():
        assert abs(sum(out.values()) - 1.0) < 1e-3, j
