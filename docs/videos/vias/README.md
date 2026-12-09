# Vias and thermal vias (work in progress)

The third video, on the buck DC-DC example (`examples/buck_dcdc`). It covers how vias are modelled, the three via models, and how much vias matter, in three cases:

- **plated:** the vias as on the board, plated with 25 µm of copper, not filled;
- **no_vias:** vias turned off;
- **filled:** the vias with a conductive fill of 8 W/mK.

## Status

Draft 2 (half size, 4:00, voiced, −16 LUFS) is from take 4 and is waiting for review. Not done yet:

- the full-size render;
- the thumbnail;
- the YouTube description;
- a row in [`../README.md`](../README.md), and the item in [`../PLAN.md`](../PLAN.md) (tick it after the upload);
- the mp4 and srt here (in LFS), once final.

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

## Take 4's numbers

| Case | Q1 | U1 | Q2 | L4 |
|---|---|---|---|---|
| plated, T max | 38.34 °C | 32.64 °C | 44.75 °C | 37.91 °C |
| no_vias, Δ | +14.2 K | +9.7 K | +16.2 K | +12.9 K |
| filled, Δ | −0.13 K | −0.10 K | −0.16 K | −0.12 K |

- **k_eff of the 0.3 mm vias:** 121.6 W/mK from the area formula; 125.6 from the 2D cell (+3.3 %); 127.2 with the fill (area formula).
- **Energy balance:** 3.5 W in and out in each case.
- **Meshes:** about 5 min (712 k tets) with vias; about 2 min (487 k tets) without. Each solve takes about 20 s (SPARTA, CPU).

## Rebuilding it

Recorded on KiTherm main at 91e4048 (build 28). Before each take:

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

## Open points

- **Colour scales:** each cross-section in the results has its own automatic colour scale. A shared scale (for example 25 to 61 °C) would make the two pictures comparable by colour.
- **A stale value in the app:** in the Vias step, after the fill is changed, the "2D" value shown beside the area formula's k stays the empty via's cell value until the via types are fetched again (for example, by changing the via model).
