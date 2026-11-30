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

![The buck DC-DC board, 3D temperature](../../docs/images/buck_dcdc_temperature.png)

## The setup (`buck_dcdc.thermal.json`)

- **Heat sources:** 3.5 W in all. Q2 2 W; Q1, L4 and U1
  0.5 W each, as SMD package boxes.
- **Boundaries:** natural convection and radiation (ε 0.9) on every face,
  still air at 25 °C.
- **Solver:** SPARTA (built in).
- **Copper:** the built-in reader, or KiCad's exact shapes when `kicad-cli`
  (KiCad 9 or later) is found.

## Results

`kitherm run examples/buck_dcdc/buck_dcdc.thermal.json`, in a 4-core cloud
container: 2.0 M elements, 8 min for the build and the solve (the natural
convection loop needs 3 solves), 3 GB peak.

| Part | Power | Tmax | Rise | Rth |
|---|---|---|---|---|
| Q2 | 2.0 W | 93.5 °C | 68.5 K | 34.3 K/W |
| L4 | 0.5 W | 88.2 °C | 63.2 K | 126.3 K/W |
| Q1 | 0.5 W | 86.7 °C | 61.7 K | 123.4 K/W |
| U1 | 0.5 W | 76.2 °C | 51.2 K | 102.3 K/W |

Energy balance: 3.500 W in, 3.500 W out. The parts heat each other through the
board's copper: L4 and Q1 read nearly as hot as Q2 at a quarter of its power.

`thermal_sim/` is not shipped. It is rebuilt on the first build.

## Try next

- **A fan:** *Boundary conditions › Airflow around the board › Fan*, e.g.
  2 m/s from the left, with *parts in the air's way* ticked (C1, J1, J2 and
  L2 on top, L1 and L3 below). The airflow simulation then follows the air
  around those parts.
- **Still air with buoyancy:** *Airflow › Still air* (the airflow simulation
  with buoyancy), instead of the textbook natural-convection h.
- **The real parts:** *Part models* uses the embedded STEP models of L4 and U1
  instead of boxes.

## Studies on this board

- [`case_studies/airflow_verification`](../../case_studies/airflow_verification):
  the board in still air to 2 m/s, with and without its obstacles, laminar and
  LVEL, against the textbook methods.
- [`docs/natural_convection`](../../docs/natural_convection): the natural
  convection h per surface, and its slide deck.
