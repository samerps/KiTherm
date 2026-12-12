"""Preview pictures of the slide decks in docs/decks.json.

    python manual/tools/deck_thumbs.py          # only missing ones
    python manual/tools/deck_thumbs.py --all    # every deck again

Writes docs/deck_thumbs/<id>.jpg, 480 px wide (the tool's Case studies page
and the documentation site show it): the most pictorial of the deck's first
slides (title slides are text only), or the slide set in PAGE. Needs
pdftoppm (poppler-utils), NumPy and Pillow.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "deck_thumbs"
WIDTH = 480
FIRST, LAST = 2, 10        # slides searched for a picture
PAGE: dict[str, int] = {}  # deck id -> slide, where the automatic choice is poor


def pictorial(im: Image.Image) -> float:
    """How much of a slide is picture: the share of pixels that are
    neither near-white background nor grey text, weighted by colour."""
    a = np.asarray(im.convert("RGB").resize((160, 90)), dtype=float)
    sat = a.max(axis=2) - a.min(axis=2)
    light = a.mean(axis=2)
    return float(((sat > 40) | ((light < 200) & (light > 30))).mean() + (sat > 40).mean())


def main() -> None:
    redo = "--all" in sys.argv
    OUT.mkdir(exist_ok=True)
    decks = json.loads((ROOT / "docs" / "decks.json").read_text(encoding="utf-8"))["decks"]
    for d in decks:
        dst = OUT / f"{d['id']}.jpg"
        pdf = ROOT / d["file"]
        if (dst.exists() and not redo) or not pdf.is_file():
            continue
        with tempfile.TemporaryDirectory() as tmp:
            info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
            n = int(re.search(r"^Pages:\s+(\d+)", info, re.M).group(1))
            first, last = (PAGE[d["id"]],) * 2 if d["id"] in PAGE else (min(FIRST, n), min(LAST, n))
            subprocess.run(["pdftoppm", "-q", "-f", str(first), "-l", str(last), "-png",
                            "-scale-to-x", str(WIDTH * 2), "-scale-to-y", "-1", str(pdf), f"{tmp}/p"],
                           check=True)
            pngs = sorted(Path(tmp).glob("p*.png"))
            im = max((Image.open(f).convert("RGB") for f in pngs), key=pictorial)
            im = im.resize((WIDTH, round(im.height * WIDTH / im.width)), Image.LANCZOS)
            im.save(dst, quality=82, optimize=True, progressive=True)
        print(f"{dst.relative_to(ROOT)}  {dst.stat().st_size // 1024} KB")
    known = {f"{d['id']}.jpg" for d in decks}
    for f in OUT.glob("*.jpg"):
        if f.name not in known:
            print(f"not in decks.json (delete?): {f.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
