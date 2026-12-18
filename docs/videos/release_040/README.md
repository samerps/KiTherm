# KiTherm 0.4.0: introducing the voxel-based solver (spot)

The 0.4.0 release spot, in the [step-by-step spot](../step_spot/) style: no voice, music and UI sounds, the app's
own cards on a light canvas, serif captions. 50 s at 30 fps, 16:9 (YouTube) and 4:5 (LinkedIn, Instagram) from
one stage. Thumbnail: `thumbnail_040.html?v=a` (Sam's pick, Dec 2026). No mp4 here: renders stay outside Git.

## Story

| Scene | Caption | What is on screen |
|---|---|---|
| Title | Version 0.4.0: introducing the voxel-based solver | horizontal logo |
| Method | Two ways to solve the same board. | the app's Method card, mesh, then the voxel grid picked |
| How | How each one sees your board. | the mesh vs voxel illustration (below) |
| Grid | No mesh to build. A grid of cells. | Cell sizes card; 3.16 M cells, made in 1 second |
| Section | True to scale, vias and all. | section through the 5×6 mm power MOSFET and its vias |
| Solve | Solved on your Mac’s GPU. | 3D temperature orbit, the table, MOSFET to cold plate 8.5 vs 8.1 K/W (voxel vs mesh) |
| Speed | 7 to 17× faster than the mesh. | `case_studies/voxel_method` (buck board, same M4 Mac) |
| Measured | Checked against 30 measured boards. | `case_studies/voxel_studies`: within −3.8 to +5.2 % of the mesh; fan within 4.8 % of the measurements |
| More | Also new in 0.4.0. | air and fans, STEP part models, automatic cell size, coupling/sweeps/reports |
| End | Apple Silicon Macs today. More GPUs later. Free and open source. | stacked logo |

The stage is timed for 62.7 s and played at `RATE = 62.7 / 50` (Sam asked for about 50 s); `seek`, `END`
and the sound cues are all scaled, so change `RATE` to change the length.

## Mesh vs voxel illustration

`make_how.py` builds a true-scale 2D section (a power MOSFET on a 4-layer board with four vias and a small chip,
over a cold plate): a graded Delaunay mesh whose points sit on every material edge, a rectilinear voxel grid
(0.2 mm columns, rows on every layer face, each cell the material at its centre), and a steady 2D heat solve
(die heated, cold plate at 0) sampled per triangle and per cell. The stage draws both on canvases and colours
them hottest first. It is a picture of the idea, not of KiTherm's 3D meshes.

## YouTube description

Same layout as the other videos (see `../vias/README.md`); no chapters, since the spot is under a minute.

```text
KiTherm 0.4.0: introducing the voxel-based solver. 3D thermal simulation for KiCad.

KiTherm can now solve your board in a second way. Next to the mesh method (Gmsh mesh, then the solve), the new voxel method puts the whole board on a grid of cells: no mesh to build, each cell takes its material, and the solve runs on your Mac's GPU. You pick the method when you set up the project.

What the video shows:
- how the mesh and the voxel grid each see a section through a power MOSFET, its vias and the board
- the grid made automatically: 3.16 M cells in about a second
- the 5×6 mm power MOSFET to the cold plate: 8.5 K/W on the voxel grid vs 8.1 K/W on the mesh
- 7 to 17× faster than the mesh method on the same board and Mac
- checked against 30 boards with published θJA: within -3.8 to +5.2 % of the mesh method, and within 4.8 % of the measurements with a fan
- also new in 0.4.0: still air and fans in the same grid, STEP part models, automatic cell size, coupling, sweeps and reports

The voxel solver runs on Apple Silicon Macs today; more GPUs later.

KiTherm (free, open source): https://github.com/samerps/KiTherm
Release 0.4.0: https://github.com/samerps/KiTherm/releases/tag/v0.4.0
Documentation: https://samerps.github.io/KiTherm/
Quick start video: https://youtu.be/mEjBIi8OUYw

AI-generated video, made with instructions from KiTherm's author. No voice; music and sounds synthesized.

#KiCad #PCB #ThermalSimulation #kitherm
```

## Rebuild

```bash
cd docs/videos/step_spot          # reuse its assets/ (fonts, logos) and tools; see its README
python ../release_040/make_how.py assets          # assets/how.json + how.js
# assets/v040/: crops of the real app on examples/buck_dcdc with "method": "voxel" (light theme, 2x):
#   method_mesh.png, method_voxel.png (Method card), cellsizes.png (Cell sizes card), sec_q2_b.png (section
#   through the MOSFET), table.png (results table), res3d_c/f_0000..0119.jpg (grab_3d.js --only res3d, crop.py)
#   In a cloud container KITHERM_VOXEL_BACKEND=shim runs the GPU kernels on the CPU; keep "CPU shim" out of crops.
cp ../release_040/*.html .
for f in 169 45; do node record.js release_040.html out_$f --fmt $f && python make_bed.py bed_$f.wav out_$f/cues.json
  ffmpeg -framerate 30 -i out_$f/f_%05d.jpg -i bed_$f.wav -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k -shortest spot_$f.mp4; done
# thumbnails: canvases of the How scene (#cm, #cv at t = 12.6 s and 16.4 s) in assets/thumb040/, then
#   thumbnail_040.html?v=a|b|c screenshotted at 1280x720, deviceScaleFactor 2
```
