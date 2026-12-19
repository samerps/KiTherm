"""Help & reading › Case studies: the PDF decks of docs/decks.json, or of the
repository on GitHub for an installed copy.
"""
from __future__ import annotations

import json
import re
import urllib.request

from .paths import REPO

DECKS = REPO / "docs" / "decks.json"      # Help & reading › Case studies: the PDF decks shown in the tool
DECK_THUMBS = REPO / "docs" / "deck_thumbs"  # <id>.jpg, a preview slide (manual/tools/deck_thumbs.py)
DOCS_SITE = "https://samerps.github.io/KiTherm/"


# an installed copy (uv tool install / pip) has no docs/ or examples/: the deck
# list then comes from the repository on GitHub, and /decks/<id>.pdf redirects
# to GitHub's PDF viewer (online only; an offline install shows no decks)
GITHUB_REPO = "samerps/KiTherm"
_REMOTE_DECKS = {"t": 0.0, "decks": None}


def _remote_decks() -> list[dict]:
    """docs/decks.json from GitHub, cached; after a failure, tried again in 10 min."""
    import time
    c = _REMOTE_DECKS
    if c["decks"] is not None or time.time() - c["t"] < 600:
        return c["decks"] or []
    c["t"] = time.time()
    try:
        url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/docs/decks.json"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "kitherm"}), timeout=4) as r:
            c["decks"] = json.loads(r.read().decode())["decks"]
    except Exception:          # noqa: BLE001 - offline, blocked or private: no decks
        c["decks"] = None
    return c["decks"] or []


def deck_url_remote(d: dict) -> str:
    """A deck's PDF in GitHub's viewer (the browser shows it, not a download)."""
    return f"https://github.com/{GITHUB_REPO}/blob/main/{d['file']}"


def _deck_links(d: dict, remote: bool) -> dict:
    """The deck's preview picture and its page on the documentation site."""
    has_thumb = remote or (DECK_THUMBS / f"{d['id']}.jpg").is_file()
    return dict(thumb=f"/decks/{d['id']}.jpg" if has_thumb else None,
                docs_url=DOCS_SITE + d["docs"] if d.get("docs") else None)


def deck_catalog() -> list[dict]:
    """The decks of docs/decks.json, each with whether its PDF is here (a pip
    install may not have examples/), its size and page count. Without the
    repository's docs/ (an installed copy) the list comes from GitHub
    ("remote": the PDF opens there)."""
    try:
        decks = json.loads(DECKS.read_text())["decks"]
    except (OSError, ValueError, KeyError):
        decks = None
    if decks is None:
        return [dict(d, present=True, remote=True, size=None, pages=None, url=f"/decks/{d['id']}.pdf",
                     **_deck_links(d, True))
                for d in _remote_decks() if d.get("id") and d.get("file")]
    out = []
    for d in decks:
        f = (REPO / d["file"]).resolve()
        ok = REPO in f.parents and f.is_file() and f.suffix.lower() == ".pdf"
        pages = None
        if ok:
            data = f.read_bytes()
            pages = len(re.findall(rb"/Type\s*/Page(?!s)", data)) or None
        out.append(dict(d, present=ok, size=f.stat().st_size if ok else None, pages=pages,
                        url=f"/decks/{d['id']}.pdf" if ok else None, **_deck_links(d, False)))
    return out
