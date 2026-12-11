# How via prisms are meshed

Every via and plated hole is meshed as a volume of its own. Gmsh fills it
with tetrahedra, and it shares its nodes and faces with the laminate and
copper around it, so the mesh is conformal. Its shape is simpler than a real
via, though.

![Vertical cut through a row of vias under Q2 on the buck DC-DC board: the via prisms (red) run through the FR4 (olive) between the copper layers (orange)](section_q2.png)

## What the model builds

- **Shape.** Each via is a solid prism with 8 flat sides and the same
  cross-section area as the drill. For a 0.3 mm drill that is a radius of
  0.158 mm and sides of 0.121 mm. It runs from the top of the bottom copper
  to the bottom of the top copper (blind and buried vias: their own span).
  Flat sides mesh cleanly where a via crosses a thin copper layer. A round
  cylinder gave folded triangles there, and at normal mesh sizes Gmsh
  faceted it to about 6 sides, which lost 8.7 % of its area.
- **No barrel.** The plated wall is not meshed. The prism is solid and gets
  one effective conductivity: the area formula (k_cu × barrel area / drill
  area, plus the fill), or a 2D axisymmetric cell for blind and micro vias
  and custom via types. See [the via validation](../../case_studies/via_validation).
- **Groups.** The prisms are grouped by drill size and span (`via_1`,
  `via_2`, ...). Each group is one body in the solver.
- **Where a via crosses copper.** All solids are joined into one model, and
  where two overlap the copper wins. The slice of a via inside a copper
  layer is plain copper (KiCad's drill holes in the planes are left solid
  for this). A through via is meshed as one piece per stretch of laminate:
  three on the buck board where it meets both inner planes, two in the cut
  above, where In2.Cu has a clearance hole around the vias.
- **Element size.** Vias take the copper size (0.5 mm on the buck board),
  and 0.1 mm close to a heat source. Across its width a 0.3 mm via is one
  element: 8 triangles fanned from a centre node.

![One 0.3 mm via under Q2, cut at mid-board: the 8-sided prism, its edges shared with the FR4 mesh around it](via_zoom.png)

## Measured on the buck DC-DC example

The whole board ([examples/buck_dcdc](../../examples/buck_dcdc)), built in
a 4-core cloud container in 462 s (KiTherm 0.3.0, build 33). The numbers are
in [stats.json](stats.json).

| | |
|---|---|
| Mesh | 524,721 nodes, 2,728,735 tetrahedra |
| Via prisms | 289: 282 vias of 0.3 mm, 4 plated holes of 1.2 mm, 3 of 3.2 mm |
| Tets in vias | 92,418, 3.4 % of the mesh |
| Tets per 0.3 mm via | median 162 (min 140); about 1,200 under Q2 |
| Edge length in vias | median 0.11 mm (0.026 – 0.37 mm, 5 – 95 %) |
| Volume | the meshed via volume equals the CAD volume |

![Cut at mid-board around Q2: the via prisms (red) as small 8-sided islands in the FR4 mesh](plan_q2.png)

## Making the pictures again

```
python -m kitherm build examples/buck_dcdc/buck_dcdc.thermal.json
python docs/via_mesh/make_images.py examples/buck_dcdc/thermal_sim
python docs/via_mesh/make_deck.py
```

`make_images.py` writes `stats.json` and the three cuts (each tetrahedron
crossed by the plane, coloured by its volume). `make_deck.py` builds
`via_mesh_slides.pdf` from them.
