"""Prototype (e): Gmsh option changes, by interception (model.py unchanged).
A profile_build.py hook:

    --hook proto_options:install --hook-args "set=Mesh.Optimize:0;Mesh.Algorithm3D:11"

Every option in `set` is applied at the start and pinned: later setNumber
calls by model.py for that option are replaced by the pinned value. For
Mesh.Algorithm3D this also replaces the fallback mesher (model.py's
Delaunay -> HXT order), so a failure of the pinned algorithm shows as an
error, not as a silent fallback.
"""
from __future__ import annotations


def install(gmsh, set: str = ""):     # noqa: A002  (hook argument name)
    pins = {}
    for kv in filter(None, set.split(";")):
        k, v = kv.split(":")
        pins[k] = float(v)
    real = gmsh.option.setNumber
    real_init = gmsh.initialize

    def set_number(name, value):
        return real(name, pins.get(name, value))

    def initialize(*a, **k):          # model.build calls gmsh.initialize(), which resets every option
        r = real_init(*a, **k)
        for k_, v_ in pins.items():
            real(k_, v_)
        return r
    gmsh.option.setNumber = set_number
    gmsh.initialize = initialize
