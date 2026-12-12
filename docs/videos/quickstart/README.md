# KiTherm quick start

The [quick start video on YouTube](https://youtu.be/mEjBIi8OUYw) (2:50, 1920×1080) takes you from a KiCad board to the results with the basic minimum settings. The mp4 isn't kept in the repository; [Rebuilding it](#rebuilding-it) makes it again. Subtitles of the voiceover are in [`kitherm_quickstart.srt`](kitherm_quickstart.srt).

It's an AI-generated video, made with instructions from KiTherm's author. The voice is a synthetic voice (Piper, Cori).

## What it shows (`examples/buck_dcdc`)

1. **Board:** open `buck_dcdc.kicad_pcb` through *Browse… › KiTherm examples*, then *Read sizes from 3D models*.
2. **Heat sources:**
   - Q1 and U1 are typed in; Q2 and L4 are clicked in the 3D view.
   - The cards keep their defaults.
   - Q2 is set to 2 W and the others stay at 0.5 W, for 3.5 W in total.
3. **Part models:** optional, not used.
4. **Materials and geometry:**
   - stack-up thicknesses *All as in the board file*;
   - board materials and copper features at their defaults;
   - *Model: all nets*;
   - region *Whole board*.
5. **Vias:** *Auto*. The advanced options are shown but not changed.
6. **Boundary conditions:**
   - *Cold plate under the board*: a fixed 25 °C under the whole board. This shows how hot each part gets above the bottom surface, which is usually the very first thermal simulation you run.
   - The solder mask is read from the board.
7. **Mesh:** *Auto all sizes*, then *Build mesh*: 679 k tetrahedra, about 4 min.
8. **Solve:** the built-in SPARTA solver, 12 s.
9. **Results:** top, bottom, cross-section, 3D and h map.

| Part | Power | T max | Rise above the 25 °C bottom |
|---|---|---|---|
| Q2 | 2 W | 44.0 °C | 19.0 K |
| Q1 | 0.5 W | 37.8 °C | 12.8 K |
| L4 | 0.5 W | 37.4 °C | 12.4 K |
| U1 | 0.5 W | 32.5 °C | 7.5 K |

Recorded on KiTherm main at 99ff067, which includes the fix for issue #22 (the cold plate through the mask, PR #23). Natural convection, airflow and part models are covered in later videos.

## Rebuilding it

See [`../README.md`](../README.md). The scripts are in [`../tools/`](../tools/), and the voice and pacing settings are in [`../voice.json`](../voice.json).
