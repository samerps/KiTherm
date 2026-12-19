"""Forced and still air on the mesh method (airbox/, flow.py, airflow.py,
airview.py), on the small smoke-test board (kt_project.py): a coarse air box,
SPARTA's (or SciPy's) own flow solver, no Elmer.

- a 2 m/s fan: the board <-> air loop settles, the heat balances, the air
  field and its views are written; the one-way check and the saved-h
  ("frozen") solve reuse that flow;
- a slow fan with buoyancy (the pseudo-time / steady buoyant rounds);
- still air: the quick method at 0 m/s (natural convection), the refusal of
  a fan-less simulation without buoyancy, and a buoyant still-air round that
  does not settle in its step limit: FlowNotSettled, and the case keeps no
  results.

About 25 s in all on one core (the slow fan's buoyant loop is the longest, 8 s).

    python -m pytest tests/test_air_mesh_method.py -v
"""
import json
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kt_project as K  # noqa: E402

pytest.importorskip("numpy")
pytest.importorskip("scipy")
try:
    from kitherm.gmsh_loader import import_gmsh
    import_gmsh()
except Exception:          # noqa: BLE001
    pytest.skip("Gmsh is not available", allow_module_level=True)

from kitherm import airbox, airview, elmer, model, results  # noqa: E402
from kitherm import project as P  # noqa: E402

LOG = []


def log(msg):
    LOG.append(str(msg))


def unpack(blob: bytes) -> dict:
    """airview._pack's header (JSON after a 4-byte length)."""
    n = struct.unpack("<I", blob[:4])[0]
    head = json.loads(blob[4:4 + n])
    assert len(blob) > 4 + n
    return head


@pytest.fixture(scope="module")
def forced(tmp_path_factory):
    """The 2 m/s fan: board mesh, then the board <-> air loop (case 'forced')."""
    pp = K.make_project(tmp_path_factory.mktemp("forced"), power=1.0, airflow=True)
    proj = P.load(pp)
    model.build(proj, log=log)
    s = airbox.run_board_loop(proj, "forced", log=log)
    return proj, s


def test_forced_air_loop_settles_and_balances(forced):
    proj, s = forced
    assert s["converged"] and 1 <= s["rounds"] <= 12
    assert s["power_in_W"] == pytest.approx(1.0)
    assert abs(s["board_energy_error_pct"]) < 0.5
    q1 = s["sources"]["Q1"]
    assert 25.0 < q1["T_max_C"] < 150.0 and q1["rth_K_per_W"] == pytest.approx(q1["rise_K"], rel=1e-6)
    assert s["tiles"]["board"] > 0 and s["tiles"]["air"] > 0 and not s["buoyancy"]
    out = P.output_dir(proj)
    r = json.loads((out / "forced" / "results.json").read_text())
    assert r["sources"][0]["ref"] == "Q1"
    assert (out / "forced" / "air_field.npz").exists()
    assert any("converged in" in m for m in LOG)


def test_air_views(forced):
    """The Mesh step's air shell and cut, Results' T and speed sections."""
    proj, s = forced
    out = P.output_dir(proj)
    m = json.loads((out / "model.json").read_text())
    from kitherm.server import air_state
    st = air_state(proj, m)
    assert st["exists"] and st["key"]
    head = unpack(airview.shell_payload(out, st["key"], m))
    assert head["lines"] > 0                       # the box, board and parts as edges
    head = unpack(airview.mesh_payload(out, st["key"], m, "along", None))
    assert head["lines"] > 0 and head["cells"] > 0
    for field in ("T", "speed"):
        for plane in ("along", "across", "level"):
            head = unpack(airview.field_payload(out, "forced", m, plane, None, field, "board"))
            assert head["values"] and head["nodes"] > 0, (field, plane)


def test_one_way_check_reuses_the_flow(forced):
    """`kitherm airflow --case forced`: the air mesh and flow (cached) and the
    one-way air check at that case's board temperatures."""
    proj, _ = forced
    summ = airbox.run(proj, "forced", log=log)
    assert summ["mesh"]["nodes"] > 0 and summ["flow"]
    ow = summ["one_way"]
    assert ow and json.dumps(ow)
    out = P.output_dir(proj)
    assert (out / "air" / summ["mesh"]["key"] / "one_way_forced.json").exists()
    assert (out / "air" / "summary.json").exists()


def test_frozen_h_matches_the_loop(forced):
    """The saved-h solve (one board solve with the loop's h per tile) lands
    on the loop's own answer for the same powers."""
    proj, s = forced
    p2 = dict(proj, airflow=dict(proj["airflow"], method="frozen", frozen_case="forced"))
    fr = airbox.run_frozen(p2, "frozen", log=log)
    out = P.output_dir(proj)
    r = json.loads((out / "frozen" / "results.json").read_text())
    t_loop = s["sources"]["Q1"]["T_max_C"]
    t_frozen = r["sources"][0]["T_max_C"]
    assert t_frozen == pytest.approx(t_loop, abs=0.5), (fr, t_loop, t_frozen)
    saved = airbox.frozen_sources(out)
    assert any(x["case"] == "forced" for x in saved)


def test_card_values(forced):
    """What the Forced-air card shows: textbook h, tall parts, Richardson."""
    proj, _ = forced
    m = json.loads((P.output_dir(proj) / "model.json").read_text())
    st = airbox.settings(proj, m)
    tb = airbox.textbook_h(m, st)
    assert tb["h"] > 0
    assert isinstance(airbox.tall_parts(m, st), list)
    ri = airbox.richardson_est(m, st)
    assert ri is not None and 0 < ri < 1          # 2 m/s over 20 mm: the fan wins
    assert airbox.flow_axis(st) == (0, 1.0)
    assert airbox.inlet_speed(st, airbox.domain(m, st, airbox.part_boxes(m))[0]) == pytest.approx(2.0)


def test_slow_fan_with_buoyancy(tmp_path):
    """0.5 m/s with buoyancy: the air's flow and temperature solved together
    each round; hotter than the 2 m/s fan, cooler than nothing."""
    pp = K.make_project(tmp_path, power=1.0, airflow=dict(speed_m_s=0.5, buoyancy=True))
    proj = P.load(pp)
    s = airbox.run_board_loop(proj, "slow", log=log)
    assert s["converged"] and s["buoyancy"]
    assert abs(s["board_energy_error_pct"]) < 0.5
    assert 25.0 < s["sources"]["Q1"]["T_max_C"] < 200.0


def test_still_air_needs_buoyancy_or_the_quick_method(tmp_path):
    pp = K.make_project(tmp_path, airflow=dict(speed_m_s=0.0))
    st = airbox.settings(P.load(pp))
    errs = airbox.validate(st)
    assert errs and "buoyancy" in errs[0]
    assert airbox.validate(dict(st, flow_engine="nope"))          # an unknown engine is refused too


def test_still_air_quick_method(tmp_path):
    """Still air with the quick method: natural convection on each face
    (mixed with a 0 W/m2K fan), one board solve."""
    pp = K.make_project(tmp_path, power=0.5, airflow=dict(speed_m_s=0.0, method="quick"))
    proj = P.load(pp)
    model.build(proj, log=log)
    m = json.loads((P.output_dir(proj) / "model.json").read_text())
    q = airbox.quick_for(proj, m)
    assert q is not None and q["Ri_30K"] is None                 # no fan: no Richardson number
    qp = airbox.apply_quick(proj, q["h"])
    assert all(b["h_mode"] == "natural" for b in qp["boundaries"] if b["type"] == "convection")
    elmer.solve(proj, "still", log=log)
    r = results.open_case(P.output_dir(proj), "still").analyse()
    assert r["power_in_W"] == pytest.approx(0.5)
    assert r["sources"][0]["T_max_C"] > 25.0


def test_still_air_that_does_not_settle_keeps_no_results(tmp_path, monkeypatch):
    """Buoyant still air on this coarse box does not settle in two
    pseudo-time steps: the loop stops with FlowNotSettled and removes the
    case's results (not this run's board-only start, not an older run's)."""
    pp = K.make_project(tmp_path, airflow=dict(speed_m_s=0.0, buoyancy=True))
    proj = P.load(pp)
    d = P.output_dir(proj) / "still"
    d.mkdir(parents=True)
    (d / "results.json").write_text("{}")                         # an older run's
    monkeypatch.setattr(airbox.loop, "BUOY_OWN_MAX_IT", (2, 2))     # where the loop reads it
    with pytest.raises(airbox.FlowNotSettled) as e:
        airbox.run_board_loop(proj, "still", log=log)
    assert "did not settle" in str(e.value)
    assert not (d / "results.json").exists() and not (d / "airflow.json").exists()
