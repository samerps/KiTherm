"""KiTherm brand kit: palette, wordmark and chip mark for the promo videos.

    python docs/videos/tools/brand.py <out dir>

Writes wordmark_dark.png / wordmark_light.png (transparent), mark.png (the
"hot chip" icon, also an avatar), wordmark.svg, palette.png and a brand
sheet. make_promo.py imports wordmark(), mark() and the palette from here.
Colours come from the app's temperature scale (view3d.js CMAP, the inferno
stops), on the app's dark navy.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_DIR = Path("/usr/share/fonts/opentype/inter")
F_BLACK = str(FONT_DIR / "InterDisplay-Black.otf")
F_XBOLD = str(FONT_DIR / "InterDisplay-ExtraBold.otf")
F_BOLD = str(FONT_DIR / "InterDisplay-Bold.otf")
F_SEMI = str(FONT_DIR / "InterDisplay-SemiBold.otf")
F_MED = str(FONT_DIR / "InterDisplay-Medium.otf")

NAVY = (11, 18, 32)          # #0b1220 background
NAVY2 = (15, 23, 42)         # #0f172a panels
ORANGE = (249, 115, 22)      # #f97316
AMBER = (251, 191, 36)       # #fbbf24
HOT = (252, 255, 164)        # #fcffa4 (the top of the inferno scale)
SLATE = (148, 163, 184)      # #94a3b8
WHITE = (248, 250, 252)
# the "Therm" gradient: the upper inferno stops (view3d.js CMAP 4..7)
HEAT = [(212, 72, 66), (245, 125, 21), (250, 193, 39), (252, 255, 164)]


def gradient(w: int, h: int, stops=HEAT, angle_x=1.0, angle_y=0.25) -> Image.Image:
    """An RGB gradient through the stops along a slightly tilted axis."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    t = (x / max(w - 1, 1)) * angle_x + (1 - y / max(h - 1, 1)) * angle_y
    t = (t - t.min()) / max(float(t.max() - t.min()), 1e-6) * (len(stops) - 1)
    i = np.minimum(t.astype(int), len(stops) - 2)
    f = (t - i)[..., None]
    s = np.array(stops, np.float32)
    return Image.fromarray((s[i] * (1 - f) + s[i + 1] * f).astype(np.uint8), "RGB")


def _text_mask(text: str, font: ImageFont.FreeTypeFont, pad: int) -> Image.Image:
    l, t, r, b = font.getbbox(text)
    m = Image.new("L", (r - l + 2 * pad, b - t + 2 * pad), 0)
    ImageDraw.Draw(m).text((pad - l, pad - t), text, font=font, fill=255)
    return m


def wordmark(height: int = 200, dark: bool = True, glow: float = 1.0) -> Image.Image:
    """'Ki' solid + 'Therm' in the heat gradient with a soft glow, transparent background.
    `height` is the cap height-ish size of the text in pixels."""
    size = int(height * 1.38)
    font = ImageFont.truetype(F_BLACK, size)
    pad = int(height * 0.35)
    track = -int(size * 0.03)                       # a little tighter than default
    ki, th = _text_mask("Ki", font, pad), _text_mask("Therm", font, pad)
    # baseline-align: both masks start at the font's top; use the same bbox top
    top_ki, top_th = font.getbbox("Ki")[1], font.getbbox("Therm")[1]
    W = ki.width + th.width - 2 * pad + track
    H = max(ki.height + top_ki, th.height + top_th)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    solid = WHITE if dark else NAVY
    ki_img = Image.new("RGBA", ki.size, (*solid, 255)); ki_img.putalpha(ki)
    th_x = ki.width - 2 * pad + track
    # on a light background the hot-white end would vanish: stop at amber
    g = gradient(th.width, th.height, HEAT if dark else HEAT[:3]).convert("RGBA")
    if glow > 0 and dark:
        halo = Image.new("RGBA", th.size, (*ORANGE, 0))
        halo.putalpha(th.filter(ImageFilter.GaussianBlur(height * 0.18)).point(lambda v: int(v * 0.55 * glow)))
        out.alpha_composite(halo, (th_x, top_th))
    g.putalpha(th)
    out.alpha_composite(ki_img, (0, top_ki))
    out.alpha_composite(g, (th_x, top_th))
    bb = out.getbbox()
    return out.crop(bb) if bb else out


def mark(size: int = 512) -> Image.Image:
    """The 'hot chip': a rounded navy square, a die outline and an inferno hotspot."""
    S = size * 4                                     # supersample
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
    base = Image.new("RGBA", (S, S), (*NAVY2, 255))
    # the hotspot: inferno radial from hot white at the centre to navy at the edge
    y, x = np.mgrid[0:S, 0:S].astype(np.float32)
    cx, cy = S * 0.5, S * 0.52
    r = np.hypot(x - cx, (y - cy) * 1.05) / (S * 0.46)
    t = np.clip(1 - r, 0, 1) ** 1.25
    stops = np.array([NAVY2, (40, 11, 84), (101, 21, 110), (159, 42, 99), (212, 72, 66),
                      (245, 125, 21), (250, 193, 39), HOT], np.float32)
    tt = t * (len(stops) - 1)
    i = np.minimum(tt.astype(int), len(stops) - 2)
    f = (tt - i)[..., None]
    heat = (stops[i] * (1 - f) + stops[i + 1] * f).astype(np.uint8)
    base = Image.alpha_composite(base, Image.fromarray(np.dstack([heat, (np.clip(t * 3, 0, 1) * 255).astype(np.uint8)]), "RGBA"))
    d = ImageDraw.Draw(base)
    # die outline + pins: reads as a chip at avatar size
    w = int(S * 0.012) + 2
    a0, a1 = S * 0.27, S * 0.73
    d.rounded_rectangle([a0, a0, a1, a1], radius=int(S * 0.05), outline=(*WHITE, 230), width=w * 2)
    for k in range(4):
        p = a0 + (a1 - a0) * (k + 0.5) / 4
        for (x0, y0, x1, y1) in ((p, a0 - S * 0.09, p, a0), (p, a1, p, a1 + S * 0.09),
                                 (a0 - S * 0.09, p, a0, p), (a1, p, a1 + S * 0.09, p)):
            d.line([x0, y0, x1, y1], fill=(*WHITE, 200), width=w * 2)
    im.paste(base, (0, 0), m)
    return im.resize((size, size), Image.LANCZOS)


def svg(path: Path):
    stops = "".join(f'<stop offset="{k / (len(HEAT) - 1):.2f}" stop-color="#{r:02x}{g:02x}{b:02x}"/>'
                    for k, (r, g, b) in enumerate(HEAT))
    path.write_text(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 220">
  <defs><linearGradient id="heat" x1="0" y1="1" x2="1" y2="0.2">{stops}</linearGradient></defs>
  <rect width="900" height="220" fill="#0b1220"/>
  <text x="40" y="165" font-family="Inter Display, Inter, Arial, sans-serif" font-weight="900" font-size="170"
        letter-spacing="-5"><tspan fill="#f8fafc">Ki</tspan><tspan fill="url(#heat)">Therm</tspan></text>
</svg>
''')


def main(argv=None):
    out = Path((argv or sys.argv[1:])[0])
    out.mkdir(parents=True, exist_ok=True)
    wd, wl, mk = wordmark(220, True), wordmark(220, False, glow=0), mark(512)
    wd.save(out / "wordmark_dark.png"); wl.save(out / "wordmark_light.png"); mk.save(out / "mark.png")
    svg(out / "wordmark.svg")
    # brand sheet: dark hero, light version, mark, palette, type
    W, H = 1920, 1080
    sh = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(sh)
    big = wordmark(190, True)
    sh.paste(big, ((W - big.width) // 2 + 120, 150), big)
    m2 = mark(230); sh.paste(m2, ((W - big.width) // 2 - 210, 140), m2)
    tag = ImageFont.truetype(F_SEMI, 54)
    t = "Thermal simulation for KiCad."
    d.text(((W - d.textlength(t, font=tag)) / 2 + 30, 430), t, font=tag, fill=SLATE)
    light = Image.new("RGB", (760, 300), WHITE)
    small = wordmark(110, False, glow=0); light.paste(small, ((760 - small.width) // 2, (300 - small.height) // 2), small)
    sh.paste(light, (140, 600))
    lab = ImageFont.truetype(F_MED, 28)
    sw = [(NAVY, "#0b1220 navy"), (NAVY2, "#0f172a panel"), (ORANGE, "#f97316 orange"),
          (AMBER, "#fbbf24 amber"), (HOT, "#fcffa4 hot"), (SLATE, "#94a3b8 slate")]
    for k, (c, name) in enumerate(sw):
        x, y = 1000 + (k % 3) * 270, 600 + (k // 3) * 160
        d.rounded_rectangle([x, y, x + 240, y + 100], radius=18, fill=c, outline=(51, 65, 85), width=2)
        d.text((x, y + 108), name, font=lab, fill=SLATE)
    sh.save(out / "brand_sheet.png")
    print(out)


if __name__ == "__main__":
    main()
