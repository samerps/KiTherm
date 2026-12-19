"""The environment the app reports (solvers, Gmsh, GPU, settings) and the
file dialog's shortcuts.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

from .paths import REPO


# ---------------------------------------------------------------- helpers
def _nightly_env() -> dict:
    """Settings › Experimental › Gmsh nightly: the fetched copy and whether
    there is one for this computer."""
    from .. import fetch, gmsh_loader
    try:
        nxt = gmsh_loader.planned()
    except Exception:      # noqa: BLE001
        nxt = {}
    return dict(info=fetch.nightly_info(), available=bool(fetch.nightly_asset()),
                stale_days=fetch.NIGHTLY_STALE_DAYS, on=fetch.gmsh_nightly(), next=nxt)


def _meshing_env() -> dict:
    """Settings › Meshing: the volume mesher tried first and Gmsh's threads, as
    a build would use them now (environment variables included)."""
    from .. import model
    return dict(algo3d=model.algo3d(), threads=model.gmsh_threads(),
                env_algo3d=bool(os.environ.get("KT_ALGO3D")), env_threads=bool(os.environ.get("KT_THREADS")))


def _voxel_gpu():
    from ..voxel import gpu_info
    return gpu_info()


def environment():
    from .. import elmer, settings as cfg
    from ..gmsh_loader import describe
    from ..pyenv import status as py_status
    # before describe(): finding Gmsh can add another Python's site-packages to the path
    py = py_status()
    np_ok = importlib.util.find_spec("numpy") is not None
    gm, gm_where = describe()
    from ..gmsh_loader import source as gmsh_source
    from ..version import build_info, text
    b = build_info()
    from .. import kicad_step
    kc = kicad_step.find_cli()
    mpl_ok = importlib.util.find_spec("matplotlib") is not None
    return dict(python=sys.version.split()[0], executable=sys.executable, py=py, gmsh=gm, gmsh_where=gm_where,
                gmsh_source=gmsh_source() if gm else {},
                can_fetch=dict(sparta=__import__("kitherm.fetch", fromlist=["can_fetch"]).can_fetch("sparta")[0]),
                numpy=np_ok,
                matplotlib=mpl_ok,
                own=elmer.own_status(), voxel=_voxel_gpu(),
                defaults=dict(solver=elmer.default_engine(), flow_engine=__import__("kitherm.airbox", fromlist=["default_flow_engine"]).default_flow_engine()),
                elmer=elmer.find_elmer(), settings=cfg.load_settings(), features=cfg.features(), gmsh_nightly=_nightly_env(),
                cpus=os.cpu_count(), meshing=_meshing_env(), build=b, version_text=text(b),
                kicad_cli=dict(found=bool(kc["cmd"]), version=kc.get("version"), path=kc.get("path"), note=kc.get("note")),
                memory=dict(__import__("kitherm.sysmem", fromlist=["system"]).system(),
                            limit_pct=__import__("kitherm.sysmem", fromlist=["limit_pct"]).limit_pct(),
                            action=__import__("kitherm.sysmem", fromlist=["guard_action"]).guard_action()))


def browse_shortcuts(current: Path | None = None) -> list[dict]:
    """[{label, path}] for step 1's file dialog: the folders that exist, in
    order: the current folder, home, Desktop, Documents, Downloads, KiCad's
    projects and demos, KiTherm's examples."""
    import glob
    home = Path.home()
    out, seen = [], set()

    def add(label, path):
        try:
            path = Path(path).expanduser()
            if path.is_file():
                path = path.parent
            path = path.resolve()
        except OSError:
            return
        if path.is_dir() and str(path) not in seen:
            seen.add(str(path))
            out.append(dict(label=label, path=str(path)))
    if current:
        add("Current folder", current)
    add("Home", home)
    for name in ("Desktop", "Documents", "Downloads"):
        add(name, home / name)

    def ver(p):                  # KiCad's version folders, newest first ("10.0" > "9.0")
        try:
            return tuple(int(x) for x in Path(p).parent.name.split("."))
        except ValueError:
            return (0,)
    projects = sorted(glob.glob(str(home / "Documents" / "KiCad" / "*" / "projects")), key=ver, reverse=True)
    add("KiCad projects", projects[0] if projects else home / "Documents" / "KiCad")
    demos = ["/Applications/KiCad/KiCad.app/Contents/SharedSupport/demos", "/usr/share/kicad/demos",
             "/usr/local/share/kicad/demos", *sorted(glob.glob("C:/Program Files/KiCad/*/share/kicad/demos"), reverse=True)]
    for d in demos:
        if Path(d).is_dir():
            add("KiCad demos", d)
            break
    add("KiTherm examples", REPO / "examples")
    return out
