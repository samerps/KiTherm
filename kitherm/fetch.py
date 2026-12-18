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

Fetching downloads the one pinned wheel for this computer, checks its
sha256, and unpacks it into ~/.cache/kicad_thermal/fetched/<name>-<version>/:
nothing is installed into any Python, and the copy survives `uv tool upgrade`.

SPARTA comes with KiTherm: each KiTherm release carries the pinned SPARTA
wheels (and SPARTA's source, licence and notices) as release assets, and
KiTherm fetches the one for this computer by itself the first time it needs
SPARTA and finds none (ensure()). The wheel comes from this KiTherm version's
release when there is one, else from PyPI, and must match the sha256 pinned
in SPARTA_SHA256 either way. KT_SPARTA_AUTOFETCH=0, or the setting
"sparta_autofetch": false, turns the automatic fetch off (kitherm setup and
Settings › Tool locations still fetch). SPARTA is AGPL-3.0-or-later; its
licence, notices and the source offer are in kitherm/licenses/sparta/.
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
import threading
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
# the SPARTA files every KiTherm release carries (release.yml attaches them,
# checked against these): sha256 of each, as PyPI lists them. Raise with PINS.
SPARTA_SHA256 = {
    "sparta_solver-0.3.9-cp39-abi3-macosx_10_12_x86_64.whl":
        "1d559db86fab21bd5435faa0fecadd563499e0c2dbc7c1003fdb7cc404429a3d",
    "sparta_solver-0.3.9-cp39-abi3-macosx_11_0_arm64.whl":
        "01b7d1cdc7cb88f3a9a12d7d21b75091e838e6c6b4f9c5ed32eef95cd97c3cbf",
    "sparta_solver-0.3.9-cp39-abi3-manylinux2014_aarch64.manylinux_2_17_aarch64.whl":
        "26f17751a350bac4d10f1621ffe8e7d6e9613c1d1d425181056309087a831291",
    "sparta_solver-0.3.9-cp39-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl":
        "79c2a99a666a944390c7160b60f39d96e9e1b534b0b8a1f3d11353968b72be00",
    "sparta_solver-0.3.9-cp39-abi3-win_amd64.whl":
        "f2817ed2cd424831a53cdee0a3f89f9db2c8860876f62bc0dd7f232e0aa9c2b2",
    "sparta_solver-0.3.9.tar.gz":           # the source (AGPL: offered with the wheels)
        "99b84fcd412148a8af5e5ce1b448a52a185097b44fd886a7fc2387515cddc259",
}
# SPARTA's licence, notices and source offer, shipped inside KiTherm
SPARTA_LICENSES = Path(__file__).resolve().parent / "licenses" / "sparta"
# where KiTherm's releases keep their assets (KT_RELEASE_DOWNLOAD: tests)
RELEASE_DOWNLOAD = os.environ.get("KT_RELEASE_DOWNLOAD") or "https://github.com/samerps/KiTherm/releases/download"


# ---------------------------------------------------------------- versions
def vtuple(s) -> tuple:
    out = []
    for p in re.split(r"[.+-]", str(s or "")):
        if not p.isdigit():
            break
        out.append(int(p))
    return tuple(out)


def gmsh_nightly() -> bool:
    """Is the Gmsh nightly (5.0 development builds from gmsh.info) switched
    on? KT_GMSH_NIGHTLY ("1" / "0"), else the experimental feature
    "gmsh_nightly" (Settings › Experimental). Off by default."""
    env = os.environ.get("KT_GMSH_NIGHTLY")
    if env is not None and env.strip() != "":
        return env.strip().lower() not in ("0", "false", "no", "off")
    try:
        from .settings import features
        return bool(features().get("gmsh_nightly"))
    except Exception:      # noqa: BLE001
        return False


# with the nightly on, Gmsh 5.x (development) is accepted too
NIGHTLY_ACCEPT = ((4, 11), (6,))


def accepted(kind: str, version) -> bool:
    """Whether a found version is one KiTherm works with (unknown: yes)."""
    v = vtuple(version)
    if not v:
        return True
    lo, hi = NIGHTLY_ACCEPT if kind == "gmsh" and gmsh_nightly() else ACCEPT[kind]
    return lo <= v < hi


def why_not(kind: str, version) -> str:
    """Why a found version is passed over (accepted() is False), for the
    "found but could not use" list."""
    v, lab = vtuple(version), f"{LABEL[kind]} {version}"
    lo, hi = NIGHTLY_ACCEPT if kind == "gmsh" and gmsh_nightly() else ACCEPT[kind]
    if v < lo:
        return f"{lab}: older than {'.'.join(map(str, lo))}"
    if kind == "gmsh" and v < NIGHTLY_ACCEPT[1]:
        return f"{lab} is unreleased: KiTherm uses it only with Settings › Experimental › Gmsh nightly on"
    return f"{lab}: newer than KiTherm supports"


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


def _release_wheel() -> tuple[str, str] | None:
    """(file name, sha256) of the pinned SPARTA wheel for this computer."""
    hits = [(f, h) for f, h in SPARTA_SHA256.items() if f.endswith(".whl") and platform_ok(f)]
    return min(hits, key=lambda x: len(x[0])) if hits else None


def _sources(kind: str, log=print) -> list[tuple[str, str, str, int]]:
    """Where to download the wheel from, in order: [(url, file name, sha256,
    size)]. SPARTA: this KiTherm version's release first (its assets are the
    pinned wheels), then PyPI. Gmsh: PyPI."""
    name, ver = PINS[kind]
    out = []
    pinned = _release_wheel() if kind == "sparta" else None
    if pinned:
        from .version import __version__
        out.append((f"{RELEASE_DOWNLOAD}/v{__version__}/{pinned[0]}", pinned[0], pinned[1], 0))
    try:
        meta = _http_json(f"https://pypi.org/pypi/{name}/{ver}/json")
    except Exception as e:          # noqa: BLE001
        if not out:
            raise RuntimeError(f"could not reach PyPI for {name} {ver}: {e}") from e
        log(f"could not reach PyPI for {name} {ver}: {e}")
        return out
    wheels = [u for u in meta.get("urls", []) if u.get("filename", "").endswith(".whl") and platform_ok(u["filename"])]
    if pinned:
        wheels = [u for u in wheels if u["filename"] == pinned[0]]
    if not wheels and not out:
        raise RuntimeError(f"{name} {ver} has no download for {sys.platform} {platform.machine()}")
    if wheels:
        w = min(wheels, key=lambda u: u.get("size") or 0)         # the single-architecture wheel over universal2
        sha = (w.get("digests") or {}).get("sha256")
        if pinned and sha != pinned[1]:
            log(f"PyPI's sha256 for {w['filename']} is not the one KiTherm pins; not used")
        elif sha:
            out.append((w["url"], w["filename"], sha, w.get("size") or 0))
        elif not out:
            raise RuntimeError(f"PyPI lists no sha256 for {w['filename']}")
    return out


def _download(url: str, fname: str, sha: str, total: int, log=print, progress=None) -> Path:
    """Download url into the cache as fname, checking its sha256."""
    CACHE.mkdir(parents=True, exist_ok=True)
    part = CACHE / (fname + ".part")
    where = "PyPI" if "pythonhosted.org" in url or "pypi.org" in url else "KiTherm's release"
    log(f"fetching {fname}" + (f" ({total / 1e6:.0f} MB)" if total else "") + f" from {where}")
    h = hashlib.sha256()
    done = 0
    req = urllib.request.Request(url, headers={"User-Agent": "kitherm"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            total = total or int(r.headers.get("Content-Length") or 0)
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
        raise RuntimeError(f"download of {fname} from {where} failed: {e}") from e
    if h.hexdigest() != sha:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{fname}: the download from {where} does not match its sha256; not used")
    return part


def fetch(kind: str, log=print, progress=None) -> Path:
    """Download the pinned wheel of `kind` for this computer (SPARTA: from
    this KiTherm version's release, else PyPI; Gmsh: PyPI), check its sha256,
    unpack it into the cache; returns the folder (for sys.path).
    progress(done_bytes, total_bytes) is called while downloading."""
    name, ver = PINS[kind]
    ok, why = can_fetch(kind)
    if not ok:
        raise RuntimeError(why)
    dest = FETCHED / f"{name}-{ver}"
    if (dest / ".ok").exists():
        return dest
    errors = []
    part = None
    for url, fname, sha, total in _sources(kind, log=log):
        try:
            part = _download(url, fname, sha, total, log=log, progress=progress)
            w = {"filename": fname}
            break
        except RuntimeError as e:
            errors.append(str(e))
            log(str(e))
    if part is None:
        raise RuntimeError("; ".join(errors) or f"no download of {name} {ver}")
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
        if kind == "sparta":
            # SPARTA's licence, notices and where its source is, next to the copy
            for f in SPARTA_LICENSES.glob("*"):
                if f.is_file():
                    shutil.copy2(f, dest / ("SPARTA-" + f.name))
        (dest / ".ok").write_text(json.dumps(dict(wheel=w["filename"], sha256=sha, t=int(time.time()))))
    finally:
        whl.unlink(missing_ok=True)
    log(f"{LABEL[kind]} {ver} fetched into {dest}")
    return dest


# ---------------------------------------------------------------- SPARTA comes with KiTherm
_ensure_lock = threading.Lock()
_ensure_failed: dict = {}          # kind -> why the automatic fetch failed (once per process)


def autofetch_on() -> bool:
    """Does KiTherm fetch SPARTA by itself when it finds none? On unless
    KT_SPARTA_AUTOFETCH=0 or the setting "sparta_autofetch" is false."""
    env = os.environ.get("KT_SPARTA_AUTOFETCH")
    if env is not None and env.strip() != "":
        return env.strip().lower() not in ("0", "false", "no", "off")
    try:
        from .settings import load_settings
        return load_settings().get("sparta_autofetch", True) is not False
    except Exception:          # noqa: BLE001
        return True


def ensure(kind: str = "sparta", log=print, progress=None) -> Path | None:
    """The fetched copy of `kind`, fetching it now if there is none (once per
    process; callers in other threads wait for the same download). None when
    the automatic fetch is off, this computer has no download, or it failed."""
    d = fetched_dir(kind)
    if d:
        return d
    if not autofetch_on() or not can_fetch(kind)[0] or kind in _ensure_failed:
        return None
    with _ensure_lock:
        d = fetched_dir(kind)
        if d or kind in _ensure_failed:
            return d
        try:
            log(f"{LABEL[kind]} is not on this computer yet: fetching the copy that comes with KiTherm")
            return fetch(kind, log=log, progress=progress)
        except Exception as e:          # noqa: BLE001
            _ensure_failed[kind] = str(e)
            log(f"{LABEL[kind]}: could not fetch it ({e}); the solver uses SciPy until `kitherm setup` fetches it")
            return None


def ensure_in_background(kind: str = "sparta") -> threading.Thread | None:
    """At the app's start: look for SPARTA in a thread, which fetches the
    copy that comes with KiTherm when there is none (sparta_loader step 7),
    so the first solve doesn't wait for the download. None when there's
    nothing to do."""
    if kind != "sparta" or fetched_dir(kind) or not autofetch_on() or not can_fetch(kind)[0]:
        return None
    from . import sparta_loader
    t = threading.Thread(target=sparta_loader.available, name="find-sparta", daemon=True)
    t.start()
    return t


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


# ---------------------------------------------------------------- the Gmsh nightly (experimental)
# Gmsh's development builds (5.0, unreleased), rebuilt every night at
# gmsh.info. KiTherm keeps one copy, replaced by each update; the loader uses
# it while gmsh_nightly() is on. Breaking changes land without notice, so it
# stays an experimental feature, off by default.
NIGHTLY = FETCHED / "gmsh-nightly"
NIGHTLY_STALE_DAYS = 14          # older than this: the build log suggests an update


def nightly_asset() -> tuple[str, str] | None:
    """(folder, file) of this computer's nightly SDK at gmsh.info, or None."""
    m = platform.machine().lower()
    if sys.platform.startswith("linux") and m in ("x86_64", "amd64"):
        return "Linux", "gmsh-nox-git-Linux64-sdk.tgz"            # no GUI: smaller, no X11 libraries
    if sys.platform == "darwin":
        return "macOS", "gmsh-git-MacOSARM-sdk.tgz" if m in ("arm64", "aarch64") else "gmsh-git-MacOSX-sdk.tgz"
    if sys.platform.startswith("win") and m in ("amd64", "x86_64"):
        return "Windows", "gmsh-git-Windows64-sdk.zip"
    return None


def nightly_url() -> str | None:
    a = nightly_asset()
    base = os.environ.get("KT_GMSH_NIGHTLY_URL", "https://gmsh.info/bin").rstrip("/")
    return f"{base}/{a[0]}/{a[1]}" if a else None


def nightly_info() -> dict | None:
    """The fetched nightly: {version, build, fetched (epoch s), age_days,
    sha256, url, folder}, or None if there is none."""
    try:
        d = json.loads((NIGHTLY / ".ok").read_text())
    except (OSError, ValueError):
        return None
    d["folder"] = str(NIGHTLY)
    d["age_days"] = round((time.time() - float(d.get("fetched") or 0)) / 86400, 1)
    return d


def _safe_members(names):
    for n in names:
        if n.startswith(("/", "\\")) or ".." in Path(n).parts or re.match(r"^[A-Za-z]:", n):
            raise ValueError(f"unsafe path in the archive: {n}")


def fetch_gmsh_nightly(log=print, progress=None, force=False) -> Path:
    """Download this computer's Gmsh nightly SDK from gmsh.info, check it
    against the .sha256 published next to it, and unpack gmsh.py with its
    library into NIGHTLY (replacing the copy there). Without force, a copy
    whose sha256 matches the current nightly is kept. Returns the folder."""
    import tarfile
    url = nightly_url()
    if not url:
        raise RuntimeError(f"no Gmsh nightly for {sys.platform} {platform.machine()} at gmsh.info")
    try:
        req = urllib.request.Request(url + ".sha256", headers={"User-Agent": "kitherm"})
        with urllib.request.urlopen(req, timeout=30) as r:
            sha = r.read().decode().split()[0].strip().lower()
    except Exception as e:          # noqa: BLE001
        raise RuntimeError(f"could not reach gmsh.info for the nightly's checksum: {e}") from e
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise RuntimeError(f"gmsh.info gave no sha256 for {url}")
    info = nightly_info()
    if info and info.get("sha256") == sha and not force:
        log(f"the Gmsh nightly is up to date ({info.get('version')}, build {info.get('build') or '?'})")
        return NIGHTLY
    CACHE.mkdir(parents=True, exist_ok=True)
    name = url.rsplit("/", 1)[1]
    part = CACHE / (name + ".part")
    log(f"fetching {name} (Gmsh nightly) from gmsh.info")
    h, done = hashlib.sha256(), 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kitherm"})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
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
        raise RuntimeError(f"download of {name} failed: {e}") from e
    if h.hexdigest() != sha:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{name}: the download does not match gmsh.info's sha256; not used")
    raw = CACHE / "gmsh-nightly.raw"
    new = CACHE / "gmsh-nightly.new"
    for d in (raw, new):
        shutil.rmtree(d, ignore_errors=True)
    try:
        raw.mkdir(parents=True)
        if name.endswith(".zip"):
            with zipfile.ZipFile(part) as z:
                _safe_members(z.namelist())
                z.extractall(raw)
        else:
            with tarfile.open(part) as z:
                _safe_members(z.getnames())
                if hasattr(tarfile, "data_filter"):
                    z.extractall(raw, filter="data")
                else:
                    z.extractall(raw)       # noqa: S202  (paths checked above)
        py = next(raw.rglob("lib/gmsh.py"), None)
        if py is None:
            raise RuntimeError(f"{name} has no lib/gmsh.py")
        new.mkdir(parents=True)
        # gmsh.py looks for its library next to itself: gmsh.py and libgmsh* (lib),
        # and on Windows the DLLs in bin
        for f in py.parent.iterdir():
            if f.name == "gmsh.py" or f.name.startswith(("libgmsh", "gmsh")) and f.suffix in (".so", ".dylib", ".dll", ".0") \
                    or ".so." in f.name or f.suffix == ".dll":
                shutil.move(str(f), new / f.name)
        for f in py.parent.parent.joinpath("bin").glob("*.dll"):
            shutil.move(str(f), new / f.name)
        build = next((m.group(1) for d in py.parent.glob("gmsh-*.dist-info")
                      for m in [re.search(r"dev(\d{8})", d.name)] if m), None)
        ver = gmsh_py_version(new / "gmsh.py")
        (new / ".ok").write_text(json.dumps(dict(version=ver, build=build, sha256=sha, url=url,
                                                fetched=int(time.time())), indent=1))
        shutil.rmtree(NIGHTLY, ignore_errors=True)
        NIGHTLY.parent.mkdir(parents=True, exist_ok=True)
        os.replace(new, NIGHTLY)
    finally:
        shutil.rmtree(raw, ignore_errors=True)
        shutil.rmtree(new, ignore_errors=True)
        part.unlink(missing_ok=True)
    i = nightly_info() or {}
    log(f"Gmsh nightly {i.get('version')} (build {i.get('build') or '?'}) is in {NIGHTLY}")
    return NIGHTLY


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
