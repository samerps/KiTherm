"""docs/decks.json: every deck has what the Case studies page shows (CLAUDE.md)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = {"Overview", "Vias", "Packages", "Cooling", "Solver and mesh"}


def test_decks_complete():
    decks = json.loads((ROOT / "docs" / "decks.json").read_text(encoding="utf-8"))["decks"]
    for d in decks:
        assert d.get("blurb") and len(d["blurb"]) <= 120, d["id"]
        assert d.get("group") in GROUPS, d["id"]
        assert (ROOT / d["file"]).is_file(), d["id"]
        assert (ROOT / "docs" / "deck_thumbs" / f"{d['id']}.jpg").is_file(), \
            f"{d['id']}: run python manual/tools/deck_thumbs.py"
        doc = d.get("docs")
        if doc:      # a page manual/gen_pages.py builds
            assert doc.endswith("/"), d["id"]
            part = doc.strip("/").split("/")
            src = {"case-studies": lambda: ROOT / "case_studies" / part[1] / "README.md",
                   "background": lambda: ROOT / "docs" / part[1] / "README.md",
                   "reference": lambda: ROOT / "kitherm" / "docs" / "OWN_SOLVER.md"}[part[0]]()
            assert src.is_file(), d["id"]


def test_catalog_links():
    from kitherm.server import deck_catalog
    for d in deck_catalog():
        assert d["thumb"] == f"/decks/{d['id']}.jpg"
        assert (d["docs_url"] is None) == (not d.get("docs"))
