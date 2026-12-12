# KiTherm at a glance (the summary slide)

One slide with the tool's main features, as a grid of tiles around the
KiTherm title: `docs/images/kitherm_summary.png` (top of the README) and
`kitherm_summary.pdf` (Help & reading › Case studies).

The slide is kept current: when a feature lands, give it a tile, or let it
replace a tile that matters less.

## Update it

1. Edit `tiles.json`. It holds one tile per line, in reading order (left to
   right, top to bottom; the grid fills the gaps):
   - `id`, `label` (short), `sub` (optional, one short line);
   - `size`: `s` (1 × 1), `w` (2 × 1), `t` (1 × 2) or `l` (2 × 2);
   - a picture: `image` (a path in the repo) and `crop` (`[x0, y0, x1, y1]`
     as fractions of the picture; it is then trimmed to fill the tile);
   - or an `icon`: `browser`, `crop`, `mask`, `waves`, `vias`, `plate`,
     `chain`, `bars`, `bolt`, `profile`, `thermo`, `diff`, `paths`, `chip`,
     `layers`, `cloud`, `terminal`, `export`, `report` or `licence` (new ones
     go in `ICONS` in `make_summary.py`);
   - or a project's own `logo` (an SVG or PNG under `logos/`, e.g. SPARTA's,
     Gmsh's): credit it in the footer and in `THIRD_PARTY.md`.
2. Run:

   ```bash
   python docs/summary/make_summary.py
   ```

   It writes the PNG and the PDF. It needs Pillow, and Playwright with
   Chromium (`node`).

## Rules

- **The grid is 8 × 5 cells.** The title takes 2 × 2 in the middle (rows
  2–3), so the tiles must fill the other 36 exactly: `s` = 1 cell, `w` and `t` = 2,
  `l` = 4. The script warns when they don't (holes or overflow).
- **Labels:** keep them to about 26 characters on a 1 × 1 tile and 44 on a
  2 × 1. The script warns about longer ones, and about any text that
  overflows its tile, or an icon that touches its label. Put the detail in
  `sub`.
- **Pictures:** choose ones that read at a glance. Wide pictures go on `w`
  tiles. The README shows the slide about 940 px wide, half its size, so
  look at it at that size before committing.
- **Credits:** a picture of a third-party board needs its licence in the
  footer (`footer` in `tiles.json`) and in `THIRD_PARTY.md`.
