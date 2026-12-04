# Video tools

The quick start: see [`../README.md`](../README.md). The voice and pacing for every video: [`../voice.json`](../voice.json).

## Promo videos

The KiTherm trailer (30 s), social cut (15 s) and bumper (6 s): silent, cut to a
120 BPM grid (a beat is 0.5 s), in 16:9, 1:1 and 9:16. They are built from cached results,
the README figures and the app itself. Nothing is solved here.

| Script | What it does |
|---|---|
| `brand.py` | the wordmark, the "hot chip" mark and the palette (the app's inferno scale on navy) |
| `blender_prep.py` | a solved case to a scene `.npz`: board temperatures and an air section |
| `blender_scene.py` | the real board (the KiCad GLB) with the temperatures painted on: one `.blend` per shot |
| `render_all.py` | renders those `.blend` files (GPU if there is one) and joins each into an mp4 |
| `render_colab.ipynb` | the same on a Google Colab GPU: installs Blender 5.0.1, takes the zip of `.blend` files, returns the mp4s |
| `make_music.py` | the soundtrack, made from scratch: synthwave (used in the videos) or an 80s power ballad, written to each cut's cue points; `--samples` plays the ballad's guitars from the FreePats CC0 banks |
| `blender_render.py` | older orbit renders of a scene `.npz` (no real board) |
| `record_promo.js` | clean full-screen takes of the app's 3D viewers (Playwright), and `marks.json` |
| `make_promo.py` | the compositor: shots, panels, kinetic type, flashes, cue sheets and a click track |
| `record_quickstart.js` | the quick start take: a visible cursor clicks through the app (Playwright); frames plus a log of every click, hold, scroll and 3D turn |
| `make_quickstart.py` | the quick start cut: squeezed waits, gentle zooms on small targets, captions, title and end cards, the voice-aware pace |
| `make_voice.py` | the voiceover (Piper, the approved voice and delivery in `../voice.json`), a calm music bed ducked under it, the `.srt` and the muxed videos |
| `chatterbox_say.py` | optional: a voice cloned from a recording (Chatterbox, MIT), for `make_voice.py --engine chatterbox` |
| `make_thumbnail.py` | video thumbnails, 16:9 and square, with an optional still-air plume |

## Steps (MHz inverter example)

1. **Solve once:** `still_air` and `air_1` in `examples/mhz_inverter`.
2. **Make the scenes:**

   ```bash
   python docs/videos/tools/blender_prep.py <project> --case still_air -o still.npz
   ```

   Then the same with `--case air_1 -o fan.npz`.
3. **Export the board with its 3D models:**

   ```bash
   kicad-cli pcb export glb --subst-models --include-tracks --include-pads --include-zones --include-silkscreen --include-soldermask --user-origin 0x0mm -o board.glb <board>
   ```

   Parts with no model in the board file need one added first.
4. **Build the Blender files:**

   ```bash
   python docs/videos/tools/blender_scene.py board.glb still.npz fan.npz blend/
   ```

   Use Python with the bpy 5.0 wheel. `--offset` and `--toroid` are for this board.
5. **Render:**

   ```bash
   blender -b -P blend/render_all.py
   ```

   Copy `render_all.py` next to the `.blend` files first.
6. **Record the app:**

   ```bash
   node docs/videos/tools/record_promo.js <url> <project> ui/
   ```

   Run it against `kitherm ui <project> --no-browser` with the results already there.
7. **Cut:**

   ```bash
   python docs/videos/tools/make_promo.py out/ --shots blend/renders --ui ui --images docs/images --cut trailer
   ```

The cue sheet (`cues_<cut>.csv`) gives the drop at 8.0 s and the end hit at 28.0 s for the
trailer. `click_120bpm_<cut>.wav` lines up a music track.

Fonts: Inter Display (`/usr/share/fonts/opentype/inter`).
