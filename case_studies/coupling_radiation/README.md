# Coupling matrix with radiation: the regression check

`check.py` checks that the coupling matrix (Results › Analysis › Coupling,
`analysis.coupling`) reproduces its case at the case's own powers when the
boundaries radiate.

```bash
python case_studies/coupling_radiation/check.py                  # SPARTA (own solver)
python case_studies/coupling_radiation/check.py --engine elmer   # Elmer (ELMER_CMD or found)
python case_studies/coupling_radiation/check.py --contrast       # also the old, unlinearised unit solves
```

It writes `results_<engine>.json` next to itself and exits with code 1 if a
case misses the 0.1 K tolerance. A run takes about 30 s with SPARTA and
3 min with Elmer.

## The board

`check.py` generates the board (`check.kicad_pcb`, in a scratch folder):
- 30 × 20 mm, 2 layers, 1.6 mm FR-4, 1 oz copper;
- two 5 × 5 mm exposed pads, Q1 at 1 W and Q2 at 0.5 W, each on its own
  12 × 16 mm top copper island, with a full copper pour on the bottom;
- box parts, 1 mm thick, k 20 W/mK.

Every surface loses heat to 25 °C air: the board's top, bottom and edges,
and the parts' tops and sides. Three cases run on one mesh:

| Case | Boundaries |
|---|---|
| `rad` | h 10 W/m²K, and radiation with ε 0.9 |
| `natrad` | natural convection (`h_mode: "natural"`), and radiation with ε 0.9 |
| `conv` | h 10 W/m²K, no radiation (the control, which is exactly linear) |

## What it checks

The coupling matrix comes from one solve per source at 1 W, with the others
off. The what-if superposes those fields. Conduction and a fixed h are
linear; natural convection and radiation are not. The unit solves are
therefore linearised at the case's temperatures:
- natural convection: each surface keeps the h it had in the case;
- radiation: a frozen h on every face, h_rad = εσ(T*² + T_a²)(T* + T_a),
  where T* is the case's temperature there.

So at the case's own powers, the superposed fields must give back the
solved Tmax of every source.

## Results

| Case | Engine | Solved Tmax Q1 / Q2 (°C) | Max difference, linearised | Max difference, before (unlinearised) |
|---|---|---|---|---|
| rad | SPARTA | 108.21 / 90.22 | 0.0000 K | 2.29 K |
| natrad | SPARTA | 98.21 / 81.08 | 0.0000 K | 1.40 K |
| conv | SPARTA | 154.68 / 135.16 | 0.0000 K | (linear) |
| rad | Elmer | 108.21 / 90.22 | 0.0032 K | 2.29 K |
| natrad | Elmer | 98.21 / 81.08 | 0.0031 K | 1.40 K |
| conv | Elmer | 154.68 / 135.16 | 0.0000 K | (linear) |

Before the fix, each unit solve ran its own radiation Newton loop at its own,
much cooler temperatures. Its radiation h was therefore lower than in the
case, and the superposed rises came out too high.

**LibreSolar BMS C1 power stage** (the README's coupling picture; eight TOLL
MOSFETs at 1 W, natural convection, ε 0.9, 1.62 M nodes, SPARTA;
`bms_c1.json`). The board's files are not part of this repository.

| | Full solve | What-if at the case's powers | Max difference | Self / mutual K/W |
|---|---|---|---|---|
| before | 102.2–103.6 °C | 110.9–112.3 °C | 8.71 K | 13.7–15.3 / 9.2–12.7 |
| now | 102.2–103.6 °C | 102.2–103.6 °C | 0.0000 K | 12.6–14.2 / 8.2–11.6 |

**How each solver freezes h:**
- **SPARTA (`fem.py`):** h is frozen at each face Gauss point, the same
  points where it integrates T⁴, so the case is reproduced to round-off.
- **Elmer:** the variant restarts from the case's field (`rad_lin.result`)
  and makes one Picard step, which freezes h per node. Elmer's own base
  solve converges with Newton on nodal-interpolated T⁴, so the match is at
  the discretisation level (0.003 K here) rather than at round-off.
