"""Build the promo's Blender shots of the real board, one .blend per shot, ready to render.

    /opt/py311/bin/python docs/videos/tools/blender_scene.py <board.glb> <still.npz> <fan.npz> <out dir>
        [--offset 169.125,-71.4,0] [--toroid 2.875,0.25,13.5]

<board.glb> is `kicad-cli pcb export glb --user-origin 0x0mm` of the board (with its
3D models); <still.npz>/<fan.npz> are blender_prep.py scenes of two solved cases
(board temperatures and an air section). Nothing is solved here.

<out dir> gets hook.blend, reveal.blend, plume.blend, cmp_still.blend, cmp_fan.blend and
hero.blend, each one scene with its own animated camera, frame range and output path, and:
  * the real board (the GLB, model mm -> scene units, centred like the thermal model);
  * a hand-built toroid for a part the board has no 3D model for (--toroid x,y,height);
  * the temperature, painted onto every material from a top-down image of the solved
    board ("KiTherm heat" node group). How much shows is driven by three scene
    properties, keyframed per shot: heat (0..1), wipe (a scan line across the board,
    0..1 of its length, with a hot edge) and radius (heat spreading out from the
    hottest point). heatset picks the still-air (0) or fan (1) temperatures; air_on
    fades the air section in.
Render with render_all.py next to the .blend files (GPU when there is one).
Needs Python 3.11 with the bpy 5.0 wheel (cloud-cad-tools skill).
"""
from __future__ import annotations

import argparse
import math
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blender_render import S, air_material, mesh  # noqa: E402

FPS = 30
SIZE = 2160                                     # square: crops to 16:9, 1:1 and 9:16


# ---------------------------------------------------------------- heat images
def heat_image(npz: Path, name: str, lo, hi, px_per_mm=40) -> bpy.types.Image:
    """The solved board seen from straight above (flat vertex colours), as a packed image."""
    d = np.load(npz)
    sc = bpy.data.scenes.new("bake_" + name)
    ob = mesh("bake_" + name, d["board_v"], d["board_f"], d["board_c"])
    bpy.context.scene.collection.objects.unlink(ob)
    sc.collection.objects.link(ob)
    w, h = hi[0] - lo[0], hi[1] - lo[1]
    cd = bpy.data.cameras.new("bake_cam"); cd.type = "ORTHO"; cd.ortho_scale = max(w, h) * S
    cam = bpy.data.objects.new("bake_cam", cd); sc.collection.objects.link(cam); sc.camera = cam
    cam.location = (0.5 * (lo[0] + hi[0]) * S, 0.5 * (lo[1] + hi[1]) * S, 1.0)
    # flat colours: an emission shader of the vertex colours, Cycles (no GPU drawing needed)
    m = bpy.data.materials.new("bake_flat"); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    vc = nt.nodes.new("ShaderNodeVertexColor"); vc.layer_name = "Col"
    em = nt.nodes.new("ShaderNodeEmission"); o = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(vc.outputs["Color"], em.inputs["Color"]); nt.links.new(em.outputs[0], o.inputs["Surface"])
    ob.data.materials.append(m)
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 4
    sc.cycles.use_denoising = False
    sc.view_settings.view_transform = "Standard"
    sc.render.resolution_x, sc.render.resolution_y = int(w * px_per_mm), int(h * px_per_mm)
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    path = Path(tempfile.mkdtemp()) / f"heat_{name}.png"
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True, scene=sc.name)
    img = bpy.data.images.load(str(path)); img.name = f"heat_{name}"; img.pack()
    bpy.data.objects.remove(ob); bpy.data.objects.remove(cam); bpy.data.scenes.remove(sc)
    return img


def heat_group(img_still, img_fan, lo, hi, hot):
    """Shader group: Base Color in -> Color, Emission Color, Emission Strength out."""
    g = bpy.data.node_groups.new("KiTherm heat", "ShaderNodeTree")
    g.interface.new_socket("Base Color", in_out="INPUT", socket_type="NodeSocketColor")
    st = g.interface.new_socket("Strength", in_out="INPUT", socket_type="NodeSocketFloat")
    st.default_value = 1.0
    g.interface.new_socket("Color", in_out="OUTPUT", socket_type="NodeSocketColor")
    g.interface.new_socket("Emission Color", in_out="OUTPUT", socket_type="NodeSocketColor")
    g.interface.new_socket("Emission Strength", in_out="OUTPUT", socket_type="NodeSocketFloat")
    N, L = g.nodes, g.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")

    def node(kind, **kw):
        n = N.new(kind)
        for k, v in kw.items():
            setattr(n, k, v)
        return n

    def attr(name):
        return node("ShaderNodeAttribute", attribute_type="VIEW_LAYER", attribute_name=name).outputs["Fac"]

    def math_(op, a, b=None, clamp=False):
        n = node("ShaderNodeMath", operation=op, use_clamp=clamp)
        for i, x in enumerate((a, b)):
            if x is None:
                continue
            if isinstance(x, (int, float)):
                n.inputs[i].default_value = x
            else:
                L.new(x, n.inputs[i])
        return n.outputs[0]

    lo_s, size = Vector(lo) * S, (Vector(hi) - Vector(lo)) * S
    pos = node("ShaderNodeNewGeometry").outputs["Position"]
    sub = node("ShaderNodeVectorMath", operation="SUBTRACT"); L.new(pos, sub.inputs[0]); sub.inputs[1].default_value = lo_s
    div = node("ShaderNodeVectorMath", operation="DIVIDE"); L.new(sub.outputs[0], div.inputs[0])
    div.inputs[1].default_value = (size.x, size.y, 1.0)
    uv = div.outputs[0]
    cols = []
    for img in (img_still, img_fan):
        t = node("ShaderNodeTexImage", image=img, extension="EXTEND", interpolation="Linear")
        L.new(uv, t.inputs["Vector"]); cols.append(t.outputs["Color"])
    pick = node("ShaderNodeMix", data_type="RGBA")
    L.new(attr("heatset"), pick.inputs["Factor"]); L.new(cols[0], pick.inputs["A"]); L.new(cols[1], pick.inputs["B"])
    heat_col = pick.outputs["Result"]
    sep = node("ShaderNodeSeparateXYZ"); L.new(uv, sep.inputs[0])
    u = sep.outputs["X"]
    wipe = attr("wipe")
    # scan line: heat behind it (u < wipe), a soft 4 % edge
    wmask = math_("DIVIDE", math_("SUBTRACT", wipe, u), 0.04)
    wmask = math_("MINIMUM", math_("MAXIMUM", wmask, 0.0), 1.0)
    # radial spread from the hottest point (in board lengths)
    hv = node("ShaderNodeVectorMath", operation="SUBTRACT"); L.new(pos, hv.inputs[0]); hv.inputs[1].default_value = Vector(hot) * S
    hl = node("ShaderNodeVectorMath", operation="LENGTH"); L.new(hv.outputs[0], hl.inputs[0])
    dist = math_("DIVIDE", hl.outputs["Value"], size.x)
    rmask = math_("DIVIDE", math_("SUBTRACT", attr("radius"), dist), 0.12)
    rmask = math_("MINIMUM", math_("MAXIMUM", rmask, 0.0), 1.0)
    mask = math_("MULTIPLY", math_("MAXIMUM", wmask, rmask), attr("heat"))
    mix = node("ShaderNodeMix", data_type="RGBA")
    L.new(math_("MULTIPLY", math_("MULTIPLY", mask, 0.85), gi.outputs["Strength"]), mix.inputs["Factor"])
    L.new(gi.outputs["Base Color"], mix.inputs["A"]); L.new(heat_col, mix.inputs["B"])
    L.new(mix.outputs["Result"], go.inputs["Color"])
    # the hot edge of the scan line: a thin bright band while the wipe is on the board
    band = math_("SUBTRACT", 1.0, math_("DIVIDE", math_("ABSOLUTE", math_("SUBTRACT", u, wipe)), 0.006), clamp=True)
    onb = math_("MULTIPLY", math_("GREATER_THAN", wipe, 0.0), math_("LESS_THAN", wipe, 1.0))
    band = math_("MULTIPLY", band, onb)
    ecol = node("ShaderNodeMix", data_type="RGBA")
    L.new(band, ecol.inputs["Factor"]); L.new(heat_col, ecol.inputs["A"])
    ecol.inputs["B"].default_value = (1.0, 0.75, 0.35, 1.0)
    L.new(ecol.outputs["Result"], go.inputs["Emission Color"])
    L.new(math_("ADD", math_("MULTIPLY", math_("MULTIPLY", mask, 0.55), gi.outputs["Strength"]), math_("MULTIPLY", band, 8.0)),
          go.inputs["Emission Strength"])
    return g


def add_heat(mat: bpy.types.Material, group, strength=1.0):
    if mat is None or not mat.use_nodes or mat.get("kitherm_heat"):
        return
    nt = mat.node_tree
    b = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if b is None:
        return
    gn = nt.nodes.new("ShaderNodeGroup"); gn.node_tree = group; gn.location = b.location - Vector((260, 0))
    gn.inputs["Strength"].default_value = strength
    bc = b.inputs["Base Color"]
    if bc.is_linked:
        nt.links.new(bc.links[0].from_socket, gn.inputs["Base Color"])
    else:
        gn.inputs["Base Color"].default_value = bc.default_value
    nt.links.new(gn.outputs["Color"], bc)
    nt.links.new(gn.outputs["Emission Color"], b.inputs["Emission Color"])
    nt.links.new(gn.outputs["Emission Strength"], b.inputs["Emission Strength"])
    mat["kitherm_heat"] = 1


# ---------------------------------------------------------------- the toroid
def toroid(coll, x, y, z0, height, od=28.0, turns=26):
    """A flat toroidal inductor: a painted core and a copper winding (model mm)."""
    rw = 0.55                                    # wire radius
    rm = (height - 2 * rw) / 2 - 0.6             # core tube radius
    R = od / 2 - rm - 2 * rw                     # core ring radius
    cz = z0 + 0.6 + rw * 2 + rm
    bpy.ops.mesh.primitive_torus_add(major_radius=R * S, minor_radius=rm * S, major_segments=128, minor_segments=40,
                                     location=(x * S, y * S, cz * S))
    core = bpy.context.active_object; core.name = "L5 core"
    for p in core.data.polygons:
        p.use_smooth = True
    m = bpy.data.materials.new("toroid core"); m.use_nodes = True
    bs = m.node_tree.nodes["Principled BSDF"]
    bs.inputs["Base Color"].default_value = (0.09, 0.16, 0.10, 1)           # painted powder core
    bs.inputs["Roughness"].default_value = 0.45
    core.data.materials.append(m)
    cu = bpy.data.curves.new("L5 winding", "CURVE"); cu.dimensions = "3D"
    cu.bevel_depth = rw * S; cu.bevel_resolution = 6
    sp = cu.splines.new("POLY")
    n = turns * 48
    t = np.linspace(0, 1, n)
    th = math.radians(20) + t * math.radians(320)
    ph = t * turns * 2 * math.pi
    rr = rm + rw * 1.05
    pts = np.stack([(R + rr * np.cos(ph)) * np.cos(th) + x, (R + rr * np.cos(ph)) * np.sin(th) + y,
                    cz + rr * np.sin(ph)], 1) * S
    # the two leads down to the board
    a, b = pts[0], pts[-1]
    lead0 = [a + (Vector((0, 0, 0)) - Vector((0, 0, (cz - z0) * S * k))).to_tuple() for k in (1.0, 0.5)]
    lead1 = [b + (Vector((0, 0, 0)) - Vector((0, 0, (cz - z0) * S * k))).to_tuple() for k in (0.5, 1.0)]
    allp = [tuple(p) for p in lead0] + [tuple(p) for p in pts] + [tuple(p) for p in lead1]
    sp.points.add(len(allp) - 1)
    for k, p in enumerate(allp):
        sp.points[k].co = (*p, 1.0)
    wire = bpy.data.objects.new("L5 winding", cu)
    wm = bpy.data.materials.new("copper wire"); wm.use_nodes = True
    bs = wm.node_tree.nodes["Principled BSDF"]
    bs.inputs["Base Color"].default_value = (0.93, 0.45, 0.22, 1); bs.inputs["Metallic"].default_value = 1.0
    bs.inputs["Roughness"].default_value = 0.28
    cu.materials.append(wm)
    for o in (core, wire):
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    return core, wire


# ---------------------------------------------------------------- shots
def keyprop(sc, name, keys):
    """keys: [(frame, value), ...] on a scene custom property (read by the heat group)."""
    for f, v in keys:
        sc[name] = float(v)
        sc.keyframe_insert(f'["{name}"]', frame=f)


def ease(s):
    return 0.5 - 0.5 * math.cos(math.pi * min(1.0, max(0.0, s)))


def camera_shot(sc, frames, target, az, elev, dist, diag, lens=50, fstop=None, target2=None):
    """An eased camera move: azimuth/elevation (degrees) and distance (board diagonals) each go
    from start to end; keyed every 6 frames so the curves stay editable."""
    cd = bpy.data.cameras.new(sc.name + "_cam"); cd.lens = lens; cd.clip_start = 0.001; cd.clip_end = 100
    cam = bpy.data.objects.new(sc.name + "_cam", cd); sc.collection.objects.link(cam); sc.camera = cam
    tgt = bpy.data.objects.new(sc.name + "_target", None); sc.collection.objects.link(tgt)
    tgt.empty_display_size = 0.05
    con = cam.constraints.new("TRACK_TO"); con.target = tgt; con.track_axis = "TRACK_NEGATIVE_Z"; con.up_axis = "UP_Y"
    if fstop:
        cd.dof.use_dof = True; cd.dof.aperture_fstop = fstop; cd.dof.focus_object = tgt
    t0, t1 = Vector(target) * S, Vector(target2 or target) * S
    pr = lambda p: p if isinstance(p, (tuple, list)) else (p, p)     # noqa: E731
    (a0, a1), (e0, e1), (d0, d1) = pr(az), pr(elev), pr(dist)
    keys = sorted(set(list(range(1, frames + 1, 6)) + [frames]))
    for f in keys:
        e = ease((f - 1) / max(1, frames - 1))
        a, el, R = math.radians(a0 + (a1 - a0) * e), math.radians(e0 + (e1 - e0) * e), (d0 + (d1 - d0) * e) * diag
        tg = t0.lerp(t1, e)
        tgt.location = tg; tgt.keyframe_insert("location", frame=f)
        cam.location = tg + Vector((R * math.cos(el) * math.cos(a), R * math.cos(el) * math.sin(a), R * math.sin(el)))
        cam.keyframe_insert("location", frame=f)
    return cam


def new_shot(name, frames, shared, world):
    sc = bpy.data.scenes.new(name)
    for c in shared:
        sc.collection.children.link(c)
    sc.world = world
    sc.frame_start, sc.frame_end = 1, frames
    sc.render.fps = FPS
    sc.render.engine = "CYCLES"
    sc.cycles.device = "GPU"                       # falls back to the CPU when no GPU is set up
    # render defaults (KiTherm CLAUDE.md, "Blender renders"): 64 samples, adaptive noise threshold 0.1,
    # denoising on the GPU, Persistent Data
    sc.cycles.samples = 64
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = 0.1
    sc.cycles.use_denoising = True
    sc.cycles.denoising_use_gpu = True
    sc.cycles.max_bounces = 8
    sc.cycles.transparent_max_bounces = 24
    sc.render.use_persistent_data = True          # keep the BVH and textures between frames (faster)
    sc.render.resolution_x = sc.render.resolution_y = SIZE
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.filepath = f"//renders/{name}/f_"
    sc.view_settings.view_transform = "Standard"  # the temperature colours as the app shows them
    for k, v in (("heat", 1.0), ("wipe", 2.0), ("radius", 0.0), ("heatset", 0.0), ("air_on", 0.0)):
        sc[k] = v
    return sc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("glb"); ap.add_argument("still"); ap.add_argument("fan", help="the fan case's scene, or none")
    ap.add_argument("out")
    ap.add_argument("--offset", default="auto", help="GLB mm minus this = thermal model mm (auto: match the "
                    "board outlines' centres)")
    ap.add_argument("--toroid", default="none", help="x,y,height (mm) of a toroid to build (a part with no 3D model)")
    ap.add_argument("--shots", default="hook,reveal,plume,cmp_still,cmp_fan,hero", help="the shots to write")
    ap.add_argument("--hook-target", help="x,y,z (mm) the hook looks at (default: above the hottest point)")
    ap.add_argument("--air-glow", type=float, default=3.0, help="brightness of the air section (plume, wake)")
    ap.add_argument("--mask-alpha", type=float, default=0.35, help="solder mask opacity (the traces show through)")
    ap.add_argument("--dist-scale", type=float, default=1.0, help="all camera distances times this (a smaller board: more)")
    ap.add_argument("--hot", help="x,y,z (mm) the heat spreads from in the hook (default: the hottest point)")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    base = bpy.context.scene; base.name = "build"

    dS = np.load(a.still)
    bv = dS["board_v"]
    lo, hi = bv.min(0), bv.max(0)
    hot = [float(x) for x in a.hot.split(",")] if a.hot else bv[np.argmax(dS["board_c"].sum(1))].tolist()
    diag = float(np.linalg.norm(hi - lo)) * S
    centre = (lo + hi) / 2

    img_s = heat_image(Path(a.still), "still_air", lo, hi)
    has_fan = a.fan != "none"
    img_f = heat_image(Path(a.fan), "fan", lo, hi) if has_fan else img_s
    group = heat_group(img_s, img_f, lo, hi, hot)

    # the real board
    board = bpy.data.collections.new("KiCad board")
    base.collection.children.link(board)
    bpy.context.view_layer.active_layer_collection = bpy.context.view_layer.layer_collection.children["KiCad board"]
    bpy.ops.import_scene.gltf(filepath=str(Path(a.glb).resolve()))
    xf = bpy.data.objects.new("board transform", None); board.objects.link(xf)
    if a.offset == "auto":                      # the PCB body's outline centre onto the thermal board's
        pcb = [o for o in board.objects if o.type == "MESH" and o.data.name.endswith("_PCB")]
        bpy.context.view_layer.update()
        pts = np.array([list(o.matrix_world @ Vector(c)) for o in pcb for c in o.bound_box]) * 1000
        gc = (pts.min(0) + pts.max(0)) / 2
        off = [gc[0] - centre[0], gc[1] - centre[1], 0.0]
        print("GLB offset (mm):", [round(float(v), 3) for v in off])
    else:
        off = [float(x) for x in a.offset.split(",")]
    xf.scale = (1000 * S,) * 3
    xf.location = (-off[0] * S, -off[1] * S, -off[2] * S)
    for o in list(board.objects):
        if o is not xf and o.parent is None:
            o.parent = xf
    bpy.context.view_layer.update()
    if a.toroid != "none":
        tx, ty, th = (float(x) for x in a.toroid.split(","))
        pcb = [o for o in board.objects if o.type == "MESH" and o.data.name.endswith("_PCB")]
        top = max((o.matrix_world @ Vector(c)).z for o in pcb for c in o.bound_box) / S if pcb else 0.0
        toroid(board, tx, ty, top, th)
        bpy.context.view_layer.update()
    # the board's own layers (KiCad GLB names): the mask see-through and painted lightly, the
    # copper a copper tone, so the traces and planes read through the mask, cold or hot
    for o in board.objects:
        if o.type != "MESH":
            continue
        n = o.data.name
        for slot in o.material_slots:
            m = slot.material
            b = m and m.use_nodes and next((x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED"), None)
            if b and not m.get("kitherm_heat"):
                if n.endswith("_soldermask") or "_soldermask." in n:
                    b.inputs["Alpha"].default_value = a.mask_alpha
                    b.inputs["Roughness"].default_value = 0.35
                elif any(n.endswith(k) for k in ("_copper", "_via", "_pad")):
                    b.inputs["Base Color"].default_value = (0.95, 0.55, 0.30, 1)
                    b.inputs["Metallic"].default_value = 1.0
                    b.inputs["Roughness"].default_value = 0.3
            strength = (0.25 if "_soldermask" in n else 0.45 if any(k in n for k in ("_copper", "_via", "_pad"))
                        else 0.3 if "_silkscreen" in n else 1.0)
            add_heat(m, group, strength)

    # lights (shared), aimed at the board centre
    lights = bpy.data.collections.new("lights")
    c = Vector(centre) * S

    def light(name, loc, energy, size, color=(1, 1, 1)):
        ld = bpy.data.lights.new(name, "AREA"); ld.energy = energy; ld.size = size; ld.color = color
        ob = bpy.data.objects.new(name, ld); lights.objects.link(ob)
        ob.location = c + Vector(loc) * diag
        ob.rotation_euler = (c - ob.location).to_track_quat("-Z", "Y").to_euler()
    light("key", (-0.8, -1.0, 1.4), 45 * diag ** 2, diag)
    light("rim", (1.2, 1.0, 0.6), 45 * diag ** 2, diag * 0.6, (0.75, 0.85, 1.0))
    light("fill", (0.2, -1.4, 0.3), 14 * diag ** 2, diag)

    world = bpy.data.worlds.new("KiTherm navy"); world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.012, 0.016, 0.03, 1)

    def air(npz, name):
        d = np.load(npz)
        coll = bpy.data.collections.new(name)
        ob = mesh(name, d["air_v"], d["air_f"], d["air_c"])
        bpy.context.scene.collection.objects.unlink(ob); coll.objects.link(ob)
        m = air_material(a.air_glow); m.name = name
        nt = m.node_tree
        fade = nt.nodes["reveal"]
        at = nt.nodes.new("ShaderNodeAttribute"); at.attribute_type = "VIEW_LAYER"; at.attribute_name = "air_on"
        nt.links.new(at.outputs["Fac"], fade.inputs[1])
        ob.data.materials.append(m); ob.visible_shadow = False
        return coll
    shots = a.shots.split(",")
    has_air = "air_v" in dS.files
    air_s = air(a.still, "air still") if has_air and {"plume", "cmp_still"} & set(shots) else None
    air_f = air(a.fan, "air fan") if has_fan and "cmp_fan" in shots and "air_v" in np.load(a.fan).files else None

    shared = [board, lights]
    cdiag = diag * a.dist_scale                 # camera distances only; the lights keep diag
    ht = [float(x) for x in a.hook_target.split(",")] if a.hook_target else [hot[0], hot[1], hot[2] + 2.0]
    # hook: macro on the hottest part, the heat spreading out from it
    if "hook" in shots:
        sc = new_shot("hook", 135, shared, world)
        camera_shot(sc, 135, ht, (196, 201), (13, 12), (0.66, 0.63), cdiag, lens=65, fstop=2.8)
        keyprop(sc, "wipe", [(1, -1)]); keyprop(sc, "radius", [(10, 0.0), (110, 1.6)])
    # reveal: top-down, the real board wiped to its temperature
    if "reveal" in shots:
        sc = new_shot("reveal", 75, shared, world)
        camera_shot(sc, 75, centre, (270, 282), (72, 64), (1.35, 1.15), cdiag)
        keyprop(sc, "wipe", [(8, -0.05), (52, 1.05)])
    # plume: still air rising off the parts
    if "plume" in shots and air_s:
        sc = new_shot("plume", 75, shared + [air_s], world)
        camera_shot(sc, 75, (-5, 0, 12), (190, 215), 14, 1.15, cdiag, fstop=4)
        keyprop(sc, "air_on", [(1, 1)])
    # the still-air / 1 m/s comparison: the same camera, two cases
    for name, coll, hs in (("cmp_still", air_s, 0.0), ("cmp_fan", air_f, 1.0)):
        if name in shots and (coll or name == "cmp_still"):   # still air may have no air section (h on the faces)
            sc = new_shot(name, 75, shared + ([coll] if coll else []), world)
            camera_shot(sc, 75, (centre[0] + 9, centre[1], 4), (262, 274), (20, 17), 1.35, cdiag, fstop=4)
            keyprop(sc, "air_on", [(1, 1)]); keyprop(sc, "heatset", [(1, hs)])
    # hero: the wide orbit for the end card
    if "hero" in shots:
        sc = new_shot("hero", 195, shared, world)
        camera_shot(sc, 195, centre, (120, 175), (30, 22), (1.25, 1.05), cdiag, lens=50)
        keyprop(sc, "heat", [(1, 0.75)])           # keep some of the real board showing

    bpy.data.scenes.remove(base)
    # one file per shot: a file's own (only) scene is the one Blender animates in the
    # background, and one shot per file is simple to open, tweak and render
    out = Path(a.out).resolve(); out.mkdir(parents=True, exist_ok=True)
    bpy.ops.file.pack_all()
    full = out / "_all.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(full), compress=True)
    names = [s.name for s in bpy.data.scenes]
    for name in names:
        bpy.ops.wm.open_mainfile(filepath=str(full))
        for s in list(bpy.data.scenes):
            if s.name != name:
                bpy.data.scenes.remove(s)
        bpy.data.orphans_purge(do_recursive=True)
        f = out / f"{name}.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(f), compress=True)
        print(f, f"{f.stat().st_size / 1e6:.1f} MB")
    full.unlink()


if __name__ == "__main__":
    main()
