"""Crops for the spot, from grab_cards.js's 2x card shots:  python crop.py <assets dir>"""
import sys
from pathlib import Path
from PIL import Image
a = Path(sys.argv[1])
Image.open(a / "vias.png").crop((40, 590, 1380, 1300)).save(a / "vias_crop.png")       # the 3D stack and its labels
Image.open(a / "surfaces_full.png").crop((0, 0, 1652, 890)).save(a / "surfaces.png")   # the diagram and the first two rows
# the 3D orbit captures from grab_3d.js: drop the controls under the view
for name, box in [("board3d", (60, 140, 1600, 1560)), ("res3d", (40, 330, 1652, 1640))]:
    (a / f"{name}_c").mkdir(exist_ok=True)
    for f in sorted((a / name).glob("f_*.jpg")):
        Image.open(f).crop(box).save(a / f"{name}_c" / f.name, quality=92)
