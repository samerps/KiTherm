"""The app's HTTP API (kitherm/server/), end to end over a real socket: the server
on a free port of 127.0.0.1, a small solved project (kt_project.py), and a
call to each endpoint the web app uses (GET and POST), checking the status,
the content type and the main fields. One job runs through the Job queue
(`kitherm solve` + `report` in a child process).

Not here: Settings › Updates (asks GitHub; update.check is replaced),
fetching SPARTA or the Gmsh nightly, a STEP part's solids (part_info).

The user's settings are not read or written: the server and its child
process get their own settings file (and HOME).

    python -m pytest tests/test_server_api.py -v
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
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

from kitherm import elmer, model, results, server, settings, update  # noqa: E402
from kitherm import project as P  # noqa: E402


class App:
    def __init__(self, base, pp):
        self.base, self.pp = base, Path(pp)
        self.proj = P.load(pp)
        self.q = urllib.parse.quote(str(pp))

    def call(self, path, body=None, headers=None):
        """(status, content type, bytes) of a GET (body None) or POST."""
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {},
                                     method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, r.headers.get("Content-Type"), r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type"), e.read()

    def json(self, path, body=None, status=200):
        code, ctype, data = self.call(path, body)
        assert code == status, (path, code, data[:500])
        assert ctype == "application/json", (path, ctype)
        return json.loads(data)

    def page(self):
        """The project as the page sends it."""
        return dict(project=P.load(self.pp), project_path=str(self.pp))


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    d = tmp_path_factory.mktemp("app")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(settings, "SETTINGS", d / "settings.json")
        mp.setenv("HOME", str(d))                      # the job's child process: its settings in d too
        mp.setenv("KT_NO_PY_SWITCH", "1")
        mp.setattr(update, "check", lambda force=False, **k: dict(current="0", latest=None, newer=False, checked=0))
        pp = K.make_project(d / "board", power=2.0)
        proj = P.load(pp)
        model.build(proj, log=lambda m: None)
        elmer.solve(proj, "baseline", log=lambda m: None)
        results.open_case(P.output_dir(proj), "baseline").analyse()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        srv.start_dir = str(d)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            yield App(f"http://127.0.0.1:{srv.server_address[1]}", pp)
        finally:
            server.JOB.stop()
            srv.shutdown()
            srv.server_close()


# ------------------------------------------------------------------ static files and decks
def test_page_and_static_files(app):
    code, ctype, data = app.call("/")
    assert code == 200 and ctype == "text/html" and b"<html" in data.lower()
    code, ctype, _ = app.call("/app.js")
    assert code == 200 and "javascript" in ctype
    assert app.call("/nothing.here")[0] == 404
    assert app.call("/../server/handler.py")[0] == 404                       # nothing outside web/


def test_decks(app):
    decks = app.json("/api/decks")["decks"]
    assert decks and all("id" in d and "title" in d for d in decks)
    d = next(x for x in decks if x.get("present") and not x.get("remote"))
    code, ctype, data = app.call(f"/decks/{d['id']}.pdf")
    assert code == 200 and ctype == "application/pdf" and data[:5] == b"%PDF-"
    t = next((x for x in decks if x.get("thumb") and not x.get("remote")), None)
    if t:
        code, ctype, data = app.call(f"/decks/{t['id']}.jpg")
        assert code == 200 and ctype == "image/jpeg" and data[:2] == b"\xff\xd8"
    assert app.call("/decks/no-such-deck.pdf")[0] == 404
    assert app.call("/decks/no-such-deck.jpg")[0] == 404


# ------------------------------------------------------------------ GET endpoints
def test_env_update_doc(app):
    e = app.json("/api/env")
    assert e["numpy"] and e["gmsh"] and isinstance(e["settings"], dict)
    assert e["defaults"]["solver"]
    u = app.json("/api/update")
    assert u["newer"] is False and "last" in u
    doc = app.json("/api/doc?name=INSTALL")
    assert doc["name"] == "INSTALL" and len(doc["text"]) > 100
    assert "unknown document" in app.json("/api/doc?name=../../etc/passwd", status=400)["error"]
    assert "unknown API" in app.json("/api/nope", status=404)["error"]


def test_browse(app):
    folder = app.pp.parent
    b = app.json("/api/browse?path=" + urllib.parse.quote(str(folder)))
    names = [f["name"] for f in b["files"]]
    assert b["path"] == str(folder.resolve()) and "smoke.kicad_pcb" in names and "smoke.thermal.json" in names
    assert "thermal_sim" in b["dirs"] and b["shortcuts"]
    b2 = app.json("/api/browse?path=" + urllib.parse.quote(str(app.pp)))           # a file: its folder
    assert b2["path"] == b["path"]
    b3 = app.json("/api/browse?path=" + urllib.parse.quote(str(folder / "missing" / "deeper")))
    assert b3["path"] == b["path"]                                                  # the nearest folder there is


def test_mesh_cases_result(app):
    m = app.json(f"/api/mesh?project={app.q}")
    assert m["exists"] and m["fresh"] and m["elements"] > 0 and m["air"]["needed"] is False
    cs = app.json(f"/api/cases?project={app.q}")
    assert any(c["case"] == "baseline" and c["solved"] for c in cs["cases"])
    r = app.json(f"/api/result?project={app.q}&case=baseline")
    assert r["sources"][0]["ref"] == "Q1" and r["stamp"] and r["air_view"] is False
    assert r["power_in_W"] == pytest.approx(2.0)
    assert "has no results" in app.json(f"/api/view?project={app.q}&case=nothing", status=400)["error"]


def test_result_views(app):
    v = app.json(f"/api/view?project={app.q}&case=baseline&kind=top")
    assert v and json.dumps(v)
    v = app.json(f"/api/view?project={app.q}&case=baseline&kind=slice&axis=y&pos=110")
    assert v and json.dumps(v)
    for field in ("T", "h"):
        code, ctype, data = app.call(f"/api/view3d?project={app.q}&case=baseline&field={field}")
        assert code == 200 and ctype == "application/octet-stream" and len(data) > 100


def test_mesh_pictures(app):
    """One picture of each kind the endpoint serves (preview.py's own test
    draws every kind)."""
    code, ctype, data = app.call(f"/api/mesh_png?project={app.q}&kind=top")
    assert code == 200 and ctype == "image/png" and data[:4] == b"\x89PNG"
    meta = app.json(f"/api/mesh_png?project={app.q}&kind=top&meta=1")          # the same picture, cached
    assert meta["kind"] == "top" and meta["triangles"] > 0
    lv = app.json(f"/api/mesh_png?project={app.q}&kind=levels")
    assert "F.Cu" in [x["name"] for x in lv["levels"]] and lv["thickness"] > 1.0
    code, ctype, data = app.call(f"/api/mesh3d?project={app.q}")
    assert code == 200 and ctype == "application/octet-stream" and len(data) > 100


def test_disk_parts_airbox_params(app):
    d = app.json(f"/api/disk?project={app.q}")
    assert d["total"] > 0 and d["items"] and d["output"].endswith("thermal_sim")
    p = app.json(f"/api/parts?project={app.q}")
    assert "vars" in p and "KIPRJMOD" not in p["vars"]
    a = app.json(f"/api/airbox?project={app.q}")
    assert a["box"] and a["axis"] == 0 and a["sign"] == 1 and a["fresh"]
    assert [x["ref"] for x in a["parts"]] == ["Q1"]
    sp = app.json(f"/api/sweep_params?project={app.q}")
    assert any(x["id"] == "power:Q1" for x in sp["params"])
    # the page's own project (not the file): POST
    sp = app.json("/api/sweep_params", dict(project=P.load(app.pp)))
    assert any(x["id"] == "k:copper" for x in sp["params"])
    err = app.json(f"/api/air3d?project={app.q}&field=shell", status=400)["error"]
    assert "no air mesh yet" in err
    err = app.json(f"/api/report_file?project={app.q}&case=baseline&name=../results.json", status=400)["error"]
    assert "no such report file" in err


# ------------------------------------------------------------------ POST endpoints
def test_open_and_save(app):
    o = app.json("/api/open", dict(path=str(app.pp)))
    assert o["project_path"] == str(app.pp) and o["saved"] and o["mesh"]["exists"]
    assert [f["ref"] for f in o["board"]["footprints"]] == ["Q1"] and o["presets"] and o["materials"]
    assert set(o["project"]["materials"]["dielectric_k"]) >= {"dielectric 1", "dielectric 2", "dielectric 3"}
    ob = app.json("/api/open", dict(path=str(app.pp.with_name("smoke.kicad_pcb"))))   # the board: its project
    assert ob["project_path"] == str(app.pp)
    assert "choose a .kicad_pcb" in app.json("/api/open", dict(path=str(app.pp.parent)), status=400)["error"]
    s = app.json("/api/save", app.page())
    assert s["saved"] and s["errors"] == [] and s["mesh"]["fresh"]
    pg, keep = app.page(), app.page()
    pg["project"]["sources"] = []
    v = app.json("/api/save", pg)                                    # saved, with what is wrong
    assert any("No heat sources" in e for e in v["errors"]) and not P.load(app.pp)["sources"]
    assert app.json("/api/save", keep)["errors"] == []


def test_board_endpoints(app):
    n = app.json("/api/nets", app.page())
    assert "GND" in n["stats"]
    mk = app.json("/api/mask", app.page())
    assert set(mk) >= {"F", "B", "t", "count", "area_mm2", "finishes"}
    vt = app.json("/api/via_types", app.page())
    assert vt["types"] and vt["types"][0]["count"] == 1
    b = app.json("/api/board", app.page())
    assert b["board"]["footprints"] and b["board_stamp"]
    ma = app.json("/api/mesh_auto", app.page())
    assert {"fine", "copper", "max"} <= set(ma)
    st = app.json("/api/voxel_grid", dict(app.page(), stamp=1))
    assert st and json.dumps(st)


def test_analyses(app):
    body = dict(project_path=str(app.pp), case="baseline")
    ld = app.json("/api/analysis", dict(body, kind="load"))
    assert "baseline" in ld["cases"] and ld["sweep_params"] and "matplotlib" in ld
    err = app.json("/api/analysis", dict(body, kind="whatif", powers={"Q1": 4.0}), status=400)["error"]
    assert "coupling matrix first" in err
    from kitherm import analysis
    analysis.coupling(P.load(app.pp), "baseline", log=lambda m: None)
    w = app.json("/api/analysis", dict(body, kind="whatif", powers={"Q1": 4.0}))
    rise = json.loads((P.output_dir(P.load(app.pp)) / "baseline" / "results.json").read_text())["sources"][0]["rise_K"]
    assert w["sources"][0]["rise_K"] == pytest.approx(2 * rise, rel=1e-3)          # linear: twice the power
    assert app.json("/api/analysis", dict(body, kind="components"))
    assert app.json("/api/analysis", dict(body, kind="heatpaths"))
    assert app.json("/api/analysis", dict(body, kind="profile", lines=[]))  is not None
    c = app.json("/api/analysis", dict(body, kind="compare", other="baseline"))
    assert c["same_mesh"] and c["sources"][0]["diff_K"] == 0.0
    assert "unknown analysis" in app.json("/api/analysis", dict(body, kind="nope"), status=400)["error"]
    err = app.json("/api/analysis_start", dict(body, kind="coupling"), status=400)["error"]
    assert "Solve step" in err


def test_settings_are_kept_in_the_test_file(app):
    e = app.json("/api/settings", dict(mesh_algo3d="hxt", gmsh_threads="9999", memory_limit_pct=150,
                                         solver_memory="lowmem", model_dirs="KICAD9_3DMODEL_DIR=/nowhere\nbad line",
                                         features={"not_a_feature": True}))
    s = e["settings"]
    assert s["mesh_algo3d"] == "hxt" and s["gmsh_threads"] == 1024 and s["memory_limit_pct"] == 99.0
    assert s["solver_memory"] == "lowmem" and s["model_dirs"] == {"KICAD9_3DMODEL_DIR": "/nowhere"}
    assert "not_a_feature" not in (s.get("features") or {})
    assert json.loads(settings.SETTINGS.read_text())["mesh_algo3d"] == "hxt"       # the test's own file
    app.json("/api/settings", dict(mesh_algo3d="delaunay", gmsh_threads=0, memory_limit_pct=0,
                                   solver_memory="direct", model_dirs=""))


def test_post_guards(app):
    code, _, data = app.call("/api/save", dict(project={}, project_path="x"),
                             headers={"Origin": "http://evil.example", "Content-Type": "application/json"})
    assert code == 403 and b"cross-origin" in data
    code, _, data = app.call("/api/save", b"{not json")
    assert code == 400 and b"bad JSON" in data
    assert app.call("/index.html", b"{}")[0] == 404


def wait_for_job(app, seconds=120):
    """The last state of the running job, and its log."""
    t0 = time.time()
    while True:
        st = app.json("/api/job?since=0")
        if not st["running"] or time.time() - t0 > seconds:
            return st, "\n".join(st["lines"])
        time.sleep(0.2)


def test_current_in_copper(app, tmp_path):
    """Heat sources › Current in copper: problems while the currents are typed
    in, Check copper as a job, its pictures, and out of date after a change."""
    from test_copper_heat import strip
    p = strip(tmp_path, 12)
    pp = p["_path"]
    P.save(p, pp)
    pg = dict(project=P.load(pp), project_path=pp)
    q = urllib.parse.quote(pp)
    assert app.json("/api/current", pg) == dict(check=None, problems=[])
    assert "Check copper" in json.loads(app.call(f"/api/copper_view?project={q}")[2])["error"]
    pads = pg["project"]["currents"][0]["pads"]
    pads[0]["A"] = None
    assert "J1.1" in app.json("/api/current", pg)["problems"][0]
    pads[0]["A"] = 12
    assert app.json("/api/run", dict(pg, stage="current", T=60))["started"] == ["current"]
    st, log = wait_for_job(app)
    assert st["returncode"] == 0, log[-2000:]
    c = app.json("/api/current", pg)["check"]
    assert c["fresh"] and c["T_C"] == 60 and c["nets"]["N"]["sets"]["dc"]["current_A"] == pytest.approx(12)
    code, ctype, data = app.call(f"/api/copper_view?project={q}&layer=F.Cu")
    n = int.from_bytes(data[:4], "little")
    h = json.loads(data[4:4 + n])
    assert code == 200 and ctype == "application/octet-stream" and h["layer"] == "F.Cu" and len(data) == 4 + n + 5 * h["w"] * h["h"]
    pads[0]["A"] = 14
    assert app.json("/api/current", pg)["check"]["fresh"] is False
    pads[0]["pad"] = "J9.1"                                     # the job says what is wrong
    app.json("/api/run", dict(pg, stage="current", T=60))
    st, log = wait_for_job(app)
    assert st["returncode"] and "error: problems with the project's currents" in log and "J9" in log


def test_job_solve_and_report(app):
    """Solve step › Run: `kitherm solve` and `report` in a child process,
    the log streamed through /api/job."""
    pg = dict(app.page(), stage="solve", case="web")
    r = app.json("/api/run", pg)
    assert r["started"] == ["solve", "report"]
    assert "already running" in app.json("/api/run", pg, status=400)["error"]
    st, log = wait_for_job(app)
    assert not st["running"] and st["returncode"] == 0, log[-2000:]
    assert "case web: 2.000 W in" in log
    assert (P.output_dir(P.load(app.pp)) / "web" / "results.json").exists()
    assert app.json("/api/job?since=1000000")["lines"] == []
    assert app.json("/api/stop", {})["running"] is False
    # the mesh method has no grid check
    assert "voxel method" in app.json("/api/run", dict(app.page(), stage="gridcheck"), status=400)["error"]
    bad = app.page()
    bad["project"]["sources"] = []
    assert "Fix these first" in app.json("/api/run", dict(bad, stage="solve"), status=400)["error"]


def test_clean_nothing(app):
    r = app.json("/api/clean", dict(project_path=str(app.pp), ids=[]))
    assert r["freed"] == 0 and r["mesh"]["exists"]
