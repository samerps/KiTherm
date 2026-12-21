"""packaging/ (the standalone app): its pins and settings hang together, and
boot.py starts `kitherm ui` isolated (no network, no app build)."""
import json
import os
import re
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PK = ROOT / "packaging"


def test_runtime_json():
    r = json.loads((PK / "runtime.json").read_text())
    assert isinstance(r["runtime"], int) and r["runtime"] >= 1
    assert re.fullmatch(r"3\.\d+\.\d+", r["python"])
    assert re.fullmatch(r"\d+\.\d+", r["macos_min"])
    plist = (PK / "macos" / "Info.plist").read_text()
    assert f"<key>LSMinimumSystemVersion</key><string>{r['macos_min']}</string>" in plist


def test_lock_pins_every_requirement_with_hashes():
    wanted = {re.split(r"[<>=;\s\[]", ln.strip())[0].lower().replace("_", "-")
              for ln in (PK / "requirements.in").read_text().splitlines() if ln.strip() and not ln.startswith("#")}
    lock = (PK / "runtime.lock").read_text()
    pinned = {m.group(1).lower().replace("_", "-") for m in re.finditer(r"^([A-Za-z0-9_.-]+)==", lock, re.M)}
    assert wanted <= pinned, wanted - pinned
    assert "--hash=sha256:" in lock


def test_boot_runs_kitherm_ui_isolated(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("PYTHONPATH", "/somewhere")
    monkeypatch.setenv("PYTHONNOUSERSITE", "")           # set here so the test restores them afterwards
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", "")
    monkeypatch.setattr(sys, "argv", ["boot.py", "-psn_0_12345", "--no-browser", "--port", "8799"])
    monkeypatch.setattr(sys, "pycache_prefix", sys.pycache_prefix)
    boot = runpy.run_path(str(PK / "boot.py"), run_name="boot")
    monkeypatch.setattr(boot["runpy"], "run_module", lambda name, **k: seen.update(name=name, argv=list(sys.argv)))
    monkeypatch.chdir(tmp_path)
    boot["main"]()
    assert seen == {"name": "kitherm", "argv": ["kitherm", "ui", "--no-browser", "--port", "8799"]}
    assert "PYTHONPATH" not in os.environ and os.environ["PYTHONNOUSERSITE"] == "1"
    assert os.environ["PYTHONPYCACHEPREFIX"] == sys.pycache_prefix and str(tmp_path) in sys.pycache_prefix
    assert Path.cwd() == tmp_path                      # the file browser starts in the home folder
