# The standalone KiTherm app

One download with everything inside: KiTherm, its own Python and the
packages it needs (NumPy, SciPy, Gmsh, SPARTA, matplotlib). Users install
nothing else. Installs with uv, pip or a git clone are not affected.

**Status: phase 1 (prototype).** GitHub Actions builds an unsigned `.dmg`
(Apple Silicon Macs, macOS 14+) and an unsigned per-user `Setup.exe`
(Windows 10/11, x64) and checks both (`.github/workflows/desktop.yml`); they
are kept as workflow artifacts for 14 days, not attached to releases yet.
The app opens KiTherm in the default browser; its own window and in-app
updates are the next phases (plan: project files, `standalone_app/`).

## How it is built

`build.py` (run on the computer it builds for; needs `uv`):

1. fetches python-build-standalone (`runtime.json` → `python`) with
   `uv python install`;
2. installs the pinned packages (`runtime.lock`, with hashes) and the
   KiTherm wheel into it;
3. trims what the app never uses (Tk, tests, IDLE, pip, headers);
4. writes `kitherm-runtime.json` next to that Python, which tells KiTherm it
   runs in the app (`kitherm/runtime.py`), plus `licenses/` (every bundled
   package's licence, and where the Gmsh and SPARTA source is);
5. wraps it: `KiTherm.app` with a small compiled launcher
   (`macos/launcher.c`), every binary ad-hoc signed, in a compressed `.dmg`;
   on Windows an Inno Setup installer (`windows/kitherm.iss`).

```bash
python -m build --wheel
python packaging/build.py build --wheel dist/kitherm-*.whl --out build/app
python packaging/smoke_test.py --root build/app/KiTherm        # Linux / Windows folder
```

On Linux the same command makes a folder and a `.tar.gz` for trying the
build; no Linux app is published.

## How it starts

`boot.py` runs `kitherm ui` on the app's Python with `-I` (isolated: no
PYTHONPATH, no user site-packages, also for KiTherm's own subprocesses).
The app ships no `.pyc` files: Python compiles into the user's cache folder
(`-X pycache_prefix=…`), about 2 s on the first start only, so nothing is
ever written inside the app. Logs: `~/Library/Logs/KiTherm/kitherm.log` on
the Mac, `%LOCALAPPDATA%\KiTherm\logs\kitherm.log` on Windows.

## Changing what is inside

- A package or its version: edit `requirements.in`, run
  `python packaging/build.py lock`, raise `runtime` in `runtime.json`.
- Python: change `python` in `runtime.json` (a version uv can install),
  raise `runtime`.
- Icons: `node packaging/icons/make_icons.js && python packaging/icons/make_icons.py`
  (from `kitherm/web/kitherm-icon.svg`).

## Opening an unsigned build

- **Mac:** drag KiTherm to Applications, open it, click *Done* on the
  warning, then *System Settings › Privacy & Security › Open Anyway*.
- **Windows:** SmartScreen's *More info › Run anyway*. Windows 11's Smart
  App Control, when on, blocks unsigned apps outright.
