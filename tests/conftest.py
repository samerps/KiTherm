"""Shared test set-up.

- The repository and tests/ are on sys.path (``import kitherm``,
  ``import synthetic_board``, ``from _need import ...``) however pytest is started.
- Tests run without the network: KiTherm doesn't fetch SPARTA by itself here
  (tests/test_sparta_bundled.py checks that path with a fake release).
- Markers: ``slow`` (the dozen tests that take most of the run: a quick
  local pass is ``python -m pytest -m "not slow" tests``). What a test needs
  (Gmsh, kicad-cli, zstandard) is in tests/_need.py.
- CI runs the files in parallel (pytest-xdist): a test writes only under its
  own tmp_path.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("KT_SPARTA_AUTOFETCH", "0")


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: one of the long tests (deselect with -m \"not slow\")")
