"""Step 1's file dialog (server.api_browse): folders, boards and projects with
size and date, the shortcut folders that exist, and an error for a folder
that can't be read."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import server  # noqa: E402


def _handler(start):
    h = server.Handler.__new__(server.Handler)
    h.server = SimpleNamespace(start_dir=str(start))
    return h


def test_listing_and_shortcuts(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    (home / "Documents" / "KiCad" / "9.0" / "projects").mkdir(parents=True)
    (home / "Documents" / "KiCad" / "10.0" / "projects").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    work = tmp_path / "work"
    (work / "sub").mkdir(parents=True)
    (work / ".hidden").mkdir()
    (work / "board.kicad_pcb").write_text("x" * 2048)
    (work / "board.thermal.json").write_text("{}")
    (work / "notes.txt").write_text("not listed")
    r = _handler(work).api_browse({"path": str(work), "current": str(work / "board.kicad_pcb")}, None)
    assert r["path"] == str(work.resolve()) and r["dirs"] == ["sub"]
    assert [f["name"] for f in r["files"]] == ["board.kicad_pcb", "board.thermal.json"]
    assert r["files"][0]["size"] == 2048 and r["files"][0]["mtime"] > 0 and r["error"] is None
    sc = {s["label"]: s["path"] for s in r["shortcuts"]}
    assert sc["Current folder"] == str(work.resolve())                 # the folder of the board in the box
    assert sc["Home"] == str(home.resolve()) and "Desktop" in sc
    assert "Downloads" not in sc                                     # only folders that exist
    assert sc["KiCad projects"].endswith(os.path.join("10.0", "projects"))     # the newest KiCad version
    assert list(sc)[:2] == ["Current folder", "Home"]


def test_missing_path_goes_to_nearest_parent(tmp_path):
    (tmp_path / "a").mkdir()
    r = _handler(tmp_path).api_browse({"path": str(tmp_path / "a" / "gone" / "deeper")}, None)
    assert r["path"] == str((tmp_path / "a").resolve())


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="root reads every folder")
def test_unreadable_folder_says_so(tmp_path):
    d = tmp_path / "locked"
    d.mkdir()
    d.chmod(0)
    try:
        r = _handler(tmp_path).api_browse({"path": str(d)}, None)
        assert r["error"] and "can't be read" in r["error"]
    finally:
        d.chmod(0o755)
