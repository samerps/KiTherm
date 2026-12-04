"""Render the KiTherm promo shots (the .blend files made by blender_scene.py).

All six, one after another (run from the folder with the .blend files):

    blender -b -P render_all.py

One shot:

    blender -b hero.blend -P render_all.py

Each shot renders to renders/<shot>/f_0001.png ... next to the .blend files (frames
already there are skipped, so a stopped run picks up where it left off), then is
joined into renders/<shot>.mp4 with Blender's own FFmpeg. Upload the mp4s.

Options (after "--", e.g. blender -b -P render_all.py -- --samples 64):
  --only NAME[,NAME]    with no .blend given: only these shots
  --device GPU|CPU      GPU (default) picks OptiX, CUDA, HIP, Metal or oneAPI, whichever works;
                        falls back to the CPU when there is none
  --samples N           Cycles samples (default 64)
  --noise-threshold T   adaptive sampling noise threshold (default 0.1)
  --pct N               resolution percentage (default 100 = 2160x2160)
  --frames A-B          only these frames (e.g. 1-1 for a test still); no mp4
  --out DIR             render folder (default: renders/ next to the .blend files)
  --no-mp4              keep the PNG frames only
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import bpy

ORDER = ["hook", "reveal", "plume", "cmp_still", "cmp_fan", "hero"]
HERE = Path(__file__).resolve().parent


def use_gpu(want: str) -> str:
    if want.upper() == "CPU":
        return "CPU"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
        try:
            prefs.compute_device_type = kind
        except TypeError:
            continue
        prefs.get_devices()
        devs = [d for d in prefs.devices if d.type == kind]
        if devs:
            for d in prefs.devices:
                d.use = d.type == kind
            print(f"GPU: {kind}: {', '.join(d.name for d in devs)}")
            return "GPU"
    print("no GPU found: rendering on the CPU")
    return "CPU"


def encode(sc, frames_dir: Path, out: Path):
    """Join the PNG frames into an H.264 mp4 with Blender's FFmpeg (a throwaway VSE scene)."""
    files = sorted(frames_dir.glob("f_*.png"))
    if not files:
        return
    enc = bpy.data.scenes.new("encode")
    enc.render.resolution_x, enc.render.resolution_y = sc.render.resolution_x, sc.render.resolution_y
    enc.render.resolution_percentage = sc.render.resolution_percentage
    enc.render.fps = sc.render.fps
    ed = enc.sequence_editor_create()
    coll = ed.strips if hasattr(ed, "strips") else ed.sequences
    strip = coll.new_image("frames", str(files[0]), channel=1, frame_start=1)
    for f in files[1:]:
        strip.elements.append(f.name)
    enc.frame_start, enc.frame_end = 1, len(files)
    r = enc.render
    if hasattr(r.image_settings, "media_type"):          # Blender 5: video is its own media type
        r.image_settings.media_type = "VIDEO"
    r.image_settings.file_format = "FFMPEG"
    r.ffmpeg.format = "MPEG4"
    r.ffmpeg.codec = "H264"
    r.ffmpeg.constant_rate_factor = "PERC_LOSSLESS"
    r.ffmpeg.ffmpeg_preset = "GOOD"
    r.filepath = str(out)
    r.use_file_extension = False
    bpy.ops.render.render(animation=True, scene=enc.name)
    bpy.data.scenes.remove(enc)
    print("wrote", out)


def render_open_file(a):
    sc = bpy.context.scene
    name = Path(bpy.data.filepath).stem
    sc.cycles.device = use_gpu(a.device)
    # render defaults: 64 samples, adaptive noise threshold 0.1, denoising (on the GPU when there is one)
    sc.cycles.samples = a.samples
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = a.noise_threshold
    sc.cycles.use_denoising = True
    sc.cycles.denoising_use_gpu = sc.cycles.device == "GPU"
    if a.pct:
        sc.render.resolution_percentage = a.pct
    root = Path(a.out) if a.out else Path(bpy.path.abspath("//renders"))
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    sc.render.use_persistent_data = True             # keep the BVH and textures between frames (faster)
    f0, f1 = sc.frame_start, sc.frame_end
    if a.frames:
        f0, f1 = (int(x) for x in a.frames.split("-"))
    for f in range(f0, f1 + 1):
        path = d / f"f_{f:04d}.png"
        if path.exists() and path.stat().st_size > 0:
            continue
        sc.frame_set(f)
        sc.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        print(f"{name}: frame {f}/{f1}", flush=True)
    if not a.no_mp4 and not a.frames:
        encode(sc, d, root / f"{name}.mp4")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="render_all.py")
    ap.add_argument("--only")
    ap.add_argument("--device", default="GPU")
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--noise-threshold", type=float, default=0.1)
    ap.add_argument("--pct", type=int)
    ap.add_argument("--frames")
    ap.add_argument("--no-mp4", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if bpy.data.filepath:                       # a .blend is open: render that shot
        render_open_file(a)
        return
    # no file: render every shot next to this script, each in its own Blender
    names = a.only.split(",") if a.only else ORDER
    for name in names:
        f = HERE / f"{name}.blend"
        if not f.exists():
            print("missing", f)
            continue
        print(f"=== {name}", flush=True)
        subprocess.run([bpy.app.binary_path, "-b", str(f), "-P", str(Path(__file__).resolve()), "--", *argv],
                       check=True)


main()
