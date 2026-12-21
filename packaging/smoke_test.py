"""Check a built KiTherm app from the outside (CI runs it after build.py).

    python packaging/smoke_test.py --root <the app's runtime folder> [--launcher <exe>] [--work DIR]

--root is the folder holding ``python/`` and ``boot.py`` (KiTherm.app/Contents/
Resources on the Mac, the installed or built KiTherm folder elsewhere). It
checks, using only the app's own Python:

1. ``kitherm env --json``: KiTherm, NumPy, SciPy, Gmsh, SPARTA and matplotlib
   all come from inside the app, and it knows it is the app;
2. the small test board (tests/kt_project.py) meshes and solves (mesh method,
   SPARTA) with a sane peak temperature;
3. the UI server starts through boot.py (or --launcher) and answers /api/env;
   the start-up time is reported.

Writes smoke_report.json into --work and exits non-zero on a failure.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MAKE = """
import sys, kitherm
sys.path.append({tests!r})
import kt_project as K
pp = K.make_project(__import__("pathlib").Path({folder!r}), power=1.0)
print(kitherm.__file__)
print(pp)
"""


PYC: list = []          # -X pycache_prefix=<work>/pyc: nothing is written inside the app


def py_of(root: Path) -> Path:
    return root / "python" / ("python.exe" if os.name == "nt" else "bin/python3")


def check(cond, what, failures):
    print(("ok   " if cond else "FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


def inside(path, root: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(root.resolve())
    except (TypeError, ValueError, OSError):
        return False


def env_check(py: Path, root: Path, failures: list, report: dict) -> None:
    r = subprocess.run([py, "-I", *PYC, "-m", "kitherm", "env", "--json"], capture_output=True, text=True, timeout=300)
    check(r.returncode == 0, "kitherm env --json runs", failures)
    if r.returncode:
        print(r.stdout[-2000:], r.stderr[-2000:])
        return
    e = json.loads(r.stdout)
    own = e.get("own") or {}
    report["env"] = dict(python=e.get("python"), gmsh=e.get("gmsh"), sparta=own.get("sparta"),
                         backend=own.get("sparta_backend"), voxel=e.get("voxel"), version=e.get("version_text"))
    check(inside(e.get("executable"), root), f"runs on the app's Python ({e.get('executable')})", failures)
    check(bool(e.get("numpy")) and bool(own.get("scipy")), "NumPy and SciPy", failures)
    check(bool(e.get("gmsh")) and inside((e.get("gmsh_source") or {}).get("folder"), root),
          f"Gmsh {e.get('gmsh')} from inside the app", failures)
    check(bool(own.get("sparta")), f"SPARTA {own.get('sparta')} ({own.get('sparta_backend')})", failures)
    check(bool(e.get("matplotlib")), "matplotlib (PDF report)", failures)
    r2 = subprocess.run([py, "-I", *PYC, "-c", "from kitherm import runtime; import json; print(json.dumps(runtime.info()))"],
                        capture_output=True, text=True, timeout=120)
    info = json.loads(r2.stdout or "null") if r2.returncode == 0 else None
    report["runtime"] = info
    check(bool(info) and info.get("runtime", 0) >= 1, "KiTherm knows it runs in the app (kitherm-runtime.json)", failures)


def solve_check(py: Path, root: Path, work: Path, failures: list, report: dict) -> None:
    folder = work / "smoke_board"
    r = subprocess.run([py, "-I", *PYC, "-c", MAKE.format(tests=str(REPO / "tests"), folder=str(folder))],
                       capture_output=True, text=True, timeout=300, cwd=work)
    check(r.returncode == 0, "test project written", failures)
    if r.returncode:
        print(r.stdout[-2000:], r.stderr[-3000:])
        return
    kfile, pp = r.stdout.strip().splitlines()[-2:]
    check(inside(kfile, root), f"KiTherm imported from the app ({kfile})", failures)
    t0 = time.time()
    r = subprocess.run([py, "-I", *PYC, "-m", "kitherm", "run", pp, "--quiet"], capture_output=True, text=True,
                       timeout=1200, cwd=work)
    dt = time.time() - t0
    check(r.returncode == 0, f"kitherm run (mesh + SPARTA) in {dt:.0f} s", failures)
    if r.returncode:
        print(r.stdout[-3000:], r.stderr[-3000:])
        return
    res = json.loads((folder / "thermal_sim" / "baseline" / "results.json").read_text())
    tmax = max((v.get("Tmax") or v.get("T_max") or 0) for v in (res.get("sources") or {}).values()) \
        if isinstance(res.get("sources"), dict) else res.get("Tmax")
    stats = folder / "thermal_sim" / "baseline" / "fem_stats.json"
    st = json.loads(stats.read_text()) if stats.exists() else {}
    report["solve"] = dict(seconds=round(dt, 1), solver=st.get("solver"), nodes=st.get("nodes"),
                           Tmax_C=st.get("Tmax_C", tmax))
    t = st.get("Tmax_C", tmax)
    check(st.get("solver") == "sparta", f"solved with {st.get('solver')}", failures)
    check(isinstance(t, (int, float)) and 25 < t < 300, f"peak temperature {t} C is sane", failures)


def server_check(cmd: list, failures: list, report: dict, env=None) -> None:
    t0 = time.time()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    url, lines = None, []
    try:
        deadline = t0 + 180
        while time.time() < deadline and url is None:
            line = p.stdout.readline()
            if not line:
                if p.poll() is not None:
                    break
                continue
            lines.append(line)
            m = re.search(r"KiTherm UI at (http://127\.0\.0\.1:\d+/)", line)
            if m:
                url = m.group(1)
        check(url is not None, f"UI server started ({url})", failures)
        if url is None:
            print("".join(lines)[-3000:])
            return
        ok = False
        while time.time() < deadline and not ok:
            try:
                with urllib.request.urlopen(url + "api/env", timeout=30) as r:
                    ok = r.status == 200 and "gmsh" in json.loads(r.read())
            except OSError:
                time.sleep(0.5)
        dt = time.time() - t0
        report.setdefault("startup_s", {})[Path(cmd[0]).name] = round(dt, 1)
        check(ok, f"/api/env answers ({dt:.1f} s after start)", failures)
        with urllib.request.urlopen(url, timeout=30) as r:
            check(r.status == 200 and b"KiTherm" in r.read(), "the page loads", failures)
    finally:
        p.terminate()
        try:
            p.wait(20)
        except subprocess.TimeoutExpired:
            p.kill()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--launcher", type=Path, help="the app's own launcher (macOS: Contents/MacOS/KiTherm)")
    ap.add_argument("--work", type=Path)
    a = ap.parse_args(argv)
    root = a.root.resolve()
    work = (a.work or Path(tempfile.mkdtemp(prefix="kitherm-smoke-"))).resolve()
    work.mkdir(parents=True, exist_ok=True)
    py = py_of(root)
    PYC[:] = ["-X", f"pycache_prefix={work / 'pyc'}"]
    failures, report = [], dict(root=str(root))
    check(py.exists(), f"the app's Python is there ({py})", failures)
    if py.exists():
        env_check(py, root, failures, report)
        solve_check(py, root, work, failures, report)
        env = dict(os.environ, KITHERM_APP_LOG="0")
        server_check([py, "-I", *PYC, root / "boot.py", "--no-browser", "--port", "8790"], failures, report, env)
        if a.launcher:
            server_check([a.launcher, "--no-browser", "--port", "8810"], failures, report, env)
    report["failures"] = failures
    (work / "smoke_report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))
    print("SMOKE TEST " + ("PASSED" if not failures else f"FAILED: {failures}"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
