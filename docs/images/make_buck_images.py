"""The README's buck DC-DC pictures: the board as KiCad renders it and its
solved top-surface temperature, aligned pixel for pixel.

    kitherm run examples/buck_dcdc/buck_dcdc.thermal.json        # the solved field
    kicad-cli pcb render --side top --quality high --width 2400 --height 1800 \
        --background transparent -o <dir>/top.png examples/buck_dcdc/buck_dcdc.kicad_pcb
    python docs/images/make_buck_images.py <dir>

<dir> holds top.png (KiCad 9 or later, with the KiCad 3D library: point
KICAD10_3DMODEL_DIR at it). Writes docs/images/buck_dcdc_board_temperature.png
(the board | its temperature | the two laid over each other, one colour bar,
and each heat source's Tmax)
and docs/images/buck_dcdc_overlay.png (the temperature over the board).
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from kitherm import kicad  # noqa: E402
from kitherm.results import read_vtu  # noqa: E402

HERE = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
OUT = ROOT / "docs" / "images"
EX = ROOT / "examples" / "buck_dcdc"
SIM = EX / "thermal_sim"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONTB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(px, bold=False):
    try:
        return ImageFont.truetype(FONTB if bold else FONT, px)
    except OSError:
        return ImageFont.load_default()


board = kicad.load_board(EX / "buck_dcdc.kicad_pcb")
pts = np.array([p for poly in board.outline for p in poly])
bx0, by0 = pts.min(0)
bx1, by1 = pts.max(0)
frame = json.loads((SIM / "model.json").read_text())["frame"]
res = json.loads((SIM / "baseline" / "results.json").read_text())


def board_rect(rgba):
    """Pixel rectangle of the board in a top render: the mostly opaque rows /
    columns (soft shadows around it are faint)."""
    a = np.asarray(rgba.getchannel("A")) > 200
    cols = np.where(a.mean(0) > 0.5)[0]
    rows = np.where(a.mean(1) > 0.5)[0]
    return cols[0], rows[0], cols[-1] + 1, rows[-1] + 1


top = Image.open(HERE / "top.png").convert("RGBA")
x0p, y0p, x1p, y1p = board_rect(top)
render = top.crop((x0p, y0p, x1p, y1p))
W, H = render.size
flat = Image.new("RGBA", render.size, (255, 255, 255, 255))
flat.alpha_composite(render)
render = flat.convert("RGB")
print("board in render", (x0p, y0p, x1p, y1p), "size", render.size)


def to_px(xb, yb):
    return (xb - bx0) / (bx1 - bx0) * W, (yb - by0) / (by1 - by0) * H


# ---- the top-surface temperature, drawn on the same pixel grid
import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.tri import Triangulation  # noqa: E402

X, T, g, temp, loads, tri, tri_g = read_vtu(SIM / "baseline" / "mesh" / "case_t0001.vtu")
tc = temp - 273.15 if temp.max() > 200 else temp
xb = X[:, 0] + frame["cx"]
yb = frame["cy"] - X[:, 1]
P = X[tri]
n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
up = n[:, 2] / np.maximum(np.linalg.norm(n, axis=1), 1e-30)
keep = np.abs(up) > 0.5                                   # faces looking up or down: the tops are drawn last
zc = P[:, :, 2].mean(1)
order = np.argsort(zc[keep])                              # painter's order: the highest faces on top
faces = tri[keep][order]
vmin, vmax = float(tc.min()), float(tc.max())
CMAP = "inferno"
fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
ax = fig.add_axes([0, 0, 1, 1])
ax.tripcolor(Triangulation(xb, yb, faces), tc, shading="gouraud", cmap=CMAP, vmin=vmin, vmax=vmax, rasterized=True)
ax.set_xlim(bx0, bx1)
ax.set_ylim(by1, by0)
ax.axis("off")
fig.savefig(HERE / "_thermal.png", dpi=100, transparent=True)
plt.close(fig)
thermal = Image.open(HERE / "_thermal.png").convert("RGB").resize(render.size)

# colour bar
fig = plt.figure(figsize=(1.25, H / 100), dpi=100)
cax = fig.add_axes([0.18, 0.06, 0.22, 0.86])
cb = fig.colorbar(plt.cm.ScalarMappable(norm=plt.Normalize(vmin, vmax), cmap=CMAP), cax=cax)
cb.outline.set_visible(False)
cb.ax.tick_params(labelsize=22, length=0, pad=8, colors="#344054")
cb.set_ticks([round(vmin), 50, 60, 70, 80, round(vmax)])
fig.text(0.18, 0.955, "°C", fontsize=24, color="#344054")
fig.savefig(HERE / "_cbar.png", dpi=100, transparent=True)
plt.close(fig)
cbar = Image.open(HERE / "_cbar.png").convert("RGBA")

# hot-spot labels: each heat source's Tmax at its footprint
labels = []
fps = {f.ref: f for f in board.footprints}
for s in res["sources"]:
    f = fps.get(s["ref"])
    if f:
        labels.append((s["ref"], s["T_max_C"], s["power_W"], to_px(f.x, f.y)))


def draw_labels(img, scale=1.0, dark=False):
    d = ImageDraw.Draw(img, "RGBA")
    fb, fs = font(int(30 * scale), True), font(int(24 * scale))
    for ref, tmax, pw, (px, py) in labels:
        t1, t2 = f"{ref}  {tmax:.0f} °C", f"{pw:g} W"
        w = max(d.textlength(t1, font=fb), d.textlength(t2, font=fs)) + 24 * scale
        h = 74 * scale
        bx, by = px - w / 2, py - h / 2
        d.rounded_rectangle([bx, by, bx + w, by + h], radius=10 * scale, fill=(255, 255, 255, 225),
                            outline=(16, 24, 40, 60), width=max(1, int(2 * scale)))
        d.text((bx + 12 * scale, by + 8 * scale), t1, font=fb, fill=(16, 24, 40))
        d.text((bx + 12 * scale, by + 42 * scale), t2, font=fs, fill=(71, 84, 103))
    return img


def card(img, pad=48, bg=(255, 255, 255)):
    out = Image.new("RGB", (img.width + 2 * pad, img.height + 2 * pad), bg)
    out.paste(img, (pad, pad))
    return out


def shadowed(img, pad=60, radius=18, bg=(246, 247, 249)):
    """img on a soft drop shadow with rounded corners."""
    W2, H2 = img.width + 2 * pad, img.height + 2 * pad
    out = Image.new("RGB", (W2, H2), bg)
    sh = Image.new("L", (W2, H2), 0)
    ImageDraw.Draw(sh).rounded_rectangle([pad, pad + 10, pad + img.width, pad + img.height + 10], radius, fill=110)
    sh = sh.filter(ImageFilter.GaussianBlur(22))
    out.paste(Image.new("RGB", (W2, H2), (16, 24, 40)), (0, 0), sh)
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius, fill=255)
    out.paste(img, (pad, pad), m)
    return out


def caption_strip(width, left, right, h=90, bg=(246, 247, 249)):
    s = Image.new("RGB", (width, h), bg)
    d = ImageDraw.Draw(s)
    d.text((60, 26), left, font=font(32, True), fill=(16, 24, 40))
    if right:
        tw = d.textlength(right, font=font(28))
        d.text((width - 60 - tw, 30), right, font=font(28), fill=(71, 84, 103))
    return s


# the temperature laid over the render, stronger where hotter
tn = np.asarray(thermal.convert("L"), dtype=float) / 255.0
alpha = np.clip(0.35 + 0.5 * tn, 0, 0.85)
ov_plain = Image.fromarray((np.asarray(render, dtype=float) * (1 - alpha[..., None])
                            + np.asarray(thermal, dtype=float) * alpha[..., None]).astype(np.uint8))

# 1. three in a row: the board | its temperature | the two laid over each other,
# one colour bar; labels large enough to read at README width
gap, head = 60, 96
LS = 1.7                                                    # label scale
sb = Image.new("RGB", (W * 3 + 2 * gap + cbar.width, H + head), (246, 247, 249))
d3 = ImageDraw.Draw(sb)
for k, (img, title) in enumerate([(render, "The board (KiCad render)"),
                                  (draw_labels(thermal.copy(), LS), "Its temperature (KiTherm)"),
                                  (draw_labels(ov_plain.copy(), LS), "Both, laid over each other")]):
    x = k * (W + gap)
    sb.paste(img, (x, head))
    d3.text((x + 4, 22), title, font=font(52, True), fill=(52, 64, 84))
sb.paste(cbar.resize((round(cbar.width * 1.3), round(cbar.height * 1.0))), (3 * W + 2 * gap - 10, head),
         cbar.resize((round(cbar.width * 1.3), round(cbar.height * 1.0))))
sb = shadowed(sb, pad=50, radius=0)
cap = caption_strip(sb.width, "", "", h=10)
full = Image.new("RGB", (sb.width, sb.height + cap.height), (246, 247, 249))
full.paste(cap, (0, 0))
full.paste(sb, (0, cap.height))
full.thumbnail((2400, 99999), Image.LANCZOS)
full.save(OUT / "buck_dcdc_board_temperature.png", optimize=True)

# 2. the overlay alone (the example's README)
ov = draw_labels(ov_plain.copy(), 0.9)
op = Image.new("RGB", (W + cbar.width + 20, H), (246, 247, 249))
op.paste(ov, (0, 0))
op.paste(cbar, (W + 20, 0), cbar)
op = shadowed(op, pad=50, radius=0)
op.thumbnail((1400, 99999), Image.LANCZOS)
op.save(OUT / "buck_dcdc_overlay.png", optimize=True)

for f in ("_thermal.png", "_cbar.png"):
    (HERE / f).unlink()
print("wrote buck_dcdc_board_temperature.png and buck_dcdc_overlay.png; T", round(vmin, 1), "to", round(vmax, 1), "C")
