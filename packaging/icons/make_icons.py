"""icon-1024.png -> kitherm.icns (macOS) and kitherm.ico (Windows), with Pillow."""
from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
im = Image.open(HERE / "icon-1024.png").convert("RGBA")
im.save(HERE / "kitherm.icns")
# Windows: the white square fills the icon (no macOS margin)
sq = im.crop((100, 100, 924, 924))
sq.save(HERE / "kitherm.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("ok")
