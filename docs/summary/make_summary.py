"""KiTherm at a glance: the one-slide feature summary (an Apple-style grid of
tiles), built from tiles.json.

    python docs/summary/make_summary.py            # docs/images/kitherm_summary.png + docs/summary/kitherm_summary.pdf

To change the slide, edit tiles.json (see README.md beside this file) and run
it again. Needs Pillow and Playwright (Node, with Chromium). The page itself
(HTML with the cropped pictures inlined) is written to a temporary folder.
"""
import base64
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COLS, ROWS = 8, 5                       # the grid; the title tile sits in its middle (2 x 2, rows 2-3)
W, H, PAD, GAP, FOOT = 1920, 1080, 30, 16, 34
CW = (W - 2 * PAD - (COLS - 1) * GAP) / COLS
CH = (H - 2 * PAD - FOOT - (ROWS - 1) * GAP) / ROWS
SPAN = {"s": (1, 1), "w": (2, 1), "t": (1, 2), "l": (2, 2)}
MAXCH = {"s": 26, "w": 44, "t": 26, "l": 44}  # label characters that fit on one or two lines

# CSS-only icons (inline SVG, 64 x 64, drawn in the slide's warm accent)
ICONS = {
    "browser": '<rect x="6" y="12" width="52" height="40" rx="6"/><path d="M6 22h52"/><circle cx="13" cy="17" r="1.6"/><circle cx="19" cy="17" r="1.6"/><path d="M18 36l8 6 18-14"/>',
    "waves": '<path d="M14 50c0-8 8-8 8-16s-8-8-8-16"/><path d="M30 50c0-8 8-8 8-16s-8-8-8-16"/><path d="M46 50c0-8 8-8 8-16s-8-8-8-16"/><path d="M6 56h52"/>',
    "vias": '<rect x="6" y="20" width="52" height="24" rx="3"/><path d="M18 14v36M32 14v36M46 14v36"/>',
    "plate": '<path d="M8 40h48"/><rect x="18" y="28" width="28" height="12" rx="2"/><path d="M10 48h44v8H10z"/><path d="M22 28V12M30 28V12M38 28V12M46 28V12M14 28V12"/>',
    "chain": '<circle cx="10" cy="32" r="5"/><circle cx="54" cy="32" r="5"/><path d="M15 32h6l3-7 5 14 5-14 5 14 3-7h7"/>',
    "bars": '<path d="M8 56h48"/><rect x="12" y="38" width="8" height="18"/><rect x="26" y="26" width="8" height="30"/><rect x="40" y="14" width="8" height="42"/>',
    "chip": '<rect x="16" y="16" width="32" height="32" rx="4"/><rect x="25" y="25" width="14" height="14" rx="2"/><path d="M24 8v8M32 8v8M40 8v8M24 48v8M32 48v8M40 48v8M8 24h8M8 32h8M8 40h8M48 24h8M48 32h8M48 40h8"/>',
    "layers": '<path d="M32 10 6 22l26 12 26-12z"/><path d="M6 32l26 12 26-12"/><path d="M6 42l26 12 26-12"/>',
    "cloud": '<path d="M18 48h30a10 10 0 0 0 0-20 14 14 0 0 0-27-3 11 11 0 0 0-3 23z"/><path d="M32 30v16M25 37l7-7 7 7"/>',
    "terminal": '<rect x="6" y="12" width="52" height="40" rx="6"/><path d="M16 26l8 6-8 6M28 40h14"/>',
    "export": '<path d="M28 12H12v40h40V36"/><path d="M36 12h16v16M52 12 28 36"/>',
    "report": '<path d="M16 8h22l10 10v38H16z"/><path d="M38 8v10h10"/><path d="M22 30h20M22 38h20M22 46h12"/>',
    "licence": '<circle cx="32" cy="32" r="24"/><path d="M40 26a10 10 0 1 0 0 12"/>',
    "crop": '<path d="M16 6v42h42"/><path d="M6 16h42v42"/><rect x="24" y="24" width="16" height="16" rx="2"/>',
    "mask": '<rect x="6" y="14" width="52" height="36" rx="4"/><circle cx="20" cy="32" r="6"/><circle cx="44" cy="32" r="6"/><path d="M26 32h12"/>',
    "bolt": '<path d="M36 6 14 36h16l-4 22 24-32H34z"/>',
    "profile": '<path d="M8 8v48h48"/><path d="M12 46c8 0 10-30 20-30s12 22 22 22"/>',
    "thermo": '<path d="M26 40V12a6 6 0 0 1 12 0v28a11 11 0 1 1-12 0z"/><path d="M32 22v26"/><path d="M46 14h8M46 24h8M46 34h6"/>',
    "diff": '<rect x="6" y="14" width="22" height="22" rx="3"/><rect x="36" y="14" width="22" height="22" rx="3"/><path d="M22 50h20"/>',
    "paths": '<path d="M6 18h52M6 32h52M6 46h52"/><path d="M20 10v44M44 10v44" stroke-dasharray="2 5"/><path d="M28 12l4 4 4-4M28 40l4 4 4-4"/>',
}
# a tile can show a logo file instead (tiles.json "logo": a path in the repo)


def crop_to(path, crop, w, h):
    """The picture's crop box (fractions), filling a w x h tile (cover), as a
    data URI."""
    im = Image.open(ROOT / path).convert("RGB")
    x0, y0, x1, y1 = crop
    im = im.crop((round(x0 * im.width), round(y0 * im.height), round(x1 * im.width), round(y1 * im.height)))
    a, b = im.width / im.height, w / h
    if a > b:                                    # wider than the tile: trim the sides
        nw = round(im.height * b)
        im = im.crop(((im.width - nw) // 2, 0, (im.width - nw) // 2 + nw, im.height))
    else:                                        # taller: trim top and bottom
        nh = round(im.width / b)
        im = im.crop((0, (im.height - nh) // 2, im.width, (im.height - nh) // 2 + nh))
    im = im.resize((round(w * 2), round(h * 2)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def tile_html(t):
    cw, rh = SPAN[t["size"]]
    w, h = cw * CW + (cw - 1) * GAP, rh * CH + (rh - 1) * GAP
    sub = f'<div class="sub">{t["sub"]}</div>' if t.get("sub") else ""
    if t.get("image"):
        uri = crop_to(t["image"], t.get("crop", [0, 0, 1, 1]), w, h)
        return (f'<div class="tile pic {t["size"]}" style="background-image:url({uri})">'
                f'<div class="cap"><div class="lab">{t["label"]}</div>{sub}</div></div>')
    if t.get("logo"):                            # a project's own logo (an SVG or PNG in the repo)
        f = ROOT / t["logo"]
        mime = "image/svg+xml" if f.suffix.lower() == ".svg" else "image/png"
        svg = f'<img src="data:{mime};base64,{base64.b64encode(f.read_bytes()).decode()}" alt="">'
    else:
        svg = (f'<svg viewBox="0 0 64 64" fill="none" stroke="url(#warm)" stroke-width="3.2" stroke-linecap="round" '
               f'stroke-linejoin="round">{ICONS[t["icon"]]}</svg>')
    return f'<div class="tile txt {t["size"]}"><div class="ico">{svg}</div><div class="lab">{t["label"]}</div>{sub}</div>'


def build(spec):
    warn = []
    cells = 4 + sum(SPAN[t["size"]][0] * SPAN[t["size"]][1] for t in spec["tiles"])
    if cells != COLS * ROWS:
        warn.append(f"the tiles fill {cells} of {COLS * ROWS} cells: "
                    + ("there will be holes" if cells < COLS * ROWS else "they overflow the slide"))
    for t in spec["tiles"]:
        if t["size"] not in SPAN:
            sys.exit(f"tile {t['id']}: size must be one of {', '.join(SPAN)}")
        if not t.get("image") and not t.get("logo") and t.get("icon") not in ICONS:
            sys.exit(f"tile {t['id']}: give an image, a logo or one of the icons {', '.join(ICONS)}")
        if len(t["label"]) > MAXCH[t["size"]]:
            warn.append(f"tile {t['id']}: the label is long for a '{t['size']}' tile ({len(t['label'])} characters)")
    tiles = "\n".join(tile_html(t) for t in spec["tiles"])
    css = f"""
* {{ box-sizing: border-box; margin: 0; }}
html, body {{ width: {W}px; height: {H}px; background: #0b0d12; }}
body {{ font-family: Inter, "Inter Display", system-ui, sans-serif; color: #f3f4f6; -webkit-font-smoothing: antialiased; }}
.grid {{ position: absolute; left: {PAD}px; top: {PAD}px; width: {W - 2 * PAD}px; height: {H - 2 * PAD - FOOT}px;
  display: grid; grid-template-columns: repeat({COLS}, 1fr); grid-template-rows: repeat({ROWS}, 1fr);
  gap: {GAP}px; grid-auto-flow: dense; }}
.tile {{ border-radius: 22px; background: #161a22; box-shadow: inset 0 0 0 1px rgba(255,255,255,0.07);
  position: relative; overflow: hidden; }}
.s {{ grid-column: span 1; grid-row: span 1; }} .w {{ grid-column: span 2; grid-row: span 1; }}
.t {{ grid-column: span 1; grid-row: span 2; }} .l {{ grid-column: span 2; grid-row: span 2; }}
.title {{ grid-column: {COLS // 2} / span 2; grid-row: 2 / span 2;
  background: radial-gradient(120% 90% at 85% 15%, #fcffa4 0%, #f7d13d 14%, #fb9b06 28%, rgba(237,105,37,0.0) 48%),
              radial-gradient(90% 80% at 10% 100%, #bc3754 0%, rgba(188,55,84,0) 60%),
              linear-gradient(160deg, #000004 0%, #1b0c41 30%, #57106e 55%, #a52c60 78%, #dd513a 100%);
  display: flex; flex-direction: column; justify-content: center; align-items: center; }}
.title h1 {{ font-size: 104px; font-weight: 800; letter-spacing: -3px; color: #fff; text-shadow: 0 6px 30px rgba(0,0,0,0.35); }}
.title p {{ font-size: 25px; font-weight: 600; color: rgba(255,255,255,0.92); margin-top: 4px; text-align: center; padding: 0 24px; }}
.txt {{ padding: 18px 20px 16px; display: flex; flex-direction: column; justify-content: flex-end; }}
.txt .ico {{ position: absolute; top: 16px; left: 20px; width: 42px; height: 42px; }}
.txt .ico svg, .txt .ico img {{ width: 100%; height: 100%; object-fit: contain; object-position: left top; }}
.txt.w .ico img {{ object-position: center; }}
.txt:not(.w) .ico:has(img) {{ width: 72px; height: 72px; top: 14px; }}
.txt.w .ico:has(img) {{ height: 150px; width: 140px; transform: translateY(-52%); }}
.txt.w .ico {{ top: 50%; left: auto; right: 34px; width: 116px; height: 116px; transform: translateY(-54%); opacity: 0.9; }}
.txt.w .lab, .txt.w .sub {{ max-width: 58%; }}
.lab {{ font-size: 23px; font-weight: 700; line-height: 1.15; letter-spacing: -0.3px; }}
.sub {{ font-size: 18px; font-weight: 500; color: #9aa3b2; margin-top: 3px; line-height: 1.2; }}
.pic {{ background-size: cover; background-position: center; }}
.pic .cap {{ position: absolute; left: 0; right: 0; bottom: 0; padding: 40px 20px 16px;
  background: linear-gradient(to top, rgba(11,13,18,0.92) 0%, rgba(11,13,18,0.75) 55%, rgba(11,13,18,0) 100%); }}
.foot {{ position: absolute; left: {PAD}px; right: {PAD}px; bottom: 14px; font-size: 15px; color: #6b7280;
  display: flex; justify-content: space-between; }}
"""
    html = f"""<!doctype html><html><head><meta charset="utf-8"><style>{css}</style></head><body>
<svg width="0" height="0" style="position:absolute"><defs><linearGradient id="warm" x1="0" y1="1" x2="1" y2="0">
<stop offset="0" stop-color="#dd513a"/><stop offset="0.55" stop-color="#fb9b06"/><stop offset="1" stop-color="#fcffa4"/>
</linearGradient></defs></svg>
<div class="grid">
<div class="tile title"><h1>{spec["title"]}</h1><p>{spec["subtitle"]}</p></div>
{tiles}
</div>
<div class="foot"><span>{spec.get("footer", "")}</span><span>github.com/samerps/KiTherm</span></div>
</body></html>"""
    return html, warn


def main():
    spec = json.loads((HERE / "tiles.json").read_text())
    html, warn = build(spec)
    for w in warn:
        print("warning:", w)
    tmp = Path(tempfile.mkdtemp(prefix="kitherm_summary_"))
    page = tmp / "summary.html"
    page.write_text(html)
    png, pdf = ROOT / "docs" / "images" / "kitherm_summary.png", HERE / "kitherm_summary.pdf"
    js = tmp / "render.js"
    js.write_text(f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage({{ viewport: {{ width: {W}, height: {H} }}, deviceScaleFactor: 1.5 }});
  await p.goto('file://{page}'); await p.waitForTimeout(500);
  const over = await p.evaluate(() => [...document.querySelectorAll('.tile')].filter((t) => t.scrollHeight > t.clientHeight + 1 || t.scrollWidth > t.clientWidth + 1).map((t) => t.textContent.trim().slice(0, 40)));
  if (over.length) console.log('warning: text overflows', JSON.stringify(over));
  // an icon in the top corner must stay clear of the label below it
  const clash = await p.evaluate(() => [...document.querySelectorAll('.txt:not(.w)')].filter((t) => {{
    const i = t.querySelector('.ico'), l = t.querySelector('.lab');
    return i && l && i.getBoundingClientRect().bottom > l.getBoundingClientRect().top - 4; }}).map((t) => t.textContent.trim().slice(0, 40)));
  if (clash.length) console.log('warning: icon touches the label', JSON.stringify(clash));
  await p.screenshot({{ path: {json.dumps(str(png))} }});
  await p.pdf({{ path: {json.dumps(str(pdf))}, width: '{W}px', height: '{H}px', printBackground: true, pageRanges: '1' }});
  await b.close();
}})();
""")
    subprocess.run(["node", str(js)], check=True, cwd=tmp)
    im = Image.open(png)
    im.convert("RGB").save(png, optimize=True)
    print(f"wrote {png.relative_to(ROOT)} ({im.width} x {im.height}) and {pdf.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
