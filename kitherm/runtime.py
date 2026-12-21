"""The standalone app: KiTherm running from its own bundled Python.

The app (packaging/, a .dmg on the Mac, a Setup.exe on Windows) carries a
private Python with NumPy, SciPy, Gmsh, SPARTA and matplotlib inside. Its
build writes ``kitherm-runtime.json`` next to that Python (in ``sys.prefix``);
KiTherm reads it to know it runs in the app:

- it never switches to another Python (pyenv.maybe_relaunch): the bundled one
  has everything;
- updates come as a new download of the app, not with uv or pip (update.py).

Installs with uv, pip or a git clone have no such file, so nothing changes
for them.
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

MARKER = "kitherm-runtime.json"
DOWNLOAD_URL = "https://github.com/samerps/KiTherm/releases/latest"


@lru_cache(maxsize=1)
def info() -> dict | None:
    """The app's runtime description (runtime number, Python, platform, ...),
    or None outside the app."""
    f = Path(sys.prefix) / MARKER
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def standalone() -> bool:
    """True when KiTherm runs from the standalone app."""
    return info() is not None
