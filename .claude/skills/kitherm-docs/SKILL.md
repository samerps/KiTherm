---
name: kitherm-docs
description: Work on KiTherm's documentation site (https://samerps.github.io/KiTherm/, MkDocs Material in manual/), its look, its pages, and the screenshots and picture cards in it. Use when asked to add or fill a docs page, add screenshots or images to the docs, change the site's layout or navigation, or check how the docs look.
---

# KiTherm documentation site

Source: `mkdocs.yml`, `manual/` (hand-written pages, `SUMMARY.md` is the
sidebar), plus pages that `manual/gen_pages.py` builds from the repository's
Markdown. The full authoring guide is `manual/contributing/writing-docs.md`;
what is still missing is `manual/contributing/docs-todo.md`. Read both first.

## What Sam wants (decided, keep to it)

- **Pictures over text.** A cropped screenshot with numbered marks, a result
  picture or a short MP4 first; only the words the picture can't carry. Don't
  pad thin pages with prose.
- **A calm manual, like Blender's and Altium's** (PR #35, 10 Dec 2026): one
  sidebar on the left, no top tabs, no right-hand column (`toc.integrate`),
  a white header, a light footer, a home page of picture cards.
- **Sidebar style A** (chosen from three samples): a rule and an orange
  small-capital title above each section; the open page's headings indented
  under an orange bar, smaller and grey; the sidebar 16rem wide.
- **Show samples before a big visual change.** Build two or three variants,
  screenshot them (dark and light, Sam reads the site in dark), post them with
  a decision card, then implement the one picked.
- **No mp4 videos in the repository** (Sam, 12 Dec 2026): finished videos go
  on YouTube and are linked or embedded; drafts and renders stay outside Git
  (project files). `.gitignore` ignores every `*.mp4` except the short silent
  docs clips in `manual/assets/media/`.
- Edit the READMEs, not generated pages. Every change goes through a PR on a
  new branch; squash-merge only when Sam says so.

## Where things live

| What | Where |
|---|---|
| Home page (cards) | `manual/index.md`, hand-written; card images `manual/assets/cards/*.jpg` from `manual/tools/make_cards.py` (16:9 crops of repo images, 640 × 360) |
| About KiTherm | `README.md` → `start/about.md` |
| Installation | `kitherm/docs/INSTALL.md` → `start/install.md`. *What you need* (`kitherm/README.md`) is generated but `not_in_nav`: it repeats the install guide's summary |
| Steps, reference | `kitherm/README.md`, split at `## ` and the numbered steps |
| Style | `manual/assets/stylesheets/extra.css` (layout block at the end) |
| "Under construction" bar | `manual/overrides/main.html`; remove when the to-do list is empty |
| UI screenshots | `docs/images/ui/`, taken by `manual/tools/ui_shots.py` |

## Building and checking (cloud container)

```bash
pip install -r manual/requirements.txt
python manual/gen_pages.py --strict
NO_MKDOCS_2_WARNING=1 DISABLE_MKDOCS_2_WARNING=true mkdocs build --strict
cd site && python3 -m http.server 8010 &     # then screenshot with Playwright
```

- Python Playwright isn't preinstalled: `pip install playwright`, launch with
  `executable_path="/opt/pw-browsers/chromium"` (never `playwright install`).
- The PDF (`kitherm-docs.pdf`) is built only in CI; a local 404 for it is
  expected.
- `gen_pages.py` deletes pages it wrote before and no longer writes, unless the
  file no longer starts with its `---\nedit_url:` front matter (so a
  hand-written page that replaces a generated one survives).
- Try a style variant without touching the repo: copy `mkdocs.yml` to `/tmp`
  with absolute `docs_dir`/`custom_dir`, a `site_dir` of its own and an extra
  CSS file, and `mkdocs build -f` it. Delete the variant CSS from `manual/`
  before committing.
- Material overrides needing `!important`: `.md-nav--primary` width and the
  sidebar inner's right padding (65 px) keep the sidebar narrow otherwise.

## Retaking screenshots

They need a solved copy of the buck example (case `still_air`, Q2 ≈ 88.6 °C):

```bash
pip install -e '.[all]'; apt-get install -y libglu1-mesa libxcursor1 libxft2 libxinerama1
cp examples/buck_dcdc/buck_dcdc.* /tmp/buck/ && cd /tmp/buck
python -m kitherm run buck_dcdc.thermal.json --case still_air   # ~12 min, SPARTA, 2.7 M tets
python -m kitherm ui --no-browser --port 8765 &
python manual/tools/ui_shots.py /tmp/buck/buck_dcdc.thermal.json OUT [shot ...]
```

- **Voxel shots** (`board_method voxel_grid solve_voxel results_voxel
  voxel_air`): a copy of the buck example with `"method": "voxel"` and a
  solved case `voxel`. With no Apple GPU, `KITHERM_VOXEL_BACKEND=shim` solves
  on the CPU with the same kernels (buck at 0.2 mm, 3.15 M cells: about 5 min
  on 4 cores). The shim calls itself "CPU shim (tests only)", so start both
  `run` and `ui` from a wrapper that first sets
  `kitherm.voxel._GPU.update(available=True, device="Apple M4",
  working_set_bytes=int(19.1e6 * 400 / 0.6))` (a 16 GB M4's budget), so the
  GPU lines and cell budget read as on a Mac. Keep the results' Solver card
  (it says shim, and the CPU time) out of the crops.
- Shots run at deviceScaleFactor 2; the site shows `docs/images/ui/` files at
  half width. Quantise UI-only crops to 256 colours; keep temperature maps
  lossless.
- `crop()` uses `document.querySelector`: plain CSS only (`:has(#id)`, not
  Playwright's `:has-text`).
- Marks: orange outline + numbered badge; the caption under the image explains
  the numbers.
- No kicad-cli in the container: the built-in copper reader is used (slower,
  same model). Elmer isn't needed for the screenshots (SPARTA solves).
- Unused images worth placing: run a quick search of `docs/images`,
  `docs/*/` and `case_studies/*/` for PNGs no `.md` links to.
