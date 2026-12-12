# KiTherm logo

A thermometer wired like a part on a board: pads, traces and vias either side,
ticks on the right, the liquid going from orange to red. The wordmark is Inter
Bold, "Ki" in the ink colour and "Therm" in the liquid's orange.

| Colour | Use |
|---|---|
| `#1d2b4c` | ink (outline, traces, "Ki") on light backgrounds |
| `#e6e9ef` | ink on dark backgrounds |
| `#fe5e06` | the liquid's top, and "Therm" |
| `#ff3744` | the liquid's bottom |

| File | What |
|---|---|
| `kitherm-logo.svg`, `-dark.svg` (and `.png`) | icon over the wordmark |
| `kitherm-logo-horizontal.svg`, `-dark.svg` (and `.png`) | icon beside the wordmark: headers, the README |
| `kitherm-icon.svg`, `-dark.svg`, `kitherm-icon-512.png` | the icon alone |
| `favicon.svg` | a simpler icon for 16 to 48 px (fewer traces); follows the browser's light or dark theme |
| `favicon-light.svg`, `favicon-dark.svg`, `favicon.ico`, `apple-touch-icon.png` | the same, fixed ink, and as bitmaps |

All of them come from `make_logo.py` (the SVGs; it also copies the icons into
`kitherm/web/` and `manual/assets/logo/`) and `render_png.js` (the PNGs and
`favicon.ico`). Change the drawing there, not in the SVGs.

The wordmark's outlines are from Inter (Rasmus Andersson, SIL Open Font
License 1.1).
