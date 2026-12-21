"""Start KiTherm from the standalone app (copied next to the app's Python by
packaging/build.py and run as ``python -I boot.py [args]``).

- Output goes to a log file (the app has no terminal): ~/Library/Logs/KiTherm
  on the Mac, %LOCALAPPDATA%\\KiTherm\\logs on Windows.
- Compiled .pyc files go to the user's cache folder (pycache_prefix), never
  inside the app: that would break the Mac app's signature seal, and the app
  ships without them (smaller). The first start compiles what it imports
  (about 2 s), later starts reuse it.
- KiTherm's own subprocesses (``python -m kitherm ...``) get the same
  isolation as ``-I``: no PYTHONPATH, no user site-packages.
- The file browser starts in the home folder, not in / (where Finder starts
  apps).
- Then it runs ``kitherm ui`` with the given arguments (a board or project
  file, --port, --no-browser).
"""
import os
import runpy
import sys
import time
from pathlib import Path


def log_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "KiTherm"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "KiTherm" / "logs"
    return Path.home() / ".cache" / "kitherm" / "logs"


def cache_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "KiTherm"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "KiTherm" / "cache"
    return Path.home() / ".cache" / "kitherm" / "app"


def main() -> None:
    pyc = cache_dir() / "pycache"
    sys.pycache_prefix = str(pyc)
    os.environ["PYTHONPYCACHEPREFIX"] = str(pyc)      # KiTherm's own subprocesses too
    os.environ["PYTHONNOUSERSITE"] = "1"
    for v in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONSAFEPATH"):
        os.environ.pop(v, None)
    args = [a for a in sys.argv[1:] if not a.startswith("-psn_")]   # Finder's old process-serial argument
    if sys.stdout is None or os.environ.get("KITHERM_APP_LOG") == "1":   # pythonw (Windows) or asked: log to a file
        d = log_dir()
        d.mkdir(parents=True, exist_ok=True)
        f = open(d / "kitherm.log", "a", buffering=1, encoding="utf-8", errors="replace")
        f.write(f"\n--- KiTherm app started {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        sys.stdout = sys.stderr = f
    if not any(a.endswith((".kicad_pcb", ".json")) for a in args):
        os.chdir(Path.home())
    sys.argv = ["kitherm", "ui", *args]
    runpy.run_module("kitherm", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
