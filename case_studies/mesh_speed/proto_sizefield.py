"""Prototype (d): faster sizing fields for adaptive passes, by interception
(no change to kitherm/model.py). Used as a profile_build.py hook:

    profile_build.py <project> --size-map sizes.npz --hook proto_sizefield:install --hook-args mode=octree_pv

Modes:
  octree_pv   the adaptive PostView field is wrapped in Gmsh's Octree field
              (the PostView is sampled once onto an octree; every later size
              query interpolates the octree instead of locating the point in
              the previous mesh)
  octree_all  the final background field (the Min of all fields) is wrapped
              in an Octree field
"""
from __future__ import annotations


def install(gmsh, mode: str = "octree_pv"):
    F = gmsh.model.mesh.field
    real_add, real_set_numbers, real_bg = F.add, F.setNumbers, F.setAsBackgroundMesh
    postviews: set = set()

    def add(kind, tag=-1):
        t = real_add(kind, tag)
        if kind == "PostView":
            postviews.add(t)
        return t

    def wrap(t):
        o = real_add("Octree")
        F.setNumber(o, "InField", t)
        return o

    def set_numbers(tag, option, values):
        if mode == "octree_pv" and option == "FieldsList":
            values = [wrap(v) if v in postviews else v for v in values]
        return real_set_numbers(tag, option, values)

    def set_bg(tag):
        if mode == "octree_all":
            tag = wrap(tag)
        return real_bg(tag)

    F.add, F.setNumbers, F.setAsBackgroundMesh = add, set_numbers, set_bg
