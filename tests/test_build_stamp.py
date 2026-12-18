"""The build stamp (kitherm/build.json, written by setup.py, not committed)
and the check that lets documentation-only pull requests skip the suite
(.github/scripts/changes.py)."""
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import version  # noqa: E402


def _changes():
    spec = importlib.util.spec_from_file_location("changes", ROOT / ".github" / "scripts" / "changes.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_text_without_a_build_number():
    """A shallow clone stamps no build number; the commit still shows."""
    i = dict(version="9.9.9", build=None, commit="abc1234", date="2026-12-18")
    assert version.text(i) == "v9.9.9 (abc1234) · 2026-12-18"
    assert version.text(dict(i, build=12)) == "v9.9.9 · build 12 (abc1234) · 2026-12-18"


def test_stamp_is_not_committed():
    ignored = subprocess.run(["git", "check-ignore", "-q", "kitherm/build.json"], cwd=ROOT).returncode
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", "kitherm/build.json"], cwd=ROOT,
                             capture_output=True).returncode
    if (ROOT / ".git").exists():
        assert ignored == 0 and tracked != 0


def test_documentation_only_changes():
    is_doc = _changes().is_doc
    for f in ["README.md", "docs/decks.json", "docs/via_mesh/make_deck.py", "manual/index.md", "mkdocs.yml",
              "case_studies/gn005/GN005_slides.pdf", "examples/buck_dcdc/board.png", ".claude/skills/kitherm/SKILL.md",
              "kitherm/docs/INSTALL.md", "kitherm/README.md"]:
        assert is_doc(f), f
    for f in ["kitherm/web/app.js", "kitherm/web/favicon.svg", "kitherm/web/apple-touch-icon.png", "kitherm/model.py",
              "case_studies/voxel_gpu/voxel/grid.py", "case_studies/voxel_bc/board.kicad_pcb", "tests/test_decks.py",
              ".github/workflows/tests.yml", "pyproject.toml", "setup.py", "tests/requirements.txt"]:
        assert not is_doc(f), f
