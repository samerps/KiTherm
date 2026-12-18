"""Writes kitherm/build.json, the build stamp of installs without git, when
the package is built from a git checkout (python -m build, pip/uv installs
from git). Everything else about the package is in pyproject.toml.

build.json is not committed (.gitignore): every commit changing it made open
pull requests conflict. Built from an sdist (no .git), the sdist's own
build.json is used as it is.
"""
import importlib.util
from pathlib import Path

from setuptools import setup

_spec = importlib.util.spec_from_file_location("_kt_version", Path(__file__).parent / "kitherm" / "version.py")
_version = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_version)
try:
    _version.stamp(next_commit=False)
except RuntimeError:            # not a git checkout: keep the build.json that came with the source
    pass

setup()
