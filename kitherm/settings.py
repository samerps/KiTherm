"""The user's settings: ~/.config/kitherm/settings.json.

One JSON object, edited in the app (Settings, the setup page) or by
`kitherm setup` / `kitherm features`, or by hand. A missing or unreadable
file reads as {} (every setting at its default).

Also the experimental-feature switches of the browser UI (FEATURES,
features()).

Also the folders KiTherm keeps its own files in: CONFIG_DIR (settings, your
SPARTA wheels) and CACHE_DIR (what it found, fetched and computed). They
were called kicad_thermal before 0.4.1; importing this module moves them to
the new names once (migrate_old_folders).

Standard library only: pyenv.py reads the "python" setting before NumPy is
known to be there. elmer.py re-exports these names, so older code that
imports them from kitherm.elmer keeps working.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "kitherm"
CACHE_DIR = Path.home() / ".cache" / "kitherm"
SETTINGS = CONFIG_DIR / "settings.json"
# the folders of KiTherm's old name (kicad_thermal, until 0.4.0)
OLD_CONFIG_DIR = Path.home() / ".config" / "kicad_thermal"
OLD_CACHE_DIR = Path.home() / ".cache" / "kicad_thermal"


def _move_folder(old: Path, new: Path) -> bool:
    """Move old to new: one rename when new isn't there yet, else (or when
    the rename fails, e.g. a file open in it on Windows) entry by entry,
    where new's own entries win; whatever is left stays for the next start.
    True when anything moved."""
    if not old.is_dir() or old.is_symlink():
        return False
    if not new.exists():
        try:
            new.parent.mkdir(parents=True, exist_ok=True)
            os.replace(old, new)
            return True
        except OSError:
            pass
    moved = False
    try:
        new.mkdir(parents=True, exist_ok=True)
        for p in list(old.iterdir()):
            q = new / p.name
            if q.exists() or q.is_symlink():
                continue
            try:
                os.replace(p, q)
                moved = True
            except OSError:
                pass
        old.rmdir()                     # only when it is empty now
    except OSError:
        pass
    return moved


def _repoint(f: Path, pairs) -> None:
    """Paths in a JSON file that point into an old folder now point into the new one."""
    def fix(v):
        if isinstance(v, str):
            for old, new in pairs:
                if v == old or v.startswith(old + os.sep) or v.startswith(old + "/"):
                    return new + v[len(old):]
            return v
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fix(x) for x in v]
        return v
    try:
        d = json.loads(f.read_text())
        d2 = fix(d)
        if d2 != d:
            tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(d2, indent=2 if f.name == "settings.json" else 1))
            os.replace(tmp, f)
    except (OSError, ValueError):
        pass


def migrate_old_folders() -> None:
    """Move ~/.config/kicad_thermal and ~/.cache/kicad_thermal (KiTherm's old
    name) to ~/.config/kitherm and ~/.cache/kitherm, and point the paths in
    settings.json and found.json at the new folders. Cheap when there is
    nothing to move (two stat calls); never raises."""
    pairs = [(str(OLD_CONFIG_DIR), str(CONFIG_DIR)), (str(OLD_CACHE_DIR), str(CACHE_DIR))]
    if any([_move_folder(Path(o), Path(n)) for o, n in pairs]):     # both, not any() short-circuited
        _repoint(SETTINGS, pairs)
        _repoint(CACHE_DIR / "found.json", pairs)


migrate_old_folders()


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        return {}


def save_settings(s: dict):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=2))


# experimental features of the browser UI (Settings › Experimental), off by
# default: they only show or hide controls; the CLI and scripts are not gated
FEATURES = {"airflow_simulation": False, "buoyancy": False, "via_blocks": False, "adaptive_mesh": False,
            "gmsh_nightly": False}     # (voxel_method left in 0.4.0: Board › Method is always offered) gmsh_nightly: meshes with the Gmsh nightly (fetch.gmsh_nightly; CLI too)


def features(s: dict | None = None) -> dict:
    """The experimental-feature switches: the defaults, overlaid by settings.json."""
    s = load_settings() if s is None else s
    f = dict(FEATURES)
    f.update({k: bool(v) for k, v in (s.get("features") or {}).items() if k in FEATURES})
    return f
