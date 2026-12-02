"""Run on Google Colab (kitherm/cloud.py): the board merged here, mesh + solve there.

    python -m pytest tests/test_cloud.py -v

Covers the stages a job runs, the kicad-cli key override, the geometry-only
build and the strict cache (KT_GEOMETRY_CACHE_ONLY), the job zip, collect on
the cloud machine, unpack back home and the server's import route. The build
tests need Gmsh (skipped without it).
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kitherm import cloud, kicad_step, model, project as P  # noqa: E402
from synthetic_board import write_board  # noqa: E402


def _gmsh_ok():
    try:
        from kitherm.gmsh_loader import import_gmsh
        import_gmsh()
        return True
    except Exception:      # noqa: BLE001
        return False


def make_project(tmp_path):
    bf = write_board(tmp_path / "cl.kicad_pcb", {"F.Cu": 110, "B.Cu": 110})
    proj = P.default_project(bf)
    proj["geometry"].update(copper_source="builtin", region=[95, 104, 110, 125])
    proj["mesh"] = dict(fine=0.3, copper=0.5, max=1.5)
    path = tmp_path / "cl.thermal.json"
    P.save(proj, path)
    return P.load(path)


# --- what a job runs ---------------------------------------------------------------

def test_study_stages():
    base = ["build", "solve", "report"]
    assert cloud.study_stages({}, list(base)) == base
    assert cloud.study_stages({"solver": {"study": {"type": "coupling"}}}, list(base)) == base + ["coupling"]
    assert cloud.study_stages({"solver": {"study": {"type": "sweep"}}}, list(base)) == base + ["sweep"]
    assert cloud.study_stages({"solver": {"adapt": {"enabled": True}}}, list(base)) == ["adapt", "report"]
    # the adaptive mesh only goes with the general study
    assert cloud.study_stages({"solver": {"adapt": {"enabled": True}, "study": {"type": "network"}}},
                              list(base)) == base + ["network"]
    with pytest.raises(ValueError, match="airflow"):
        cloud.job_stages({"airflow": {"enabled": True}})


def test_kicad_cli_key_override(tmp_path, monkeypatch):
    proj = make_project(tmp_path)
    proj["geometry"]["copper_source"] = "kicad"
    monkeypatch.setenv("KT_KICAD_CLI_KEY", "10.0.8")
    assert kicad_step.version_key() == "10.0.8"
    k1 = model.geometry_key(proj, P.board_path(proj))
    monkeypatch.setenv("KT_KICAD_CLI_KEY", "9.0.1")
    assert model.geometry_key(proj, P.board_path(proj)) != k1      # the version is part of the key


# --- geometry here, strict cache there ----------------------------------------------------

@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
def test_geometry_only_and_strict_cache(tmp_path, monkeypatch):
    proj = make_project(tmp_path)
    out = P.output_dir(proj)
    lines = []
    info = model.build(proj, log=lines.append, geometry_only=True)
    assert (out / "geometry.brep").exists() and (out / "geometry.json").exists()
    assert not (out / "model.msh").exists() and info["volumes"] > 0 and not info["cached"]
    assert cloud.geometry_current(proj)
    monkeypatch.setenv("KT_GEOMETRY_CACHE_ONLY", "1")
    info = model.build(proj, log=lines.append, geometry_only=True)
    assert info["cached"] and any("geometry from cache" in ln for ln in lines)
    proj["geometry"]["include_tracks"] = not proj["geometry"].get("include_tracks", True)   # another geometry
    assert not cloud.geometry_current(proj)
    with pytest.raises(SystemExit, match="does not match the project"):
        model.build(proj, log=lines.append, geometry_only=True)


@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
def test_pack_contents(tmp_path, monkeypatch):
    proj = make_project(tmp_path)
    monkeypatch.setattr(cloud.P, "validate", lambda p: [])          # no heat sources on the test board
    log = []
    job = cloud.pack(proj, "base", log=log.append)
    assert job == cloud.job_path(proj, "base") and job.name == "cl_base_job.zip"
    assert any("merging the board" in ln for ln in log)             # no geometry yet: merged first
    with zipfile.ZipFile(job) as z:
        names = set(z.namelist())
        meta = json.loads(z.read("job.json"))
        shipped = json.loads(z.read("project/cl.thermal.json"))
    assert meta["format"] == cloud.JOB_FORMAT and meta["case"] == "base"
    assert meta["stages"] == ["build", "solve", "report"] and meta["engine"] == "own"
    assert meta["kicad_cli_key"] == kicad_step.version_key()
    assert {"project/cl.kicad_pcb", "project/thermal_sim/geometry.brep", "project/thermal_sim/geometry.json",
            "kitherm/cloud.py", "kitherm/model.py", "kitherm/colab/colab_vulkan.sh"} <= names
    assert not any(n.startswith(("kitherm/web/", "kitherm/docs/")) for n in names)
    assert shipped["board"] == "cl.kicad_pcb" and shipped["output_dir"] == "thermal_sim"
    log.clear()
    cloud.pack(proj, "base", log=log.append)                       # second time: no merge
    assert any("geometry cache is current" in ln for ln in log)


# --- on the cloud machine, and back --------------------------------------------------------

def fake_job_dir(tmp_path, case="base"):
    jd = tmp_path / "job"
    od = jd / "project" / "thermal_sim"
    od.mkdir(parents=True)
    (jd / "job.json").write_text(json.dumps(dict(format=cloud.JOB_FORMAT, project="cl.thermal.json", case=case,
                                                 stages=["build", "solve", "report"], engine="own",
                                                 backend="auto", kicad_cli_key="none")))
    for f in ("geometry.brep", "geometry.json"):           # shipped: never sent back
        (od / f).write_text("shipped")
    started = time.time()
    time.sleep(1.2)
    (od / "model.msh").write_text("mesh")
    (od / "model.json").write_text(json.dumps(dict(board="/content/kitherm_job/project/cl.kicad_pcb",
                                                   hash="h", elements=10)))
    (od / case / "mesh").mkdir(parents=True)
    (od / case / "case.json").write_text("{}")
    (od / case / "mesh" / "case_t0001.vtu").write_text("<VTKFile/>")
    (od / case / "results.json").write_text(json.dumps(dict(vtu="/content/x/case_t0001.vtu")))
    (od / "run.json").write_text(json.dumps(dict(stages=[], exit=0, started=started)))
    return jd


def test_collect_sends_only_what_the_run_wrote(tmp_path):
    jd = fake_job_dir(tmp_path)
    res = cloud.collect(jd, tmp_path / "res.zip")
    with zipfile.ZipFile(res) as z:
        names = set(z.namelist())
        meta = json.loads(z.read("result.json"))
    assert "thermal_sim/model.msh" in names and "thermal_sim/base/results.json" in names
    assert not any("geometry" in n for n in names)
    assert meta["format"] == cloud.RESULT_FORMAT and meta["case"] == "base"
    res2 = cloud.collect(jd, tmp_path / "res2.zip", with_mesh=False)
    assert "thermal_sim/model.msh" not in zipfile.ZipFile(res2).namelist()


def test_unpack_keeps_the_old_case_and_rewrites_paths(tmp_path):
    proj = make_project(tmp_path)
    res = cloud.collect(fake_job_dir(tmp_path), tmp_path / "res.zip")
    od = P.output_dir(proj)
    (od / "base").mkdir(parents=True)
    (od / "base" / "case.json").write_text('{"old": true}')
    (od / "model.msh").write_text("old mesh")
    r = cloud.unpack(proj, res, log=lambda m: None)
    assert r["case"] == "base"
    assert json.loads((od / "base.old" / "case.json").read_text()) == {"old": True}
    assert (od / "mesh.old" / "model.msh").read_text() == "old mesh"
    assert json.loads((od / "model.json").read_text())["board"] == str(P.board_path(proj))
    vtu = json.loads((od / "base" / "results.json").read_text())["vtu"]
    assert vtu == str(od / "base" / "mesh" / "case_t0001.vtu")
    other = dict(proj, _path=str(tmp_path / "other.thermal.json"))
    with pytest.raises(ValueError, match="not of other.thermal.json"):
        cloud.unpack(other, res)
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("x.txt", "x")
    with pytest.raises(ValueError, match="no result.json"):
        cloud.unpack(proj, bad)


def test_import_route(tmp_path):
    from kitherm import server
    proj = make_project(tmp_path)
    res = cloud.collect(fake_job_dir(tmp_path), tmp_path / "res.zip")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/api/cloud_import?project={proj['_path']}&name="

    def post(data, name, origin=None):
        rq = urllib.request.Request(url + name, data=data, method="POST",
                                    headers={"Content-Type": "application/zip", **({"Origin": origin} if origin else {})})
        try:
            with urllib.request.urlopen(rq) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    try:
        code, j = post(b"not a zip", "bad.txt")
        assert code == 400 and "not a zip" in j["error"]
        code, j = post(res.read_bytes(), "res.zip", origin="http://elsewhere.example")
        assert code == 403
        code, j = post(res.read_bytes(), "kitherm_results.zip")
        assert code == 200 and j["case"] == "base" and j["files"] > 0
        assert (P.output_dir(proj) / "cloud" / "kitherm_results.zip").exists()
    finally:
        srv.shutdown()
