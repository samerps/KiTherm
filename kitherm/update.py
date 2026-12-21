"""Updates: is there a newer KiTherm release, and installing it.

The check asks GitHub for the latest release of samerps/KiTherm (drafts and
pre-releases are not counted) and compares its tag with ``__version__``. The
answer is cached in ``~/.cache/kitherm/update.json`` for a day, so
KiTherm asks GitHub at most once a day. It sends nothing but the request
itself (User-Agent ``kitherm/<version>``). Offline, it says nothing.
Turn it off in Settings › Updates (``update_check: false`` in settings.json) or
with ``KT_NO_UPDATE_CHECK=1``.

Installing depends on how KiTherm was installed:

  uv     ``uv tool install`` (a ``uv-receipt.toml`` above the package): KiTherm
         runs ``uv tool install --force "kitherm[<your extras>] @ <the release's wheel>"``
         (the wheel attached to the GitHub release, under 1 MB; not the git
         repository, whose history is over 100 MB).
         It does so from a small separate process (RUNNER, copied to a temporary
         folder and run on a Python outside the tool's environment) that waits
         for KiTherm to exit first, because Windows does not let a program
         replace its own files while it runs. The UI then starts again on the
         same board and port.
  git    a clone: ``git pull`` is shown, not run (it is your checkout).
  pip    anything else: the pip command is shown.
  app    the standalone app (kitherm/runtime.py): a link to download the
         new app is shown.

``kitherm update --check`` and ``kitherm update`` do the same from the
command line.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from .settings import CACHE_DIR
from .version import __version__

GITHUB_REPO = "samerps/KiTherm"
# KT_UPDATE_REPO_URL / KT_UPDATE_API: another repository and release API (tests only)
REPO_URL = os.environ.get("KT_UPDATE_REPO_URL") or f"https://github.com/{GITHUB_REPO}"
API_LATEST = os.environ.get("KT_UPDATE_API") or f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
CACHE = CACHE_DIR
CACHE_FILE = CACHE / "update.json"
LOG_FILE = CACHE / "update.log"
STATUS_FILE = CACHE / "update_status.json"
CHECK_EVERY = 24 * 3600          # seconds between two checks
RETRY_AFTER = 6 * 3600           # after a failed check (offline, rate limit)
PKG = Path(__file__).resolve().parent


# ------------------------------------------------------------------ versions

def parse_version(v: str) -> tuple:
    """'v0.10.2' -> (0, 10, 2); text after the numbers is ignored."""
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(v or ""))
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(latest: str, current: str = __version__) -> bool:
    a, b = parse_version(latest), parse_version(current)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


# ------------------------------------------------------------------ the check

def enabled(settings: dict | None = None) -> bool:
    if os.environ.get("KT_NO_UPDATE_CHECK", "").strip() not in ("", "0"):
        return False
    if settings is None:
        from .settings import load_settings
        settings = load_settings()
    return settings.get("update_check", True) is not False


def _read_cache() -> dict:
    try:
        return json.loads(CACHE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _write_cache(d: dict) -> None:
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(d, indent=1))
    except OSError:
        pass


def fetch_latest(timeout: float = 5.0) -> dict:
    """The latest release on GitHub: tag, name, url, notes, date."""
    req = urllib.request.Request(API_LATEST, headers={
        "User-Agent": f"kitherm/{__version__}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode())
    return dict(tag=d["tag_name"], name=d.get("name") or d["tag_name"], url=d.get("html_url") or f"{REPO_URL}/releases",
                notes=(d.get("body") or "")[:20000], date=(d.get("published_at") or "")[:10])


def check(force: bool = False, settings: dict | None = None, now: float | None = None) -> dict:
    """What the UI and ``kitherm update --check`` show. Asks GitHub only when
    the cached answer is older than a day (6 h after a failure), or ``force``."""
    now = time.time() if now is None else now
    on = enabled(settings)
    out = dict(current=__version__, enabled=on, latest=None, newer=False, checked=None, error=None,
               install=install_info())
    if not on and not force:
        return out
    c = _read_cache()
    age = now - float(c.get("checked") or 0)
    stale = age > (RETRY_AFTER if c.get("error") else CHECK_EVERY) or age < 0
    if force or stale or c.get("for") != __version__:
        try:
            c = dict(checked=now, latest=fetch_latest(), error=None, **{"for": __version__})
        except Exception as e:          # noqa: BLE001 - offline, blocked, rate-limited: keep the last answer
            c = dict(c, checked=now, error=f"{type(e).__name__}: {e}", **{"for": __version__})
        _write_cache(c)
    latest = c.get("latest") or None
    out.update(latest=latest, checked=c.get("checked"), error=c.get("error"),
               newer=bool(latest and is_newer(latest.get("tag", ""))))
    return out


# ------------------------------------------------------------- how installed

def find_receipt(pkg: Path = PKG) -> Path | None:
    """uv-receipt.toml of a `uv tool install` (Linux/macOS: <tool>/lib/pythonX/site-packages/kitherm,
    Windows: <tool>/Lib/site-packages/kitherm). Found from the package's own folder, so it also
    works after KiTherm switched to another Python (pyenv.relaunch)."""
    for p in list(pkg.parents)[:5]:
        if (p / "uv-receipt.toml").is_file():
            return p / "uv-receipt.toml"
    return None


def read_receipt(path: Path) -> dict:
    """The bits of a uv receipt we need, without a TOML parser (Python 3.10 has none)."""
    t = path.read_text(encoding="utf-8", errors="replace")
    req = re.search(r'\{[^{}]*name\s*=\s*"kitherm"[^{}]*\}', t)
    req = req.group(0) if req else ""
    extras = re.search(r"extras\s*=\s*\[([^\]]*)\]", req)
    extras = re.findall(r'"([^"]+)"', extras.group(1)) if extras else []
    git = re.search(r'git\s*=\s*"([^"]+)"', req)
    url = re.search(r'url\s*=\s*"([^"]+)"', req)
    python = re.search(r'^\s*python\s*=\s*"([^"]+)"', t, re.M)
    launcher = None
    for m in re.finditer(r'\{[^{}]*name\s*=\s*"kitherm"[^{}]*install-path\s*=\s*"([^"]+)"[^{}]*\}', t):
        launcher = m.group(1).replace("\\\\", "\\")
    return dict(extras=extras, git=git.group(1) if git else None, url=url.group(1) if url else None, python=python.group(1) if python else None,
                launcher=launcher, tool_dir=str(path.parent))


def find_uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    exe = "uv.exe" if os.name == "nt" else "uv"
    for d in (Path.home() / ".local" / "bin", Path.home() / ".cargo" / "bin", Path("/opt/homebrew/bin"),
              Path("/usr/local/bin")):
        if (d / exe).is_file():
            return str(d / exe)
    return None


def wheel_url(tag: str) -> str:
    """The wheel attached to a release (.github/workflows/release.yml)."""
    return f"{REPO_URL}/releases/download/{tag}/kitherm-{tag.lstrip('v')}-py3-none-any.whl"


def spec(tag: str, extras: list[str] | None = None) -> str:
    """What to install for a release: its wheel, not the git repository (a git
    install fetches the whole history, over 100 MB, for a 1 MB package)."""
    ex = f"[{','.join(extras)}]" if extras else ""
    return f"kitherm{ex} @ {wheel_url(tag)}"


def install_info(tag: str = "vX.Y.Z") -> dict:
    """How this copy was installed, whether KiTherm can update it by itself,
    and the command (shown to the user when it can't)."""
    from . import runtime
    if runtime.standalone():       # the app: a new version comes as a new download of the app
        return dict(kind="app", can_update=False, why="the KiTherm app: download the new version",
                    command=[], command_text=runtime.DOWNLOAD_URL, url=runtime.DOWNLOAD_URL)
    receipt = find_receipt()
    if receipt:
        r = read_receipt(receipt)
        uv = find_uv()
        cmd = [uv or "uv", "tool", "install", "--force", spec(tag, r["extras"])] + (
            ["--python", r["python"]] if r["python"] else [])
        why = None if uv else "uv was not found on the PATH"
        ours = REPO_URL.rstrip("/").removesuffix(".git").lower()
        if not any((s or "").lower().removeprefix("git+").startswith(ours) for s in (r["git"], r["url"])):
            why = "installed from somewhere other than KiTherm's GitHub releases"
        return dict(kind="uv", can_update=why is None, why=why, command=cmd,
                    command_text=" ".join(f'"{c}"' if " " in c else c for c in [Path(cmd[0]).name, *cmd[1:]]),
                    extras=r["extras"], launcher=r["launcher"], uv=uv)
    if (PKG.parent / ".git").exists():
        cmd = ["git", "-C", str(PKG.parent), "pull", "--ff-only"]
        return dict(kind="git", can_update=False, why="a git checkout: update it with git", command=cmd,
                    command_text=f"cd {PKG.parent} && git pull")
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", spec(tag)]
    return dict(kind="pip", can_update=False, why="installed with pip: update it with pip", command=cmd,
                command_text=f'pip install --upgrade "{spec(tag)}"')


# ------------------------------------------------------------------ installing

# Runs on its own (stdlib only, copied out of the package, which it replaces):
# wait for the given processes to end, run the command, write the status file,
# then start KiTherm again if asked.
RUNNER = r'''
import json, os, subprocess, sys, time

def alive(pid):
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259          # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:                                               # a zombie has exited
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True

cfg = json.load(open(sys.argv[1], encoding="utf-8"))
log = open(cfg["log"], "a", encoding="utf-8")
log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} update to {cfg['tag']}\n")
end = time.time() + cfg.get("wait_s", 120)
while time.time() < end and any(alive(p) for p in cfg["wait"]):
    time.sleep(0.3)
log.write("$ " + " ".join(cfg["command"]) + "\n"); log.flush()
try:
    rc = subprocess.call(cfg["command"], stdout=log, stderr=subprocess.STDOUT)
except OSError as e:
    log.write(f"{e}\n"); rc = -1
status = dict(tag=cfg["tag"], ok=rc == 0, returncode=rc, finished=time.time(), log=cfg["log"])
with open(cfg["status"] + ".tmp", "w", encoding="utf-8") as f:
    json.dump(status, f)
os.replace(cfg["status"] + ".tmp", cfg["status"])
log.write(f"exit code {rc}\n"); log.flush()
if cfg.get("relaunch"):
    kw = dict(stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, close_fds=True)
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    env = {k: v for k, v in os.environ.items() if k not in cfg.get("unset", [])}
    subprocess.Popen(cfg["relaunch"], env=env, **kw)
'''


def _outside_python() -> str:
    """A Python that is not the uv tool's own (its files are replaced)."""
    base = getattr(sys, "_base_executable", None)
    if base and os.path.isfile(base):
        return base
    return sys.executable


def processes_to_wait_for() -> list[int]:
    """This process, and on Windows the launcher that waits for it after a
    Python switch (pyenv.relaunch uses subprocess.call there)."""
    from .pyenv import SWITCHED
    pids = [os.getpid()]
    if os.environ.get(SWITCHED) and os.name == "nt":
        pids.append(os.getppid())
    return pids


def start(tag: str, relaunch: list[str] | None = None, wait: list[int] | None = None,
          command: list[str] | None = None) -> dict:
    """Start the detached updater. The caller then exits (the UI server shuts
    down); the updater waits for it, installs ``tag`` and, with ``relaunch``,
    starts KiTherm again."""
    info = install_info(tag)
    if command is None:
        if not info["can_update"]:
            raise RuntimeError(f"KiTherm can't update this copy by itself ({info['why']}). Run: {info['command_text']}")
        command = info["command"]
    CACHE.mkdir(parents=True, exist_ok=True)
    try:
        STATUS_FILE.unlink()
    except OSError:
        pass
    d = Path(tempfile.mkdtemp(prefix="kitherm-update-"))
    (d / "runner.py").write_text(RUNNER, encoding="utf-8")
    cfg = dict(tag=tag, command=command, relaunch=relaunch, wait=wait if wait is not None else processes_to_wait_for(),
               log=str(LOG_FILE), status=str(STATUS_FILE))
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, cwd=str(d))
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    # a clean start for the updater and the new KiTherm: not the old package's path, and free to
    # switch to the Python with NumPy again (pyenv)
    from .pyenv import SWITCHED
    cfg["unset"] = ["PYTHONPATH", "PYTHONHOME", SWITCHED]
    (d / "job.json").write_text(json.dumps(cfg), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in cfg["unset"]}
    proc = subprocess.Popen([_outside_python(), "-I", str(d / "runner.py"), str(d / "job.json")], env=env, **kw)
    return dict(started=True, pid=proc.pid, tag=tag, command=" ".join(command), log=str(LOG_FILE))


def relaunch_command(project_path: str | None, port: int) -> list[str] | None:
    """`kitherm [project] --port N --no-browser` with the tool's own launcher:
    the open page reconnects to the same port and reloads."""
    info = install_info()
    exe = info.get("launcher") or shutil.which("kitherm")
    if not exe:
        return None
    return [exe, *([project_path] if project_path else []), "--port", str(port), "--no-browser"]


def last_result(consume: bool = False) -> dict | None:
    """The outcome of the last update (the updater's status file), once."""
    try:
        d = json.loads(STATUS_FILE.read_text())
    except (OSError, ValueError):
        return None
    if consume:
        try:
            STATUS_FILE.unlink()
        except OSError:
            pass
    d["current"] = __version__
    return d


# ------------------------------------------------------------------ command line

def main(argv: list[str]) -> int:
    only_check = "--check" in argv
    r = check(force=True)
    info = r["install"]
    if r["error"] and not r["latest"]:
        print(f"KiTherm {__version__}: could not reach GitHub ({r['error']}).")
        return 2
    lt = r["latest"]
    if not r["newer"]:
        print(f"KiTherm {__version__} is the latest release" + (f" ({lt['tag']})." if lt else "."))
        return 0
    print(f"KiTherm {lt['tag']} is available (you have {__version__}): {lt['url']}")
    cmd_text = install_info(lt["tag"])["command_text"]
    if only_check:
        print(f"Update: kitherm update   (runs: {cmd_text})" if info["can_update"]
              else f"Download the new app: {cmd_text}" if info["kind"] == "app" else f"Update: {cmd_text}")
        return 1
    if info["kind"] == "app":
        print(f"Download the new KiTherm app: {cmd_text}")
        return 1
    if not info["can_update"]:
        print(f"KiTherm can't update this copy by itself ({info['why']}). Run:\n  {cmd_text}")
        return 1
    cmd = install_info(lt["tag"])["command"]
    if os.name == "nt":            # this process's files can't be replaced while it runs: a detached updater
        s = start(lt["tag"])
        print(f"Updating to {lt['tag']} in the background once this command ends; log: {s['log']}")
        return 0
    print("$ " + " ".join(cmd), flush=True)
    rc = subprocess.call(cmd)
    print(f"Updated to {lt['tag']}." if rc == 0 else f"The update failed (exit code {rc}).")
    return rc
