"""SPARTA comes with KiTherm: when none is on the computer, the pinned wheel
is fetched from this KiTherm version's release (else PyPI), checked against
the sha256 KiTherm pins, and unpacked with SPARTA's licence and notices.

    python -m pytest tests/test_sparta_bundled.py -v

No network: the release is a temporary folder (a file:// URL), PyPI is
unreachable.
"""
import hashlib
import io
import re
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import fetch  # noqa: E402
from kitherm.version import __version__  # noqa: E402


def fake_wheel() -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("sparta/__init__.py", '__version__ = "0.3.9"\n')
        z.writestr("sparta_solver-0.3.9.dist-info/licenses/LICENSE", "AGPL\n")
    return b.getvalue()


@pytest.fixture
def release(tmp_path, monkeypatch):
    """A fake KiTherm release holding this computer's SPARTA wheel."""
    pinned = fetch._release_wheel()
    if pinned is None:
        pytest.skip("SPARTA has no wheel for this computer")
    data = fake_wheel()
    rel = tmp_path / "release" / f"v{__version__}"
    rel.mkdir(parents=True)
    (rel / pinned[0]).write_bytes(data)
    monkeypatch.setattr(fetch, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(fetch, "FETCHED", tmp_path / "cache" / "fetched")
    monkeypatch.setattr(fetch, "RELEASE_DOWNLOAD", (tmp_path / "release").as_uri())
    monkeypatch.setattr(fetch, "SPARTA_SHA256", {pinned[0]: hashlib.sha256(data).hexdigest()})
    monkeypatch.setattr(fetch, "_ensure_failed", {})

    def no_pypi(url, timeout=30):
        raise OSError("no network in tests")
    monkeypatch.setattr(fetch, "_http_json", no_pypi)
    monkeypatch.setenv("KT_SPARTA_AUTOFETCH", "1")
    return rel / pinned[0]


def test_pins_match_the_version():
    name, ver = fetch.PINS["sparta"]
    assert all(f.startswith(f"sparta_solver-{ver}") for f in fetch.SPARTA_SHA256)
    assert f"sparta_solver-{ver}.tar.gz" in fetch.SPARTA_SHA256          # the source goes with the wheels
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in fetch.SPARTA_SHA256.values())
    for f in ("LICENSE", "THIRD-PARTY-NOTICES", "LICENSE-THIRD-PARTY", "README.md"):
        assert (fetch.SPARTA_LICENSES / f).is_file(), f


def test_ensure_fetches_from_the_release(release):
    logs = []
    d = fetch.ensure("sparta", log=logs.append)
    assert d is not None and (d / "sparta" / "__init__.py").is_file()
    assert (d / "SPARTA-LICENSE").is_file() and (d / "SPARTA-THIRD-PARTY-NOTICES").is_file()
    assert any("KiTherm's release" in m for m in logs)
    release.unlink()                       # the second time it is already there
    assert fetch.ensure("sparta", log=logs.append) == d


def test_a_wrong_sha256_is_refused(release, monkeypatch):
    monkeypatch.setattr(fetch, "SPARTA_SHA256", {release.name: "0" * 64})
    logs = []
    assert fetch.ensure("sparta", log=logs.append) is None
    assert "sparta" in fetch._ensure_failed
    assert fetch.fetched_dir("sparta") is None


def test_autofetch_off(release, monkeypatch):
    monkeypatch.setenv("KT_SPARTA_AUTOFETCH", "0")
    assert not fetch.autofetch_on()
    assert fetch.ensure("sparta", log=lambda m: None) is None


def test_ci_tests_the_pinned_sparta():
    """CI installs SPARTA from tests/requirements.txt: the same version KiTherm pins."""
    req = (ROOT / "tests" / "requirements.txt").read_text()
    m = re.search(r"^sparta-solver==(\S+)", req, re.M)
    assert m and m[1] == fetch.PINS["sparta"][1]
