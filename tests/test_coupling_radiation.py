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
sys.path.insert(0, str(ROOT / "case_studies" / "coupling_radiation"))

pytestmark = [pytest.mark.skipif(not (importlib.util.find_spec("gmsh") and importlib.util.find_spec("scipy")),
                                 reason="needs Gmsh and SciPy"),
              pytest.mark.slow]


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


FIXED = [dict(name="plate", type="fixed", T=50.0, surfaces=["bottom_cu", "bottom_bare"]),
         dict(name="air", type="convection", h=10.0, T=25.0, emissivity=0.9,
              surfaces=["top", "edges", "sources_top", "sources_sides"])]


@pytest.mark.skipif(os.environ.get("KT_TEST_ENGINE", "own") != "own", reason="the one-factor solve is the own engine's")
@pytest.mark.parametrize("kind", ["natrad", "fixed"])
def test_one_factor_solve_equals_one_solve_per_source(solved, kind, monkeypatch):
    """The own engine solves the unit cases on one factorisation (fem.solve_case_units).
    It must give what one full solve per source gives, also with a fixed boundary
    away from the reference temperature (the zero-power field and fixed-node heat)."""
    C, proj = solved
    from kitherm import analysis, elmer
    q = dict(proj, boundaries=FIXED if kind == "fixed" else C.boundaries(kind))
    elmer.solve(q, kind, log=lambda m: None)
    got = {}
    for b in ("0", "1"):
        monkeypatch.setenv("KT_CPL_BATCH", b)
        lines = []
        cp = analysis.coupling(q, kind, log=lines.append)
        nw = analysis.network(q, kind, log=lambda m: None)
        got[b] = (cp, nw, any("one factor" in l for l in lines))
    (c0, n0, used0), (c1, n1, used1) = got["0"], got["1"]
    assert not used0 and used1
    assert c0["zero_solved"] == c1["zero_solved"] == (kind == "fixed")
    for i in c0["refs"]:
        for j in c0["refs"]:
            assert abs(c0["theta"][i][j] - c1["theta"][i][j]) < 1e-6, (i, j)
    for j in c0["refs"]:
        for k, v in c0["heat_out_per_W"][j].items():
            assert abs(v - c1["heat_out_per_W"][j][k]) < 1e-8, (j, k)
    for r, s0 in n0["sources"].items():
        for e0, e1 in zip(s0["elements"]["series"], n1["sources"][r]["elements"]["series"]):
            assert abs(e0["R"] - e1["R"]) <= 1e-4 * max(1.0, abs(e0["R"])), (r, e0.get("key"))
    assert c1["check"]["max_diff_K"] < C.TOL_K
    # nothing left behind
    assert not list(analysis.P.output_dir(q).glob("_cpl_*"))


@pytest.mark.skipif(os.environ.get("KT_TEST_ENGINE", "own") != "own", reason="the one-factor solve is the own engine's")
def test_one_factor_solve_falls_back(solved, monkeypatch):
    """If the one-factor solve fails, the study solves each source in turn."""
    C, proj = solved
    from kitherm import analysis, elmer
    q = dict(proj, boundaries=C.boundaries("conv"))
    elmer.solve(q, "conv", log=lambda m: None)
    monkeypatch.setenv("KT_CPL_BATCH_FAIL", "1")
    lines = []
    cp = analysis.coupling(q, "conv", log=lines.append)
    assert any("solving each source in turn" in l for l in lines)
    assert cp["check"]["max_diff_K"] < C.TOL_K
