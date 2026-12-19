# Writing the docs

This site is built with [MkDocs](https://www.mkdocs.org) and the
[Material](https://squidfunk.github.io/mkdocs-material/) theme, and published
to GitHub Pages by `.github/workflows/docs.yml` on every merge to `main`.
Pull requests build it too (with `--strict`), so a broken link fails the PR
before it reaches the site.

## Where the pages come from

| Pages | Source | Edit |
|---|---|---|
| Home (the picture cards) | `manual/index.md`; the cards are made by `manual/tools/make_cards.py` into `manual/assets/cards/` | that page |
| About KiTherm | `README.md` | the README |
| Installation | `kitherm/docs/INSTALL.md` (also shown in the app) | that file |
| What you need, Starting KiTherm, The steps, Reference | `kitherm/README.md`, split at its `## ` headings; *The steps* also at its numbered items | the README |
| Own solver | `kitherm/docs/OWN_SOLVER.md` | that file |
| Release notes | `CHANGELOG.md` | that file |
| Examples | `examples/*/README.md` | those files |
| Case studies | `case_studies/*/README.md`, `REPORT.md`, `LOG.md`; the deck list from `docs/decks.json` | those files |
| Background | `docs/*/README.md` | those files |
| Hand-written pages (this one) | `manual/` | here |

`manual/gen_pages.py` builds the generated pages before each build. They are
git-ignored and never edited by hand: each text has one source, and the
README on GitHub and the site can't drift apart. The pencil button at the top
of a generated page opens its source file on GitHub.

The generator also adapts GitHub Markdown for the site: links to other
Markdown files become links to their pages (anchors included), images and
PDFs are copied into the site, other files link to GitHub, and GitHub alerts
(`> [!WARNING]`) become admonitions.

New slide decks need nothing extra here: an entry in `docs/decks.json` (the
standing rule in `CLAUDE.md`) and its preview picture
(`python manual/tools/deck_thumbs.py`) put the deck on the *Case studies*
page. Step pages don't list decks.

## Adding a page

1. Write it under `manual/`, in a folder of its own (e.g. `manual/guides/`);
   `start/`, `steps/`, `reference/`, `examples/`,
   `case-studies/`, `background/` and `files/` belong to the generator.
2. List it in `manual/SUMMARY.md`, which is the navigation.
3. Preview it (below), and open a PR.

To take over a generated page by hand, remove it from `gen_pages.py` in the
same change, so the two don't fight.

## Preview

```bash
python -m venv .venv-docs && . .venv-docs/bin/activate
pip install -r manual/requirements.txt
python manual/gen_pages.py && mkdocs serve
```

The site is at <http://127.0.0.1:8000/> and reloads on save. After editing a
README, run `python manual/gen_pages.py` again. `mkdocs build --strict` is
what CI runs.

## Images

- Put a page's images in `manual/assets/media/`, and link them relatively:
  `![The mesh near U1](../assets/media/u1_mesh.png)`. Clicking an image
  opens it full size (lightbox); add `{.no-lightbox}` after it to turn that
  off.
- A caption goes in a figure:

    ```html
    <figure markdown>
      ![Alt text](../assets/media/u1_mesh.png){ width="600" }
      <figcaption>The mesh near U1, 0.1 mm elements.</figcaption>
    </figure>
    ```

- Keep temperature maps and other colour-map plots **lossless PNG**:
  palette-quantised PNGs band. Renders, screenshots and charts can be
  quantised or JPEG.
- Aim for under ~500 KB an image; 1400–2000 px wide is plenty.
- Before committing, run `python manual/tools/shrink_media.py` (the new and
  changed PNGs and PDFs, lossless; `--quantise` for screenshots, renders and
  charts; `--jpeg` for the photos in a deck). CI fails a picture over 1 MB
  or any other file over 3 MB (`tests/test_media_sizes.py`).

## Screenshots of the app

The step pages show cropped screenshots of KiTherm with the controls to
click outlined in orange and numbered; the caption under each says what the
numbers are. They live in `docs/images/ui/` and are linked from
`kitherm/README.md`, so GitHub shows them too.

- They are taken at 2× (a 1222 px file is a 611 px wide box on screen).
  The generator gives every PNG in `docs/images/ui/` a width of half its
  pixels, so they show at their real size and stay sharp; the lightbox
  opens them at 2×.
- `manual/tools/ui_shots.py` retakes them all from a solved copy of the buck
  DC-DC example (how to run it is at its top). Quantise the UI crops to 256
  colours; keep the temperature maps lossless.
- Crop to the box that matters, keep the marks to the two or three controls
  the text names, and use the example boards: no private boards.

## Short animations: MP4, not GIF

A short loop as MP4 is a fraction of the size of the same GIF and looks
better. The clip below is 6 s at 640 px: **229 KB as MP4** (H.264) and
**3.3 MB as a GIF** at only 480 px, 14 times as large.

<figure>
<video autoplay loop muted playsinline poster="../../assets/media/buck_kicad_to_temperature.jpg" width="560">
  <source src="../../assets/media/buck_kicad_to_temperature.mp4" type="video/mp4">
</video>
<figcaption>The buck DC-DC example: the KiCad render, the two laid over each other, and the temperature from KiTherm.</figcaption>
</figure>

Embed a clip with raw HTML. `autoplay` needs `muted`, and `playsinline`
stops phones going full screen:

```html
<video autoplay loop muted playsinline poster="../assets/media/clip.jpg" width="560">
  <source src="../assets/media/clip.mp4" type="video/mp4">
</video>
```

Paths in raw HTML are relative to the page's URL, which is one folder deeper
than its file (this page, `contributing/writing-docs.md`, is served at
`contributing/writing-docs/`), hence `../../assets/` above. Markdown links
don't have this quirk.

Making a clip with ffmpeg, from a screen recording or an image sequence:

```bash
# H.264, no sound, starts playing before it has fully downloaded
ffmpeg -i recording.mov -vf "fps=25,scale=960:-2" -c:v libx264 -crf 26 \
  -preset slow -pix_fmt yuv420p -movflags +faststart -an clip.mp4
# the poster: the frame at 1 s
ffmpeg -ss 1 -i clip.mp4 -frames:v 1 -q:v 4 clip.jpg
```

- Keep clips **short (≤ 15 s) and small (≤ 2 MB)**; drop the audio (`-an`).
- Docs clips are ordinary files in Git. **Not Git LFS:** GitHub Pages can't
  serve LFS files, and the repository uses no LFS.
- Long or voiced videos (like the quick start) go on YouTube and are embedded
  or linked; their scripts stay in `docs/videos/`, but the mp4s are not
  committed.
- Use a GIF only where video can't play, e.g. in a GitHub README.

Embedding a YouTube video:

```html
<div class="video-embed">
  <iframe src="https://www.youtube-nocookie.com/embed/mEjBIi8OUYw"
          title="KiTherm quick start" allowfullscreen></iframe>
</div>
```

## Useful Markdown

```markdown
!!! warning "Mesh size"
    Elements above 0.5 mm miss the via barrels.

??? note "Collapsed by default"
    Details here.

=== "macOS"
    `brew install gmsh`
=== "Ubuntu"
    `sudo apt install gmsh`

Press ++ctrl+s++ to save.
```

Lists and tables need a blank line before them (GitHub doesn't mind;
Python-Markdown does). The generator adds them for the generated pages.

## The PDF

`manual/tools/docs_pdf.py` prints the whole site, from its single-page
version (`/print_page/`), to `kitherm-docs.pdf`. The workflow publishes it
with the site: <a href="../../kitherm-docs.pdf">kitherm-docs.pdf</a>.

## Future: Zensical

Material for MkDocs is in maintenance until 5 May 2027; its successor from
the same team, [Zensical](https://zensical.org), reads `mkdocs.yml`. That is
why the generator is a plain script and not an MkDocs plugin: its output
works with either. Tried with Zensical 0.1.5 (2026-12-06): the same
`mkdocs.yml` and generated pages build without changes (both builders take
about 1.5 s here), with the navigation, lists, lightbox and clips working.
What Zensical doesn't run is the print-site plugin, so the PDF would need
another route. To try it:

```bash
pip install zensical mdx-truly-sane-lists
python manual/gen_pages.py && zensical serve -f mkdocs.yml
```
