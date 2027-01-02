"""The Gmsh nightly (experimental): fetched from gmsh.info into one folder,
checked against the published sha256, and used while the switch is on.

    python -m pytest tests/test_gmsh_nightly.py -v

No network: the downloads come from a fake gmsh.info in a temporary folder
(KT_GMSH_NIGHTLY_URL with a file:// URL).
"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

from kitherm import fetch  # noqa: E402

FAKE_GMSH = 'GMSH_API_VERSION = "5.0.0"\n__version__ = GMSH_API_VERSION\n'


def make_sdk(dest: Path, build="20261201", extra=None) -> Path:
    """A fake Linux nightly SDK tarball (+ .sha256) under dest/Linux."""
    d = dest / "Linux"
    d.mkdir(parents=True, exist_ok=True)
    tgz = d / "gmsh-nox-git-Linux64-sdk.tgz"
    top = "gmsh-nox-git-Linux64-sdk"
    files = {f"{top}/lib/gmsh.py": FAKE_GMSH, f"{top}/lib/libgmsh.so.5.0.0": "not a library",
             f"{top}/lib/gmsh.jl": "julia", f"{top}/README.txt": "readme",
             f"{top}/lib/gmsh-5.0.0.dev{build}+nox.dist-info/METADATA": "Name: gmsh"}
    files.update(extra or {})
    with tarfile.open(tgz, "w:gz") as z:
        for name, text in files.items():
            data = text.encode()
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            z.addfile(ti, io.BytesIO(data))
    sha = hashlib.sha256(tgz.read_bytes()).hexdigest()
    (d / (tgz.name + ".sha256")).write_text(f"{sha}  {tgz.name}\n")
    return tgz


@pytest.fixture
def linux_cache(tmp_path, monkeypatch):
    """fetch's cache in tmp_path, a Linux x86_64 computer, a fake gmsh.info."""
    monkeypatch.setattr(fetch, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(fetch, "FETCHED", tmp_path / "cache" / "fetched")
    monkeypatch.setattr(fetch, "NIGHTLY", tmp_path / "cache" / "fetched" / "gmsh-nightly")
    monkeypatch.setattr(fetch.sys, "platform", "linux")
    monkeypatch.setattr(fetch.platform, "machine", lambda: "x86_64")
    site = tmp_path / "gmsh.info"
    monkeypatch.setenv("KT_GMSH_NIGHTLY_URL", site.as_uri())
    return site


def test_asset_per_platform(monkeypatch):
    cases = [("linux", "x86_64", ("Linux", "gmsh-nox-git-Linux64-sdk.tgz")),
             ("darwin", "arm64", ("macOS", "gmsh-git-MacOSARM-sdk.tgz")),
             ("darwin", "x86_64", ("macOS", "gmsh-git-MacOSX-sdk.tgz")),
             ("win32", "AMD64", ("Windows", "gmsh-git-Windows64-sdk.zip")),
             ("linux", "aarch64", None)]
    for plat, mach, want in cases:
        monkeypatch.setattr(fetch.sys, "platform", plat)
        monkeypatch.setattr(fetch.platform, "machine", lambda m=mach: m)
        assert fetch.nightly_asset() == want, (plat, mach)


@pytest.mark.parametrize("nightly", ["0", "1"])
def test_accepted_versions(monkeypatch, nightly):
    """Gmsh 4.11 to 5.x, whether the nightly is on or not: 5.0 is what
    Homebrew and pip install since its release (2026-12-18)."""
    monkeypatch.setenv("KT_GMSH_NIGHTLY", nightly)
    assert fetch.accepted("gmsh", "4.15.2") and fetch.accepted("gmsh", "5.0.0")
    assert not fetch.accepted("gmsh", "6.0.0") and not fetch.accepted("gmsh", "4.10")
    assert fetch.accepted("sparta", "0.3.9") and not fetch.accepted("sparta", "0.4.0")


def test_fetch_update_and_checks(linux_cache):
    make_sdk(linux_cache)
    d = fetch.fetch_gmsh_nightly(log=lambda m: None)
    names = sorted(p.name for p in d.iterdir())
    assert names == [".ok", "gmsh.py", "libgmsh.so.5.0.0"]           # no Julia, README or dist-info
    i = fetch.nightly_info()
    assert i["version"] == "5.0.0" and i["build"] == "20261201" and i["age_days"] == 0.0
    # the same nightly again: kept, not downloaded
    lines = []
    fetch.fetch_gmsh_nightly(log=lines.append)
    assert any("up to date" in m for m in lines)
    # a newer nightly replaces the copy
    make_sdk(linux_cache, build="20261202")
    fetch.fetch_gmsh_nightly(log=lambda m: None)
    assert fetch.nightly_info()["build"] == "20261202"


def test_bad_checksum_keeps_the_old_copy(linux_cache):
    make_sdk(linux_cache)
    fetch.fetch_gmsh_nightly(log=lambda m: None)
    tgz = make_sdk(linux_cache, build="20261203")
    (tgz.parent / (tgz.name + ".sha256")).write_text("0" * 64 + "  x\n")
    with pytest.raises(RuntimeError, match="does not match"):
        fetch.fetch_gmsh_nightly(log=lambda m: None)
    assert fetch.nightly_info()["build"] == "20261201"


def test_unsafe_archive_is_refused(linux_cache):
    make_sdk(linux_cache, extra={"../escape.txt": "x"})
    with pytest.raises(ValueError, match="unsafe path"):
        fetch.fetch_gmsh_nightly(log=lambda m: None)
    assert fetch.nightly_info() is None
    assert not (linux_cache.parent / "escape.txt").exists()


def test_fingerprint_marks_nightly_meshes(tmp_path, monkeypatch):
    from synthetic_board import write_board
    from kitherm import model, project as P
    bf = write_board(tmp_path / "b.kicad_pcb", {"F.Cu": 110})
    proj = P.default_project(bf)
    proj["_path"] = str(tmp_path / "b.thermal.json")
    proj["geometry"]["copper_source"] = "builtin"
    monkeypatch.setenv("KT_GMSH_NIGHTLY", "0")
    h0 = model.geometry_hash(proj, bf)
    monkeypatch.setenv("KT_GMSH_NIGHTLY", "1")
    h1 = model.geometry_hash(proj, bf)
    monkeypatch.setenv("KT_GMSH_NIGHTLY", "0")
    assert h0 != h1 and model.geometry_hash(proj, bf) == h0


def test_loader_prefers_the_nightly(tmp_path):
    """With the switch on and a fetched copy, gmsh_loader loads it (in a fresh
    Python: the test process may have imported the real Gmsh)."""
    home = tmp_path / "home"
    nightly = home / ".cache" / "kitherm" / "fetched" / "gmsh-nightly"
    nightly.mkdir(parents=True)
    (nightly / "gmsh.py").write_text(FAKE_GMSH)
    (nightly / ".ok").write_text(json.dumps(dict(version="5.0.0", build="20261201", fetched=0)))
    code = ("from kitherm import gmsh_loader as g; m = g.import_gmsh(); "
            "print(m.__version__, g.source()['source']); print('|'.join(g.nightly_notes()))")
    env = dict(os.environ, HOME=str(home), KT_GMSH_NIGHTLY="1", PYTHONPATH=str(ROOT))
    env.pop("GMSH_PYTHON", None)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    first, notes = out.stdout.splitlines()[:2]
    assert first.startswith("5.0.0 the Gmsh nightly (build 20261201")
    assert "days old" in notes                       # fetched at epoch 0: due an update


def test_why_not():
    assert "older than 4.11" in fetch.why_not("gmsh", "4.10.5")
    assert "newer than" in fetch.why_not("gmsh", "6.0.0")


def _run_loader(tmp_path, home, code, nightly="1", gmsh_python=None, setting=None):
    """Run code in a fresh Python with a fake HOME (settings.json from setting)."""
    if setting:
        cfg = home / ".config" / "kitherm"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "settings.json").write_text(json.dumps(setting))
    env = dict(os.environ, HOME=str(home), KT_GMSH_NIGHTLY=nightly, KT_FIND_EXISTING="0", PYTHONPATH=str(ROOT))
    env.pop("GMSH_PYTHON", None)
    env.pop("KT_AUTO_GMSH_PYTHON", None)
    if gmsh_python:
        env["GMSH_PYTHON"] = str(gmsh_python)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    return out.stdout.splitlines()


def _fake_gmsh(d: Path, version: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "gmsh.py").write_text(f'GMSH_API_VERSION = "{version}"\n__version__ = GMSH_API_VERSION\n')
    return d


def test_own_gmsh5_beats_a_4x_found_first(tmp_path):
    """Switch on, nothing fetched: the user's own Gmsh 5 (here the Tool
    locations setting) wins over a 4.15 that comes first (GMSH_PYTHON); with
    the switch off the order is the usual one and the 4.15 is used."""
    home = tmp_path / "home"
    g4, g5 = _fake_gmsh(tmp_path / "g4", "4.15.2"), _fake_gmsh(tmp_path / "g5", "5.0.0")
    code = ("from kitherm import gmsh_loader as g; m = g.import_gmsh(); "
            "print(m.__version__, g.source()['source']); print('|'.join(g.nightly_notes()))")
    first, notes = _run_loader(tmp_path, home, code, gmsh_python=g4, setting={"gmsh_python": str(g5)})[:2]
    assert first.startswith("5.0.0 your own Gmsh 5 (your setting (Tool locations))")
    assert "not fetched; using your own Gmsh 5" in notes
    first = _run_loader(tmp_path, home, code, nightly="0", gmsh_python=g4, setting={"gmsh_python": str(g5)})[0]
    assert first.startswith("4.15.2 GMSH_PYTHON")


def test_released_gmsh5_is_used_without_the_switch(tmp_path):
    """`brew install gmsh` and `pip install gmsh` give Gmsh 5: used as it is."""
    home, g5 = tmp_path / "home", _fake_gmsh(tmp_path / "g5", "5.0.0")
    code = "from kitherm import gmsh_loader as g; m = g.import_gmsh(); print(m.__version__, g.source()['source'])"
    assert _run_loader(tmp_path, home, code, nightly="0", gmsh_python=g5)[0] == "5.0.0 GMSH_PYTHON"


def test_a_gmsh_that_is_too_new_is_named(tmp_path):
    """Found but not usable: `kitherm env` and the start page say which copy
    and why, not just "missing"."""
    home, g6 = tmp_path / "home", _fake_gmsh(tmp_path / "g6", "6.0.0")
    code = ("import sys; sys.path[:] = [p for p in sys.path if 'site-packages' not in p]\n"      # no real Gmsh
            "from kitherm import __main__ as m, gmsh_loader as g, setup_page\n"
            "where = g.describe()[1]\n"
            "print([x['detail'] for x in setup_page.missing_required() if x['name'] == 'gmsh'][0])\n"
            "print([r for r in m.env_report(dict(gmsh=None, gmsh_where=where)).splitlines() if ' Gmsh ' in r][0])")
    for line in _run_loader(tmp_path, home, code, nightly="0", gmsh_python=g6)[:2]:
        assert "found, but not usable" in line and "Gmsh 6.0.0: newer than KiTherm supports" in line


def test_planned_says_what_the_next_build_uses(tmp_path):
    home = tmp_path / "home"
    g5 = _fake_gmsh(tmp_path / "g5", "5.0.0")
    code = "import json; from kitherm import gmsh_loader as g; print(json.dumps(g.planned()))"
    assert json.loads(_run_loader(tmp_path, home, code, nightly="0", gmsh_python=g5)[0]) == {}
    p = json.loads(_run_loader(tmp_path, home, code, gmsh_python=g5)[0])
    assert p["version"] == "5.0.0" and p["source"].startswith("your own Gmsh 5 (GMSH_PYTHON")
    nightly = home / ".cache" / "kitherm" / "fetched" / "gmsh-nightly"
    _fake_gmsh(nightly, "5.0.0")
    (nightly / ".ok").write_text(json.dumps(dict(version="5.0.0", build="20261201", fetched=0)))
    p = json.loads(_run_loader(tmp_path, home, code, gmsh_python=g5)[0])
    assert p["source"].startswith("the Gmsh nightly (build 20261201")
