"""Settings › Meshing: the volume mesher tried first and Gmsh's threads.
The environment variables win, then settings.json, then the defaults
(Delaunay; every core)."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import model, settings  # noqa: E402


def _settings(tmp_path, monkeypatch, data):
    f = tmp_path / "settings.json"
    f.write_text(json.dumps(data))
    monkeypatch.setattr(settings, "SETTINGS", f)


def test_defaults(tmp_path, monkeypatch):
    _settings(tmp_path, monkeypatch, {})
    monkeypatch.delenv("KT_ALGO3D", raising=False)
    monkeypatch.delenv("KT_THREADS", raising=False)
    assert model.algo3d() == "delaunay"
    assert model.gmsh_threads() == (os.cpu_count() or 1)          # every core, no cap of 8


def test_setting_then_environment(tmp_path, monkeypatch):
    _settings(tmp_path, monkeypatch, {"mesh_algo3d": "hxt", "gmsh_threads": 3})
    monkeypatch.delenv("KT_ALGO3D", raising=False)
    monkeypatch.delenv("KT_THREADS", raising=False)
    assert model.algo3d() == "hxt" and model.gmsh_threads() == 3
    monkeypatch.setenv("KT_ALGO3D", "delaunay")
    monkeypatch.setenv("KT_THREADS", "1")                          # the crash retry's setting
    assert model.algo3d() == "delaunay" and model.gmsh_threads() == 1


def test_bad_values_fall_back(tmp_path, monkeypatch):
    _settings(tmp_path, monkeypatch, {"mesh_algo3d": "frontal", "gmsh_threads": "lots"})
    monkeypatch.setenv("KT_ALGO3D", "nonsense")
    monkeypatch.setenv("KT_THREADS", "0")
    assert model.algo3d() == "delaunay"
    assert model.gmsh_threads() == (os.cpu_count() or 1)


def test_server_saves_and_reports(tmp_path, monkeypatch):
    from kitherm import server
    _settings(tmp_path, monkeypatch, {})
    monkeypatch.delenv("KT_ALGO3D", raising=False)
    monkeypatch.delenv("KT_THREADS", raising=False)
    h = server.Handler.__new__(server.Handler)
    env = h.api_settings({}, {"mesh_algo3d": "hxt", "gmsh_threads": "6"})
    s = json.loads((tmp_path / "settings.json").read_text())
    assert s["mesh_algo3d"] == "hxt" and s["gmsh_threads"] == 6
    assert env["meshing"]["algo3d"] == "hxt" and env["meshing"]["threads"] == 6 and env["cpus"] == os.cpu_count()
    h.api_settings({}, {"mesh_algo3d": "frontal", "gmsh_threads": ""})   # unknown mesher ignored; empty = every core
    s = json.loads((tmp_path / "settings.json").read_text())
    assert s["mesh_algo3d"] == "hxt" and s["gmsh_threads"] == 0
