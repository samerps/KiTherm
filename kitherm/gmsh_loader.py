"""Find Gmsh's Python API: the copy already on this computer first.

`pip install gmsh` puts gmsh.py on a Python's path. Other installs do not:
Homebrew (`brew install gmsh`) puts gmsh.py next to libgmsh in
$(brew --prefix)/lib, apt's python3-gmsh in /usr/lib/python3/dist-packages,
and the Gmsh SDK download has it in sdk/lib. In order (fetch.py has the
whole story):

  1. the GMSH_PYTHON environment variable or the "gmsh_python" setting
     (a folder containing gmsh.py)
  2. where it was found last time (~/.cache/kicad_thermal/found.json)
  3. Homebrew, apt, conda and the Gmsh SDK folders
  4. this Python's own (kitherm[all], or pip install gmsh)
  5. a pip-installed gmsh in another Python on this computer
  6. a copy fetched by KiTherm (kitherm setup)

gmsh.py loads libgmsh from its own (real) folder, so adding that folder to
sys.path is enough. The library must match the Python's architecture
(arm64 vs x86_64 on a Mac). Versions below 4.11 are passed over, and so is
Gmsh 5 (unreleased) unless the experimental Gmsh nightly is on. While it is
on: KiTherm's fetched nightly first, then (not fetched) a Gmsh 5 of the
user's own anywhere in the order above, then the order above.
"""
from __future__ import annotations

import glob
import importlib
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import fetch

_source: dict = {}


def _brew_dirs():
    """Homebrew's lib folders (macOS, or Linuxbrew)."""
    out = []
    brew = shutil.which("brew") or next((b for b in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew")
                                         if os.path.exists(b)), None)
    if brew:
        for args in (["--prefix", "gmsh"], ["--prefix"]):
            try:
                p = subprocess.run([brew] + args, capture_output=True, text=True, timeout=20).stdout.strip()
                if p:
                    out.append(Path(p) / "lib")
            except Exception:      # noqa: BLE001
                pass
    if sys.platform == "darwin":
        for p in ("/opt/homebrew/opt/gmsh/lib", "/opt/homebrew/lib", "/usr/local/opt/gmsh/lib", "/usr/local/lib"):
            out.append(Path(p))
    return out


def explicit_dirs() -> list[tuple[Path, str]]:
    """[(folder, label)] the user set: GMSH_PYTHON, then the setting."""
    out = []
    env = os.environ.get("GMSH_PYTHON")
    if env:
        auto = env == os.environ.get("KT_AUTO_GMSH_PYTHON")      # set by KiTherm for its child processes
        out.append((Path(env).expanduser(), "found by KiTherm" if auto else "GMSH_PYTHON"))
    try:
        from .settings import load_settings
        s = load_settings().get("gmsh_python")
        if s:
            out.append((Path(s).expanduser(), "your setting (Tool locations)"))
    except Exception:      # noqa: BLE001
        pass
    return out


def system_dirs() -> list[tuple[Path, str]]:
    """[(folder, label)] where Gmsh installs outside Python put gmsh.py."""
    if not fetch.find_existing():
        return []
    dirs = [(d, "Homebrew") for d in _brew_dirs()]
    if os.environ.get("CONDA_PREFIX"):
        c = Path(os.environ["CONDA_PREFIX"])
        dirs += [(c / "lib", "conda"), (c / "Library" / "lib", "conda")]
    if sys.platform != "darwin":
        dirs.append((Path("/usr/local/lib"), "/usr/local"))
    dirs += [(Path("/usr/lib/python3/dist-packages"), "the system (apt)"), (Path("/usr/local/lib/gmsh"), "/usr/local"),
             (Path.home() / "gmsh" / "lib", "~/gmsh")]
    for base in ("C:/Program Files", "C:/Program Files (x86)"):
        dirs += [(Path(p), "the Gmsh SDK") for p in glob.glob(f"{base}/gmsh*/lib")]
    # also any python*/site-packages below those folders (some formulae use that layout)
    more = []
    for d, lab in dirs:
        more += [(Path(p), lab) for p in glob.glob(str(d / "python3*" / "site-packages"))]
    # not this Python's own folders: a gmsh there is "the Python KiTherm runs on" (step 4)
    own = {os.path.realpath(p) for p in sys.path if p}
    return [(d, lab) for d, lab in dirs + more if os.path.realpath(d) not in own]


def candidate_dirs():
    """Every folder searched for gmsh.py (explicit, then system)."""
    return [d for d, _ in explicit_dirs() + system_dirs()]


def _try_dir(d: Path, tried: list):
    """Import gmsh from folder d (which holds gmsh.py), or None."""
    f = d / "gmsh.py"
    if not f.exists():
        return None
    v = fetch.gmsh_py_version(f)
    if not fetch.accepted("gmsh", v):
        tried.append(f"{d} ({fetch.why_not('gmsh', v)})")
        return None
    # gmsh.py on its own, never its whole folder: a site-packages folder holds
    # other packages (its numpy, built for another Python, would come first)
    own_dir = fetch.FETCHED in d.parents or fetch.LINKED in d.parents
    try:
        use = d if own_dir else fetch.link("gmsh", f)
    except OSError as e:
        tried.append(f"{d} (could not link: {e})")
        return None
    sys.path.insert(0, str(use))
    try:
        mod = importlib.import_module("gmsh")
        os.environ["GMSH_PYTHON"] = os.environ["KT_AUTO_GMSH_PYTHON"] = str(use)   # child processes find it straight away
        return mod
    except (ImportError, OSError) as e:
        sys.path.remove(str(use))
        sys.modules.pop("gmsh", None)
        tried.append(f"{d} (failed: {e})")
        return None


def _found(mod, folder, label, keep=True):
    _source.update(folder=str(folder) if folder else str(Path(mod.__file__).parent), source=label)
    if keep:
        fetch.remember("gmsh", folder, label, getattr(mod, "__version__", None))
    return mod


def _own():
    """This Python's own gmsh (plain import), or None."""
    try:
        return importlib.import_module("gmsh")
    except ImportError:
        return None
    except OSError as e:          # found but its library failed to load
        raise ImportError(f"gmsh was found but failed to load: {e}") from e


OWN5 = "your own Gmsh 5"


def _own5_label(where: str) -> str:
    return f"{OWN5} ({where}, experimental)"


def _is5(v) -> bool:
    return fetch.vtuple(v) >= (5,)


def own_gmsh5() -> list[tuple]:
    """[(folder or gmsh.py, label, version, how)]: Gmsh 5 copies of the
    user's own (not KiTherm's nightly), in the loader's order, found without
    importing. how: "dir" (a folder holding gmsh.py), "own" (this Python's),
    "other" (another Python's gmsh.py, to link)."""
    out = []
    for d, lab in explicit_dirs() + system_dirs():
        if fetch.NIGHTLY == d or fetch.NIGHTLY in d.parents:
            continue
        v = fetch.gmsh_py_version(d / "gmsh.py") if (d / "gmsh.py").exists() else None
        if _is5(v):
            out.append((d, lab, v, "dir"))
    try:
        spec = importlib.util.find_spec("gmsh")
    except (ImportError, ValueError):
        spec = None
    if spec and spec.origin and spec.origin.endswith(".py"):
        v = fetch.gmsh_py_version(spec.origin)
        if _is5(v):
            out.append((Path(spec.origin).parent, fetch.OWN, v, "own"))
    for py in fetch.other_pythons():
        hit = py["found"].get("gmsh")
        if hit and hit.get("origin") and _is5(hit.get("version")):
            out.append((Path(hit["origin"]), f"another Python ({py['path']})", hit.get("version"), "other"))
    return out


def planned() -> dict:
    """What the next build will load, as far as it can be told without
    importing: dict(version, source, folder), or {} for "the usual Gmsh"
    (the released one, found in the usual order)."""
    if not fetch.gmsh_nightly():
        return {}
    i = fetch.nightly_info()
    if i and (fetch.NIGHTLY / "gmsh.py").exists():
        return dict(version=i.get("version"), source=f"the Gmsh nightly (build {i.get('build') or '?'}, experimental)",
                    folder=str(fetch.NIGHTLY))
    for where, lab, v, how in own_gmsh5():
        f = where if how == "other" else where / "gmsh.py"
        return dict(version=v, source=_own5_label(lab), folder=str(f.resolve().parent))
    return {}


def import_gmsh():
    """Return the gmsh module: the copy already on this computer first (see
    the module docstring); ImportError with what to do if there is none."""
    if "gmsh" in sys.modules and getattr(sys.modules["gmsh"], "__file__", None):
        return sys.modules["gmsh"]
    tried: list = []
    if fetch.gmsh_nightly():                            # 0. the Gmsh nightly, when switched on (experimental)
        if (fetch.NIGHTLY / "gmsh.py").exists():
            m = _try_dir(fetch.NIGHTLY, tried)
            if m:
                i = fetch.nightly_info() or {}
                return _found(m, fetch.NIGHTLY, f"the Gmsh nightly (build {i.get('build') or '?'}, experimental)",
                              keep=False)
        else:
            tried.append("the Gmsh nightly is switched on but not fetched (Settings › Experimental, "
                         "or kitherm setup --gmsh-nightly)")
            for where, lab, v, how in own_gmsh5():      # 0b. not fetched: a Gmsh 5 of the user's own, before any 4.x
                if how == "own":
                    m = _own()
                    if m:
                        return _found(m, None, _own5_label(lab), keep=False)
                    continue
                if how == "other":
                    try:
                        where = fetch.link("gmsh", where)
                    except OSError as e:
                        tried.append(f"{where} (could not link: {e})")
                        continue
                m = _try_dir(where, tried)
                if m:
                    return _found(m, where, _own5_label(lab), keep=False)
    for d, lab in explicit_dirs():                      # 1. what the user set
        m = _try_dir(d, tried)
        if m:
            return _found(m, d, lab, keep=False)
    r = None if fetch.gmsh_nightly() else fetch.recall("gmsh")     # 2. where it was last time
    if r:
        if r.get("folder"):
            m = _try_dir(Path(r["folder"]), [])
        else:
            m = _own()
        if m:
            return _found(m, r.get("folder"), r.get("source") or "?", keep=False)
        fetch.forget("gmsh")
    for d, lab in system_dirs():                        # 3. installed outside Python
        m = _try_dir(d, tried)
        if m:
            return _found(m, d, lab)
    m = _own()                                          # 4. this Python's own
    if m and fetch.accepted("gmsh", getattr(m, "__version__", None)):
        return _found(m, None, fetch.OWN)
    if m:
        tried.append(f"{m.__file__} ({fetch.why_not('gmsh', m.__version__)})")
        sys.modules.pop("gmsh", None)
    for py in fetch.other_pythons():                    # 5. pip-installed in another Python
        hit = py["found"].get("gmsh")
        if not hit or not hit.get("origin"):
            continue
        if not fetch.accepted("gmsh", hit.get("version")):
            tried.append(f"{py['path']} ({fetch.why_not('gmsh', hit.get('version'))})")
            continue
        try:
            d = fetch.link("gmsh", Path(hit["origin"]))
        except OSError as e:
            tried.append(f"{hit['origin']} (could not link: {e})")
            continue
        m = _try_dir(d, tried)
        if m:
            return _found(m, d, f"another Python ({py['path']})")
    d = fetch.fetched_dir("gmsh")                       # 6. fetched by KiTherm
    if d:
        m = _try_dir(d, tried)
        if m:
            return _found(m, d, fetch.FETCHED_LABEL)
    setup = "kitherm setup" if (Path(sys.prefix) / "uv-receipt.toml").is_file() else f"{sys.executable} -m kitherm setup"
    hint = (f"Gmsh's Python module was not found for {sys.executable}.\n"
            f"  Easiest fix:  {setup}   (fetches Gmsh {fetch.PINS['gmsh'][1]} into KiTherm's own folder)\n"
            "  Or install Gmsh yourself (brew install gmsh, apt install python3-gmsh, pip install gmsh): KiTherm "
            "uses the copy it finds. A Gmsh in another folder: set the folder that contains gmsh.py in the UI "
            "(Settings > Tool locations) or in the GMSH_PYTHON environment variable.")
    if fetch.gmsh_nightly():
        hint += ("\n  The Gmsh nightly is on: fetch it (Settings › Experimental › Gmsh nightly, or kitherm setup "
                 "--gmsh-nightly), or use your own Gmsh 5 (GMSH_PYTHON, or pip install -i "
                 "https://gmsh.info/python-packages-dev-nox gmsh).")
    if tried:
        hint += "\n  Found gmsh.py but could not use it from: " + "; ".join(tried)
    raise ImportError(hint)


def source() -> dict:
    """dict(folder, source) of the loaded Gmsh (after import_gmsh)."""
    return dict(_source)


def nightly_notes() -> list[str]:
    """For the build log, while the Gmsh nightly is switched on: which Gmsh
    is in use, and whether the nightly is missing or due an update."""
    if not fetch.gmsh_nightly():
        return []
    s, i = source(), fetch.nightly_info()
    if not i:
        if (s.get("source") or "").startswith(OWN5):
            return [f"note: the Gmsh nightly is switched on but not fetched; using {s['source']} at {s.get('folder')}"]
        return [f"note: the Gmsh nightly is switched on but not fetched; using {s.get('source') or 'the usual Gmsh'} "
                "(fetch it in Settings › Experimental, or kitherm setup --gmsh-nightly)"]
    out = []
    if "nightly" not in (s.get("source") or ""):
        out.append(f"note: the Gmsh nightly is switched on but {s.get('source') or 'another Gmsh'} was loaded "
                   "(set before the switch, or the nightly failed to load)")
    if i.get("age_days", 0) > fetch.NIGHTLY_STALE_DAYS:
        out.append(f"note: the Gmsh nightly is {i['age_days']:.0f} days old (build {i.get('build') or '?'}); update it "
                   "in Settings › Experimental, or kitherm setup --gmsh-nightly")
    return out


def describe():
    """(version or None, where it was loaded from or the error)."""
    try:
        g = import_gmsh()
        s = source()
        return g.__version__, f"{s.get('folder') or Path(g.__file__).parent} ({s.get('source') or '?'})"
    except ImportError as e:
        return None, str(e)
