"""kitherm.runtime: KiTherm in the standalone app (packaging/) knows it from
the kitherm-runtime.json next to its Python, never switches to another Python,
and points updates at a new download of the app."""
import json
import sys

import pytest

from kitherm import pyenv, runtime, update as U


@pytest.fixture
def app(tmp_path, monkeypatch):
    """Pretend this Python is the app's: a kitherm-runtime.json in sys.prefix."""
    (tmp_path / runtime.MARKER).write_text(json.dumps(dict(runtime=1, python="3.12", platform="test")))
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    runtime.info.cache_clear()
    yield tmp_path
    runtime.info.cache_clear()


def test_not_the_app_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))        # no marker here
    runtime.info.cache_clear()
    try:
        assert runtime.info() is None and not runtime.standalone()
    finally:
        runtime.info.cache_clear()


def test_a_broken_marker_is_not_the_app(tmp_path, monkeypatch):
    (tmp_path / runtime.MARKER).write_text("not json")
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    runtime.info.cache_clear()
    try:
        assert not runtime.standalone()
    finally:
        runtime.info.cache_clear()


def test_the_app(app):
    assert runtime.standalone() and runtime.info()["runtime"] == 1


def test_app_never_switches_python(app, monkeypatch):
    called = []
    monkeypatch.delenv(pyenv.SWITCHED, raising=False)
    monkeypatch.delenv("KT_NO_PY_SWITCH", raising=False)
    monkeypatch.setattr(pyenv, "relaunch", lambda *a, **k: called.append(a))
    monkeypatch.setattr(pyenv, "chosen_python", lambda: ("/somewhere/else/python3", "your setting"))
    monkeypatch.setattr(pyenv, "this_python", lambda: dict(path=sys.executable, numpy=False, scipy=False))
    pyenv.maybe_relaunch(["ui"])
    assert called == []


def test_app_updates_by_download(app, monkeypatch, capsys):
    i = U.install_info("v99.0.0")
    assert i["kind"] == "app" and not i["can_update"] and i["url"] == runtime.DOWNLOAD_URL
    for name, f in (("CACHE", "c"), ("CACHE_FILE", "c/update.json"), ("STATUS_FILE", "c/status.json"),
                    ("LOG_FILE", "c/update.log")):
        monkeypatch.setattr(U, name, app / f)
    monkeypatch.setattr(U, "fetch_latest", lambda timeout=5.0: dict(
        tag="v99.0.0", name="v99.0.0", url="https://example.invalid/r", notes="", date="2027-01-01"))
    monkeypatch.delenv("KT_NO_UPDATE_CHECK", raising=False)
    assert U.main(["--check"]) == 1
    assert "Download the new app: " + runtime.DOWNLOAD_URL in capsys.readouterr().out
    assert U.main([]) == 1
    assert "Download the new KiTherm app" in capsys.readouterr().out
