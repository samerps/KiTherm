"""Where the server finds its files: the web app, the repository (or the
installed package's parent), for the decks, examples and child processes.
"""
from __future__ import annotations

from pathlib import Path

# (this file is kitherm/server/paths.py: parents[1] is the package, parents[2] its parent)
WEB = Path(__file__).resolve().parents[1] / "web"
REPO = Path(__file__).resolve().parents[2]
PKG_PARENT = Path(__file__).resolve().parents[2]
