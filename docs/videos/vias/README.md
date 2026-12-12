# Modelling vias

The [modelling vias video on YouTube](https://youtu.be/AF-ohvBx88g) (4:46, 1920×1080) shows how KiTherm models vias and how much they matter, on the buck DC-DC example (`examples/buck_dcdc`). The mp4 isn't kept in the repository; [Rebuilding it](#rebuilding-it) makes it again. Subtitles of the voiceover are in [`kitherm_vias.srt`](kitherm_vias.srt); the thumbnail is [`kitherm_vias_thumbnail.png`](kitherm_vias_thumbnail.png).

It's an AI-generated video, made with instructions from KiTherm's author. The voice is a synthetic voice (Piper, Cori).

It compares three cases:

- **plated:** the vias as on the board, plated with 25 µm of copper, not filled;
- **no_vias:** vias turned off;
- **filled:** the vias filled solid with copper (398 W/mK).

Three slides are held over the recording through the story's `SLIDES`: Q2 on its pad with its 8 vias at the start (`slides.py`), the via model, one solid prism per via with two ways to find its k (`slide_via_model.py`), and the three cases compared at the end, no vias, plated and copper-filled (`slides.py`, with the sections from `grab_sections.js`). Both cross-sections in the recording use one colour scale (25 to 61 °C).

## YouTube description

The chapter times are from `kitherm_vias.srt` (YouTube needs the first at 0:00 and each at least 10 s long). The hashtags are the quick start's.

```text
Modelling vias in KiTherm: 3D thermal simulation for KiCad.

How vias are modelled, and how much they matter, on a 4-layer buck DC-DC board on a cold plate. Each via becomes one solid 8-sided prism with the drill's area; only its conductivity changes. KiTherm finds that conductivity from an area formula (fast) or a 2D axisymmetric cell (detailed), and Auto picks between them.

Three cases, for the 2 W MOSFET Q2:
- plated vias (25 µm copper): 41.2 °C
- no vias: +19.7 K
- vias filled with copper: -5.6 K

Chapters:
0:00 Q2 and the vias under it
0:18 The Vias step: the holes modelled
1:01 How a via is modelled: one solid prism
1:28 Area formula, 2D cell and Auto; plating and fill
2:19 Case 1: plated vias
2:34 Case 2: no vias
2:56 Case 3: copper-filled vias
3:23 Comparing the three cases
4:09 Cross-section through Q2
4:30 All three cases side by side

KiTherm (free, open source): https://github.com/samerps/KiTherm
Documentation: https://samerps.github.io/KiTherm/
Quick start video: https://youtu.be/mEjBIi8OUYw

AI-generated video, made with instructions from KiTherm's author. Synthetic voice (Piper, Cori).

#KiCad #PCB #ThermalSimulation #kitherm
```

## The story

1. **Intro.**
2. **The Vias step:**
   - the holes modelled: 278 board vias of 0.3 mm, 4 thermal vias in U1's exposed pad, the connector pins (1.2 mm) and the mounting holes (3.2 mm);
   - each via type cut open, then the vias on the board.
3. **The three via models:**
   - the area formula, the fastest;
   - the 2D cell, the most detailed: chosen, computed on screen, then k_cal against the area formula;
   - Auto, recommended.
4. **Plating and fill.**
5. **The three cases,** each meshed and solved under its own case name.
6. **Results:**
   - Compare cases: plated against no_vias (with the difference on the map), then against filled;
   - a cross-section through Q2 at z × 6, first plated, then the same section with no vias.

## The numbers (take 7)

| Case | Q1 | U1 | Q2 | L4 |
|---|---|---|---|---|
| plated, T max | 35.85 °C | 32.41 °C | 41.21 °C | 35.22 °C |
| no_vias, Δ | +16.7 K | +10.0 K | +19.7 K | +15.6 K |
| filled (copper, 398 W/mK), Δ | −4.6 K | −2.2 K | −5.6 K | −3.5 K |

- **k_eff of the 0.3 mm vias:** 121.6 W/mK from the area formula; 125.6 from the 2D cell (+3.3 %); 398 filled with copper (area formula).
- **Energy balance:** 3.5 W in and out in each case.
- **Meshes:** about 5 min (712 k tets) with vias; about 2 min (487 k tets) without. Each solve takes about 20 s (SPARTA, CPU).

## Rebuilding it

Recorded on KiTherm main at 70bbf2f (PR 37 merged). Before each take:

- copy [`start.thermal.json`](start.thermal.json) to `examples/buck_dcdc/buck_dcdc.thermal.json`;
- remove `examples/buck_dcdc/thermal_sim/`;
- start the app on port 8790, with `KICAD10_3DMODEL_DIR` set if KiCad's 3D library isn't installed.

The take runs about 20 minutes and needs about 1.6 GB of frames; the screencast is thinned while meshing. Add `--dry` to check the click path with screenshots instead of frames.

```bash
node docs/videos/tools/record_vias.js http://localhost:8790/ <take dir>
```

Run this twice: the second run times the lines with the take's own voice lengths.

```bash
python docs/videos/tools/make_voice.py <take dir> <voice dir> --story docs/videos/vias/story.py
```

```bash
python docs/videos/tools/make_quickstart.py <take dir> picture.mp4 --story docs/videos/vias/story.py --voice-lengths <voice dir>/lines.json
```

```bash
python docs/videos/tools/make_voice.py <take dir> <voice dir> --story docs/videos/vias/story.py --video picture.mp4
```

Add `--half` to `make_quickstart.py` for a quick draft. The captions, the spoken lines, the cards and the numbers read from the take are in [`story.py`](story.py).

## Thumbnail

[`kitherm_vias_thumbnail.png`](kitherm_vias_thumbnail.png), in the style of the earlier videos: the opening slide's Q2 on its pad, an arrow, and the real barrel → solid prism picture from the via-model slide.

```bash
python docs/videos/tools/make_thumbnail.py q2_pad.png docs/videos/vias/kitherm_vias_thumbnail.png --pair prisms.png --line "Modelling vias" --labels "|In KiTherm: solid prisms" --tag "Tutorial · 3D thermal simulation for KiCad"
```

`q2_pad.png` is the left panel of `slide_q2_vias.png` (crop 110,300 to 910,890); `prisms.png` is `slide_via_model.png` cropped to 100,330 to 950,845 and pasted at y 110 on an 850×680 canvas of (20,29,48). `slides.py` also draws `kitherm_vias_results_card.png`, the three cases on one card, for a short or a post.

## Known issue

- **Cursor:** in the plated cross-section the cursor rests over Q2 after typing the colour range. The closing slide's sections come from `grab_sections.js`, which has no cursor.
