"""kitherm.update: the release check, how KiTherm was installed, and the
detached updater (no network: GitHub's answer is faked)."""
import subprocess
import sys
import time

import pytest

from kitherm import update as U


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(U, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(U, "CACHE_FILE", tmp_path / "cache" / "update.json")
    monkeypatch.setattr(U, "STATUS_FILE", tmp_path / "cache" / "update_status.json")
    monkeypatch.setattr(U, "LOG_FILE", tmp_path / "cache" / "update.log")
    monkeypatch.delenv("KT_NO_UPDATE_CHECK", raising=False)
    return tmp_path / "cache"


def test_versions():
    assert U.parse_version("v0.10.2") == (0, 10, 2)
    assert U.parse_version("0.3") == (0, 3)
    assert U.parse_version("main") == ()
    assert U.is_newer("v0.4.0", "0.3.0")
    assert U.is_newer("v0.10.0", "0.9.9")          # numbers, not text
    assert not U.is_newer("v0.3.0", "0.3.0")
    assert not U.is_newer("v0.3", "0.3.0")
    assert not U.is_newer("v0.2.9", "0.3.0")
    assert not U.is_newer("nightly", "0.3.0")


def _fake(monkeypatch, tag="v99.0.0", fail=False):
    calls = []

    def fetch(timeout=5.0):
        calls.append(1)
        if fail:
            raise OSError("offline")
        return dict(tag=tag, name=tag, url="https://example.invalid/r", notes="notes", date="2027-01-01")
    monkeypatch.setattr(U, "fetch_latest", fetch)
    return calls


def test_check_caches_for_a_day(monkeypatch):
    calls = _fake(monkeypatch)
    r = U.check(settings={}, now=1000.0)
    assert r["newer"] and r["latest"]["tag"] == "v99.0.0" and len(calls) == 1
    U.check(settings={}, now=1000.0 + 3600)                 # an hour later: the cached answer
    assert len(calls) == 1
    U.check(settings={}, now=1000.0 + U.CHECK_EVERY + 1)    # a day later: asks again
    assert len(calls) == 2
    U.check(settings={}, now=1000.0 + U.CHECK_EVERY + 2, force=True)
    assert len(calls) == 3


def test_check_offline_keeps_quiet_and_retries_later(monkeypatch):
    calls = _fake(monkeypatch, fail=True)
    r = U.check(settings={}, now=0.0)
    assert not r["newer"] and r["error"] and r["latest"] is None
    U.check(settings={}, now=U.RETRY_AFTER - 1)
    assert len(calls) == 1
    U.check(settings={}, now=U.RETRY_AFTER + 1)
    assert len(calls) == 2


def test_check_off(monkeypatch):
    calls = _fake(monkeypatch)
    assert not U.check(settings={"update_check": False})["newer"]
    monkeypatch.setenv("KT_NO_UPDATE_CHECK", "1")
    assert not U.check(settings={})["enabled"]
    assert not calls
    assert U.check(settings={}, force=True)["newer"]        # "Check now" still asks


def test_not_newer_than_this_version(monkeypatch):
    _fake(monkeypatch, tag="v" + U.__version__)
    assert not U.check(settings={})["newer"]


RECEIPT = '''[tool]
requirements = [{ name = "kitherm", extras = ["all", "report"], git = "https://github.com/samerps/KiTherm?tag=v0.3.0" }]
entrypoints = [
    { name = "kicad-thermal", install-path = "/home/u/.local/bin/kicad-thermal", from = "kitherm" },
    { name = "kitherm", install-path = "/home/u/.local/bin/kitherm", from = "kitherm" },
]
python = "3.12"
'''


def test_receipt(tmp_path):
    pkg = tmp_path / "tools" / "kitherm" / "lib" / "python3.12" / "site-packages" / "kitherm"
    pkg.mkdir(parents=True)
    (tmp_path / "tools" / "kitherm" / "uv-receipt.toml").write_text(RECEIPT)
    f = U.find_receipt(pkg)
    assert f and f.parent.name == "kitherm"
    r = U.read_receipt(f)
    assert r["extras"] == ["all", "report"] and r["python"] == "3.12"
    assert r["launcher"] == "/home/u/.local/bin/kitherm" and r["git"].startswith("https://github.com/")
    wheel = f"{U.REPO_URL}/releases/download/v0.4.0/kitherm-0.4.0-py3-none-any.whl"
    assert U.spec("v0.4.0", r["extras"]) == f"kitherm[all,report] @ {wheel}"


def test_install_info_uv(tmp_path, monkeypatch):
    pkg = tmp_path / "t" / "kitherm" / "Lib" / "site-packages" / "kitherm"       # Windows layout
    pkg.mkdir(parents=True)
    (tmp_path / "t" / "kitherm" / "uv-receipt.toml").write_text(RECEIPT.replace('python = "3.12"\n', ""))
    monkeypatch.setattr(U, "PKG", pkg)
    monkeypatch.setattr(U, "find_receipt", lambda pkg=pkg: U.Path(tmp_path / "t" / "kitherm" / "uv-receipt.toml"))
    monkeypatch.setattr(U, "find_uv", lambda: "/usr/bin/uv")
    i = U.install_info("v0.4.0")
    assert i["kind"] == "uv" and i["can_update"]
    wheel = f"{U.REPO_URL}/releases/download/v0.4.0/kitherm-0.4.0-py3-none-any.whl"
    assert i["command"] == ["/usr/bin/uv", "tool", "install", "--force", f"kitherm[all,report] @ {wheel}"]
    monkeypatch.setattr(U, "find_uv", lambda: None)
    assert not U.install_info("v0.4.0")["can_update"]


def test_install_info_uv_from_wheel(tmp_path, monkeypatch):
    """Installed from a release's wheel (uv records its url): updates by itself too;
    from anywhere else it shows the command instead."""
    rc = tmp_path / "uv-receipt.toml"
    monkeypatch.setattr(U, "find_receipt", lambda pkg=None: rc)
    monkeypatch.setattr(U, "find_uv", lambda: "/usr/bin/uv")
    wheel = f"{U.REPO_URL}/releases/download/v0.4.0/kitherm-0.4.0-py3-none-any.whl"
    rc.write_text(f'[tool]\nrequirements = [{{ name = "kitherm", url = "{wheel}" }}]\n')
    assert U.read_receipt(rc)["url"] == wheel and U.read_receipt(rc)["git"] is None
    i = U.install_info("v0.5.0")
    assert i["can_update"] and i["command"][-1] == f"kitherm @ {U.wheel_url('v0.5.0')}"
    assert U.wheel_url("v0.5.0").endswith("/releases/download/v0.5.0/kitherm-0.5.0-py3-none-any.whl")
    rc.write_text('[tool]\nrequirements = [{ name = "kitherm", url = "https://example.com/kitherm-0.4.0-py3-none-any.whl" }]\n')
    assert not U.install_info("v0.5.0")["can_update"]


def test_install_info_checkout():
    # the tests run from a clone
    if not (U.PKG.parent / ".git").exists() or U.find_receipt():
        pytest.skip("not a git checkout")
    i = U.install_info()
    assert i["kind"] == "git" and not i["can_update"] and "git pull" in i["command_text"]


def test_runner_waits_installs_and_relaunches(tmp_path):
    """The detached updater: waits for the process to end, runs the command,
    writes the status, starts the relaunch command."""
    waiter = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
    marker = tmp_path / "relaunched"
    t0 = time.time()
    s = U.start("v9.9.9", wait=[waiter.pid],
                command=[sys.executable, "-c", "print('installing')"],
                relaunch=[sys.executable, "-c", f"open({str(marker)!r}, 'w').write('ok')"])
    assert s["started"]
    waiter.wait()
    for _ in range(100):
        if marker.exists():
            break
        time.sleep(0.1)
    assert marker.read_text() == "ok"
    st = U.last_result(consume=True)
    assert st["ok"] and st["tag"] == "v9.9.9" and st["finished"] >= t0 + 1.0     # waited for the process
    assert U.last_result() is None
    assert "installing" in U.LOG_FILE.read_text()


def test_runner_reports_failure(tmp_path):
    U.start("v9.9.9", wait=[], command=[sys.executable, "-c", "import sys; sys.exit(3)"])
    for _ in range(100):
        if U.STATUS_FILE.exists():
            break
        time.sleep(0.1)
    time.sleep(0.2)
    st = U.last_result()
    assert st["ok"] is False and st["returncode"] == 3


def test_cli_check(monkeypatch, capsys):
    _fake(monkeypatch, tag="v99.0.0")
    assert U.main(["--check"]) == 1
    assert "v99.0.0 is available" in capsys.readouterr().out
    _fake(monkeypatch, tag="v0.0.1")
    assert U.main(["--check"]) == 0
