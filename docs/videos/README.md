# Videos

KiTherm's videos, and the scripts that make them.

| Folder | What's in it |
|---|---|
| [`quickstart/`](quickstart/) | **Quick start** (2:50, [on YouTube](https://youtu.be/mEjBIi8OUYw)): your first thermal simulation with the basic minimum settings, on the buck DC-DC example. Voiced, with captions and subtitles. |
| [`heatsources/`](heatsources/) | **Heat sources, the die and 3D part models** (2:56, [on YouTube](https://youtu.be/zeEdL-ep4wY)): the heat source card, then Q2 and L4 from their STEP models, with a die inside Q2, on the same buck DC-DC board. Voiced, with captions and subtitles. |
| [`vias/`](vias/) | **Modelling vias** (4:46, [on YouTube](https://youtu.be/AF-ohvBx88g)): how vias are modelled (one solid prism each, its k from an area formula or a 2D cell), then plated, no vias and copper-filled vias compared on the same buck DC-DC board. Voiced, with captions and subtitles. |
| [`PLAN.md`](PLAN.md) | **The video plan:** a checklist of the videos done and to do, in order. Tick them as they're published, and add new ones. |
| [`tools/`](tools/) | The scripts: the app recorder, the compositor (captions, zooms, pacing, title and end cards), the voiceover and music, the promo trailer and Blender renders. |
| [`voice.json`](voice.json) | **The approved voice and pacing for every video**: the voice, its delivery, the mix levels, the pace and the caption look. |

**The finished videos are on YouTube, not in the repository.** Up to December 2026 they were committed with Git LFS; they were taken out so that a clone needs no Git LFS. Everything that makes them is kept here: each video's recorder, `story.py` (captions, spoken lines, cards), subtitles (`.srt`), slides and start-up files, and the shared tools. **No mp4 goes into the repository from now on:** `.gitignore` ignores every `*.mp4` (except the short docs clips in `manual/assets/media/`). Keep takes, drafts and renders outside the repository and publish the finished video on YouTube.

### What a rebuild needs from outside the repository

- **The app on the commit it was recorded on** (named in each video's README), the buck DC-DC example and a solver (the built-in SPARTA is enough).
- **Node.js with Playwright** for the recorders, **Python** with numpy, scipy and Pillow, and **ffmpeg**.
- **The voice:** `pip install piper-tts` and the `en_GB-cori-high` `.onnx` and `.onnx.json` from Hugging Face (URLs in `voice.json`) in `~/.cache/kitherm/voices/`. Some cloud environments block huggingface.co; use one that allows it, or copy the two files in.
- **The Inter font** (`fonts-inter`, read from `/usr/share/fonts/opentype/inter`) for the cards and captions.
- **KiCad's 3D model library** for the heat sources and vias videos (Q2's STEP model): set `KICAD10_3DMODEL_DIR` to a copy when KiCad isn't installed.
- The music bed is synthesised by the scripts, so it needs nothing else.

A rebuild is a new take, not a byte-identical copy: the clicks, timings and mesh counts land slightly differently, and the numbers in the captions are read from the take's own results.

## The house voice and style (`voice.json`)

Use these settings for every new video, so they all sound and look alike.

- **Voice:** *Cori*, UK English, female (Piper `en_GB-cori-high`).
  - Public domain (LibriVox recordings), free to use with no credit needed.
  - The voice files aren't in the repo: download the `.onnx` and `.onnx.json` (URLs in `voice.json`) into `~/.cache/kitherm/voices/`.
- **Delivery, "firm":** chosen over Piper's softer default, which sounded too relaxing.
  - 15 % faster (length scale 0.85);
  - flatter, more matter-of-fact (noise 0.4, noise w 0.5);
  - brighter: a 250 Hz cut, a 3.5 kHz lift, light compression.
- **Mix:** a calm music bed made in the script (`make_voice.py`: pad and soft plucks, no drums).
  - It sits 16 dB under the voice and dips another ~6 dB while the voice speaks.
  - The mix comes out at about −16 LUFS.
- **Pace:**
  - the recording plays at 1.25×;
  - after a spoken line, a quiet hold plays at 3× and lasts at most 0.6 s;
  - page scrolls with no line over them play at 2.5×.
- **Look:**
  - captions centred at the bottom, a heading and one line under it;
  - a 4 s title card, with the disclaimer "AI-generated video · made with instructions from KiTherm's author";
  - a 5 s end card.
- **Frame rate:** 30 fps for every video (Sam, Dec 2026), including the spots and any 3D or Blender capture.

## Making a video like the quick start

From the repository root, with the app running (`python -m kitherm ui --port 8790 --no-browser`) on a fresh copy of the example (no `.thermal.json`, no `thermal_sim/`):

```bash
node docs/videos/tools/record_quickstart.js http://localhost:8790/ <take dir>
```

```bash
python docs/videos/tools/make_voice.py <take dir> <voice dir>
```

```bash
python docs/videos/tools/make_quickstart.py <take dir> picture.mp4 --voice-lengths <voice dir>/lines.json --meta "tets=679 k"
```

```bash
python docs/videos/tools/make_voice.py <take dir> <voice dir> --video picture.mp4
```

What each command does:
1. **The recorder** clicks through the app with a visible cursor, saving the frames and a log of every click and hold.
2. **`make_voice.py`** (first run) speaks the lines and writes their lengths to `lines.json`.
3. **`make_quickstart.py`** cuts the video: captions, gentle zooms, the cards, and faster quiet holds.
4. **`make_voice.py --video`** (second run) adds the voice and music to the cut, giving `picture_voice.mp4` and `picture_music.mp4`.

For a new video:
- the click path lives in its own recorder (`record_quickstart.js`, `record_heatsources.js`);
- the title and end cards, the captions (`CAPTIONS`) and the spoken lines (`LINES`) live in the video's own `story.py` (`quickstart/story.py`, `heatsources/story.py`), with the values read from the take's results;
- pass `--story <folder>/story.py` to `make_quickstart.py` and to both runs of `make_voice.py`. Without it, they use the quick start's story.

Keep `voice.json` as it is, so the new video matches.
