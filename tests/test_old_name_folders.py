"""KiTherm's old name (kicad_thermal) is gone: its folders move to
~/.config/kitherm and ~/.cache/kitherm on the first start (settings.py), and
the package and command of that name no longer exist."""
import json
import os
import subprocess
import sys
from pathlib import Path

from kitherm import settings as S

ROOT = Path(__file__).resolve().parents[1]


def _start(home: Path, code: str = "import kitherm.settings") -> subprocess.CompletedProcess:
    """A fresh Python with HOME = home (the folders are read from Path.home() at import)."""
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), PYTHONPATH=str(ROOT))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=home)
    assert out.returncode == 0, out.stderr
    return out


def test_old_folders_move_and_paths_follow(tmp_path):
    home = tmp_path / "home"
    old_cfg, old_cache = home / ".config" / "kicad_thermal", home / ".cache" / "kicad_thermal"
    (old_cfg / "wheels").mkdir(parents=True)
    (old_cfg / "wheels" / "sparta_solver-0.3.9-cp39-abi3-x.whl").write_text("w")
    (old_cfg / "settings.json").write_text(json.dumps(
        {"sparta_path": str(old_cfg / "wheels"), "elmer_bin": "/opt/elmer/bin", "features": {"buoyancy": True}}))
    fetched = old_cache / "fetched" / "gmsh-4.15.2"
    fetched.mkdir(parents=True)
    (fetched / "gmsh.py").write_text("")
    (old_cache / "found.json").write_text(json.dumps(
        {"gmsh": {"folder": str(fetched), "source": "KiTherm's fetched copy"},
         "sparta": {"folder": "/usr/lib/python3/dist-packages", "source": "elsewhere"}}))

    _start(home)

    new_cfg, new_cache = home / ".config" / "kitherm", home / ".cache" / "kitherm"
    assert not old_cfg.exists() and not old_cache.exists()
    assert (new_cfg / "wheels" / "sparta_solver-0.3.9-cp39-abi3-x.whl").read_text() == "w"
    assert (new_cache / "fetched" / "gmsh-4.15.2" / "gmsh.py").exists()
    s = json.loads((new_cfg / "settings.json").read_text())
    assert s == {"sparta_path": str(new_cfg / "wheels"), "elmer_bin": "/opt/elmer/bin", "features": {"buoyancy": True}}
    found = json.loads((new_cache / "found.json").read_text())
    assert found["gmsh"]["folder"] == str(new_cache / "fetched" / "gmsh-4.15.2")
    assert found["sparta"]["folder"] == "/usr/lib/python3/dist-packages"      # outside: untouched

    _start(home)                                     # the next start: nothing to do
    assert json.loads((new_cfg / "settings.json").read_text()) == s


def test_merge_into_existing_new_folder(tmp_path):
    """New folder already there: old entries move in one by one, the new
    folder's own entries win, and an old leftover stays for the next start."""
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "parts").mkdir(parents=True)
    (old / "update.log").write_text("old log")
    (old / "model_bbox.json").write_text("{}")
    new.mkdir()
    (new / "update.log").write_text("new log")
    assert S._move_folder(old, new)
    assert (new / "parts").is_dir() and (new / "model_bbox.json").exists()
    assert (new / "update.log").read_text() == "new log"
    assert (old / "update.log").read_text() == "old log" and not (old / "parts").exists()
    assert not S._move_folder(tmp_path / "missing", new)


def test_nothing_to_move(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    _start(home)
    assert not (home / ".config").exists() and not (home / ".cache").exists()   # no empty folders made


def test_old_package_and_command_are_gone():
    assert not (ROOT / "kicad_thermal").exists()
    toml = (ROOT / "pyproject.toml").read_text()
    assert "kicad-thermal" not in toml and "kicad_thermal" not in toml
