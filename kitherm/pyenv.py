"""Which Python runs the tool.

KiTherm itself is pure Python with no required dependencies: it runs on a
Python of yours and uses that Python's packages (NumPy, SciPy, zstandard;
Gmsh and SPARTA are found anywhere, see fetch.py). Installed with
`uv tool install` (or started with any Python that lacks NumPy or SciPy, such
as macOS's built-in /usr/bin/python3), it switches by itself to the Python
that has them (relaunch), in this order:

  1. the Python you chose: KT_PYTHON, or the "python" setting (Settings >
     Tool locations, the setup page, or `kitherm setup --python PATH`)
  2. the other python3s on PATH, then Homebrew's

preferring one with both NumPy and SciPy. If none has NumPy, the tool does
not start: setup_page says what to install and lets you pick a Python.

Standard library only (this runs before NumPy is known to be there).
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

SWITCHED = "KT_PY_SWITCHED"            # set on the relaunch: never switch twice
HOMEBREW = ("/opt/homebrew/bin/python3", "/usr/local/bin/python3")
SETTINGS = Path.home() / ".config" / "kicad_thermal" / "settings.json"


def macos_system_python(exe: str | None = None) -> bool:
    """macOS's own Python (Xcode / Command Line Tools), not Homebrew's or python.org's."""
    exe = exe or sys.executable or ""
    return sys.platform == "darwin" and (exe.startswith(("/usr/bin/", "/Library/Developer/CommandLineTools/",
                                                         "/Applications/Xcode")) or "/Xcode.app/" in exe)


# ---------------------------------------------------------------- the chosen Python
def _read_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        return {}


def chosen_python() -> tuple[str | None, str]:
    """(the Python the user chose, where that choice is from) or (None, "")."""
    if os.environ.get("KT_PYTHON"):
        return os.path.expanduser(os.environ["KT_PYTHON"]), "KT_PYTHON"
    p = (_read_settings().get("python") or "").strip()
    return (os.path.expanduser(p), "your setting") if p else (None, "")


def save_python(path: str | None) -> None:
    """Remember the Python to run KiTherm on (None or "" forgets it)."""
    s = _read_settings()
    if path:
        s["python"] = str(path)
    else:
        s.pop("python", None)
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=2))


# ---------------------------------------------------------------- probing Pythons
def _candidates() -> list[str]:
    """Every python3 on PATH (in PATH order), then Homebrew's; not this one."""
    names = ("python3", "python") if os.name == "nt" else ("python3",)
    seen, out = set(), []
    me = os.path.realpath(sys.executable or "")
    # inside a virtual environment (uv tool, pipx) the base interpreter is a
    # different set of packages: it is a candidate too
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    dirs = os.environ.get("PATH", "").split(os.pathsep)
    found = [shutil.which(n, path=d) for d in dirs for n in names]
    for p in [f for f in found if f] + [h for h in HOMEBREW if sys.platform == "darwin" and os.path.exists(h)]:
        rp = os.path.realpath(p)
        if rp in seen or (rp == me and not in_venv) or os.path.abspath(p) == os.path.abspath(sys.executable or ""):
            continue
        seen.add(rp)
        out.append(p)
    return out


_PROBE = ("import sys, importlib.util as u; "
          "f = lambda m: u.find_spec(m) is not None; "
          "z = f('zstandard') or sys.version_info >= (3, 14); "
          "print(sys.version.split()[0], f('numpy'), f('scipy'), z, sys.version_info >= (3, 9))")
_probe_cache: dict = {}


def probe(exe: str) -> dict | None:
    """dict(path, version, numpy, scipy, zstandard) for a Python, or None if it doesn't run."""
    if exe in _probe_cache:
        return _probe_cache[exe]
    out = None
    try:
        r = subprocess.run([exe, "-I", "-c", _PROBE], capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            v, np_, sp, zs, new = r.stdout.split()
            if new == "True":
                out = dict(path=exe, version=v, numpy=np_ == "True", scipy=sp == "True", zstandard=zs == "True")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    _probe_cache[exe] = out
    return out


def this_python() -> dict:
    """The same as probe(), for the running Python (no subprocess)."""
    f = lambda m: importlib.util.find_spec(m) is not None          # noqa: E731
    return dict(path=sys.executable, version=sys.version.split()[0], numpy=f("numpy"), scipy=f("scipy"),
                zstandard=f("zstandard") or sys.version_info >= (3, 14))


def _score(d: dict) -> tuple:
    return (d["numpy"] and d["scipy"], d["numpy"], d["zstandard"])


def best_python() -> tuple[dict | None, str]:
    """(the Python to switch to, why) or (None, a warning or ""): the chosen
    one if it has NumPy, else the first other python3 with NumPy and SciPy,
    else the first with NumPy."""
    warn = ""
    p, src = chosen_python()
    if p:
        d = probe(p)
        if d and d["numpy"]:
            return d, src
        warn = f"{src}: {p} " + ("does not run" if d is None else "has no NumPy")
    best = None
    for c in _candidates():
        d = probe(c)
        if d and d["numpy"] and (best is None or _score(d) > _score(best)):
            best = d
            if d["scipy"]:
                break
    return (best, "found on PATH" + (f"; {warn}" if warn else "")) if best else (None, warn)


def python_with_numpy() -> tuple[str | None, str | None]:
    """(path, version) of the Python KiTherm would switch to (compatibility)."""
    d, _ = best_python()
    return (d["path"], d["version"]) if d else (None, None)


def install_hint(exe: str | None = None) -> str:
    exe = exe or sys.executable
    if sys.platform == "darwin" and not macos_system_python(exe):
        return "brew install numpy scipy"
    if sys.platform.startswith("linux"):
        return "sudo apt install python3-numpy python3-scipy"
    return f"{exe} -m pip install numpy scipy"


def status() -> dict:
    """For the status box: which Python runs the tool, why, and if it isn't
    fit to (no NumPy), what to do."""
    me = this_python()
    p, src = chosen_python()
    why = os.environ.get("KT_PY_WHY") or (
        src if p and os.path.realpath(p) == os.path.realpath(sys.executable) else "the Python that started KiTherm")
    out = dict(executable=sys.executable, macos_system=macos_system_python(), other=None, advice=None,
               why=why, chosen=p or "", chosen_from=src, scipy=me["scipy"])
    if me["numpy"] and not out["macos_system"]:
        return out
    d, _ = best_python()
    out["other"] = d["path"] if d else None
    who = "This is macOS's built-in Python" if out["macos_system"] else f"This Python ({sys.executable})"
    who += "" if me["numpy"] else ", without numpy"
    if d:
        out["advice"] = (f"{who}. Start the tool with {d['path']} (Python {d['version']}, has numpy): {d['path']} -m kitherm"
                         + (", or put /opt/homebrew/bin before /usr/bin in PATH (open a new terminal)"
                            if out["macos_system"] else ""))
    elif out["macos_system"]:
        out["advice"] = (f"{who}. Install Homebrew's Python with numpy and SciPy (brew install python numpy scipy), "
                         "then start the tool again")
    else:
        out["advice"] = f"{who}. Install them for it: {install_hint()}"
    return out


def relaunch(exe: str, argv: list[str], why: str) -> None:
    """Run KiTherm again on another Python (same arguments, once)."""
    os.environ[SWITCHED] = "1"
    os.environ["KT_PY_WHY"] = why
    # what this Python's search found is not for the other one: let it search itself
    for var, auto in (("GMSH_PYTHON", "KT_AUTO_GMSH_PYTHON"), ("KT_SPARTA_PATH", "KT_AUTO_SPARTA_PATH")):
        if os.environ.get(auto) and os.environ.get(var) == os.environ.get(auto):
            os.environ.pop(var, None)
        os.environ.pop(auto, None)
    # the package from this install or checkout, whatever the current folder
    os.environ["PYTHONPATH"] = str(Path(__file__).resolve().parents[1]) + (
        os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
    sys.stdout.flush()
    if os.name == "nt":            # execv on Windows starts a new process and returns to the shell early
        sys.exit(subprocess.call([exe, "-m", "kitherm", *argv]))
    os.execv(exe, [exe, "-m", "kitherm", *argv])


def maybe_relaunch(argv: list[str]) -> None:
    """Started on a Python without NumPy or SciPy (e.g. a `uv tool install`
    with no extras): run again on the Python that has them, your choice
    first. Otherwise __main__ stops with the setup page (setup_page)."""
    if os.environ.get(SWITCHED) or os.environ.get("KT_NO_PY_SWITCH"):
        return
    me = this_python()
    p, src = chosen_python()
    chosen_is_me = p and os.path.realpath(p) == os.path.realpath(sys.executable) and \
        os.path.abspath(p) == os.path.abspath(sys.executable)
    if me["numpy"] and me["scipy"] and (not p or chosen_is_me):
        return
    d, why = best_python()
    if d and not (os.path.abspath(d["path"]) == os.path.abspath(sys.executable)) and (
            why in ("KT_PYTHON", "your setting") or _score(d) > _score(me)):
        has = ", ".join(k for k in ("numpy", "scipy", "zstandard") if d[k])
        print(f"note: running KiTherm on {d['path']} (Python {d['version']}, has {has}; {why})", flush=True)
        relaunch(d["path"], argv, why)
    elif why and not d:
        print(f"note: {why}", flush=True)
    # none better: __main__ shows what is missing and how to install it (setup_page)
