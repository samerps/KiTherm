# Heat sources, the die and 3D part models

The [heat sources video on YouTube](https://youtu.be/zeEdL-ep4wY) (2:56, 1920×1080) models parts from their real 3D STEP models instead of boxes: a MOSFET with a die inside its package, and an inductor. The mp4 isn't kept in the repository; [Rebuilding it](#rebuilding-it) makes it again. Subtitles of the voiceover are in [`kitherm_heatsources.srt`](kitherm_heatsources.srt).

It's an AI-generated video, made with instructions from KiTherm's author. The voice is a synthetic voice (Piper, Cori).

## What it shows (`examples/buck_dcdc`)

It starts from the quick start's setup: the same board, powers (Q2 2 W, the others 0.5 W) and cold plate.

1. **The heat source card (Q2):**
   - the body size (the package outline, the courtyard, or your own);
   - the type (bare die, SMD package, exposed pad, chip resistor or custom);
   - the contact (the whole body, or the pads only);
   - the body and the solder under it.
2. **Part models, the MOSFET Q2:**
   - *Use the 3D model…* reads the footprint's STEP model: here KiCad's library `TDSON-8-1.step` (a model can also be embedded in the board);
   - *Split by colour:* KiCad's library models are one fused solid, a dark body with silver leads. Each silver patch (a lead, or the thermal pad) is cut out of the body as its own part. This happens automatically for any second colour that covers more than 5 % of the surface, and you can untick it;
   - *suggested roles:* each part gets a role and material from its size, colour and position. The largest solid, the body, makes the heat, and the metal parts carry it. Clicking a row shows why it was suggested;
   - *add a die inside the package*: the die sits on the lead frame's paddle, on silver epoxy, at a default size you can change;
   - the die makes Q2's 2 W, and the rest of the body becomes mould compound (0.8 W/mK);
   - *explode* and the viewer's *opacity* show the die through the moulding.
3. **Part models, the inductor L4:** its STEP model is embedded in the board and already has five separate solids, so each gets its own row with no split. The moulded body makes the heat, the copper terminals carry it, and both pads touch the model through the solder.
4. **Mesh:** *Auto all sizes*, then *Build mesh*: 702 k tetrahedra, about 7 min (the quick start's boxes took about 4 min).
5. **Solve:** the built-in SPARTA solver, about 13 s.
6. **Results:** one row per solid, a cross-section through Q2, and 3D.

| Part | As a box (quick start) | With its 3D model |
|---|---|---|
| Q2 (2 W) | 44.0 °C | 44.8 °C at the die |
| L4 (0.5 W) | 37.4 °C | 39.6 °C |
| Q1 (0.5 W, a box) | 37.8 °C | 37.6 °C |
| U1 (0.5 W, a box) | 32.5 °C | 32.7 °C |

Q2's die comes out close to the box because it sits right on the thermal pad. L4 runs about 2 K hotter with its real model.

Recorded on KiTherm main at 94f360d (build 24). Q2's model is in KiCad's 3D model library. On a machine without KiCad, set `KICAD10_3DMODEL_DIR` to a copy of that library before starting the app.

## Rebuilding it

From the repository root, with the app running and the quick start's saved setup (the `buck_dcdc.thermal.json` that the quick start's recording leaves, with no `thermal_sim/`) in `examples/buck_dcdc/`:

```bash
node docs/videos/tools/record_heatsources.js http://localhost:8790/ <take dir>
```

```bash
python docs/videos/tools/make_voice.py <take dir> <voice dir> --story docs/videos/heatsources/story.py
```

```bash
python docs/videos/tools/make_quickstart.py <take dir> picture.mp4 --story docs/videos/heatsources/story.py --voice-lengths <voice dir>/lines.json --meta "tets=702 k"
```

```bash
python docs/videos/tools/make_voice.py <take dir> <voice dir> --story docs/videos/heatsources/story.py --video picture.mp4
```

The captions, the spoken lines and the cards are in [`story.py`](story.py). The tools are described in [`../README.md`](../README.md).
