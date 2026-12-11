"""Cinematic orbit render of a blender_prep.py scene with Blender's Cycles (bpy).

    /opt/py311/bin/python docs/videos/tools/blender_render.py scene.npz out_dir
        [--frames 150] [--fps 30] [--az 20,70] [--elev 28] [--dist 1.6] [--target x,y,z]
        [--samples 64] [--noise-threshold 0.1] [--pct 100] [--air-glow 1.2] [--bg 0.012,0.016,0.03]
        [--lens 50] [--fstop 2.8] [--target2 x,y,z] [--reveal 0,60] [--no-air] [--size 1920x1080]

--az, --elev and --dist each take one value or "start,end" (eased over the clip),
so one camera move covers an orbit, a push-in (--dist 1.6,0.9) or a low sweep;
--target2 moves the look-at point too. --fstop turns on depth of field, focused
on the look-at point. --reveal A,B fades the board from cold slate to its
temperature colours (and the air in) between frames A and B: the heat-up shot.

Builds the board (vertex colours: the temperature on the app's scale) and the air
section (emissive, see-through where the air is at the inlet temperature),
lights them, orbits a camera from azimuth --az[0] to --az[1] degrees (eased) at
--elev degrees, renders PNG frames with Cycles on the CPU (denoised), and joins
them into <out_dir>/orbit.mp4 with ffmpeg. Coordinates are model mm; the scene
is built at 0.01 (1 unit = 100 mm) to keep the clip range sensible.
Needs Python 3.11 with the bpy 5.0 wheel (cloud-cad-tools skill).
"""
from __future__ import annotations

import argparse
import math
import subprocess
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

S = 0.01                    # model mm -> scene units


def mesh(name: str, v: np.ndarray, f: np.ndarray, col: np.ndarray):
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(v))
    me.vertices.foreach_set("co", (v * S).astype(np.float32).ravel())
    me.loops.add(f.size)
    me.loops.foreach_set("vertex_index", f.astype(np.int32).ravel())
    me.polygons.add(len(f))
    me.polygons.foreach_set("loop_start", np.arange(0, f.size, 3, dtype=np.int32))
    me.polygons.foreach_set("loop_total", np.full(len(f), 3, np.int32))
    me.update(calc_edges=True)
    me.validate()
    rgba = np.ones((len(v), 4), np.float32)
    rgba[:, :col.shape[1]] = col
    # blender_prep gives sRGB (the app's colours); colour attributes are linear
    c = rgba[:, :3]
    rgba[:, :3] = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    a = me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
    a.data.foreach_set("color", rgba.ravel())
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


COLD = (0.035, 0.045, 0.06, 1.0)        # the unheated board for --reveal (linear)


def board_material():
    m = bpy.data.materials.new("board")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    attr = nt.nodes.new("ShaderNodeVertexColor"); attr.layer_name = "Col"
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"; mix.name = "reveal"
    mix.inputs["Factor"].default_value = 1.0
    mix.inputs["A"].default_value = COLD
    nt.links.new(attr.outputs["Color"], mix.inputs["B"])
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.55
    bsdf.inputs["Specular IOR Level"].default_value = 0.25    # no white glare across the board
    nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
    nt.links.new(mix.outputs["Result"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 0.25      # the colours read as data, not as paint
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m


def air_material(glow: float):
    m = bpy.data.materials.new("air")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    attr = nt.nodes.new("ShaderNodeVertexColor"); attr.layer_name = "Col"
    em = nt.nodes.new("ShaderNodeEmission"); em.inputs["Strength"].default_value = glow
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    fade = nt.nodes.new("ShaderNodeMath"); fade.operation = "MULTIPLY"; fade.name = "reveal"
    fade.inputs[1].default_value = 1.0
    nt.links.new(attr.outputs["Color"], em.inputs["Color"])
    nt.links.new(attr.outputs["Alpha"], fade.inputs[0])
    nt.links.new(fade.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(tr.outputs["BSDF"], mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scene")
    ap.add_argument("out")
    ap.add_argument("--frames", type=int, default=150)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--az", default="20,70")
    ap.add_argument("--elev", default="28")
    ap.add_argument("--dist", default="1.6", help="camera distance in board diagonals")
    ap.add_argument("--target", help="look-at point, model mm (default: the board's centre)")
    ap.add_argument("--target2", help="look-at point at the end of the clip, model mm")
    ap.add_argument("--lens", type=float, default=50)
    ap.add_argument("--fstop", type=float, help="depth of field, focused on the look-at point")
    ap.add_argument("--reveal", help="A,B: fade from cold slate to the temperature colours between frames A and B")
    ap.add_argument("--no-air", action="store_true")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--light", type=float, default=1.0, help="scale all lights (close shots: lower)")
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--noise-threshold", type=float, default=0.1, help="adaptive sampling noise threshold")
    ap.add_argument("--pct", type=int, default=100, help="resolution percentage (tests: 40)")
    ap.add_argument("--air-glow", type=float, default=1.2)
    ap.add_argument("--bg", default="0.012,0.016,0.03")
    ap.add_argument("--still", type=int, help="render only this frame (a test still)")
    ap.add_argument("--obst-alpha", type=float, default=0.35, help="opacity of the obstacle boxes")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    d = np.load(a.scene)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene

    board = mesh("board", d["board_v"], d["board_f"], d["board_c"])
    board.data.materials.append(board_material())
    for p in board.data.polygons:
        p.use_smooth = False
    air = None
    if "air_v" in d and not a.no_air:
        air = mesh("air", d["air_v"], d["air_f"], d["air_c"])
        air.data.materials.append(air_material(a.air_glow))
        air.visible_shadow = False

    if "obst_boxes" in d and len(d["obst_boxes"]):         # parts in the air's way: matte grey boxes
        om = bpy.data.materials.new("obstacle"); om.use_nodes = True
        bs = om.node_tree.nodes["Principled BSDF"]
        # dark and see-through: they block the air, but the air section behind them still shows
        bs.inputs["Base Color"].default_value = (0.05, 0.055, 0.065, 1); bs.inputs["Roughness"].default_value = 0.5
        bs.inputs["Alpha"].default_value = a.obst_alpha
        for k, b in enumerate(d["obst_boxes"]):
            x0, y0, z0, x1, y1, z1 = (float(x) * S for x in b)
            vb = np.array([[x, y, z] for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)], np.float32) / S
            fb = np.array([[0, 2, 3], [0, 3, 1], [4, 5, 7], [4, 7, 6], [0, 1, 5], [0, 5, 4], [2, 6, 7], [2, 7, 3],
                           [0, 4, 6], [0, 6, 2], [1, 3, 7], [1, 7, 5]], np.int32)
            ob = mesh(f"obst{k}", vb, fb, np.full((8, 3), 0.5, np.float32))
            ob.data.materials.append(om)
    v = d["board_v"] * S
    lo, hi = v.min(axis=0), v.max(axis=0)
    centre = Vector(((lo + hi) / 2).tolist())
    if a.target:
        centre = Vector([float(x) * S for x in a.target.split(",")])
    centre2 = Vector([float(x) * S for x in a.target2.split(",")]) if a.target2 else centre
    diag = float(np.linalg.norm(hi - lo))

    # world: a dark gradient so the hot colours read
    bg = [float(x) for x in a.bg.split(",")]
    w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Color"].default_value = (*bg, 1)
    w.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0

    def light(name, kind, loc, energy, size=None, color=(1, 1, 1)):
        ld = bpy.data.lights.new(name, kind); ld.energy = energy; ld.color = color
        if size: ld.size = size
        ob = bpy.data.objects.new(name, ld); sc.collection.objects.link(ob)
        ob.location = loc
        ob.rotation_euler = (centre - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        return ob
    light("key", "AREA", centre + Vector((-0.8, -1.0, 1.4)) * diag, 60 * a.light * diag ** 2, size=diag)
    light("rim", "AREA", centre + Vector((1.2, 1.0, 0.6)) * diag, 60 * a.light * diag ** 2, size=diag * 0.6, color=(0.75, 0.85, 1.0))
    light("fill", "AREA", centre + Vector((0.2, -1.4, 0.3)) * diag, 20 * a.light * diag ** 2, size=diag)

    cam_d = bpy.data.cameras.new("cam"); cam_d.lens = a.lens; cam_d.clip_start = 0.001; cam_d.clip_end = 100
    cam = bpy.data.objects.new("cam", cam_d); sc.collection.objects.link(cam); sc.camera = cam

    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = a.samples
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = a.noise_threshold
    sc.cycles.use_denoising = True
    sc.cycles.denoising_use_gpu = True             # used when Cycles renders on a GPU
    sc.render.use_persistent_data = True           # keep the BVH between frames
    sc.cycles.max_bounces = 6
    sc.cycles.transparent_max_bounces = 16
    sc.render.resolution_x, sc.render.resolution_y = (int(x) for x in a.size.split("x"))
    if a.fstop:
        cam_d.dof.use_dof = True
        cam_d.dof.aperture_fstop = a.fstop
    sc.render.resolution_percentage = a.pct
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "Standard"           # the data colours as they are

    def pair(s):
        v = [float(x) for x in s.split(",")]
        return v[0], v[-1]
    az0, az1 = pair(a.az)
    el0, el1 = pair(a.elev)
    d0, d1 = pair(a.dist)
    rv = pair(a.reveal) if a.reveal else None
    bmix = board.data.materials[0].node_tree.nodes["reveal"]
    amix = air.data.materials[0].node_tree.nodes["reveal"] if air is not None else None
    frames = [a.still] if a.still is not None else range(a.frames)
    for i in frames:
        s = i / max(1, a.frames - 1)
        e = 0.5 - 0.5 * math.cos(math.pi * s)
        az = math.radians(az0 + (az1 - az0) * e)
        el = math.radians(el0 + (el1 - el0) * e)
        R = (d0 + (d1 - d0) * e) * diag
        tgt = centre.lerp(centre2, e)
        if rv:
            r = min(1.0, max(0.0, (i - rv[0]) / max(rv[1] - rv[0], 1)))
            r = r * r * (3 - 2 * r)
            bmix.inputs["Factor"].default_value = r
            if amix is not None:
                amix.inputs[1].default_value = r
        cam.location = tgt + Vector((R * math.cos(el) * math.cos(az), R * math.cos(el) * math.sin(az), R * math.sin(el)))
        cam.rotation_euler = (tgt - cam.location).to_track_quat("-Z", "Y").to_euler()
        if a.fstop:
            cam_d.dof.focus_distance = (tgt - cam.location).length
        sc.render.filepath = str(out / f"f_{i:04d}.png")
        bpy.ops.render.render(write_still=True)
        print(f"frame {i + 1}/{a.frames}", flush=True)
    if a.still is None:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(a.fps), "-i", str(out / "f_%04d.png"),
                        "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "16",
                        "-movflags", "+faststart", str(out / "orbit.mp4")], check=True)
        print(out / "orbit.mp4")


if __name__ == "__main__":
    main()
