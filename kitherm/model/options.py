"""Settings › Memory and meshing (settings.json): the volume mesher tried first
and Gmsh's thread count. KT_ALGO3D / KT_THREADS override them for a run.
"""
from __future__ import annotations

import os

# Settings › Memory and meshing (settings.json): the volume mesher tried
# first and Gmsh's thread count. KT_ALGO3D / KT_THREADS override them for a run.
ALGO3D = {"delaunay": (1, "Delaunay"), "hxt": (10, "HXT")}
DEFAULT_ALGO3D = "delaunay"


def _setting(key, default=None):
    try:
        from ..settings import load_settings
        return load_settings().get(key, default)
    except Exception:      # noqa: BLE001
        return default


def gmsh_threads() -> int:
    """Gmsh's threads: KT_THREADS, else the "gmsh_threads" setting (0 or unset:
    every core). Only some stages use them (the surface mesh, HXT)."""
    env = os.environ.get("KT_THREADS")
    if env and env.strip().isdigit() and int(env) > 0:
        return int(env)
    try:
        n = int(_setting("gmsh_threads") or 0)
    except (TypeError, ValueError):
        n = 0
    return n if n > 0 else max(1, os.cpu_count() or 1)


def algo3d() -> str:
    """The volume mesher tried first ("delaunay" or "hxt"): KT_ALGO3D, else the
    "mesh_algo3d" setting, else Delaunay. The other one is the fallback."""
    env = (os.environ.get("KT_ALGO3D") or "").strip().lower()
    if env in ALGO3D:
        return env
    s = str(_setting("mesh_algo3d") or "").lower()
    return s if s in ALGO3D else DEFAULT_ALGO3D
