"""Open a KiTherm OpenVDB export (`python -m kitherm vdb-export`) in Blender
4.5+ / 5.x and give it a starter Geometry Nodes setup.

    blender --python kitherm/blender/vdb_nodes.py -- thermal_sim/blender/baseline.vdb

or, in Blender's Python console / a script:

    import vdb_nodes                 # this file, on sys.path
    vol, surf = vdb_nodes.setup("/path/baseline.vdb")

What it adds (nothing that Blender could not do by hand):

  <name>          the Volume object (File > Import > OpenVDB does the same):
                  every grid of the file (temperature, density, material, ...)
  <name> surface  a mesh object whose Geometry Nodes ("KiTherm VDB surface")
                  read the volume: Get Named Grid "density" -> Grid to Mesh at
                  0.5 (the material's outer surface), then Sample Grid
                  "temperature" (and "heat_flux") at each vertex, stored as
                  the point attributes "temperature" (°C) and "heat_flux"
                  (W/m²); a material ("KiTherm temperature", set by the
                  nodes) colours the surface by temperature between the
                  file's own min and max (a Color Ramp to edit)

The grids are in metres; with the export's "kicad" frame they sit where
KiCad's own 3D export (imported at real scale) puts the board.
"""
from __future__ import annotations

import json
import os
import sys

try:
    import bpy
except ImportError:                 # imported outside Blender (tests read the docs)
    bpy = None

GROUP = "KiTherm VDB surface"


def load_volume(path, name=None):
    """A Volume object reading the .vdb file (all its grids)."""
    name = name or os.path.splitext(os.path.basename(path))[0]
    vol = bpy.data.volumes.new(name)
    vol.filepath = os.path.abspath(path)
    ob = bpy.data.objects.new(name, vol)
    bpy.context.scene.collection.objects.link(ob)
    vol.grids.load()
    return ob


def surface_nodes(vol_ob, threshold=0.5, flux=True, material=None):
    """The node group: the material's surface with "temperature" (and
    "heat_flux") sampled at every vertex, and the given material set on it."""
    ng = bpy.data.node_groups.new(GROUP, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes, ng.links
    out = N.new("NodeGroupOutput")
    info = N.new("GeometryNodeObjectInfo")
    info.inputs["Object"].default_value = vol_ob
    info.transform_space = "RELATIVE"

    def grid(name, dtype):
        g = N.new("GeometryNodeGetNamedGrid")
        g.data_type = dtype
        g.inputs["Name"].default_value = name
        L.new(info.outputs["Geometry"], g.inputs["Volume"])
        return g
    dens = grid("density", "FLOAT")
    mesh = N.new("GeometryNodeGridToMesh")
    mesh.inputs["Threshold"].default_value = threshold
    L.new(dens.outputs["Grid"], mesh.inputs["Grid"])
    pos = N.new("GeometryNodeInputPosition")
    geo = mesh.outputs["Mesh"]
    fields = [("temperature", "FLOAT", "FLOAT")] + ([("heat_flux", "VECTOR", "FLOAT_VECTOR")] if flux else [])
    for name, dtype, adtype in fields:
        g = grid(name, dtype)
        s = N.new("GeometryNodeSampleGrid")
        s.data_type = dtype
        L.new(g.outputs["Grid"], s.inputs["Grid"])
        L.new(pos.outputs["Position"], s.inputs["Position"])
        st = N.new("GeometryNodeStoreNamedAttribute")
        st.data_type = adtype
        st.domain = "POINT"
        st.inputs["Name"].default_value = name
        L.new(geo, st.inputs["Geometry"])
        L.new(s.outputs["Value"], st.inputs["Value"])
        geo = st.outputs["Geometry"]
    if material is not None:
        sm = N.new("GeometryNodeSetMaterial")
        sm.inputs["Material"].default_value = material
        L.new(geo, sm.inputs["Geometry"])
        geo = sm.outputs["Geometry"]
    L.new(geo, out.inputs["Geometry"])
    for i, n in enumerate(N):
        n.location = (220 * (i % 6), -180 * (i // 6))
    return ng


def temperature_material(t_min, t_max, name="KiTherm temperature"):
    """A surface coloured by the "temperature" attribute (inferno, a Color Ramp from t_min to t_max)."""
    m = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):                     # always on (and deprecated) from 5.0
        m.use_nodes = True
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    bsdf = N.get("Principled BSDF")
    attr = N.new("ShaderNodeAttribute")
    attr.attribute_name = "temperature"
    mr = N.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = t_min
    mr.inputs["From Max"].default_value = t_max
    ramp = N.new("ShaderNodeValToRGB")
    els = ramp.color_ramp.elements
    stops = [(0.0, (0.0015, 0.0005, 0.014, 1)), (0.25, (0.106, 0.016, 0.231, 1)), (0.5, (0.548, 0.088, 0.112, 1)),
             (0.75, (0.947, 0.290, 0.031, 1)), (1.0, (0.973, 0.932, 0.433, 1))]          # inferno, linear
    els[0].position, els[0].color = stops[0]
    els[1].position, els[1].color = stops[-1]
    for p, c in stops[1:-1]:
        e = els.new(p)
        e.color = c
    L.new(attr.outputs["Fac"], mr.inputs["Value"])
    L.new(mr.outputs["Result"], ramp.inputs["Fac"])
    L.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.55
    return m


def setup(path, threshold=0.5):
    """Load the file and add the surface object. -> (volume object, surface object)."""
    vol_ob = load_volume(path)
    me = bpy.data.meshes.new(vol_ob.name + " surface")
    surf = bpy.data.objects.new(vol_ob.name + " surface", me)
    bpy.context.scene.collection.objects.link(surf)
    has_flux = any(g.name == "heat_flux" for g in vol_ob.data.grids)
    side = os.path.splitext(path)[0] + ".vdb.json"
    t_rng = (25.0, 100.0)
    if os.path.exists(side):
        with open(side) as f:
            t_rng = tuple(json.load(f)["grids"]["temperature"]["range"])
    mat = temperature_material(*t_rng)
    mod = surf.modifiers.new("KiTherm VDB", "NODES")
    mod.node_group = surface_nodes(vol_ob, threshold, flux=has_flux, material=mat)
    vol_ob.hide_viewport = vol_ob.hide_render = True      # the surface shows it; unhide for a volume render
    return vol_ob, surf


if __name__ == "__main__" and bpy is not None:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if argv and os.path.isfile(argv[0]):
        setup(argv[0])
