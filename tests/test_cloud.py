"""Export to Colab (kitherm/cloud.py): merge, mesh and solve on Google Colab.

    python -m pytest tests/test_cloud.py -v

Covers the stages a job runs, the board copy with the part models embedded
(and the project's STEP path falling back to it), the export folder and its
notebook, KiCad copper required on Colab, collect on the cloud machine, unpack
back home (the imported mesh matched to this project) and the server's import
route. The build test needs Gmsh; the embedding tests need zstandard.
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


# --- what Colab needs from this computer --------------------------------------------------

@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
def test_shipped_kicad_copper_is_required_on_colab(tmp_path, monkeypatch):
    """With KT_REQUIRE_KICAD_COPPER the build stops instead of using the built-in reader."""
    proj = make_project(tmp_path)
    proj["geometry"]["copper_source"] = "kicad"
    monkeypatch.setattr(kicad_step, "find_cli", lambda: dict(cmd=None, version=None, note="no kicad-cli"))
    monkeypatch.setenv("KT_REQUIRE_KICAD_COPPER", "1")
    with pytest.raises(RuntimeError, match="cannot be used"):
        model.build(proj, log=lambda m: None)


def _zstd_ok():
    from kitherm import models3d
    try:
        models3d._zstd_compress(b"x")
        return True
    except RuntimeError:
        return False


def lm1117_external(tmp_path):
    """The LM1117 case-study project with its part model in a STEP file of its
    own and a board that embeds nothing (the footprint at a library path)."""
    import shutil
    from kitherm import models3d, parts3d
    src_dir = ROOT / "case_studies" / "lm1117_to252"
    p0 = P.load(src_dir / "lm1117_to252_L1.thermal.json")
    b0 = P.load_board(p0, P.board_path(p0))
    m = parts3d.find_model(b0, src_dir, b0.footprint("U1"), None)
    (tmp_path / "models").mkdir()
    step = tmp_path / "models" / "TO-252-2.step"
    shutil.copy(m["file"], step)
    t = (src_dir / "lm1117_to252_L1.kicad_pcb").read_text()
    root = next(models3d._blocks(t, 0, len(t)))
    a, b = next((a, b) for k, a, b in models3d._blocks(t, root[1] + 1, root[2] - 1) if k == "embedded_files")
    t = t[:t.rfind("\n", 0, a) + 1] + t[b + 1:]
    t = t.replace('(model "kicad-embed://TO-252-2.step"',
                  '(model "${KICAD10_3DMODEL_DIR}/Package_TO_SOT_SMD.3dshapes/TO-252-2.step"')
    (tmp_path / "proj").mkdir()
    (tmp_path / "proj" / "lm.kicad_pcb").write_text(t)
    d = json.loads((src_dir / "lm1117_to252_L1.thermal.json").read_text())
    d.update(board="lm.kicad_pcb", output_dir="thermal_sim")
    for s_ in d["sources"]:
        if s_.get("body_model"):
            s_["body_model"]["file"] = str(step)
    (tmp_path / "proj" / "lm.thermal.json").write_text(json.dumps(d, indent=1))
    return P.load(tmp_path / "proj" / "lm.thermal.json"), step


@pytest.mark.skipif(not _zstd_ok(), reason="zstandard not available")
def test_embed_models_round_trip(tmp_path):
    import shutil
    from kitherm import kicad, models3d, parts3d
    proj, step = lm1117_external(tmp_path)
    original = P.board_path(proj).read_bytes()
    out, done = models3d.embed_models(proj, tmp_path / "proj" / "lm_embedded.kicad_pcb", log=lambda m: None)
    assert done == [("U1", "TO-252-2.step", f"{len(step.read_bytes()) / 1e3:.0f} kB")]
    assert P.board_path(proj).read_bytes() == original                       # the original is not touched
    b = kicad.load_board(out)
    assert list(b.embedded) == ["TO-252-2.step"]
    assert b.footprint("U1").models[0]["path"] == "kicad-embed://TO-252-2.step"
    # only the model line and the embedded block differ
    old, new = original.decode().splitlines(), out.read_text().splitlines()
    assert [l for l in old if l not in new] == [l for l in old if "(model " in l]
    # the original file gone: the project (unchanged) finds the embedded copy
    shutil.rmtree(step.parent)
    pe = dict(proj, board="lm_embedded.kicad_pcb")
    m = parts3d.find_model(b, out.parent, b.footprint("U1"), proj["sources"][0]["body_model"]["file"])
    assert m["file"] is not None and m["key"].startswith("embed:TO-252-2.step")
    assert parts3d.find_model(kicad.load_board(P.board_path(proj)), out.parent, b.footprint("U1"),
                              str(step))["file"] is None                     # not on the original board
    # embedding again on the embedded board: nothing new
    pe["_path"] = proj["_path"]
    _, again = models3d.embed_models(dict(pe, sources=[dict(s, body_model=dict(s["body_model"], file=""))
                                                       for s in pe["sources"]]),
                                     tmp_path / "again.kicad_pcb", log=lambda m: None)
    assert again == [("U1", "TO-252-2.step", "already in the board")]


@pytest.mark.skipif(not _zstd_ok(), reason="zstandard not available")
def test_export_folder(tmp_path):
    proj, step = lm1117_external(tmp_path)
    out = cloud.pack(proj, "emb", gpu="L4", high_ram=True, log=lambda m: None)
    assert out == cloud.export_dir(proj, "emb") and out.name == "lm_emb"
    files = cloud.export_files(proj, "emb")
    assert set(files) == {"kitherm_colab.ipynb", "lm_embedded.kicad_pcb", "lm.thermal.json", "lm_emb_colab.zip"}
    assert not (P.output_dir(proj) / "model.msh").exists() and not (P.output_dir(proj) / "geometry.brep").exists()
    shipped = json.loads(files["lm.thermal.json"].read_text())
    assert shipped["board"] == "lm_embedded.kicad_pcb" and shipped["output_dir"] == "thermal_sim"
    assert shipped["sources"] == json.loads(Path(proj["_path"]).read_text())["sources"]      # unchanged
    nb = json.loads(files["kitherm_colab.ipynb"].read_text())
    assert nb["metadata"]["colab"]["gpuType"] == "L4" and nb["metadata"]["colab"]["machine_shape"] == "hm"
    assert nb["metadata"]["accelerator"] == "GPU"
    ns = {}
    exec("".join(nb["cells"][1]["source"]), ns)
    job = ns["JOB"]
    assert job["format"] == cloud.JOB_FORMAT and job["case"] == "emb" and job["board"] == "lm_embedded.kicad_pcb"
    assert job["stages"] == ["build", "solve", "report"] and job["kicad"] == 10
    assert job["colab"] == {"gpu": "L4", "high_ram": True}
    assert set(zipfile.ZipFile(files["lm_emb_colab.zip"]).namelist()) == \
        {"kitherm_colab.ipynb", "lm_embedded.kicad_pcb", "lm.thermal.json"}
    nb = json.loads(cloud.export_files(cloud.P.load(proj["_path"]), "emb")["kitherm_colab.ipynb"].read_text())
    cloud.pack(proj, "emb", gpu="cpu", high_ram=False, log=lambda m: None)
    nb = json.loads(cloud.export_files(proj, "emb")["kitherm_colab.ipynb"].read_text())
    assert "gpuType" not in nb["metadata"]["colab"] and "accelerator" not in nb["metadata"]


def test_gpu_probe(tmp_path, monkeypatch):
    """The GPU check tells "no GPU" from "nvidia-smi not on PATH" and "nvidia-smi failed"."""
    import os
    from kitherm import gpu_probe
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(gpu_probe.shutil, "which", lambda name: None)       # none on PATH, whatever the machine
    bin_, dev = tmp_path / "opt_bin", tmp_path / "dev"
    bin_.mkdir()
    dev.mkdir()
    devs = str(dev / "nvidia[0-9]*")
    r = gpu_probe.probe(dirs=[str(bin_)], dev_glob=devs, with_torch=False)
    assert not r["gpu"] and "no GPU device" in r["note"] and "no nvidia-smi" in r["note"]
    smi = bin_ / "nvidia-smi"
    smi.write_text("#!/bin/sh\necho 'Tesla T4, 15360 MiB, 550.54.15'\n")
    smi.chmod(0o755)
    r = gpu_probe.probe(dirs=[str(bin_)], dev_glob=devs, with_torch=False)
    assert r["gpu"] and r["name"] == "Tesla T4" and r["driver"] == "550.54.15"
    assert "not on this process's PATH" in r["note"]
    assert gpu_probe.summary(r).startswith("GPU: Tesla T4, 15360 MiB")
    smi.write_text("#!/bin/sh\necho 'NVIDIA-SMI has failed because it could not communicate with the driver'\nexit 9\n")
    r = gpu_probe.probe(dirs=[str(bin_)], dev_glob=devs, with_torch=False)
    assert not r["gpu"] and "could not communicate" in r["smi_error"] and "nvidia-smi failed" in r["note"]
    (dev / "nvidia0").write_text("")                                     # a device node: the GPU is there
    r = gpu_probe.probe(dirs=[str(bin_)], dev_glob=devs, with_torch=False)
    assert r["gpu"] and "a GPU device is there" in r["note"]
    os.remove(smi)


def test_job_env(tmp_path):
    job = dict(engine="own", backend="gpu", kicad_copper=True)
    env = cloud.job_env(tmp_path, job)
    assert env["KT_SPARTA_BACKEND"] == "gpu" and env["KT_SOLVER"] == "own" and env["KT_REQUIRE_KICAD_COPPER"] == "1"
    env = cloud.job_env(tmp_path, dict(job, kicad_copper=False, engine="elmer"))
    assert "KT_REQUIRE_KICAD_COPPER" not in env and env["KT_SOLVER"] == "elmer"


# --- on the cloud machine, and back --------------------------------------------------------

def fake_job_dir(tmp_path, case="base", mesh_hash="h"):
    """A job folder after a run on the cloud machine."""
    jd = tmp_path / "job"
    od = jd / "project" / "thermal_sim"
    od.mkdir(parents=True)
    (jd / "job.json").write_text(json.dumps(dict(format=cloud.JOB_FORMAT, project="cl.thermal.json", case=case,
                                                 board="cl_embedded.kicad_pcb", stages=["build", "solve", "report"],
                                                 engine="own", backend="auto")))
    (od / "old_cache.json").write_text("from before the run")
    time.sleep(0.2)
    started = time.time()
    time.sleep(1.2)
    (od / "geometry.brep").write_text("merged on Colab")
    (od / "model.msh").write_text("mesh")
    (od / "model.json").write_text(json.dumps(dict(board="/content/kitherm_job/project/cl_embedded.kicad_pcb",
                                                   hash=mesh_hash, elements=10)))
    (od / case / "mesh").mkdir(parents=True)
    (od / case / "case.json").write_text("{}")
    (od / case / "model.json").write_text(json.dumps(dict(hash=mesh_hash, elements=10)))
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
    assert {"thermal_sim/model.msh", "thermal_sim/base/results.json", "thermal_sim/geometry.brep"} <= names
    assert "thermal_sim/old_cache.json" not in names
    assert meta["format"] == cloud.RESULT_FORMAT and meta["case"] == "base" and "kicad_cli" in meta["machine"]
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


def test_unpack_matches_the_cloud_mesh_to_this_project(tmp_path):
    """On Colab the mesh hash comes from the embedded board and Colab's kicad-cli;
    unpack recognises it and gives the mesh this project's hash."""
    from kitherm.model import geometry_hash
    proj = make_project(tmp_path)
    exp = cloud.export_dir(proj, "base")
    exp.mkdir(parents=True)
    emb = exp / "cl_embedded.kicad_pcb"
    emb.write_text(P.board_path(proj).read_text() + "\n")                    # other bytes than the original
    cloud_h, _ = cloud._cloud_keys(proj, emb, "10.0.8")
    local_h = geometry_hash(proj, P.board_path(proj))
    assert cloud_h != local_h
    res = cloud.collect(fake_job_dir(tmp_path, mesh_hash=cloud_h), tmp_path / "res.zip")
    r = cloud.unpack(proj, res, log=lambda m: None)
    od = P.output_dir(proj)
    m = json.loads((od / "model.json").read_text())
    assert r["fresh"] and m["hash"] == local_h and m["cloud"]["board"] == "cl_embedded.kicad_pcb"
    assert json.loads((od / "base" / "model.json").read_text())["hash"] == local_h
    # a mesh of something else stays out of date
    res = cloud.collect(fake_job_dir(tmp_path / "x", mesh_hash="another"), tmp_path / "res2.zip")
    assert not cloud.unpack(proj, res, log=lambda m: None)["fresh"]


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
