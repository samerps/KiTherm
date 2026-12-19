"""Finding a footprint's STEP model file (the footprint's 3D model entries,
KiCad's 3D library, embedded models, an override).
"""
from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from .. import kicad, models3d
from ..settings import CACHE_DIR

CACHE = CACHE_DIR / "parts"
INSPECT_VERSION = 14


# ---------------------------------------------------------------- find the model file
def model_entries(fp: kicad.Footprint):
    return [m for m in fp.models if m.get("path")]


def find_model(board: kicad.Board, board_dir: Path, fp: kicad.Footprint, override: str | None = None,
               vars_: dict | None = None):
    """-> dict(file=Path|None, key, path (as written), model (transform), note).

    Order: a STEP file the user picked (override), the footprint's model path,
    its .step sibling when the footprint points at a .wrl, an embedded model.
    """
    vars_ = vars_ if vars_ is not None else models3d.path_vars(board_dir)
    ident = dict(offset=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0), rotate=(0.0, 0.0, 0.0))
    entries = model_entries(fp)
    tr = entries[0] if entries else dict(ident, path="")
    if override:
        p = Path(override).expanduser()
        if not p.is_absolute():
            p = board_dir / p
        if not p.is_file():
            return dict(file=None, key=None, path=override, model=tr, note=f"file not found: {p}")
        return dict(file=p, key=_file_key(p), path=override, model=tr, note="")
    if not entries:
        return dict(file=None, key=None, path="", model=tr,
                    note="the footprint has no 3D model; pick a STEP file")
    notes = []
    for m in entries:
        path = m["path"]
        if path.startswith("kicad-embed://"):
            name = path[len("kicad-embed://"):]
            if not name.lower().endswith((".step", ".stp")):
                notes.append(f"embedded model {name} is not a STEP file")
                continue
            data = board.embedded.get(name)
            if not data:
                notes.append(f"embedded model {name} is not in the board file")
                continue
            digest = hashlib.sha1(data.encode() if isinstance(data, str) else data).hexdigest()[:16]
            f = CACHE / "embedded" / f"{digest}.step"
            if not f.exists():
                raw = models3d._zstd_decompress(base64.b64decode(data))
                if raw is None:
                    notes.append("this model is embedded in the board file; reading it needs the "
                                 "zstandard package (python -m pip install zstandard), or pick a STEP file")
                    continue
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(raw)
            return dict(file=f, key=f"embed:{name}:{digest}", path=path, model=m, note="")
        f, why = models3d.resolve(path, board_dir, vars_)
        if f is None:
            notes.append(why)
            continue
        if f.suffix.lower() not in (".step", ".stp"):
            notes.append(f"only a VRML model was found ({f.name}); solids need the STEP model. "
                         "Pick the .step file, or keep the box")
            continue
        return dict(file=f, key=_file_key(f), path=path, model=m, note="")
    return dict(file=None, key=None, path=entries[0]["path"], model=tr, note="; ".join(notes))


def _file_key(f: Path) -> str:
    st = f.stat()
    return f"{f.resolve()}|{st.st_mtime_ns}|{st.st_size}"
