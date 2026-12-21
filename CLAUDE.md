# KiTherm

KiCad → Gmsh → Elmer (or SPARTA) steady-state thermal simulation
(`kitherm/`), set up step by step in the browser. The old name `kicad_thermal` was
dropped in 0.4.1; its `~/.config` and `~/.cache` folders move to `kitherm`
on first start (`kitherm/settings.py`).

- **Docs:** `kitherm/README.md`. Documentation site
  (<https://samerps.github.io/KiTherm/>): `mkdocs.yml`, `manual/`; most pages
  are built from the repository's Markdown by `manual/gen_pages.py`, so edit
  the READMEs, not generated pages. Docs-site work (layout, screenshots,
  cards, checking it): `.claude/skills/kitherm-docs/SKILL.md`. Authoring guide, media rules (short clips
  as MP4 in `manual/assets/media/`, not GIF):
  `manual/contributing/writing-docs.md`.
- **Measured notes, pitfalls and timings:**
  `.claude/skills/kitherm/SKILL.md`.
- **Example projects:** `examples/*` (ready-to-run boards).
- **Studies against published data:** `case_studies/*` (each folder has its own
  README / REPORT).

## Standing rule: slide decks go into Case studies

Every PDF slide deck added to the repo (a case study, a validation or an
educational deck) gets an entry in `docs/decks.json` in the same change:
`id`, `title`, `blurb` (one short sentence for the card), `group`
(`Overview`, `Vias`, `Packages`, `Cooling` or `Solver and mesh`), `docs`
(its page on the documentation site, e.g. `case-studies/<folder>/`, when it
has one), `kind` (`"educational"` or `"case study"`), `file`
(repo-relative), `summary`, `source` (the reference it checks against),
`steps` (the internal step ids it concerns: 1 Board, 2 Heat sources,
9 Part models, 3 Materials & geometry, 10 Vias, 4 Boundary conditions,
5 Mesh, 6 Solve, 7 Results) and `date`; and a preview picture,
`python manual/tools/deck_thumbs.py` (docs/deck_thumbs/<id>.jpg). It then
appears in the tool's *Case studies* page (Help & reading in the left
column) and on the documentation site's *Case studies* page. Steps don't
list decks (Sam, Dec 2026). Open the page to check it.

## Conventions

- Commit or push only when asked. Branch first; merge to main only when
  asked.
- Every change reaches main through a pull request: push the branch, open a
  PR against main, and merge the PR only when asked, as a squash merge (one
  commit per PR on main). Never merge locally and push to main directly.
  Resolve conflicts on the branch (merge main into it), not on main.
- Improvements to work under review go onto that PR's branch; ask before
  opening a new PR (stacked or not).
- No build stamp to commit: `kitherm/build.json` is written when the package
  is built (setup.py) and is git-ignored.
- **Keep the repository small** (every clone downloads every version of
  every file, for good). Before committing pictures or a deck, run
  `python manual/tools/shrink_media.py` (lossless; `--quantise` for
  screenshots, renders and charts, never colour-map plots; `--jpeg` for
  the photos in a deck). `tests/test_media_sizes.py` caps a picture at
  1 MB and any other file at 3 MB.
- **Blender renders:** Cycles render defaults (unless the user asks otherwise): **64 samples**, adaptive sampling with a **noise threshold of 0.1**, **denoising on the GPU** (OpenImageDenoise, `denoising_use_gpu`), and **Persistent Data** on (`render.use_persistent_data`).
- **Videos:** their sources live in `docs/videos/` (the scripts in `docs/videos/tools/`); **no mp4 video is ever committed** (Sam, Dec 2026): finished videos go on YouTube, drafts and renders stay outside Git, no Git LFS. `.gitignore` ignores every `*.mp4` except the short silent docs clips in `manual/assets/media/`. Every video is **30 fps** (Sam, Dec 2026). Every
  voiced video uses the approved voice and pace in `docs/videos/voice.json`: Piper **en_GB-cori-high** (Cori,
  public domain) in the **"firm"** delivery (length 0.85, noise 0.4, noise w 0.5, 250 Hz cut, 3.5 kHz lift,
  light compression), the music bed 16 dB under the voice, the recording at 1.25× with quiet holds at 3×,
  captions centred at the bottom, and the AI disclaimer on the title card. Send voice samples before
  voicing a whole video.
- **The repository is public.** Commits, PRs, docs and decks name no private
  boards. The 4-layer buck DC-DC board is public (`examples/buck_dcdc`;
  `buck_*` in scripts and results). Design files of other private boards,
  and studies on them, stay out of this repository (the private
  `KiTherm-dev` keeps the history from before the public release).
- Never install into or change the user's own machine or their local Elmer.
  Cloud containers only (see the cloud-cad-tools skill).
