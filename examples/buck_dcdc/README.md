# Buck DC-DC converter (LM5146)

A 4-layer, 50 × 46 mm synchronous buck converter (up to 100 V in) built around
the TI LM5146 controller (U1, VQFN-20).
- **Power stage:** two 5 × 6 mm MOSFETs (Q1, Q2).
- **Power inductor:** L4, a Vishay IHLP-4040 (about 10 × 10 mm).
- **Input filter:** L1 and L3, with ceramic and electrolytic bulk capacitors.

The board was imported from Altium. Several parts carry their manufacturers'
3D models embedded in the `.kicad_pcb` (U1, L1, L3, L4, J1, J2, D1, R5, LED1),
so the board opens in KiCad 10 with its 3D view complete and KiTherm can read
those parts' real sizes. Reading embedded models needs `zstandard` (built into
Python 3.14).

```bash
kitherm examples/buck_dcdc/buck_dcdc.thermal.json
```

![The buck DC-DC board as KiCad renders it, next to its temperature](../../docs/images/buck_dcdc_board_temperature.png)

## The setup (`buck_dcdc.thermal.json`)

- **Heat sources:** 3.5 W in all. Q2 2 W; Q1, L4 and U1
  0.5 W each, as SMD package boxes the size of their 3D models: Q1 and Q2
  6.15 × 5.15 × 1.03 mm, L4 10.92 × 10.30 × 4.0 mm, U1 3.5 × 4.5 × 0.9 mm.
  L4's footprint has no fab or courtyard outline, so its box was first
  taken from its two pads (12.1 × 3.3 × 1 mm), which read it 9 K too hot.
- **Boundaries:** natural convection and radiation (ε 0.9) on every face,
  still air at 25 °C.
- **Solver:** SPARTA (built in).
- **Copper:** the built-in reader, or KiCad's exact shapes when `kicad-cli`
  (KiCad 9 or later) is found.

## Results

`kitherm run examples/buck_dcdc/buck_dcdc.thermal.json`, in a 4-core cloud
container: 2.7 M elements, 10 min for the build and the solve (the natural
convection loop needs 3 solves), 3.9 GB peak.

| Part | Power | Tmax | Rise | Rth |
|---|---|---|---|---|
| Q2 | 2.0 W | 88.6 °C | 63.6 K | 31.8 K/W |
| Q1 | 0.5 W | 81.5 °C | 56.5 K | 113.0 K/W |
| L4 | 0.5 W | 79.1 °C | 54.1 K | 108.2 K/W |
| U1 | 0.5 W | 73.3 °C | 48.3 K | 96.7 K/W |

Energy balance: 3.500 W in, 3.500 W out. The parts heat each other through the
board's copper: Q1 and L4 read within 10 K of Q2 at a quarter of its power.

![The temperature laid over the board](../../docs/images/buck_dcdc_overlay.png)

The pictures are made by [`docs/images/make_buck_images.py`](../../docs/images/make_buck_images.py)
from a `kicad-cli pcb render` of the board and the solved field.

`thermal_sim/` is not shipped. It is rebuilt on the first build.

## Try next

- **A fan:** *Boundary conditions › Airflow around the board › Fan*, e.g.
  2 m/s from the left, with *parts in the air's way* ticked (C1, J1, J2 and
  L2 on top, L1 and L3 below). The airflow simulation then follows the air
  around those parts.
- **Still air with buoyancy:** *Airflow › Still air* (the airflow simulation
  with buoyancy), instead of the textbook natural-convection h.
- **The real parts:** *Part models* uses the embedded STEP models of L4 and U1
  instead of boxes. With U1 split into moulding, lead frame and leads, and a
  0.5 W die added on its exposed pad (U1 then reaches 73.8 °C at the die):

  ![U1 in Part models: its STEP model split into solids, with a die added](../../docs/images/part_models_u1.png)

  ![A true-scale section through U1, with the heat flow from the die to the bottom copper](../../docs/images/u1_section.png)

## The mesh

![The mesh of the buck converter: copper layers, vias, solder and part bodies](../../docs/images/buck_dcdc_mesh.png)

Copper layers, vias, solder and part bodies (each heat source at its 3D
model's size), each its own solid, finer at the parts and pads.

## Studies on this board

- [`case_studies/airflow_verification`](../../case_studies/airflow_verification):
  the board in still air to 2 m/s, with and without its obstacles, laminar and
  LVEL, against the textbook methods.
- [`docs/natural_convection`](../../docs/natural_convection): the natural
  convection h per surface, and its slide deck.
