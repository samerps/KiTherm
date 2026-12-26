"""Current in the copper: voltage drop, current density and copper loss of the
nets the project gives a current (``currents`` in the project file).

    spec.py     the project's currents: which pads, how many amps, DC or ripple
    copper.py   one net's copper as flat faces per layer, with its soldered pads
                and drill holes cut out: KiCad's own (kicad-cli, one net at a
                time), else read from the board file
    sheet.py    the electrical solve: a triangle mesh per copper layer, joined
                by the via and plated-hole barrels, linear finite elements
    run.py      every net of a project; the tables ``kitherm current`` prints

What the model assumes:

- Copper is thin (35 to 70um) beside its width, so the current is even
  through its thickness: one flat sheet per layer. Square cells were tried and
  read 4.5 to 26% high on angled tracks; triangles follow every edge.
- A soldered pad is one voltage (the part's terminal spreads the current); the
  first pad of a net is 0 V. The solder feeds the copper from
  above, which costs a pad's edge 0.44 x the copper thickness of extra length
  (copper.PAD_EDGE); it counts where two pads are a millimetre apart.
- A via is its plated barrel between the layers it touches; the plating lies
  inside the drill, as in model.vias.via_k_eff. In each sheet it is a hole the
  current flows round, helped past it by the plating.
- Solder or a lead in a plated hole is left out, except where the hole is a pad
  with a current: its lead joins every layer.
- DC and ripple are two solves of the same net, each with currents that add up
  to zero. Their losses add, as the mean of (DC + AC)^2 has no cross term.
- Skin and proximity effects are left out, so ripple loss reads low when
  copper is thicker than the skin depth (92um at 500 kHz) or when the current
  crowds towards its return path.
"""
