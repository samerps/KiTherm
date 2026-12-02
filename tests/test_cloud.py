"""Export to Colab (kitherm/cloud.py): merge, mesh and solve on Google Colab.

    python -m pytest tests/test_cloud.py -v

Covers the stages a job runs, the kicad-cli key override, KiCad's copper
export reused on a machine without kicad-cli (and required there), the STEP
models shipped with the job, the notebook with the job inside, collect on the
cloud machine, unpack back home and the server's import route. The build test
needs Gmsh (skipped without it).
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


# --- what Colab needs from this computer --------------------------------------------------

def test_kicad_copper_export_reused_without_kicad_cli(tmp_path, monkeypatch):
    """The job ships copper_kicad.step: on Colab (no kicad-cli) the export is
    reused when the job's kicad-cli version makes its key match."""
    import hashlib
    bf = write_board(tmp_path / "cl.kicad_pcb", {"F.Cu": 110, "B.Cu": 110})
    monkeypatch.setattr(kicad_step, "find_cli", lambda: dict(cmd=None, version=None, note="no kicad-cli"))
    with pytest.raises(RuntimeError, match="no kicad-cli"):
        kicad_step.export(bf, tmp_path, log=lambda m: None)        # no job: as before
    monkeypatch.setenv("KT_KICAD_CLI_KEY", "10.0.8")
    flags = ["--no-board-body", "--no-components", "--include-pads", "--include-inner-copper", "--fuse-shapes",
             "--fill-all-vias", "--no-extra-pad-thickness", "--include-tracks", "--include-zones"]
    key = hashlib.sha1(bf.read_bytes() + json.dumps([flags, "10.0.8"]).encode()).hexdigest()[:16]
    (tmp_path / "copper_kicad.step").write_text("STEP")
    (tmp_path / "copper_kicad.json").write_text(json.dumps(dict(key=key)))
    log = []
    assert kicad_step.export(bf, tmp_path, log=log.append) == tmp_path / "copper_kicad.step"
    assert "reused (kicad-cli 10.0.8)" in log[0]
    monkeypatch.setenv("KT_KICAD_CLI_KEY", "9.0.1")                  # another version: not this export
    with pytest.raises(RuntimeError, match="no KiCad copper export for these settings came with the job"):
        kicad_step.export(bf, tmp_path, log=log.append)


@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
def test_shipped_kicad_copper_is_required_on_colab(tmp_path, monkeypatch):
    """With KT_REQUIRE_KICAD_COPPER the build stops instead of using the built-in reader."""
    proj = make_project(tmp_path)
    proj["geometry"]["copper_source"] = "kicad"
    monkeypatch.setattr(kicad_step, "find_cli", lambda: dict(cmd=None, version=None, note="no kicad-cli"))
    monkeypatch.setenv("KT_KICAD_CLI_KEY", "10.0.8")
    monkeypatch.setenv("KT_REQUIRE_KICAD_COPPER", "1")
    with pytest.raises(RuntimeError, match="KiCad copper export shipped with this job cannot be used"):
        model.build(proj, log=lambda m: None)


def test_job_models_point_parts_at_shipped_files(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from kitherm import parts3d
    (tmp_path / "models").mkdir()
    f = tmp_path / "models" / "U1_part.step"
    f.write_text("ISO-10303-21;")
    fp = SimpleNamespace(ref="U1", models=[dict(path="${KICAD9_3DMODEL_DIR}/Package_TO_SOT_SMD.3dshapes/x.step",
                                                offset=(0, 0, 0), scale=(1, 1, 1), rotate=(0, 0, 0))])
    m = parts3d.find_model(None, tmp_path, fp, "/home/someone/models/x.step", vars_={})
    assert m["file"] is None                                         # not on this machine
    monkeypatch.setenv("KT_MODEL_FILES", json.dumps({"U1": "models/U1_part.step"}))
    m = parts3d.find_model(None, tmp_path, fp, "/home/someone/models/x.step", vars_={})
    assert m["file"] == f.resolve() or Path(m["file"]).resolve() == f.resolve()
    fp.ref = "U2"                                                    # other parts: unchanged
    assert parts3d.find_model(None, tmp_path, fp, "/home/someone/models/x.step", vars_={})["file"] is None


def test_pack_writes_one_notebook_with_the_job_inside(tmp_path, monkeypatch):
    import base64
    proj = make_project(tmp_path)
    monkeypatch.setattr(cloud.P, "validate", lambda p: [])          # no heat sources on the test board
    log = []
    out = cloud.pack(proj, "base", log=log.append)
    assert out == cloud.export_path(proj, "base") and out.name == "cl_base_colab.ipynb"
    assert not (P.output_dir(proj) / "model.msh").exists() and not (P.output_dir(proj) / "geometry.brep").exists()
    nb = json.loads(out.read_text())
    cell = nb["cells"][1]
    assert cell["metadata"]["cellView"] == "form" and "JOB_ZIP_B64" in "".join(cell["source"])
    ns = {}
    exec("".join(cell["source"]), ns)
    job_zip = cloud.job_path(proj, "base")
    assert base64.b64decode(ns["JOB_ZIP_B64"]) == job_zip.read_bytes()
    with zipfile.ZipFile(job_zip) as z:
        names = set(z.namelist())
        meta = json.loads(z.read("job.json"))
        shipped = json.loads(z.read("project/cl.thermal.json"))
    assert meta["format"] == cloud.JOB_FORMAT and meta["case"] == "base"
    assert meta["stages"] == ["build", "solve", "report"] and meta["engine"] == "own"
    assert meta["kicad_cli_key"] == kicad_step.version_key() and meta["models"] == {}
    assert meta["kicad_copper"] is False and meta["geometry"] is False          # builtin copper, nothing merged
    assert {"project/cl.kicad_pcb", "kitherm/cloud.py", "kitherm/model.py", "kitherm/colab/colab_vulkan.sh"} <= names
    assert not any(n.startswith(("kitherm/web/", "kitherm/docs/", "project/thermal_sim/geometry")) for n in names)
    assert shipped["board"] == "cl.kicad_pcb" and shipped["output_dir"] == "thermal_sim"
    # a job too large to embed: a zip with the notebook and the job zip
    monkeypatch.setattr(cloud, "EMBED_MAX", 0)
    big = cloud.pack(proj, "base", log=log.append)
    assert big.name == "cl_base_colab.zip" and not out.exists()
    assert set(zipfile.ZipFile(big).namelist()) == {"cl_base_colab.ipynb", "cl_base_job.zip"}
    assert cloud.export_path(proj, "base") == big


def test_job_env(tmp_path):
    job = dict(kicad_cli_key="10.0.8", engine="own", backend="gpu", models={"U1": "models/U1_a.step"},
               kicad_copper=True)
    env = cloud.job_env(tmp_path, job)
    assert env["KT_KICAD_CLI_KEY"] == "10.0.8" and env["KT_SPARTA_BACKEND"] == "gpu" and env["KT_SOLVER"] == "own"
    assert json.loads(env["KT_MODEL_FILES"]) == {"U1": "models/U1_a.step"} and env["KT_REQUIRE_KICAD_COPPER"] == "1"
    env = cloud.job_env(tmp_path, dict(job, kicad_copper=False, engine="elmer"))
    assert "KT_REQUIRE_KICAD_COPPER" not in env and env["KT_SOLVER"] == "elmer"


# --- on the cloud machine, and back --------------------------------------------------------

def fake_job_dir(tmp_path, case="base", geometry=True):
    """A job folder after a run; geometry: the merged geometry came with the job."""
    jd = tmp_path / ("job" if geometry else "job_merged_there")
    od = jd / "project" / "thermal_sim"
    od.mkdir(parents=True)
    (jd / "job.json").write_text(json.dumps(dict(format=cloud.JOB_FORMAT, project="cl.thermal.json", case=case,
                                                 stages=["build", "solve", "report"], engine="own",
                                                 backend="auto", kicad_cli_key="none", geometry=geometry)))
    if geometry:
        for f in ("geometry.brep", "geometry.json"):       # shipped: never sent back
            (od / f).write_text("shipped")
    started = time.time()
    time.sleep(1.2)
    if not geometry:
        for f in ("geometry.brep", "geometry.json"):       # merged there: sent back
            (od / f).write_text("merged on Colab")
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
    merged = cloud.collect(fake_job_dir(tmp_path, geometry=False), tmp_path / "res_m.zip")
    assert "thermal_sim/geometry.brep" in zipfile.ZipFile(merged).namelist()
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
