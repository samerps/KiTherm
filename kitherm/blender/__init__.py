"""KiTherm View: draw the thermal mesh and temperatures in Blender's 3D
viewport with the GPU (Metal on macOS). Nothing is added to the .blend.

Adapted from the author's earlier Blender mesh viewer for coil EM results:
custom shader with a clip plane, polyline wireframe, section through the
tetrahedra recomputed when the clip empty moves.

Data: <output>/blender/view.npz from
    python -m kitherm blender-export project.thermal.json [--case NAME]

Use it as an add-on (zip this folder, Edit > Preferences > Add-ons >
Install from Disk), or run it directly:
    blender --python kitherm/blender/__init__.py -- path/to/view.npz
The panel is in the 3D view sidebar (N), tab "Thermal". Blender 5.0+.
"""
bl_info = {
    "name": "KiTherm View",
    "author": "kitherm",
    "version": (0, 1, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Thermal",
    "description": "GPU view of a kitherm mesh and temperature field (view.npz)",
    "category": "3D View",
}

import os
import sys

import numpy as np

try:
    import bpy
except ImportError:          # imported outside Blender (tests of view_core only)
    bpy = None

try:
    from . import view_core as vc
except ImportError:          # run as a script: blender --python __init__.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import view_core as vc

CLIP_NAME = "Thermal Clip"
V = {"data": None, "path": None, "batches": {}, "handler": None, "shader": None, "poly": None,
     "cut_key": None, "clip": None, "stats": ""}


# ---------------------------------------------------------------- GPU helpers
def _shader():
    if V["shader"] is None:
        import gpu
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant("MAT4", "viewProj")
        info.push_constant("VEC4", "clipPlane")
        info.push_constant("FLOAT", "opacity")
        info.vertex_in(0, "VEC3", "pos")
        info.vertex_in(1, "VEC4", "color")
        iface = gpu.types.GPUStageInterfaceInfo("kt_iface")
        iface.smooth("VEC4", "vColor")
        iface.smooth("VEC3", "vPos")
        info.vertex_out(iface)
        info.fragment_out(0, "VEC4", "fragColor")
        info.vertex_source("void main() { vColor = color; vPos = pos; gl_Position = viewProj * vec4(pos, 1.0); }")
        info.fragment_source("void main() { if (dot(vec4(vPos, 1.0), clipPlane) > 0.0) discard; "
                             "fragColor = vec4(vColor.rgb, vColor.a * opacity); }")
        V["shader"] = gpu.shader.create_from_info(info)
    return V["shader"]


def _poly():
    if V["poly"] is None:
        import gpu
        V["poly"] = gpu.shader.from_builtin("POLYLINE_SMOOTH_COLOR")   # line width works on Metal
    return V["poly"]


def _batch(pos, col):
    if bpy.app.background or pos is None or not len(pos):
        return None
    from gpu_extras.batch import batch_for_shader
    return batch_for_shader(_shader(), "TRIS", {"pos": pos, "color": col})


def _lines(pts, rgba):
    if bpy.app.background or pts is None or not len(pts):
        return None
    from gpu_extras.batch import batch_for_shader
    col = np.tile(np.array([rgba], np.float32), (len(pts), 1))
    return batch_for_shader(_poly(), "LINES", {"pos": pts, "color": col})


def _clip_segments(pts, plane):
    if plane is None or pts is None or not len(pts):
        return pts
    n, w = np.array(plane[:3]), plane[3]
    d = (pts @ n + w).reshape(-1, 2)
    return pts.reshape(-1, 2, 3)[d.min(1) <= 0].reshape(-1, 3)


def clip_plane():
    ob = bpy.data.objects.get(CLIP_NAME)
    if ob is None:
        return None
    import mathutils
    mw = ob.matrix_world
    n = (mw.to_3x3() @ mathutils.Vector((0, 0, 1))).normalized()
    return np.array(mw.translation), np.array(n)


# ---------------------------------------------------------------- build what is drawn
def rebuild(context, static=True):
    st = context.scene.kt_thermal
    d = V["data"]
    b = V["batches"]
    if d is None:
        V["batches"] = {}
        return
    zs = float(st.z_scale)
    mode = "TEMP" if (st.color_by == "TEMP" and d["has_T"]) else "MATERIAL"
    lo, hi = vc.t_range(d, st.auto_range, st.t_min, st.t_max)
    if st.auto_range:
        st["t_min"], st["t_max"] = lo, hi          # show the data range in the panel
    if static:
        b["surf"] = _batch(*vc.surface(d, mode, lo, hi, zs)) if st.show_surface else None
        V["wire_pts"] = vc.edges(d, zs) if st.show_wire else None
        b["vias"] = _lines(vc.via_lines(d, zs), (0.93, 0.0, 0.55, 1.0)) if st.show_vias else None
        if st.show_layer and len(d["level_names"]):
            pos, col, wire = vc.layer_cut(d, int(st.layer), mode, lo, hi, zs)
            b["layer"] = _batch(pos, col)
            b["layer_wire"] = _lines(wire, (0.05, 0.05, 0.08, 0.8)) if st.show_wire else None
        else:
            b["layer"] = b["layer_wire"] = None
    cp = clip_plane()
    V["clip"] = cp
    plane = None
    if st.show_cut and cp is not None:
        n, p = cp[1], cp[0]
        plane = (float(n[0]), float(n[1]), float(n[2]), float(-n @ p))
    b["wire"] = _lines(_clip_segments(V.get("wire_pts"), plane), (0.05, 0.05, 0.08, 0.6)) \
        if V.get("wire_pts") is not None else None
    if st.show_cut and cp is not None:
        key = (tuple(np.round(cp[0], 6)), tuple(np.round(cp[1], 6)), mode, round(lo, 6), round(hi, 6), zs, st.show_wire)
        if key != V["cut_key"] or static:
            pos, col, wire = vc.cut(d, cp[0], cp[1], mode, lo, hi, zs)
            b["cut"] = _batch(pos, col)
            b["cut_wire"] = _lines(wire, (0.05, 0.05, 0.08, 0.8)) if st.show_wire else None
            V["cut_key"] = key
    else:
        b["cut"] = b["cut_wire"] = None
        V["cut_key"] = None
    V["range"] = (lo, hi, mode)


def draw():
    if V["data"] is None or not V["batches"]:
        return
    import gpu
    ctx = bpy.context
    st = ctx.scene.kt_thermal
    sh = _shader()
    vp = gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix()
    plane = (0.0, 0.0, 0.0, -1.0)
    cp = V["clip"]
    if cp is not None and st.show_cut:
        n, p = cp[1], cp[0]
        plane = (float(n[0]), float(n[1]), float(n[2]), float(-n @ p))
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.depth_mask_set(True)
    gpu.state.blend_set("ALPHA")
    sh.bind()
    sh.uniform_float("viewProj", vp)
    sh.uniform_float("opacity", float(st.opacity))
    if V["batches"].get("surf") is not None:
        sh.uniform_float("clipPlane", plane)
        V["batches"]["surf"].draw(sh)
    sh.uniform_float("clipPlane", (0.0, 0.0, 0.0, -1.0))
    sh.uniform_float("opacity", 1.0)
    for name in ("cut", "layer"):
        if V["batches"].get(name) is not None:
            V["batches"][name].draw(sh)
    lines = [V["batches"].get(n) for n in ("wire", "cut_wire", "layer_wire", "vias") if V["batches"].get(n) is not None]
    if lines:
        ps = _poly()
        ps.bind()
        region = ctx.region
        ps.uniform_float("viewportSize", (float(region.width), float(region.height)))
        ps.uniform_float("lineWidth", float(st.line_width))
        for bt in lines:
            bt.draw(ps)
    gpu.state.blend_set("NONE")
    gpu.state.depth_mask_set(False)
    gpu.state.depth_test_set("NONE")


def _redraw(context):
    for win in context.window_manager.windows:
        for a in win.screen.areas:
            if a.type == "VIEW_3D":
                a.tag_redraw()


def load(context, path):
    V["data"] = vc.load(path)
    V["path"] = path
    V["stats"] = vc.stats(V["data"])
    V["cut_key"] = None
    st = context.scene.kt_thermal
    st.npz_path = path
    if not V["data"]["has_T"]:
        st.color_by = "MATERIAL"
    if V["handler"] is None and not bpy.app.background:
        V["handler"] = bpy.types.SpaceView3D.draw_handler_add(draw, (), "WINDOW", "POST_VIEW")
    rebuild(context)
    _redraw(context)


def clear(context=None):
    if V["handler"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(V["handler"], "WINDOW")
    V.update(data=None, path=None, batches={}, handler=None, cut_key=None, clip=None, stats="", wire_pts=None)
    if context:
        _redraw(context)


def _on_change(self, context):
    if V["data"] is not None:
        rebuild(context)
        _redraw(context)


def _layer_items(self, context):
    d = V["data"]
    if d is None or not len(d.get("level_names", [])):
        return [("0", "(load a mesh)", "")]
    return [(str(i), f"{n} ({t})", "") for i, (n, t) in enumerate(zip(d["level_names"], d["level_types"]))]


if bpy is not None:
    class KT_Props(bpy.types.PropertyGroup):
        npz_path: bpy.props.StringProperty(name="view.npz", subtype="FILE_PATH")
        color_by: bpy.props.EnumProperty(name="Colour", items=[("MATERIAL", "Material", ""), ("TEMP", "Temperature", "")],
                                         default="TEMP", update=_on_change)
        auto_range: bpy.props.BoolProperty(name="Auto range", default=True, update=_on_change)
        t_min: bpy.props.FloatProperty(name="Min °C", default=25.0, update=_on_change)
        t_max: bpy.props.FloatProperty(name="Max °C", default=50.0, update=_on_change)
        z_scale: bpy.props.FloatProperty(name="Thickness ×", default=5.0, min=1.0, max=100.0, update=_on_change)
        show_surface: bpy.props.BoolProperty(name="Surfaces", default=True, update=_on_change)
        show_wire: bpy.props.BoolProperty(name="Mesh edges", default=True, update=_on_change)
        show_vias: bpy.props.BoolProperty(name="Vias", default=True, update=_on_change)
        show_cut: bpy.props.BoolProperty(name="Section plane", default=False, update=_on_change)
        show_layer: bpy.props.BoolProperty(name="Layer cut", default=False, update=_on_change)
        layer: bpy.props.EnumProperty(name="Layer", items=_layer_items, update=_on_change)
        opacity: bpy.props.FloatProperty(name="Opacity", default=1.0, min=0.05, max=1.0, update=_on_change)
        line_width: bpy.props.FloatProperty(name="Line width", default=1.0, min=0.5, max=5.0, update=_on_change)

    class KT_OT_load(bpy.types.Operator):
        bl_idname = "kt_thermal.load"
        bl_label = "Load view.npz"
        bl_description = "Load a kitherm Blender export (<output>/blender/view.npz)"
        filepath: bpy.props.StringProperty(subtype="FILE_PATH")
        filter_glob: bpy.props.StringProperty(default="*.npz", options={"HIDDEN"})

        def invoke(self, context, event):
            context.window_manager.fileselect_add(self)
            return {"RUNNING_MODAL"}

        def execute(self, context):
            if not os.path.isfile(self.filepath):
                self.report({"WARNING"}, f"no file {self.filepath}")
                return {"CANCELLED"}
            load(context, self.filepath)
            return {"FINISHED"}

    class KT_OT_clear(bpy.types.Operator):
        bl_idname = "kt_thermal.clear"
        bl_label = "Hide"

        def execute(self, context):
            clear(context)
            return {"FINISHED"}

    class KT_OT_add_clip(bpy.types.Operator):
        bl_idname = "kt_thermal.add_clip"
        bl_label = "Add section plane"
        bl_description = "Add the 'Thermal Clip' empty: its XY plane cuts the view (move / rotate it)"
        bl_options = {"REGISTER", "UNDO"}

        def execute(self, context):
            ob = bpy.data.objects.get(CLIP_NAME)
            if ob is None:
                ob = bpy.data.objects.new(CLIP_NAME, None)
                ob.empty_display_type = "SINGLE_ARROW"
                ob.empty_display_size = 5.0
                ob.rotation_euler = (1.5708, 0, 0)       # vertical, cutting along x
                context.scene.collection.objects.link(ob)
            context.scene.kt_thermal.show_cut = True
            rebuild(context, static=False)
            _redraw(context)
            return {"FINISHED"}

    class KT_PT_panel(bpy.types.Panel):
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Thermal"
        bl_label = "KiTherm View"

        def draw(self, context):
            st = context.scene.kt_thermal
            lay = self.layout
            row = lay.row(align=True)
            row.operator("kt_thermal.load", icon="FILE_FOLDER")
            row.operator("kt_thermal.clear", text="", icon="X")
            if V["data"] is None:
                lay.label(text="Export with: python -m kitherm blender-export ...")
                return
            lay.label(text=V["stats"])
            col = lay.column(align=True)
            col.prop(st, "color_by", expand=True)
            if st.color_by == "TEMP":
                col.prop(st, "auto_range")
                r = col.row(align=True)
                r.enabled = not st.auto_range
                r.prop(st, "t_min")
                r.prop(st, "t_max")
            lay.prop(st, "z_scale")
            col = lay.column(align=True)
            col.prop(st, "show_surface")
            col.prop(st, "show_wire")
            col.prop(st, "show_vias")
            r = lay.row(align=True)
            r.prop(st, "show_layer")
            r.prop(st, "layer", text="")
            r = lay.row(align=True)
            r.prop(st, "show_cut")
            r.operator("kt_thermal.add_clip", text="", icon="EMPTY_SINGLE_ARROW")
            lay.prop(st, "opacity")
            lay.prop(st, "line_width")

    @bpy.app.handlers.persistent
    def _on_depsgraph(scene, depsgraph):
        if V["data"] is None:
            return
        if any(isinstance(u.id, bpy.types.Object) and u.id.original.name == CLIP_NAME and u.is_updated_transform
               for u in depsgraph.updates):
            rebuild(bpy.context, static=False)

    classes = (KT_Props, KT_OT_load, KT_OT_clear, KT_OT_add_clip, KT_PT_panel)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.kt_thermal = bpy.props.PointerProperty(type=KT_Props)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    clear()
    del bpy.types.Scene.kt_thermal
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__" and bpy is not None:
    # blender --python __init__.py -- path/to/view.npz
    register()
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if argv and os.path.isfile(argv[0]):
        load(bpy.context, argv[0])
