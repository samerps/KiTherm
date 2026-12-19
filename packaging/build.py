"""Build the standalone KiTherm app: a private Python with KiTherm and its
pinned packages inside, nothing else to install.

    python packaging/build.py build --wheel dist/kitherm-X.Y.Z-py3-none-any.whl --out build/app
    python packaging/build.py lock            # re-pin packaging/runtime.lock

``build`` makes, for the computer it runs on:

- macOS (Apple Silicon): ``KiTherm.app`` (ad-hoc signed) and
  ``KiTherm-X.Y.Z-macos-arm64.dmg``
- Windows (x64): the ``KiTherm`` folder and, with Inno Setup's ``iscc``,
  ``KiTherm-X.Y.Z-windows-x64-setup.exe``
- Linux (x64, for trying the build only): the ``KiTherm`` folder and a
  ``.tar.gz``

plus ``size_report.json``. Needs ``uv`` on the PATH (it fetches the Python,
python-build-standalone, and installs the wheels). The Python's version and
the runtime number are in ``runtime.json``; the packages and their hashes in
``runtime.lock``. Nothing is installed outside the output folder.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
RUNTIME = json.loads((HERE / "runtime.json").read_text())
LOCK = HERE / "runtime.lock"
MARKER = "kitherm-runtime.json"          # kitherm/runtime.py reads it

# stdlib parts the app never uses (Tk GUI, tests, IDLE, pip's bootstrap)
TRIM_STDLIB = ["test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "turtle.py"]
TRIM_GLOBS = ["**/__pycache__", "**/*.a", "**/_tkinter*", "**/tcl8*", "**/tk8*", "**/tcl9*", "**/tk9*",
              "**/libtcl*", "**/libtk*", "**/itcl*", "**/thread2*", "**/tcl86t.dll", "**/tk86t.dll",
              "**/zlib1.dll.a"]
TRIM_TOP = ["include", "share/man", "share/doc", "tcl"]
TRIM_SITE = ["pip", "pip-*.dist-info"]


def log(*a):
    print("[build]", *a, flush=True)


def run(cmd, **kw):
    log("$", " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def target() -> str:
    m = platform.machine().lower()
    arch = "arm64" if m in ("arm64", "aarch64") else "x64" if m in ("x86_64", "amd64") else m
    osn = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
    return f"{osn}-{arch}"


def uv() -> str:
    u = shutil.which("uv")
    if not u:
        sys.exit("uv is needed: https://docs.astral.sh/uv/")
    return u


def du(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file() and not f.is_symlink())


def rm(p: Path) -> None:
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.is_dir():
        shutil.rmtree(p, onerror=lambda f, q, e: (os.chmod(q, stat.S_IWRITE), f(q)))


# ------------------------------------------------------------------ the runtime

def fetch_python(work: Path) -> Path:
    """python-build-standalone at RUNTIME['python'], via uv; returns its folder."""
    inst = work / "pythons"
    run([uv(), "python", "install", "--install-dir", inst, "--no-bin", RUNTIME["python"]])
    found = [d for d in inst.iterdir() if d.is_dir() and not d.is_symlink()
             and d.name.startswith(f"cpython-{RUNTIME['python']}-")]
    if len(found) != 1:
        sys.exit(f"expected one Python {RUNTIME['python']} in {inst}, found {[d.name for d in inst.iterdir()]}")
    return found[0]


def python_exe(root: Path) -> Path:
    return root / "python.exe" if os.name == "nt" else root / "bin" / "python3"


def stdlib(root: Path) -> Path:
    if os.name == "nt":
        return root / "Lib"
    return next((root / "lib").glob("python3.*"))


def site_packages(root: Path) -> Path:
    return stdlib(root) / "site-packages"


def install(py: Path, wheel: Path) -> None:
    base = [uv(), "pip", "install", "--python", py, "--break-system-packages", "--link-mode", "copy",
            "--only-binary", ":all:", "--no-cache"]
    run(base + ["--require-hashes", "-r", LOCK])
    run(base + ["--no-deps", wheel])


def trim(root: Path) -> int:
    before = du(root)
    lib = stdlib(root)
    for n in TRIM_STDLIB:
        rm(lib / n)
    for n in TRIM_TOP:
        rm(root / n)
    sp = site_packages(root)
    for pat in TRIM_SITE:
        for p in sp.glob(pat):
            rm(p)
    for pat in TRIM_GLOBS:
        for p in sorted(root.glob(pat), key=lambda q: -len(q.parts)):
            if p.exists() or p.is_symlink():
                rm(p)
    for p in root.glob("EXTERNALLY-MANAGED"):
        rm(p)
    ext = lib / "EXTERNALLY-MANAGED"
    if ext.exists():
        rm(ext)
    return before - du(root)


def licences(root: Path, dest: Path) -> list[str]:
    """Every bundled package's licence files, Python's, KiTherm's and its
    third-party list, into dest (one folder each)."""
    dest.mkdir(parents=True, exist_ok=True)
    names = []
    for di in sorted(site_packages(root).glob("*.dist-info")):
        name = di.name.removesuffix(".dist-info")
        files = [f for f in di.rglob("*") if f.is_file() and (
            f.parent.name == "licenses" or re.match(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", f.name, re.I))]
        if files:
            (dest / name).mkdir(exist_ok=True)
            for f in files:
                shutil.copy2(f, dest / name / f.name)
            names.append(name)
    py_lic = stdlib(root) / "LICENSE.txt"
    if py_lic.exists():
        (dest / f"python-{RUNTIME['python']}").mkdir(exist_ok=True)
        shutil.copy2(py_lic, dest / f"python-{RUNTIME['python']}" / "LICENSE.txt")
    shutil.copy2(REPO / "LICENSE", dest / "KITHERM-LICENSE.txt")
    shutil.copy2(REPO / "THIRD_PARTY.md", dest / "THIRD_PARTY.md")
    gmsh = next((n for n in names if n.startswith("gmsh-")), "gmsh-?").split("-")[1]
    sparta = next((n for n in names if n.startswith("sparta_solver-")), "sparta_solver-?").split("-")[1]
    (dest / "README.txt").write_text(
        "KiTherm app: licences of everything it carries\n\n"
        f"KiTherm is GPL-3.0-or-later (KITHERM-LICENSE.txt). Python {RUNTIME['python']} (PSF licence) comes from\n"
        "python-build-standalone (https://github.com/astral-sh/python-build-standalone).\n"
        "Each other folder holds a bundled package's own licence files, as published on PyPI.\n\n"
        "Source of the copyleft parts, unmodified:\n"
        f"- Gmsh {gmsh} (GPL-2.0-or-later): https://gmsh.info/src/gmsh-{gmsh}-source.tgz\n"
        f"- SPARTA {sparta} (AGPL-3.0-or-later): sparta_solver-{sparta}.tar.gz on every KiTherm release,\n"
        "  https://github.com/samerps/KiTherm/releases\n"
        "- KiTherm: https://github.com/samerps/KiTherm\n", encoding="utf-8")
    return names


def build_runtime(wheel: Path, stage: Path, work: Path) -> dict:
    """stage/python (the runtime), stage/boot.py, stage/licenses."""
    rm(stage)
    stage.mkdir(parents=True)
    src = fetch_python(work)
    root = stage / "python"
    shutil.copytree(src, root, symlinks=True)
    py = python_exe(root)
    install(py, wheel)
    saved = trim(root)
    log(f"trimmed {saved / 1e6:.1f} MB")
    # no .pyc in the app: boot.py compiles into the user's cache (pycache_prefix) on first use
    version = wheel.name.split("-")[1]
    info = dict(runtime=RUNTIME["runtime"], python=RUNTIME["python"], platform=target(), kitherm=version,
                built=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                lock_sha256=hashlib.sha256(LOCK.read_bytes().replace(b"\r\n", b"\n")).hexdigest())  # same on every OS
    (root / MARKER).write_text(json.dumps(info, indent=1) + "\n")
    shutil.copy2(HERE / "boot.py", stage / "boot.py")
    licences(root, stage / "licenses")
    return info


def size_report(stage: Path, out: Path, info: dict, packages: dict) -> dict:
    sp = site_packages(stage / "python")
    parts = {}
    for p in sp.iterdir():
        if p.name.endswith((".dist-info", ".pth")) or p.name == "__pycache__":
            continue
        key = re.sub(r"(\.libs|\.dylibs)$", "", p.name.split(".")[0]).lower()
        parts[key] = parts.get(key, 0) + du(p)
    # Gmsh's library lands outside site-packages (lib/ or Lib/, bin/): count it with Gmsh
    gmsh_lib = sum(f.stat().st_size for f in (stage / "python").rglob("*gmsh*")
                   if f.is_file() and not f.is_symlink() and sp not in f.parents)
    if gmsh_lib:
        parts["gmsh"] = parts.get("gmsh", 0) + gmsh_lib
    total = du(stage)
    rep = dict(info, installed_mb=round(total / 1e6, 1),
               python_mb=round((total - du(sp) - gmsh_lib) / 1e6, 1),
               parts_mb={k: round(v / 1e6, 1) for k, v in sorted(parts.items(), key=lambda kv: -kv[1]) if v > 5e5},
               packages={k: round(v / 1e6, 1) for k, v in packages.items()})
    (out / "size_report.json").write_text(json.dumps(rep, indent=1) + "\n")
    return rep


# ------------------------------------------------------------------ the packages

def is_macho(f: Path) -> bool:
    try:
        with open(f, "rb") as h:
            m = h.read(4)
    except OSError:
        return False
    return m in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
                 b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce")


def package_macos(stage: Path, out: Path, version: str, work: Path) -> dict:
    app = out / "KiTherm.app"
    rm(app)
    c = app / "Contents"
    (c / "MacOS").mkdir(parents=True)
    res = c / "Resources"
    shutil.move(str(stage), str(res))
    shutil.copy2(HERE / "icons" / "kitherm.icns", res / "kitherm.icns")
    plist = (HERE / "macos" / "Info.plist").read_text().replace("@VERSION@", version)
    (c / "Info.plist").write_text(plist)
    exe = c / "MacOS" / "KiTherm"
    run(["clang", "-O2", "-Wall", "-mmacosx-version-min=" + RUNTIME["macos_min"], "-o", exe, HERE / "macos" / "launcher.c"])
    # Apple Silicon runs no code without a signature: ad-hoc sign every binary, then the bundle
    machos = [f for f in res.rglob("*") if f.is_file() and not f.is_symlink() and is_macho(f)]
    log(f"ad-hoc signing {len(machos)} binaries")
    for i in range(0, len(machos), 200):
        run(["codesign", "--force", "--sign", "-", "--timestamp=none", *machos[i:i + 200]], stdout=subprocess.DEVNULL)
    run(["codesign", "--force", "--sign", "-", "--timestamp=none", app])
    run(["codesign", "--verify", "--deep", "--strict", app])
    dmg_dir = work / "dmg"
    rm(dmg_dir)
    dmg_dir.mkdir()
    run(["ditto", app, dmg_dir / "KiTherm.app"])
    (dmg_dir / "Applications").symlink_to("/Applications")
    dmg = out / f"KiTherm-{version}-{target()}.dmg"
    rm(dmg)
    run(["hdiutil", "create", "-volname", f"KiTherm {version}", "-srcfolder", dmg_dir, "-ov",
         "-format", "ULMO", dmg])
    return dict(app=str(app), dmg=str(dmg), dmg_mb=round(dmg.stat().st_size / 1e6, 1))


def iscc() -> str | None:
    for c in (shutil.which("iscc"), shutil.which("ISCC"),
              r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe"):
        if c and Path(c).exists():
            return c
    return None


def package_windows(stage: Path, out: Path, version: str) -> dict:
    folder = out / "KiTherm"
    rm(folder)
    shutil.move(str(stage), str(folder))
    shutil.copy2(HERE / "icons" / "kitherm.ico", folder / "kitherm.ico")
    res = dict(folder=str(folder))
    cc = iscc()
    if not cc:
        log("Inno Setup's iscc not found: the folder only, no Setup.exe")
        return res
    name = f"KiTherm-{version}-{target()}-setup"
    run([cc, "/Q", f"/DAppVersion={version}", f"/DAppDir={folder}", f"/DOutputDir={out}",
         f"/DOutputName={name}", HERE / "windows" / "kitherm.iss"])
    exe = out / f"{name}.exe"
    return dict(res, setup=str(exe), setup_mb=round(exe.stat().st_size / 1e6, 1))


def package_linux(stage: Path, out: Path, version: str) -> dict:
    folder = out / "KiTherm"
    rm(folder)
    shutil.move(str(stage), str(folder))
    tgz = out / f"KiTherm-{version}-{target()}.tar.gz"
    with tarfile.open(tgz, "w:gz", compresslevel=6) as t:
        t.add(folder, arcname="KiTherm")
    return dict(folder=str(folder), tgz=str(tgz), tgz_mb=round(tgz.stat().st_size / 1e6, 1))


def build(wheel: Path, out: Path, package: bool) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    wheel = wheel.resolve()
    version = wheel.name.split("-")[1]
    with tempfile.TemporaryDirectory(prefix="kitherm-app-") as tmp:
        work = Path(tmp)
        stage = out / "stage"
        info = build_runtime(wheel, stage, work)
        rep = size_report(stage, out, info, {})
        log(f"runtime: {rep['installed_mb']} MB installed; parts {rep['parts_mb']}")
        if not package:
            return rep
        t = target()
        pk = (package_macos(stage, out, version, work) if t.startswith("macos")
              else package_windows(stage, out, version) if t.startswith("windows")
              else package_linux(stage, out, version))
    rep = dict(rep, packages={k: v for k, v in pk.items() if k.endswith("_mb")}, files=pk)
    (out / "size_report.json").write_text(json.dumps(rep, indent=1) + "\n")
    log("done:", json.dumps(pk))
    return rep


def lock() -> None:
    run([uv(), "pip", "compile", HERE / "requirements.in", "--universal", "--python-version",
         RUNTIME["python"].rsplit(".", 1)[0], "--only-binary", ":all:", "--generate-hashes", "--no-header",
         "-o", LOCK], env=dict(os.environ, MACOSX_DEPLOYMENT_TARGET=RUNTIME["macos_min"]))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python packaging/build.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the app for this computer")
    b.add_argument("--wheel", required=True, type=Path, help="the KiTherm wheel to put in the app")
    b.add_argument("--out", default=REPO / "build" / "app", type=Path)
    b.add_argument("--no-package", action="store_true", help="the runtime folder only (out/stage)")
    sub.add_parser("lock", help="re-pin runtime.lock from requirements.in")
    a = ap.parse_args(argv)
    if a.cmd == "lock":
        lock()
    else:
        build(a.wheel, a.out.resolve(), not a.no_package)


if __name__ == "__main__":
    main()
