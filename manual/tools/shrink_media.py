"""Shrink pictures and slide decks before they are committed.

    python manual/tools/shrink_media.py                  # new or changed files (against main)
    python manual/tools/shrink_media.py a.png deck.pdf   # these files
    python manual/tools/shrink_media.py --quantise shot.png      # screenshots, renders, charts
    python manual/tools/shrink_media.py --jpeg deck.pdf          # photos in a deck as JPEG
    python manual/tools/shrink_media.py --check          # only report what it would save

Needs: uv pip install pyoxipng imagequant pikepdf pillow

- PNG: lossless by default (oxipng; metadata that doesn't change the picture
  dropped). Temperature maps and other colour-map plots stay lossless
  (manual/contributing/writing-docs.md: quantised PNGs band).
  --quantise: 256 colours with dithering (libimagequant, quality 70-95), for
  screenshots, renders and charts; typically a third of the size.
- PDF: streams recompressed and object streams packed (lossless).
  --jpeg: opaque photos in it (over 60 KB) as JPEG quality 85.
- JPEG: left as it is.

A file is only rewritten when the result is smaller. Every repository
file stays under the size limits in tests/test_media_sizes.py.
"""
import argparse
import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXT = (".png", ".pdf")


def shrink_png(data: bytes, quantise: bool) -> bytes:
    import oxipng
    best = oxipng.optimize_from_memory(data, level=2, strip=oxipng.StripChunks.safe())
    if quantise:
        import imagequant
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.load()
        try:
            q = imagequant.quantize_pil_image(im.convert("RGBA"), dithering_level=1.0, max_colors=256,
                                              min_quality=70, max_quality=95)
        except Exception:     # noqa: BLE001 - quality 70 not reachable in 256 colours: keep it lossless
            q = None
        if q is not None:
            b = io.BytesIO()
            q.save(b, "PNG")
            ly = oxipng.optimize_from_memory(b.getvalue(), level=2)
            best = min(best, ly, key=len)
    return best


def shrink_pdf(data: bytes, jpeg: bool) -> bytes:
    import pikepdf
    from pikepdf import Name, PdfImage
    doc = pikepdf.open(io.BytesIO(data))
    if jpeg:
        for obj in doc.objects:
            if not (isinstance(obj, pikepdf.Stream) and obj.get("/Subtype") == Name.Image):
                continue
            if len(obj.read_raw_bytes()) < 60_000 or obj.get("/SMask") is not None \
                    or obj.get("/BitsPerComponent") != 8:
                continue
            try:
                im = PdfImage(obj).as_pil_image()
            except Exception:                 # noqa: BLE001 - an image pikepdf can't decode: keep it
                continue
            if im.mode not in ("RGB", "L"):
                continue
            b = io.BytesIO()
            im.save(b, "JPEG", quality=85, optimize=True)
            if b.tell() < 0.8 * len(obj.read_raw_bytes()):
                obj.write(b.getvalue(), filter=Name.DCTDecode)
                if "/DecodeParms" in obj:
                    del obj["/DecodeParms"]
    out = io.BytesIO()
    doc.save(out, compress_streams=True, recompress_flate=True,
             object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return out.getvalue()


def changed_files() -> list[Path]:
    """PNGs and PDFs added or changed against main, committed or not."""
    def git(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True).stdout.split("\n")
    base = "origin/main" if git("rev-parse", "--verify", "-q", "origin/main")[0] else "main"
    names = git("diff", "--name-only", "--diff-filter=AM", base) + git("ls-files", "--others", "--exclude-standard")
    return sorted({ROOT / n for n in names if n.lower().endswith(EXT) and (ROOT / n).is_file()})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--quantise", action="store_true", help="PNG: 256 colours (not for colour-map plots)")
    ap.add_argument("--jpeg", action="store_true", help="PDF: opaque photos as JPEG quality 85")
    ap.add_argument("--check", action="store_true", help="report only, change nothing")
    a = ap.parse_args(argv)
    files = a.files or changed_files()
    if not files:
        print("no new or changed PNG or PDF files")
        return 0
    before = after = 0
    for f in files:
        data = f.read_bytes()
        ext = f.suffix.lower()
        if ext == ".png":
            new = shrink_png(data, a.quantise)
        elif ext == ".pdf":
            new = shrink_pdf(data, a.jpeg)
        else:
            print(f"skipped (not PNG or PDF): {f}")
            continue
        new = new if len(new) < len(data) else data
        before += len(data)
        after += len(new)
        print(f"{len(data) / 1e3:9.0f} KB -> {len(new) / 1e3:7.0f} KB  {f}")
        if new is not data and not a.check:
            f.write_bytes(new)
    print(f"{before / 1e6:.2f} MB -> {after / 1e6:.2f} MB" + (" (nothing written: --check)" if a.check else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
