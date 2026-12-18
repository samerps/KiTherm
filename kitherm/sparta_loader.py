"""Find SPARTA (the own solver's linear solver): the copy already on this
computer first, without installing anything.

SPARTA's downloads (its GitHub release page, or PyPI) are Python wheels: zip
files holding the `sparta` package and one compiled extension, built once for
every Python 3.9+ (abi3). Python cannot load a compiled extension from inside
a zip, so a wheel given here is unpacked once into
~/.cache/kicad_thermal/wheels/<wheel name>/ and that folder goes first on
sys.path. Nothing is installed into the Python (no pip, no
--break-system-packages).

Where, in order (fetch.py has the whole story):
  1. KT_SPARTA_PATH (environment) or the "sparta_path" setting (Tool
     locations): a .whl file, a folder of .whl files (the one for this
     computer is picked, the newest version), or a folder that contains the
     `sparta` package
  2. ~/.config/kicad_thermal/wheels/ (drop the wheel there)
  3. where it was found last time (~/.cache/kicad_thermal/found.json)
  4. this Python's own (kitherm[all], or pip install sparta-solver)
  5. a pip-installed SPARTA in another Python on this computer (its `sparta`
     package is linked into the cache; abi3, so any Python 3.9+ will do)
  6. a copy fetched by KiTherm (kitherm setup, or Settings > Tool locations)
  7. none of these: KiTherm fetches the SPARTA that comes with it now
     (fetch.ensure: this KiTherm release's wheel, else PyPI's; off with
     KT_SPARTA_AUTOFETCH=0)

SPARTA's Python layer needs numpy and SciPy; those come from the Python as
usual (Homebrew: brew install scipy).
"""
from __future__ import annotations

import hashlib
import importlib
import os
import platform
import re
import sys
from pathlib import Path

from . import fetch
from .settings import CONFIG_DIR
from .fetch import platform_ok      # noqa: F401  (kept here: older code imports it from this module)

DEFAULT_DIR = CONFIG_DIR / "wheels"
CACHE = Path.home() / ".cache" / "kicad_thermal" / "wheels"
_loaded: dict = {}
_missing: list = []         # the ImportError of a search that found nothing (searched once per process)


def _version_key(name: str):
    m = re.match(r"^[^-]+-([^-]+)-", name)
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.]", m[1])) if m else ()


def _pick_wheel(folder: Path) -> Path | None:
    ws = sorted((w for w in folder.glob("sparta_solver-*.whl") if platform_ok(w.name)),
                key=lambda w: _version_key(w.name))
    return ws[-1] if ws else None


def _unpack(wheel: Path) -> Path:
    """Unpack a wheel once (cache keyed by name, size and mtime); return the folder."""
    st = wheel.stat()
    key = hashlib.sha1(f"{wheel.name}:{st.st_size}:{int(st.st_mtime)}".encode()).hexdigest()[:10]
    dest = CACHE / f"{wheel.stem}-{key}"
    if (dest / "sparta" / "__init__.py").exists():
        return dest
    return fetch.unpack(wheel, dest)


def _source(path: str | None):
    """(folder to put on sys.path, the wheel or folder it came from) or None."""
    candidates = []
    for p in (os.environ.get("KT_SPARTA_PATH"), path):
        if p:
            candidates.append(Path(p).expanduser())
    candidates.append(DEFAULT_DIR)
    for c in candidates:
        if c.is_file() and c.suffix == ".whl":
            if not platform_ok(c.name):
                raise ImportError(f"{c.name} is not built for this computer ({sys.platform}, {platform.machine()})")
            return _unpack(c), c
        if c.is_dir():
            if (c / "sparta" / "__init__.py").exists():
                return c, c
            w = _pick_wheel(c)
            if w:
                return _unpack(w), w
    return None


def _try_folder(folder: Path, origin, tried: list, check=True):
    sys.path.insert(0, str(folder))
    try:
        mod = importlib.import_module("sparta")
    except Exception as e:      # noqa: BLE001
        sys.path.remove(str(folder))
        for k in [k for k in sys.modules if k == "sparta" or k.startswith("sparta.")]:
            sys.modules.pop(k, None)
        tried.append(f"{origin} (failed: {e})")
        return None
    if check and not fetch.accepted("sparta", getattr(mod, "__version__", None)):
        sys.path.remove(str(folder))
        for k in [k for k in sys.modules if k == "sparta" or k.startswith("sparta.")]:
            sys.modules.pop(k, None)
        tried.append(f"{origin} (SPARTA {mod.__version__}: KiTherm needs 0.3.9 up to 0.4)")
        return None
    os.environ["KT_SPARTA_PATH"] = os.environ["KT_AUTO_SPARTA_PATH"] = str(origin)   # child processes (solve jobs, benchmark) find it too
    return mod


def _done(mod, origin, folder, source, keep=True):
    _loaded.update(origin=str(origin), folder=str(folder), source=source)
    if keep:
        fetch.remember("sparta", folder if source != fetch.OWN else None, source,
                       getattr(mod, "__version__", None))
    return mod


def _own():
    try:
        return importlib.import_module("sparta")
    except ImportError:
        return None


def import_sparta():
    """The sparta module: the copy already on this computer first (see the
    module docstring). Raises ImportError with what was tried."""
    if "sparta" in sys.modules:
        return sys.modules["sparta"]
    if _missing:
        raise ImportError(_missing[0])
    try:
        from .settings import load_settings
        path = load_settings().get("sparta_path")
    except Exception:      # noqa: BLE001
        path = None
    src = _source(path)                                   # 1-2. what the user set
    if src:
        folder, origin = src
        tried: list = []
        mod = _try_folder(folder, origin, tried, check=False)     # what the user chose: any version
        if mod is None:
            raise ImportError(f"SPARTA from {origin} failed to load: {tried[-1]}")
        lab = "KT_SPARTA_PATH" if os.environ.get("KT_SPARTA_PATH") == str(origin) and not path else (
            "your setting (Tool locations)" if path else f"the wheels folder ({DEFAULT_DIR})")
        return _done(mod, origin, folder, lab, keep=False)
    tried = []
    r = fetch.recall("sparta")                            # 3. where it was last time
    if r:
        mod = _try_folder(Path(r["folder"]), r["folder"], []) if r.get("folder") else _own()
        if mod is not None:
            return _done(mod, r.get("folder") or "installed", r.get("folder") or Path(mod.__file__).parent,
                         r.get("source") or "?", keep=False)
        fetch.forget("sparta")
    mod = _own()                                          # 4. this Python's own
    if mod is not None:
        return _done(mod, "installed", Path(mod.__file__).parent, fetch.OWN)
    for py in fetch.other_pythons():                      # 5. pip-installed in another Python
        hit = py["found"].get("sparta")
        if not hit or not hit.get("dirs"):
            continue
        if not fetch.accepted("sparta", hit.get("version")):
            tried.append(f"{py['path']} (SPARTA {hit.get('version')}: KiTherm needs 0.3.9 up to 0.4)")
            continue
        try:
            d = fetch.link("sparta", Path(hit["dirs"][0]))
        except OSError as e:
            tried.append(f"{hit['dirs'][0]} (could not link: {e})")
            continue
        mod = _try_folder(d, d, tried)
        if mod is not None:
            return _done(mod, d, d, f"another Python ({py['path']})")
    d = fetch.fetched_dir("sparta")                       # 6. fetched by KiTherm
    if d:
        mod = _try_folder(d, d, tried)
        if mod is not None:
            return _done(mod, d, d, fetch.FETCHED_LABEL)
    d = fetch.ensure("sparta", log=lambda m: print(m, flush=True))    # 7. the copy that comes with KiTherm
    if d:
        mod = _try_folder(d, d, tried)
        if mod is not None:
            return _done(mod, d, d, fetch.FETCHED_LABEL)
    msg = "SPARTA was not found on this computer (kitherm setup fetches it)"
    if tried:
        msg += "; could not use: " + "; ".join(tried)
    _missing.append(msg)
    raise ImportError(msg)


def search_again():
    """Forget a failed search in this process (after fetching)."""
    _missing.clear()


def source() -> dict:
    """dict(folder, source) of the loaded SPARTA (after import_sparta)."""
    return dict(folder=_loaded.get("folder"), source=_loaded.get("source"))


def available() -> bool:
    try:
        import_sparta()
        return True
    except Exception:      # noqa: BLE001
        return False


def where() -> dict:
    """Where SPARTA was loaded from (after import_sparta)."""
    return dict(_loaded)
