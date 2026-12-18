"""The user's settings: ~/.config/kicad_thermal/settings.json.

One JSON object, edited in the app (Settings, the setup page) or by
`kitherm setup` / `kitherm features`, or by hand. A missing or unreadable
file reads as {} (every setting at its default).

Also the experimental-feature switches of the browser UI (FEATURES,
features()).

Standard library only: pyenv.py reads the "python" setting before NumPy is
known to be there. elmer.py re-exports these names, so older code that
imports them from kitherm.elmer keeps working.
"""
from __future__ import annotations

import json
from pathlib import Path

# the folder keeps the tool's old name (kicad_thermal): existing installs have their settings there
CONFIG_DIR = Path.home() / ".config" / "kicad_thermal"
SETTINGS = CONFIG_DIR / "settings.json"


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
