"""A smoke test of each `kitherm` command, run in-process on the small
smoke-test board (kt_project.py): what it prints, its exit code, the files
it writes. The commands that solve again (coupling, network, sweep, adapt)
work on the one source and the coarse mesh, so they take about a second each.

Not here: `ui` (tests/test_server_api.py), `setup` and `update` (they
fetch from the network), `part-inspect` (needs a STEP model), the voxel
solve itself (needs an Apple GPU: only its refusal is checked).

The user's settings are not read or written: each test gets its own
settings file.

    python -m pytest tests/test_cli_commands.py -v
"""
import importlib.util
import json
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

import kitherm.__main__ as M  # noqa: E402
from kitherm import elmer, pyenv  # noqa: E402
from kitherm import project as P  # noqa: E402


def _isolate(mp, folder: Path):
    """The settings file in folder, no switch to another Python, the log
    back to stdout and not quiet."""
    mp.setattr(elmer, "SETTINGS", folder / "settings.json")
    mp.setattr(pyenv, "SETTINGS", folder / "settings.json")
    mp.setenv("KT_NO_PY_SWITCH", "1")
    mp.delenv("KITHERM_QUIET", raising=False)
    mp.setitem(M.LOG, "quiet", False)
    mp.setitem(M.LOG, "stderr", False)


def cli(capsys, *argv):
    """Run `kitherm ARGV` in this process: (exit code, stdout, stderr)."""
    capsys.readouterr()
    code = 0
    try:
        M.main([str(a) for a in argv])
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            code = 1
        else:
            code = e.code or 0
    finally:
        M.LOG.update(quiet=False, stderr=False)
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture(scope="module")
def solved(tmp_path_factory):
    """A project built and solved once with `kitherm run` (case baseline)."""
    d = tmp_path_factory.mktemp("cli")
    with pytest.MonkeyPatch.context() as mp:
        _isolate(mp, d)
        pp = K.make_project(d, power=2.0)
        try:
            M.main(["run", str(pp), "-q"])
        except SystemExit as e:
            assert not e.code, e.code
        finally:
            M.LOG.update(quiet=False, stderr=False)
    return pp


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    _isolate(monkeypatch, tmp_path)


def test_version(capsys):
    code, out, _ = cli(capsys, "version")
    assert code == 0 and out.startswith("kitherm ")


def test_env_text_and_json(capsys):
    code, out, _ = cli(capsys, "env")
    assert code == 0 and "numpy" in out and "Default solver" in out
    code, out, _ = cli(capsys, "env", "--json")
    e = json.loads(out)
    assert code == 0 and e["numpy"] and e["gmsh"]


def test_init_then_check(tmp_path, capsys):
    bf = K.write_test_board(tmp_path)
    code, out, _ = cli(capsys, "init", bf)
    pp = P.project_path_for(bf)
    assert code == 0 and pp.exists() and "wrote" in out
    code, _, err = cli(capsys, "init", bf)                 # never overwrites
    assert code == 1 and "already exists" in err
    code, out, _ = cli(capsys, "check", pp)                # a new project has no heat source yet
    assert code == 1 and "No heat sources" in out
    code, out, _ = cli(capsys, "sources", pp, "add", "Q1")
    assert code == 0 and "added Q1 (1 W each)" in out
    # the board file stands for its project
    code, out, _ = cli(capsys, "check", bf)
    assert code == 0 and out.strip() == "OK"


def test_check_reports_problems(tmp_path, capsys):
    pp = K.make_project(tmp_path)
    proj = P.load(pp)
    proj["geometry"]["copper_source"] = "nonsense"
    P.save(proj, pp)
    code, out, _ = cli(capsys, "check", pp)
    assert code == 1 and "Copper source must be" in out


def test_board_without_project(tmp_path, capsys):
    bf = K.write_test_board(tmp_path)
    code, _, err = cli(capsys, "check", bf)
    assert code == 1 and "no project file" in err
    code, _, err = cli(capsys, "build")
    assert code == 2 and "project file needed" in err


def test_sources(tmp_path, capsys):
    pp = K.make_project(tmp_path, source=False)
    code, out, _ = cli(capsys, "sources", pp)
    assert code == 0 and out.startswith("0 heat source(s)")
    code, out, _ = cli(capsys, "sources", pp, "add", "Q*", "--power", "1.5")
    assert code == 0 and "added Q1 (1.5 W each)" in out and "Q1  1.5 W" in out
    assert P.source_power(P.load(pp)["sources"][0]) == pytest.approx(1.5)
    code, out, _ = cli(capsys, "sources", pp, "add", "Q1")
    assert "already heat sources" in out
    code, out, _ = cli(capsys, "sources", pp, "set", "Q1", "--power", "3")
    assert code == 0 and "set Q1 to 3 W" in out and "3 W in all" in out
    code, _, err = cli(capsys, "sources", pp, "set", "Q1")
    assert code == 1 and "--power" in err
    code, _, err = cli(capsys, "sources", pp, "remove", "Z9")
    assert code == 1 and "no match: Z9" in err
    code, out, _ = cli(capsys, "sources", pp, "remove", "Q1")
    assert code == 0 and "removed Q1" in out and not P.load(pp)["sources"]
    code, _, err = cli(capsys, "sources", pp, "frobnicate", "Q1")
    assert code == 1 and "is not one of" in err
    code, _, err = cli(capsys, "sources", pp, "add")
    assert code == 1 and "name the references" in err
    code, _, err = cli(capsys, "check", pp, "extra")               # words only for sources
    assert code == 2 and "unexpected arguments" in err


def test_run_wrote_mesh_and_results(solved, capsys):
    proj = P.load(solved)
    out = P.output_dir(proj)
    assert json.loads((out / "model.json").read_text())["elements"]
    r = json.loads((out / "baseline" / "results.json").read_text())
    assert r["power_in_W"] == pytest.approx(2.0)
    # the second run finds the mesh up to date
    code, out_, _ = cli(capsys, "run", solved)
    assert code == 0 and "mesh is up to date, skipping build" in out_ and "Q1: 2.000 W" in out_


def test_report_text_json_and_limits(solved, capsys):
    code, out, _ = cli(capsys, "report", solved)
    assert code == 0 and "case baseline: 2.000 W in" in out and "boundary 'Cold plate under the board'" in out
    code, out, err = cli(capsys, "report", solved, "--json")
    r = json.loads(out)
    assert code == 0 and r["case"] == "baseline" and r["sources"][0]["ref"] == "Q1" and "ok" not in r
    t = r["sources"][0]["T_max_C"]
    assert 25.0 < t < 200.0 and r["sources"][0]["rth_K_per_W"] == pytest.approx((t - 25.0) / 2.0, rel=1e-3)
    code, out, _ = cli(capsys, "report", solved, "--limit", f"Q*={t + 10:.0f}")
    assert code == 0 and "PASS: every source within its limit" in out
    code, out, _ = cli(capsys, "report", solved, "--limit", f"Q1={t - 10:.0f}")
    assert code == 3 and "FAIL" in out
    code, out, _ = cli(capsys, "report", solved, "--json", "--limit", f"Q1={t - 10:.0f}")
    j = json.loads(out)
    assert code == 3 and j["ok"] is False and j["sources"][0]["ok"] is False
    code, out, _ = cli(capsys, "report", solved, "--limit", "Z9=100")
    assert code == 2 and "names no heat source" in out
    code, _, err = cli(capsys, "report", solved, "--limit", "Q1:100")
    assert code == 2 and "error" in err
    code, _, err = cli(capsys, "report", solved, "--case", "nothing")
    assert code == 1 and "no results for case 'nothing'" in err


def test_quiet_keeps_the_summary(solved, capsys):
    code, out, _ = cli(capsys, "solve", solved, "--case", "quiet", "-q")
    assert code == 0 and "kitherm " not in out          # the banner goes, problems and summaries stay
    code, out, _ = cli(capsys, "report", solved, "--case", "quiet", "-q")
    assert code == 0 and "case quiet: 2.000 W in" in out


def test_studies(solved, capsys):
    """coupling, network and sweep: each solves the case again (one source)."""
    an = P.output_dir(P.load(solved)) / "baseline" / "analysis"
    rise = json.loads((an.parent / "results.json").read_text())["sources"][0]["rise_K"]
    code, out, err = cli(capsys, "coupling", solved)
    assert code == 0, err
    c = json.loads((an / "coupling.json").read_text())
    # one source: the coupling matrix is its own Rth (K/W) at 2 W
    assert c["refs"] == ["Q1"] and c["theta"]["Q1"]["Q1"] == pytest.approx(rise / 2.0, rel=1e-3)
    assert sum(c["heat_out_per_W"]["Q1"].values()) == pytest.approx(1.0, abs=1e-6)
    code, out, err = cli(capsys, "network", solved)
    assert code == 0, err
    assert json.loads((an / "network.json").read_text())["sources"]["Q1"]["power_W"] == pytest.approx(2.0)
    code, out, _ = cli(capsys, "sweep", solved, "--param", "list")
    assert code == 0 and "power:Q1" in out and "k:copper" in out
    code, out, err = cli(capsys, "sweep", solved, "--param", "k:copper", "--values", "200,400")
    assert code == 0, err
    rows = json.loads((an / "sweep.json").read_text())["rows"]
    assert [r["value"] for r in rows] == [200.0, 400.0]
    assert rows[0]["T_max_C"]["Q1"] > rows[1]["T_max_C"]["Q1"]       # less copper conductivity: hotter
    code, _, err = cli(capsys, "sweep", solved, "--param", "nope", "--values", "1")
    assert code == 1 and "unknown sweep parameter" in err
    code, _, err = cli(capsys, "sweep", solved)                       # none set up in the project
    assert code == 1 and "no sweep set up" in err


def test_adapt_one_pass(solved, capsys):
    code, out, err = cli(capsys, "adapt", solved, "--case", "adapted", "--passes", "1")
    assert code == 0, err
    assert "pass 1:" in out and "Tmax Q1" in out


def test_vias_parts_and_grid(solved, capsys):
    code, out, _ = cli(capsys, "vias", solved)
    assert code == 0 and "through" in out and "1 vias" in out
    code, out, err = cli(capsys, "parts", solved)
    assert code == 0, err
    code, out, _ = cli(capsys, "grid", solved)
    assert code == 0 and "auto cell size" in out and "Q1" in out and "budget:" in out


def test_voxel_solve_refused_without_a_supported_gpu(solved, capsys):
    from kitherm.voxel import available
    if available()[0]:
        pytest.skip("this computer can run the voxel method")
    code, _, err = cli(capsys, "solve", solved, "--method", "voxel")
    assert code == 1 and "GPU" in err
    code, out, _ = cli(capsys, "build", solved, "--method", "voxel")
    assert code == 0 and "no mesh to build" in out


def test_outputs(solved, capsys):
    """report-pdf (needs matplotlib) and blender-export."""
    code, out, err = cli(capsys, "blender-export", solved)
    assert code == 0 and "written" in out, err
    if importlib.util.find_spec("matplotlib"):
        code, out, err = cli(capsys, "report-pdf", solved)
        assert code == 0 and "report:" in out, err
        assert (P.output_dir(P.load(solved)) / "baseline" / "report" / "report.pdf").exists()


def test_airflow_mesh_only(tmp_path, capsys):
    pp = K.make_project(tmp_path, airflow=True)
    code, out, err = cli(capsys, "build", pp, "-q")
    assert code == 0, err
    code, out, err = cli(capsys, "airflow", pp, "--mesh-only")
    s = json.loads(out[out.index("{"):])
    assert code == 0 and s["mesh"]["nodes"] > 0 and "flow" not in s


def test_clean(tmp_path, capsys):
    pp = K.make_project(tmp_path)
    code, _, err = cli(capsys, "build", pp, "-q")
    assert code == 0, err
    code, out, _ = cli(capsys, "clean", pp)
    assert code == 0 and "freed" in out
    code, out, _ = cli(capsys, "clean", pp, "--all")
    assert code == 0 and "freed" in out
    assert not P.output_dir(P.load(pp)).exists()
