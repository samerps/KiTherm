"""The airflow simulation before the board has a mesh: the Mesh step's job
builds the board and the air box together (mesh_state reports the air even
with no mesh), and the Forced-air card lists the parts in the air's way
from the board alone (airbox.obstacle_list)."""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import airbox, project as P, server  # noqa: E402

EX = ROOT / "examples" / "buck_dcdc"


def _project(tmp_path, **air):
    for f in ("buck_dcdc.kicad_pcb", "buck_dcdc.thermal.json"):
        shutil.copy(EX / f, tmp_path / f)
    path = tmp_path / "buck_dcdc.thermal.json"
    proj = P.load(path)
    proj["airflow"] = dict(enabled=True, method="simulation", inlet="-x", speed_m_s=1.0, **air)
    P.save(proj, path)
    return P.load(path), path


def _handler():
    return server.Handler.__new__(server.Handler)


def test_mesh_stage_builds_the_air_too(tmp_path, monkeypatch):
    proj, path = _project(tmp_path)
    ms = server.mesh_state(proj)
    assert ms["exists"] is False and ms["air"]["needed"] is True and ms["air"]["exists"] is False
    started = []
    monkeypatch.setattr(server.JOB, "start", lambda stages, p, case: started.append(list(stages)))
    body = dict(project={k: v for k, v in proj.items() if k != "_path"}, project_path=str(path), stage="mesh")
    _handler().api_run({}, body)
    assert started == [["build", "airflow-mesh"]]


def test_mesh_state_without_air(tmp_path):
    proj, _ = _project(tmp_path)
    proj["airflow"]["enabled"] = False
    assert server.mesh_state(proj)["air"]["needed"] is False


def _airbox(proj, path):
    body = dict(project={k: v for k, v in proj.items() if k != "_path"}, project_path=str(path))
    return _handler().api_airbox({}, body)


def test_obstacles_listed_before_the_mesh(tmp_path):
    proj, path = _project(tmp_path)
    r = _airbox(proj, path)
    assert r["box"] is None and "build the mesh" in r["note"]
    obs = {o["ref"]: o for o in r["obstacles"]}
    assert {"C1", "J1", "J2", "L2", "L3"} <= set(obs)
    assert not set(obs) & {s["ref"] for s in proj["sources"]}            # heat sources are not obstacles
    assert obs["C1"]["height_mm"] == pytest.approx(10.5) and obs["C1"]["source"] == "model name"
    assert obs["L3"]["side"] == "bottom"
    proj["airflow"]["obstacles"] = dict(enabled=True, min_height_mm=2, exclude=["C1"])
    assert "C1" not in {o["ref"] for o in _airbox(proj, path)["obstacles"]}
    proj["airflow"]["obstacles"] = dict(enabled=False)
    assert _airbox(proj, path)["obstacles"] == []


def test_list_matches_the_meshed_boxes():
    """With the example's own built model (local only: thermal_sim/ is not
    shipped), the list before meshing names the same parts at the same
    heights as the boxes the air mesh uses."""
    mf = EX / "thermal_sim" / "model.json"
    if not mf.exists():
        pytest.skip("examples/buck_dcdc has no built model here")
    proj = P.load(EX / "buck_dcdc.thermal.json")
    proj["airflow"] = dict(enabled=True, method="simulation", speed_m_s=1.0)
    st = airbox.settings(proj)
    model = json.loads(mf.read_text())
    boxes = {o["ref"]: (o["height_mm"], o["source"], o["side"]) for o in airbox.obstacle_boxes(proj, model, st)}
    listed = {o["ref"]: (o["height_mm"], o["source"], o["side"]) for o in airbox.obstacle_list(proj, st)}
    assert listed == boxes
