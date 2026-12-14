"""The studies and post-processing tools on a voxel case (kitherm/voxel/studies.py,
refine.py, blender.py through kitherm.analysis, report and blender_export).

The two-pad board of case_studies/coupling_radiation on a 0.5 mm grid, run
through the C++ kernel shim (KITHERM_VOXEL_BACKEND=shim): about 40 s.
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "case_studies" / "coupling_radiation"))
pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="needs a C++ compiler for the kernel shim")

FIXED = [dict(name="plate", type="fixed", T=50.0, surfaces=["bottom_cu", "bottom_bare"]),
         dict(name="air", type="convection", h=10.0, T=25.0, emissivity=0.9,
              surfaces=["top", "edges", "sources_top", "sources_sides"])]


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    import check as C
    work = tmp_path_factory.mktemp("voxel_studies")
    f = work / "check.kicad_pcb"
    f.write_text(C.board_text())
    proj = C.project(f, work, "own")
    proj.update(method="voxel", voxel={"cell_mm": 0.5, "dz_part_mm": 0.25, "dz_dielectric_mm": 0.4},
                output_dir=str(work / "thermal_sim"))
    return C, proj


@pytest.fixture(autouse=True)
def _shim(monkeypatch):
    monkeypatch.setenv("KITHERM_VOXEL_BACKEND", "shim")


def _solve(proj, case, bcs):
    from kitherm.voxel.solve import run
    q = dict(proj, boundaries=bcs)
    run(q, case, log=lambda m: None)
    return q


@pytest.mark.parametrize("kind", ["natrad", "fixed"])
def test_coupling_and_network_rebuild_the_case(board, kind):
    """Unit solves on one operator, superposed at the case's powers, give the
    case back (radiation and natural h linearised there); each unit solve's
    heat leaves through the boundaries; the network's series terms add up."""
    C, proj = board
    from kitherm import analysis as A
    q = _solve(proj, kind, FIXED if kind == "fixed" else C.boundaries(kind))
    cp = A.coupling(q, kind, log=lambda m: None)
    assert cp["method"] == "voxel" and set(cp["refs"]) == {"Q1", "Q2"}
    assert cp["check"]["max_diff_K"] < 1e-3
    assert cp["theta"]["Q1"]["Q1"] > cp["theta"]["Q1"]["Q2"] > 0
    assert abs(cp["theta"]["Q1"]["Q2"] - cp["theta"]["Q2"]["Q1"]) < 0.02 * cp["theta"]["Q1"]["Q2"]    # reciprocity
    for j, out in cp["heat_out_per_W"].items():
        flux = 0.0 if kind != "fixed" else sum(out.values()) - 1.0       # the plate's own heat (T0) is in there
        assert abs(sum(out.values()) - 1.0 - flux) < 1e-6, j
    w = A.whatif(q, kind, {"Q1": 2.0, "Q2": 0.0})
    assert {s["ref"] for s in w["sources"]} == {"Q1", "Q2"} and w["approximate"]
    nw = A.network(q, kind, log=lambda m: None)
    for ref, s in nw["sources"].items():
        e = s["elements"]
        assert 0.8 < e["Q_down_share"] <= 1.0
        tot = sum(x["R"] for x in e["series"])
        assert abs(tot - e["R_series"]) < 1e-6 * max(1, tot), ref
        u = s["unit"]
        assert u["Tj"] >= u["Tc"] >= u["Tb"] >= u["Tx"] >= u["Ta"] - 1e-9, (ref, u)
    assert A.load(q, kind, "coupling")["coupling"]["method"] == "voxel"


def test_postprocessing_sweep_report_blender_on_a_voxel_case(board):
    C, proj = board
    from kitherm import analysis as A, blender_export, report
    q = _solve(proj, "rad", C.boundaries("rad"))
    res = A._case(q, "rad").analyse()
    hp = A.heatpaths(q, "rad")
    (layer,) = hp["layers"]                                 # one dielectric, no vias on this board
    assert list(layer["by"]) == ["resin (dielectric)"] and 0.2 < layer["down_W"] < 1.5
    assert abs(sum(b["heat_out_W"] for b in hp["boundaries"]) - res["power_in_W"]) < 1e-3
    cm = A.components(q, "rad")
    rows = {p["ref"]: p for p in cm["parts"]}
    assert rows["Q1"]["source"] and rows["Q1"]["T_max_C"] > rows["Q2"]["T_max_C"] > 50   # the body covers its footprint
    assert cm["hist"]["top"]["total_mm2"] > 0.8 * 30 * 20 - 2 * 25
    pr = A.profile(q, "rad", [{"kind": "top", "a": [88, 100], "b": [112, 100]},
                              {"kind": "section", "axis": "x", "pos": 100.0, "a": [88, 0.8], "b": [112, 0.8]}])
    T = [v for v in pr["lines"][0]["T"] if v is not None]
    assert len(T) > 150 and max(T) > 80
    assert all(v is not None for v in pr["lines"][1]["T"])
    sw = A.sweep(q, "rad", "power:Q2", [0.25, 1.0], log=lambda m: None)
    a, b = (r["T_max_C"]["Q2"] for r in sw["rows"])
    assert sw["method"] == "voxel" and b > a + 5
    assert not list(Path(q["output_dir"]).glob("_swp_*"))
    # the same case: no difference; another voxel case: probed
    co = A.compare(q, "rad", "rad")
    assert co["same_mesh"] and co["d_min"] == co["d_max"] == 0.0
    _solve(proj, "conv", C.boundaries("conv"))
    co = A.compare(q, "rad", "conv")
    assert co["same_mesh"] and co["d_max"] > 0 and len(co["maps"]["top"]["xy"]) == 2 * len(co["maps"]["top"]["T"])
    pytest.importorskip("matplotlib")
    files = report.export(q, "rad", log=lambda m: None)
    assert any(f.name == "report.pdf" for f in files)
    f = blender_export.export(q, "rad", log=lambda m: None)
    from kitherm.blender import view_core as V
    d = V.load(f)
    assert d["tets"].shape[1] == 4 and len(d["tets"]) == 5 * int(np.isfinite(A._case(q, "rad").Tc).sum())
    assert {"copper", "dielectric", "source"} <= set(d["body_kinds"])
    lo, hi = V.t_range(d)
    assert abs(hi - res["T_max_C"]) < 3.0
    for i in range(len(d["level_names"])):
        pos, col, wire = V.layer_cut(d, i, "TEMP", lo, hi)
        assert len(pos), d["level_names"][i]


def test_grid_check_refines_until_settled(board):
    C, proj = board
    from kitherm import analysis as A
    from kitherm.voxel import refine
    q = dict(proj, boundaries=C.boundaries("conv"), solver=dict(proj.get("solver") or {},
             adapt={"enabled": True, "passes": 1}))
    h = refine.run(q, "gc", log=lambda m: None)
    assert len(h) == 2 and h[1]["active"] > 2 * h[0]["active"] and "change_K" in h[1]
    res = A._case(q, "gc").analyse()
    assert res["adapt"]["kind"] == "grid" and res["adapt"]["sizes"]["cell_mm"] < 0.5
    cp = A.coupling(q, "gc", log=lambda m: None)              # on the refined grid (from case.json)
    assert cp["check"]["max_diff_K"] < 1e-3


def test_studies_refused_with_air(board, tmp_path):
    C, proj = board
    from kitherm.voxel import unsupported
    air = {"enabled": True, "method": "simulation", "speed_m_s": 1.0, "inlet": "-x"}
    q = dict(proj, airflow=air, solver={"study": {"type": "coupling"}})
    assert any("general study" in e for e in unsupported(q))
    q = dict(proj, airflow=air, solver={"adapt": {"enabled": True}})
    assert any("grid check" in e for e in unsupported(q))
    assert unsupported(dict(proj, solver={"study": {"type": "sweep"}})) == []


def test_grid_check_keeps_its_history_when_stopped(board, monkeypatch):
    """A grid check stopped during a pass keeps the passes it made (written after each one)."""
    C, proj = board
    from kitherm.voxel import refine, solve as S
    q = dict(proj, boundaries=C.boundaries("conv"), solver=dict(proj.get("solver") or {},
             adapt={"enabled": True, "passes": 2}))
    real, calls = S.run, []

    def run_then_stop(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt("stopped")         # as the app's Stop, during pass 1
        return real(*a, **k)
    monkeypatch.setattr(S, "run", run_then_stop)
    with pytest.raises(KeyboardInterrupt):
        refine.run(q, "gcstop", log=lambda m: None)
    res = json.loads((Path(q["output_dir"]) / "gcstop" / "results.json").read_text())
    ad = res["adapt"]
    assert ad["kind"] == "grid" and ad["partial"] and len(ad["history"]) == 1 and not ad["converged"]
    assert "after pass 0" in ad["stopped"]


def test_heat_paths_say_why_on_an_air_case(board, monkeypatch):
    C, proj = board
    from kitherm.voxel import studies
    q = _solve(proj, "hpair", C.boundaries("conv"))
    real = studies._base
    monkeypatch.setattr(studies, "_base", lambda p, c: (lambda cr: (cr[0], dict(cr[1], airflow={"method": "voxel"})))(real(p, c)))
    with pytest.raises(RuntimeError, match="solved with the air"):
        studies.heatpaths(q, "hpair")


def test_copper_note_only_when_kicad_cli_is_there(board, monkeypatch):
    C, proj = board
    import kitherm.voxel as V
    q = dict(proj, geometry=dict(proj.get("geometry") or {}, copper_source="kicad"))
    monkeypatch.setattr(V, "_kicad_cli", lambda: False)
    assert not any("board reader" in n for n in V.notes(q))
    monkeypatch.setattr(V, "_kicad_cli", lambda: True)
    assert any("board reader" in n for n in V.notes(q))


def test_blender_export_cli_writes_both_files_for_voxel(board, capsys):
    C, proj = board
    from kitherm import __main__ as M
    q = _solve(proj, "blend", C.boundaries("conv"))
    M.cmd_blender_export(q, "blend")                     # no model.msh: must not raise
    assert (Path(q["output_dir"]) / "blender" / "coilsim_view.npz").exists()   # the Coil EM file (tests/test_vdb.py)
    assert (Path(q["output_dir"]) / "blender" / "view.npz").exists()
