"""Gmsh and SPARTA: use the copies already on this computer, fetch only what's missing.

KiTherm's install does not bring Gmsh or SPARTA (unless asked for, with
`kitherm[all]`): a package's dependencies cannot depend on what is already
installed, so the check happens here, when KiTherm starts. gmsh_loader and
sparta_loader look, in order:

  1. the folder you set (Settings > Tool locations, or GMSH_PYTHON /
     KT_SPARTA_PATH)
  2. the copies installed outside Python (Gmsh: Homebrew, apt, the Gmsh SDK,
     conda)
  3. the Python KiTherm runs on (`kitherm[all]`, or `pip install gmsh` for a
     clone)
  4. a pip-installed copy in another Python on this computer (found with
     importlib.util.find_spec run by that Python, so nothing is imported
     there). Only that one module is linked into KiTherm's cache, never the
     other Python's whole site-packages: its numpy would shadow ours.
  5. a copy fetched by KiTherm (`kitherm setup`, or the button on the setup
     page / in Settings)

KT_FIND_EXISTING=0 skips 2 and 4 (only your setting, KiTherm's own and
its fetched copy are used).

Where the copy was found is remembered in ~/.cache/kicad_thermal/found.json,
so the search runs once, not at every start; `kitherm setup` searches again.

Fetching downloads the one pinned wheel for this computer from PyPI, checks
the sha256 PyPI lists for it, and unpacks it into
~/.cache/kicad_thermal/fetched/<name>-<version>/: nothing is installed into
any Python, and the copy survives `uv tool upgrade`.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

CACHE = Path.home() / ".cache" / "kicad_thermal"
FOUND = CACHE / "found.json"
FETCHED = CACHE / "fetched"
LINKED = CACHE / "linked"
# what `kitherm setup` fetches (the versions KiTherm is tested with)
PINS = {"gmsh": ("gmsh", "4.15.2"), "sparta": ("sparta-solver", "0.3.9")}
# the versions KiTherm accepts when it finds one: [low, high)
ACCEPT = {"gmsh": ((4, 11), (5,)), "sparta": ((0, 3, 9), (0, 4))}
LABEL = {"gmsh": "Gmsh", "sparta": "SPARTA"}
# where a copy came from, as reported (found.json, kitherm env, Settings)
OWN = "the Python KiTherm runs on"
FETCHED_LABEL = "KiTherm's fetched copy"


# ---------------------------------------------------------------- versions
def vtuple(s) -> tuple:
    out = []
    for p in re.split(r"[.+-]", str(s or "")):
        if not p.isdigit():
            break
        out.append(int(p))
    return tuple(out)


def accepted(kind: str, version) -> bool:
    """Whether a found version is one KiTherm works with (unknown: yes)."""
    v = vtuple(version)
    if not v:
        return True
    lo, hi = ACCEPT[kind]
    return lo <= v < hi


def gmsh_py_version(path) -> str | None:
    """GMSH_API_VERSION from a gmsh.py, without importing it."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for _ in range(80):
                m = re.match(r'\s*GMSH_API_VERSION\s*=\s*"([^"]+)"', f.readline())
                if m:
                    return m[1]
    except OSError:
        pass
    return None


# ---------------------------------------------------------------- wheels
def platform_ok(wheel_name: str) -> bool:
    """Whether a wheel's platform tag fits this computer (abi3 or none)."""
    m = re.match(r"^(?P<name>.+?)-(?P<ver>[^-]+)-(?P<py>[^-]+)-(?P<abi>[^-]+)-(?P<plat>[^-]+)\.whl$", wheel_name)
    if not m:
        return False
    plat, mach = m["plat"], platform.machine().lower()
    if plat == "any":
        return True
    if sys.platform == "darwin":
        arch = "arm64" if mach in ("arm64", "aarch64") else "x86_64"
        return "macosx" in plat and (arch in plat or "universal2" in plat)
    if sys.platform.startswith("linux"):
        arch = "aarch64" if mach in ("aarch64", "arm64") else "x86_64"
        return ("manylinux" in plat or "musllinux" in plat or "linux" in plat) and arch in plat
    if os.name == "nt":
        return ("win_amd64" in plat) if mach in ("amd64", "x86_64") else ("win_arm64" in plat)
    return False


def unpack(wheel: Path, dest: Path) -> Path:
    """Unpack a wheel (a zip) into dest, refusing absolute or ../ paths."""
    tmp = dest.with_name(dest.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    root = tmp.resolve()
    with zipfile.ZipFile(wheel) as z:
        for info in z.infolist():
            target = (root / info.filename).resolve()
            if root not in target.parents and target != root:
                raise ValueError(f"{wheel.name}: unsafe path in the wheel: {info.filename}")
            z.extract(info, root)
            mode = info.external_attr >> 16
            if mode & 0o111 and not info.is_dir():
                os.chmod(target, os.stat(target).st_mode | 0o111)
    if dest.exists():
        shutil.rmtree(dest)
    os.replace(tmp, dest)
    return dest


# ---------------------------------------------------------------- found.json
def _read_found() -> dict:
    try:
        return json.loads(FOUND.read_text())
    except (OSError, ValueError):
        return {}


def recall(kind: str) -> dict | None:
    """Where `kind` was found last time: dict(folder, source, version), or None."""
    r = _read_found().get(kind)
    if not isinstance(r, dict):
        return None
    if not find_existing() and r.get("source") not in (OWN, FETCHED_LABEL):
        return None             # KT_FIND_EXISTING=0: not a copy from outside KiTherm
    return r


def remember(kind: str, folder, source: str, version=None) -> None:
    d = _read_found()
    d[kind] = dict(folder=str(folder) if folder else None, source=source, version=version, t=int(time.time()))
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = FOUND.with_name(f"found.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(d, indent=1))
        os.replace(tmp, FOUND)
    except OSError:
        pass


def forget(kind: str | None = None) -> None:
    """Search again next time (one kind, or all)."""
    d = {} if kind is None else {k: v for k, v in _read_found().items() if k != kind}
    try:
        if d:
            FOUND.write_text(json.dumps(d, indent=1))
        elif FOUND.exists():
            FOUND.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- other Pythons
_SCAN = r"""
import importlib.util as u, json, sys
out = {}
for kind, mod, dist in (("gmsh", "gmsh", "gmsh"), ("sparta", "sparta", "sparta-solver")):
    try:
        s = u.find_spec(mod)
    except Exception:
        s = None
    if s is None:
        continue
    try:
        from importlib.metadata import version
        v = version(dist)
    except Exception:
        v = None
    out[kind] = dict(origin=s.origin, dirs=list(s.submodule_search_locations or []), version=v)
print(json.dumps(dict(python=sys.executable, version=sys.version.split()[0], found=out)))
"""
_scan_cache: list | None = None


def find_existing() -> bool:
    """False with KT_FIND_EXISTING=0: don't look outside KiTherm for copies."""
    return os.environ.get("KT_FIND_EXISTING", "1").strip().lower() not in ("0", "no", "false", "off")


def other_pythons(log=None) -> list[dict]:
    """[dict(python, version, found={kind: dict(origin, dirs, version)})] for
    every other python3 on this computer (pyenv._candidates). Once per process."""
    global _scan_cache
    if not find_existing():
        return []
    if _scan_cache is not None:
        return _scan_cache
    from .pyenv import _candidates
    out = []
    for p in _candidates():
        try:
            r = subprocess.run([p, "-I", "-c", _SCAN], capture_output=True, text=True, timeout=20)
            if r.returncode == 0 and r.stdout.strip():
                d = json.loads(r.stdout.strip().splitlines()[-1])
                d["path"] = p
                out.append(d)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            continue
    _scan_cache = out
    return out


def link(kind: str, src: Path) -> Path:
    """A cache folder that holds only `src` (gmsh.py, or the sparta package
    folder): a symbolic link to it, or a copy where links are not allowed.
    Returns the folder to put on sys.path."""
    src = Path(src).resolve()
    key = hashlib.sha1(str(src).encode()).hexdigest()[:10]
    dest = LINKED / f"{kind}-{key}"
    target = dest / src.name
    if target.exists() or target.is_symlink():
        if target.is_symlink() and Path(os.path.realpath(target)) == src:
            return dest
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()
    dest.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(src, target, target_is_directory=src.is_dir())
    except (OSError, NotImplementedError):          # e.g. Windows without the right to make links
        if src.is_dir():
            shutil.copytree(src, target)
        else:
            shutil.copy2(src, target)
            if kind == "gmsh":
                gmsh_lib_on_path(src.parent)
    return dest


def gmsh_lib_on_path(moduledir: Path) -> None:
    """A copied gmsh.py can't find libgmsh next to the original: put the
    original's library folder on PATH (Windows) / where ctypes finds it."""
    for base in (moduledir, moduledir.parent, moduledir.parent.parent):
        for sub in ("", "lib", "Lib", "bin"):
            d = base / sub if sub else base
            if any(d.glob("gmsh-*.dll")) or any(d.glob("libgmsh*")):
                os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
                if hasattr(os, "add_dll_directory"):
                    try:
                        os.add_dll_directory(str(d))
                    except OSError:
                        pass
                return


# ---------------------------------------------------------------- fetching
def fetched_dir(kind: str) -> Path | None:
    """The folder of a copy fetched earlier (any version), newest first."""
    if not FETCHED.is_dir():
        return None
    name = PINS[kind][0]
    hits = [d for d in FETCHED.glob(f"{name}-*") if (d / ".ok").exists()]
    hits.sort(key=lambda d: vtuple(d.name[len(name) + 1:]), reverse=True)
    return hits[0] if hits else None


def can_fetch(kind: str) -> tuple[bool, str]:
    """(whether there is a download for this computer, why not)."""
    plat = f"{sys.platform} {platform.machine()}"
    if kind == "gmsh" and sys.platform.startswith("linux") and platform.machine().lower() in ("aarch64", "arm64"):
        return False, f"Gmsh has no download for {plat} on PyPI: install it with your package manager (e.g. apt install python3-gmsh)"
    if platform.machine().lower() not in ("x86_64", "amd64", "arm64", "aarch64"):
        return False, f"no {LABEL[kind]} download for {plat}"
    return True, ""


def _http_json(url: str, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "kitherm", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def fetch(kind: str, log=print, progress=None) -> Path:
    """Download the pinned wheel of `kind` for this computer from PyPI, check
    its sha256, unpack it into the cache; returns the folder (for sys.path).
    progress(done_bytes, total_bytes) is called while downloading."""
    name, ver = PINS[kind]
    ok, why = can_fetch(kind)
    if not ok:
        raise RuntimeError(why)
    dest = FETCHED / f"{name}-{ver}"
    if (dest / ".ok").exists():
        return dest
    try:
        meta = _http_json(f"https://pypi.org/pypi/{name}/{ver}/json")
    except Exception as e:          # noqa: BLE001
        raise RuntimeError(f"could not reach PyPI for {name} {ver}: {e}") from e
    wheels = [u for u in meta.get("urls", []) if u.get("filename", "").endswith(".whl") and platform_ok(u["filename"])]
    if not wheels:
        raise RuntimeError(f"{name} {ver} has no download for {sys.platform} {platform.machine()}")
    w = min(wheels, key=lambda u: u.get("size") or 0)         # the single-architecture wheel over universal2
    sha = (w.get("digests") or {}).get("sha256")
    if not sha:
        raise RuntimeError(f"PyPI lists no sha256 for {w['filename']}")
    CACHE.mkdir(parents=True, exist_ok=True)
    part = CACHE / (w["filename"] + ".part")
    total = w.get("size") or 0
    log(f"fetching {w['filename']} ({total / 1e6:.0f} MB) from PyPI")
    h = hashlib.sha256()
    done = 0
    req = urllib.request.Request(w["url"], headers={"User-Agent": "kitherm"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
                h.update(b)
                done += len(b)
                if progress:
                    progress(done, total)
    except Exception as e:          # noqa: BLE001
        part.unlink(missing_ok=True)
        raise RuntimeError(f"download of {w['filename']} failed: {e}") from e
    if h.hexdigest() != sha:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{w['filename']}: the download does not match PyPI's sha256; not used")
    whl = part.with_suffix("")          # drop .part: platform_ok/unpack look at the name
    os.replace(part, whl)
    try:
        raw = unpack(whl, dest.with_name(dest.name + ".raw"))
        if kind == "gmsh":
            # gmsh.py looks for libgmsh next to itself: put them in one folder
            if dest.exists():
                shutil.rmtree(dest)
            dest.mkdir(parents=True)
            shutil.move(str(raw / "gmsh.py"), dest / "gmsh.py")
            for lib in raw.glob("*.data/data/lib/*"):
                if lib.suffix not in (".jl", ".lib"):
                    shutil.move(str(lib), dest / lib.name)
            shutil.rmtree(raw)
        else:
            if dest.exists():
                shutil.rmtree(dest)
            os.replace(raw, dest)
        (dest / ".ok").write_text(json.dumps(dict(wheel=w["filename"], sha256=sha, t=int(time.time()))))
    finally:
        whl.unlink(missing_ok=True)
    log(f"{LABEL[kind]} {ver} fetched into {dest}")
    return dest


# ---------------------------------------------------------------- a summary
def status() -> dict:
    """{kind: dict(version, source, folder, error)} as the loaders found them
    (loads both: use after startup)."""
    out = {}
    from . import gmsh_loader, sparta_loader
    for kind, mod in (("gmsh", gmsh_loader), ("sparta", sparta_loader)):
        try:
            m = mod.import_gmsh() if kind == "gmsh" else mod.import_sparta()
            src = mod.source()
            out[kind] = dict(version=getattr(m, "__version__", None), **src)
        except Exception as e:          # noqa: BLE001
            out[kind] = dict(version=None, error=str(e).splitlines()[0] if str(e) else type(e).__name__,
                             can_fetch=can_fetch(kind)[0])
    return out


def setup(log=print, fetch_missing=True) -> dict:
    """`kitherm setup`: search again, report where each was found, fetch what's missing."""
    forget()
    st = status()
    for kind in ("gmsh", "sparta"):
        s = st[kind]
        if s.get("version") or not fetch_missing:
            continue
        ok, why = can_fetch(kind)
        if not ok:
            log(f"{LABEL[kind]}: not found, and {why}")
            continue
        try:
            fetch(kind, log=log)
        except RuntimeError as e:
            log(f"{LABEL[kind]}: {e}")
    if any(not st[k].get("version") for k in st):
        # a fresh process sees the fetched copies (this one may have failed imports cached)
        r = subprocess.run([sys.executable, "-c", "import json; from kitherm.fetch import status; print(json.dumps(status()))"],
                           capture_output=True, text=True, timeout=300,
                           env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])
                                + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")})
        try:
            st = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            pass
    return st
