"""Make the picture cards of the documentation's home page (manual/index.md).

    python manual/tools/make_cards.py

Each card is a 16:9 crop of an image already in the repository, 640 x 360,
saved as JPEG in manual/assets/cards/. A crop box is given as fractions of
the source (left, top, right, bottom); without one, the middle 16:9 is used.
"""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "manual" / "assets" / "cards"
W, H = 640, 360

CARDS = {
    # card name: (source, crop box or None)
    "board":      ("docs/images/readme/kicad_import.png", None),
    "sources":    ("docs/images/ui/sources_pick.png", (0.0, 0.25, 1.0, 0.75)),
    "parts":      ("docs/images/step_model_ic.png", (0.0, 0.17, 0.5, 0.93)),
    "materials":  ("docs/images/pcb_stackup_exploded.png", (0.05, 0.02, 1.0, 0.98)),
    "vias":       ("docs/images/u1_section.png", (0.25, 0.05, 0.85, 0.95)),
    "bcs":        ("docs/images/readme/still_air.png", None),
    "mesh":       ("docs/images/buck_dcdc_mesh.png", (0.0, 0.1, 1.0, 0.9)),
    "solve":      ("docs/images/mhz_inverter_fan_air_temperature.png", (0.1, 0.1, 0.9, 0.9)),
    "results":    ("docs/images/ui/results_3d.png", (0.0, 0.1, 1.0, 0.9)),
    "voxel":      ("docs/images/readme/mesh_vs_voxel_temperature.webp", (0.6, 0.22, 0.89, 0.72)),
    "examples":   ("docs/images/buck_dcdc_overlay.png", (0.0, 0.45, 1.0, 0.9)),
    "studies":    ("docs/images/readme/measured.png", None),
    "reference":  ("docs/images/readme/coupling.png", (0.0, 0.12, 0.55, 0.72)),
    "background": ("docs/images/kitherm_summary.png", (0.3, 0.3, 0.7, 0.7)),
}


def card(src: Path, box):
    im = Image.open(src).convert("RGB")
    if box:
        w, h = im.size
        im = im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
    w, h = im.size                       # then the largest 16:9 in the middle
    if w / h > W / H:
        nw = int(h * W / H)
        im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w * H / W)
        im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    return im.resize((W, H), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (src, box) in CARDS.items():
        card(ROOT / src, box).save(OUT / f"{name}.jpg", quality=84, optimize=True, progressive=True)
        print(name)
