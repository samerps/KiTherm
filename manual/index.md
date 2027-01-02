---
hide:
  - toc
---

# KiTherm Manual

3D steady-state thermal simulation for KiCad boards, set up step by step in
your browser: a `.kicad_pcb` in, the temperature of every part out.

<p class="kt-note">Early development, written by Claude under the author's
direction: check anything critical by measurement or with an established tool.
<a href="start/about/">About KiTherm</a> ·
<a href="kitherm-docs.pdf">The whole manual as a PDF</a></p>

## Getting started

<div class="kt-links" markdown>

- [Installing KiTherm](start/install.md)
- [Starting KiTherm](start/start.md)
- [Quick start video (2:50)](https://youtu.be/mEjBIi8OUYw)
- [Heat sources and 3D part models video (2:56)](https://youtu.be/zeEdL-ep4wY)
- [Modelling vias video (4:46)](https://youtu.be/AF-ohvBx88g)
- [Voxel-based solver video (0:50)](https://youtu.be/qjmqAy0KI-M)
- [Joule heating solver video](https://youtu.be/ZH0CrUTSxSM)

</div>

## The steps

The app walks you through nine steps, in this order.

<div class="kt-cards">
<a class="kt-card" href="steps/board/"><img src="assets/cards/board.jpg" alt=""><b>1 · Board</b><span>Open the KiCad board: copper, stack-up, vias and parts.</span></a>
<a class="kt-card" href="steps/heat-sources/"><img src="assets/cards/sources.jpg" alt=""><b>2 · Heat sources</b><span>Pick the parts that get hot and give each its watts.</span></a>
<a class="kt-card" href="steps/part-models/"><img src="assets/cards/parts.jpg" alt=""><b>3 · Part models</b><span>A box, or the part's own 3D model with the die inside.</span></a>
<a class="kt-card" href="steps/materials-and-geometry/"><img src="assets/cards/materials.jpg" alt=""><b>4 · Materials &amp; geometry</b><span>The layers, their thickness and what they are made of.</span></a>
<a class="kt-card" href="steps/vias/"><img src="assets/cards/vias.jpg" alt=""><b>5 · Vias</b><span>How the vias carry heat down through the board.</span></a>
<a class="kt-card" href="steps/boundary-conditions/"><img src="assets/cards/bcs.jpg" alt=""><b>6 · Boundary conditions</b><span>Where the heat goes: cold plate, still air or a fan.</span></a>
<a class="kt-card" href="steps/mesh-or-voxel-grid/"><img src="assets/cards/mesh.jpg" alt=""><b>7 · Mesh or voxel grid</b><span>Small elements, finer where it matters, or the voxel grid's cells.</span></a>
<a class="kt-card" href="steps/solve/"><img src="assets/cards/solve.jpg" alt=""><b>8 · Solve</b><span>Run the solver: one case, a sweep or a coupling matrix.</span></a>
<a class="kt-card" href="steps/results/"><img src="assets/cards/results.jpg" alt=""><b>9 · Results</b><span>Temperatures, maps, sections and where the heat leaves.</span></a>
</div>

## More

<div class="kt-cards">
<a class="kt-card" href="reference/voxel-method/"><img src="assets/cards/voxel.jpg" alt=""><b>Mesh or voxel</b><span>Two ways to solve: a Gmsh mesh anywhere, or a voxel grid on the GPU.</span></a>
<a class="kt-card" href="examples/buck_dcdc/"><img src="assets/cards/examples.jpg" alt=""><b>Examples</b><span>Ready-to-run boards: a buck converter and a MHz inverter.</span></a>
<a class="kt-card" href="case-studies/"><img src="assets/cards/studies.jpg" alt=""><b>Case studies</b><span>KiTherm against published measurements and textbook answers.</span></a>
<a class="kt-card" href="reference/command-line/"><img src="assets/cards/reference.jpg" alt=""><b>Reference</b><span>The command line, the model, part models, files and fixes.</span></a>
<a class="kt-card" href="background/summary/"><img src="assets/cards/background.jpg" alt=""><b>Background</b><span>KiTherm at a glance, and the studies behind it.</span></a>
</div>
