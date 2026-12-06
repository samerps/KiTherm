"""The front README's gallery: every image as a 1200 x 675 (16:9) tile, so
they sit in equal rows of two. Each source is fitted whole (no crop) and
the rest filled with its own background colour.

    python docs/images/readme/make_tiles.py
"""
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
W, H = 1200, 675
MARGIN = 0.04                      # of the tile, around images that need padding

TILES = {                          # tile name: source image in docs/images
    "kicad_import": "buck_dcdc_overlay.png",
    "coupling": "bms_c1_coupling_board.png",
    "mesh_air": "mhz_inverter_mesh_air.png",
    "fan": "mhz_inverter_fan_air_temperature.png",
    "still_air": "mhz_inverter_still_air_temperature.png",
    "step_model": "step_model_ic.png",
    "measured": "measured_vs_kitherm.png",
}


def tile(src: Path) -> Image.Image:
    im = Image.open(src).convert("RGB")
    bg = im.getpixel((2, 2))
    if abs(im.width / im.height - W / H) < 0.04:          # already 16:9: resize only
        return im.resize((W, H), Image.LANCZOS)
    s = min(W * (1 - 2 * MARGIN) / im.width, H * (1 - 2 * MARGIN) / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    out = Image.new("RGB", (W, H), bg)
    out.paste(im, ((W - im.width) // 2, (H - im.height) // 2))
    return out


if __name__ == "__main__":
    for name, src in TILES.items():
        tile(SRC / src).save(HERE / f"{name}.png", optimize=True)
        print(name, "<-", src)
