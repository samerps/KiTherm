"""Video thumbnails (YouTube 1280x720 and a square 1080x1080) from a frame of a Blender shot.

    python docs/videos/tools/make_thumbnail.py <frame.png> <out.png> [--line "..."] [--sub "..."] [--square] [--plume]

The frame (a render on the brand navy) sits on the right with a warm glow behind it; the KiTherm
wordmark, a heat-gradient headline and a smaller line go on the left (above it in the square one).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brand as B  # noqa: E402


def text(draw_img: Image.Image, xy, s, font, fill, shadow=True):
    d = ImageDraw.Draw(draw_img)
    if shadow:
        sh = Image.new("RGBA", draw_img.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((xy[0] + 3, xy[1] + 4), s, font=font, fill=(0, 0, 0, 200))
        draw_img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
    if fill == "heat":
        l, t, r, b = font.getbbox(s)
        m = Image.new("L", (r - l + 4, b - t + 4), 0)
        ImageDraw.Draw(m).text((2 - l, 2 - t), s, font=font, fill=255)
        g = B.gradient(m.width, m.height).convert("RGBA"); g.putalpha(m)
        draw_img.alpha_composite(g, (int(xy[0] + l - 2), int(xy[1] + t - 2)))
    else:
        d.text(xy, s, font=font, fill=fill)


def build(frame: Path, W: int, H: int, line: str, sub: str, plume: bool = False,
          hot=(0.50, 0.66), plume_gain=0.95) -> Image.Image:
    bg = Image.new("RGBA", (W, H), (*B.NAVY, 255))
    # a soft warm glow where the board sits
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    square = W == H
    cx, cy = (0.5 * W, 0.66 * H) if square else (0.70 * W, 0.55 * H)
    r = np.hypot((x - cx) / (0.55 * W), (y - cy) / (0.6 * H))
    glow = np.clip(1 - r, 0, 1) ** 2
    col = np.array([*B.NAVY], np.float32) * (1 - glow[..., None] * 0.6) + np.array([120, 40, 60], np.float32) * glow[..., None] * 0.6
    bg = Image.fromarray(col.astype(np.uint8)).convert("RGBA")
    im = Image.open(frame).convert("RGB")
    im = ImageEnhance.Brightness(im).enhance(1.25)
    im = ImageEnhance.Contrast(im).enhance(1.1)
    # the board's own navy blends into the background: key it out softly by darkness
    a = np.asarray(im).astype(np.float32)
    lum = a.mean(axis=2)
    alpha = np.clip((lum - 32) / 30, 0, 1)
    rgba = np.dstack([a, alpha * 255]).astype(np.uint8)
    board = Image.fromarray(rgba, "RGBA")
    s = int((0.62 if square else (0.95 if not plume else 0.80)) * H)   # room above for the plume
    board = board.resize((s, s), Image.LANCZOS)
    bx = (W - s) // 2 if square else int(W - s * 0.98)
    by = int(H - s * 0.9) if square else ((H - s) // 2 if not plume else int(H - s * 1.02))
    bg.alpha_composite(board, (bx, by))
    if plume:
        # B's rising air: a buoyant plume off the hot spot, in the colours of the still-air render
        # (warm at the base, magenta, then indigo as it cools), laid over the board in light (screen)
        hx, hy = bx + int(s * hot[0]), by + int(s * hot[1])
        yy, xx = np.mgrid[0:hy, 0:W].astype(np.float32)
        t = 1 - yy / max(hy, 1)                         # 0 at the hot spot, 1 at the top edge
        rng = np.random.default_rng(3)
        wob = np.convolve(rng.normal(0, 1, hy + 200), np.ones(120) / 120, "same")[100:100 + hy]
        cxs = hx + 40 * wob[:, None] * t                # a slight sway as it rises
        sig = 0.022 * W + 0.09 * W * t ** 1.2
        k = np.exp(-0.5 * ((xx - cxs) / sig) ** 2)
        amp = (0.25 + 0.75 * np.clip(t / 0.08, 0, 1)) * (1 - 0.55 * t)   # soft base, fades upward
        k *= amp * plume_gain
        stops = np.array([[255, 160, 70], [235, 70, 150], [120, 50, 190], [60, 40, 150]], np.float32)
        u = np.clip(t * 3, 0, 2.999); i = u.astype(int); f = (u - i)[..., None]
        colr = stops[i] * (1 - f) + stops[i + 1] * f
        add = np.clip(colr * k[..., None], 0, 255)
        base = np.asarray(bg).astype(np.float32)
        reg = base[:hy, :, :3]
        base[:hy, :, :3] = 255 - (255 - reg) * (255 - add) / 255
        bg = Image.fromarray(base.astype(np.uint8), "RGBA")
    # the type
    pad = int(0.055 * W)
    wm = B.wordmark(int(H * (0.11 if square else 0.13)))
    tx, ty = (pad, int(0.07 * H)) if square else (pad, int(0.20 * H))
    if square:
        tx = (W - wm.width) // 2
    bg.alpha_composite(wm, (tx, ty))
    f1 = ImageFont.truetype(B.F_BLACK, int(H * (0.072 if square else 0.088)))
    f2 = ImageFont.truetype(B.F_SEMI, int(H * (0.040 if square else 0.046)))
    y1 = ty + wm.height + int(0.04 * H)
    lines = line.split("\n")
    for k, ln in enumerate(lines):
        w = f1.getlength(ln)
        x0 = (W - w) / 2 if square else tx
        text(bg, (x0, y1 + k * f1.size * 1.08), ln, f1, "heat" if k == 0 else B.WHITE)
    y2 = y1 + len(lines) * f1.size * 1.08 + int(0.025 * H)
    w2 = f2.getlength(sub)
    text(bg, ((W - w2) / 2 if square else tx, y2), sub, f2, B.AMBER)
    return bg.convert("RGB")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("frame"); ap.add_argument("out")
    ap.add_argument("--line", default="PCB thermal\nsimulation")
    ap.add_argument("--sub", default="Free & open source · for KiCad")
    ap.add_argument("--square", action="store_true")
    ap.add_argument("--plume", action="store_true", help="the still-air plume rising off the board's hot spot")
    a = ap.parse_args(argv)
    W, H = (1080, 1080) if a.square else (1280, 720)
    build(Path(a.frame), W, H, a.line.replace("\\n", "\n"), a.sub, a.plume).save(a.out)
    print(a.out)


if __name__ == "__main__":
    main()
