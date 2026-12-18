"""Version and build information, shown at the top of the UI and by
``python -m kitherm version``.

  version  the release number below (bump it for a new feature set)
  build    the number of commits in the repository, plus the short commit
           hash and the commit date

Run from a git checkout, the build comes from git (and is marked
"modified" if there are uncommitted changes). Installed without git, it
comes from build.json, which the package build writes from git (setup.py,
or ``python -m kitherm stamp`` by hand); it is not committed.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

__version__ = "0.4.0"

PKG = Path(__file__).resolve().parent
STAMP = PKG / "build.json"


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=PKG.parent, capture_output=True, text=True,
                          timeout=5, check=True).stdout.strip()


def from_git() -> dict | None:
    if not (PKG.parent / ".git").exists():
        return None
    try:
        build = int(_git("rev-list", "--count", "HEAD"))
        commit = _git("rev-parse", "--short", "HEAD")
        date = _git("log", "-1", "--format=%cs")
        dirty = bool(_git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return dict(version=__version__, build=build, commit=commit, date=date, dirty=dirty, source="git")


def build_info() -> dict:
    info = from_git()
    if info:
        return info
    try:
        d = json.loads(STAMP.read_text())
        return dict(d, version=__version__, dirty=False, source="build.json")
    except (OSError, ValueError):
        return dict(version=__version__, build=None, commit=None, date=None, dirty=False, source="unknown")


def text(info: dict | None = None) -> str:
    i = info or build_info()
    s = f"v{i['version']}"
    if i.get("build") is not None:
        s += f" · build {i['build']}"
    if i.get("commit"):
        s += f" ({i['commit']})"
    if i.get("date"):
        s += f" · {i['date']}"
    if i.get("dirty"):
        s += " · modified"
    return s


def stamp(next_commit: bool = False) -> dict:
    """Write build.json for installs without git: the build of HEAD (setup.py
    does this when the package is built). With next_commit, the build number
    is that of the commit about to be made (HEAD count + 1; the hash is then
    the parent's), as when build.json was committed."""
    i = from_git()
    if not i:
        raise RuntimeError("not a git checkout")
    import datetime
    try:            # a shallow clone counts only the commits it has: no build number then
        shallow = _git("rev-parse", "--is-shallow-repository") == "true"
    except (OSError, subprocess.SubprocessError):
        shallow = False
    d = dict(build=None if shallow else i["build"] + (1 if next_commit else 0), commit=i["commit"],
             date=datetime.date.today().isoformat() if next_commit else i["date"])
    STAMP.write_text(json.dumps(d, indent=1) + "\n")
    return d
