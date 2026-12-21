# Step-by-step spot (a new video style, experiment)

A short product spot with no voice: KiTherm's real app cards float on a light canvas, one step at a
time, under a serif caption, with an original music bed and UI sounds. The style takes its cues from
modern product spots (calm pacing, editorial type, real UI instead of screen recordings, "working…"
status lines, a soft glow under the key screen); the colours, type, mark and music are KiTherm's own.

Draft 1 (12 Dec 2026): 50 s, 1920×1080. Draft 2 (12 Dec): 55 s, adds two real 3D views (the board in 3D with
its layers exploding, and the 3D temperature, both slowly orbiting) and a 4:5 cut (1080×1350, LinkedIn and
Instagram feeds) from the same stage (`?fmt=45`). Draft 4 (12 Dec): the final logo (the horizontal logo over the title,
the stacked logo on the end card). Draft 5 (13 Dec): 30 fps (the house frame rate from now on; the 3D orbits
re-taken as 120 frames). Not committed (no mp4 in the repository).

## Scenes (stage.html, `S`)

| t (s) | Scene | Caption |
|---|---|---|
| 0 | Title | Thermal simulation, straight from your KiCad board |
| 4.4 | Board card (copper layers) | Start from the board file. |
| 9.4 | The board in 3D, orbiting, layers exploding (grab_3d.js) | See every layer in 3D. |
| 14.6 | Pick-on-the-board card, four toggles (2 power MOSFETs, controller, inductor) | Pick the parts that make heat. |
| 20.8 | Vias 3D stack | Every via, modelled as built. |
| 25.8 | Surfaces diagram + "Cold plate under the board" | Say where the heat leaves. |
| 30.8 | "Meshing the board…", then the mesh preview (723,797 tetrahedra) | Meshed for you. |
| 37.0 | "Solving…", then the 3D temperature (orbiting), the heat-source table and 8.1 K/W | Solved, part by part. |
| 47.0 | Free and open source / Runs on your own computer / Made for KiCad boards, then the wordmark | |

Numbers: the buck DC-DC example with the vias video's start setup (`docs/videos/vias/start.thermal.json`:
four box sources, the 5×6 mm MOSFET at 2 W, a 25 °C cold plate), solved with SPARTA in the cloud:
8.11 K/W for the MOSFET (the app's Rth column: its rise with all four parts on over its own 2 W).

## Rebuild

```bash
# 1. solve the example and serve the app
cp -r examples/buck_dcdc /tmp/kt/ && cp docs/videos/vias/start.thermal.json /tmp/kt/buck_dcdc/buck_dcdc.thermal.json
python -m kitherm run /tmp/kt/buck_dcdc/buck_dcdc.thermal.json -q          # about 8 min on 4 cores
python -m kitherm ui /tmp/kt/buck_dcdc/buck_dcdc.thermal.json --no-browser --port 8765 &
# 2. assets: app cards, crops, brand, fonts (Source Serif 4, OFL, from github.com/google/fonts)
mkdir -p assets
U="http://127.0.0.1:8765/?open=/tmp/kt/buck_dcdc/buck_dcdc.thermal.json"
node grab_cards.js "$U" assets && node grab_3d.js "$U" assets && python crop.py assets   # 3D: WebGL on SwiftShader
cp ../../logo/kitherm-logo-horizontal.svg ../../logo/kitherm-logo.svg assets/   # the final logo (docs/logo/, PR 46)
curl -L -o assets/SourceSerif4.ttf "https://raw.githubusercontent.com/google/fonts/main/ofl/sourceserif4/SourceSerif4%5Bopsz,wght%5D.ttf"
curl -L -o assets/SourceSerif4-Italic.ttf "https://raw.githubusercontent.com/google/fonts/main/ofl/sourceserif4/SourceSerif4-Italic%5Bopsz,wght%5D.ttf"
# 3. frames, music, video
node record.js stage.html /tmp/frames --fmt 169          # or --fmt 45 for 4:5; 1656 frames, about 2 min
python make_bed.py /tmp/bed.wav /tmp/frames/cues.json    # the music, cued from the stage's CUES
ffmpeg -framerate 30 -i /tmp/frames/f_%05d.jpg -i /tmp/bed.wav -c:v libx264 -crf 18 -pix_fmt yuv420p \
  -c:a aac -b:a 192k -shortest -movflags +faststart kitherm_step_spot.mp4
```

`node record.js stage.html out --stills 2.6,18.5` writes single frames; `?t=12.3` on stage.html shows
one frame in a browser. `styleframes.html?v=b` (4:5, "Do thermal vias matter?") and `?v=c` (the same
results on the app's navy) are the two other concepts' styleframes (`v=b` also needs
`assets/true_plated.png`, the vias short's true-scale section).

## Files

- `stage.html`: every element and its keyframes; `seek(t)` sets the whole frame (no CSS animation, so
  each frame is exact).
- `record.js`: Playwright, steps t at 30 fps and screenshots each frame.
- `make_bed.py`: the music (104 BPM, F major, electric-piano pad, marimba pluck, soft pulse) and the
  whooshes, clicks and chime, cued to the same scene times. Synthesized here, free to use.
- `thumbnail.html`: the YouTube thumbnails (`?v=a` to `f`; d to f use `assets/overlay_board.png`, the top-surface
  temperature laid over a `kicad-cli pcb render --side top --quality high` of the board, lined up on the
  mounting holes).
- `grab_cards.js`, `crop.py`: the app cards (light theme, 2x) from a running UI.
- `grab_3d.js`: the two 3D orbits (120 frames each, 30 fps, the mouse dragging the view; the board's explode slider
  rises in the middle), played back by `orbit()` in stage.html.
