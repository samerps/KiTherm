# MHz inverter (Design 2)

A 4-layer, 70.25 × 40 mm, 0.88 mm thick inverter board.
- **Power stage:** a dual MOSFET (Q2, PowerPAK 1212-8 Dual) driven by U1
  (VSSOP-8 with exposed pad).
- **Inductors:** four 150 µH inductors (L1–L4, Würth WE-PD 1280, 12 × 12 mm)
  around a large ZVS inductor (L5, 30 × 35 mm, 13.5 mm tall).
- **Connectors:** U.FL connectors and test points on top; 1.27 mm pin
  sockets on the bottom.

```bash
kitherm examples/mhz_inverter/MHz_Inverter_Design_2.thermal.json
```

| Still air (buoyancy) | Fan at 2 m/s |
|---|---|
| ![The MHz inverter in still air: the board's temperature and the warm air rising above it](../../docs/images/mhz_inverter_still_air_temperature.png) | ![The MHz inverter with a fan at 2 m/s: cooler board, the air carried to the right](../../docs/images/mhz_inverter_fan_air_temperature.png) |
| ![The still air's speed: a plume rising from the parts](../../docs/images/mhz_inverter_still_air_speed.png) | ![The fan's air speed, with the wake behind the tall parts](../../docs/images/mhz_inverter_fan_air_speed.png) |

## The setup (`MHz_Inverter_Design_2.thermal.json`)

- **Heat sources:** L1–L4, Q2 and U1, 0.5 W each. L1–L4 are 12 × 12 ×
  7.46 mm blocks (box sources; no 3D model needed).
- **Air:** still air with buoyancy, the airflow simulation (SPARTA flow
  engine), LVEL turbulence. Natural convection and radiation elsewhere.
- **Copper from KiCad** (`copper_source: kicad`, needs kicad-cli 9 or
  later).
- **Solder mask from the board.**
- **Parts in the air's way:** taller than 2 mm. L5 is the big one; the
  connectors and test points are the rest.

`thermal_sim/` is not shipped. It is rebuilt on the first build (the copper
STEP from kicad-cli is about 10 MB).

## 3D models

- **L5 (the ZVS inductor):** its vendor 3D model is not included. Its height, 13.5 mm, is typed in the project
  (`parts_override`), so it stays in the air's way at its real height; its
  outline is the footprint's (36 × 30.5 mm).
- **KiCad library:** `${KICAD10_3DMODEL_DIR}` and `${KICAD9_3DMODEL_DIR}`
  for the passives, the pin sockets, Q2 and U1.
- **No model:** L1–L4 (WE-PD 1280) and the test points TP5 / TP6
  (Keystone 5015) have no 3D model in KiCad's library, so none is attached:
  L1–L4 are box sources, and the test points keep their estimated height,
  or the height typed in the parts table. The U.FL connectors use KiCad's
  Molex U.FL model.

## What this board found

- **Touching GND pours would not mesh.** Copper exported by KiCad has pours
  on the same layer that touch along an edge. Gmsh's fuse split them into
  slivers, and every board from this KiCad version failed to mesh. The fix
  was a fuzzy 2D fuse (`model.FUSE_TOL`, 10 nm).
- **Obstacle heights differed between the Board view and the air box.** In
  the Board step, L5 stood 13.5 mm tall (from its 3D model, which is not included here). The Mesh
  step's air box drew it at the 5 mm estimate. The two views used different
  rules:
  - the air box ignored heights typed in the parts table;
  - it read heights from the model's name (`CP_Elec_10x10.5`), which the
    Board view didn't;
  - the Results air view kept the obstacles it loaded first.

  Now both views follow one order: a typed height, then the 3D model, then
  the model's name, then the estimate (`server.estimate_height`,
  `airbox.obstacle_boxes`). The Results air view draws the obstacles the
  air was solved with. The Mesh step's 3D view names each obstacle's height
  and its source on hover.
- **Read the sizes before building the air mesh.** The air mesh is keyed by
  the obstacle boxes. After *Read sizes from 3D models* (or a typed height),
  the Mesh step asks for a rebuild, and the new air mesh has L5 at 13.5 mm.

## Airflow sweep: still air to 2 m/s, with buoyancy and obstacles

![The air mesh around the MHz inverter: the box, the inlet and the parts in the air's way (L5 the tallest)](../../docs/images/mhz_inverter_mesh_air.png)

**Setup:**
- the user's project: L1–L4, Q2 and U1 at 0.5 W each (3 W); the board's
  solder mask;
- their air mesh settings: near 0.5, parts 0.4, surface 0.2 and far 4 mm;
- their `thermal_sim/parts.json`, which gives 11 obstacles: L5 13.5 mm;
  J1, J6 and J9 4.6 mm; J8 3 mm (estimate); C3, C4, C6, C7, C11 and C12
  2.5 mm;
- the air comes in from −x. Upstream of L5 are L1, L2, U1 and Q2; Q2 sits
  right at L5's leading face. L3 and L4 are behind L5.

**Methods:**
- still air to 0.5 m/s: LVEL with buoyancy, and laminar in still air;
- 1 and 2 m/s: forced LVEL;
- the quick method at every speed.

**Hottest point, °C:**

| Air | Q2 | U1 | L1 | L2 | L3 | L4 | Quick, Q2 |
|---|---|---|---|---|---|---|---|
| 2 m/s | 48.08 | 46.73 | 39.40 | 39.57 | 41.26 | 41.40 | 48.26 |
| 1 m/s | 54.19 | 52.74 | 45.54 | 45.76 | 47.05 | 47.06 | 51.56 |
| 0.5 m/s | 62.46 | 60.76 | 53.72 | 53.96 | 54.76 | 54.72 | 54.49 |
| 0.25 m/s | 67.54 | 65.74 | 58.88 | 59.17 | 58.95 | 58.90 | 56.61 |
| 0.1 m/s | 71.05 | 69.39 | 62.88 | 63.17 | 61.08 | 61.01 | 58.13 |
| still air | 72.83 | 71.36 | 65.04 | 65.30 | 61.73 | 61.69 | 58.96 |

LVEL with buoyancy up to 0.5 m/s, forced LVEL at 1 and 2 m/s. Results in
`case_studies/airflow_verification/results.json` (`mhz_obstacles_a`, `_b`,
`_q`); plot `case_studies/airflow_verification/figs/mhz_obstacles_sweep.png`.

**What it found:**
- **A fan at 2 m/s takes Q2 from 72.8 to 48.1 °C.** The first 0.1 m/s
  buys only 1.8 K: the fan is no stronger than the air the parts already
  lift (0.15 m/s).
- **L5 shelters L3 and L4.**
  - At 0.1 m/s, L1 and L2 cool by 2.2 K, L3 and L4 by 0.7 K.
  - From 0.5 m/s on, L3 and L4 run 1–2 K hotter than L1 and L2: they sit
    in L5's wake, in air the upstream parts have heated.
  - The quick method gives every face the same h, so it has L3 and L4
    2.3 K cooler than L1 and L2 at every speed: the opposite.
- **The quick method reads cool in slow air:** Q2 13.9 K cool in still
  air, 12.9 K at 0.1 m/s, 10.9 K at 0.25, 8.0 K at 0.5 and 2.6 K at 1. At
  2 m/s it reads 0.2 K warm. As on the 4-layer buck DC-DC board, the correlations read cool on this small board.
- **Laminar and LVEL agree in still air** (within 0.08 K).
- **Laminar at 0.1 m/s has no steady flow.** In 6 rounds (2 h, then the
  container restarted) its flow's change never fell below 1.2 % per step,
  and climbed back to 5.4 % in round 4. Q2 swung between 71.06 and
  71.31 °C (LVEL: 71.05). At 0.1 m/s the fan is about as strong as the
  rise, and the air passes the 30 mm L5 at Re ≈ 190: the plume bends and
  the wake moves. LVEL's eddy viscosity damps it. So laminar was left
  out above still air; use LVEL in slow forced air past a tall part.
- **Forced LVEL at 2 m/s stalled on the user's Mac** (the change flat at
  3.3–3.6 % from step 19, stopped at 25). With local pseudo-time steps
  (CFL 5, now the default for forced LVEL) it settled here on the same
  air mesh (key `8b75a62f382c`) in 30 steps, the change falling at every
  step. See "Forced LVEL: pseudo-time steps" below.
- **0.5 m/s ran to the 12-round cap.** Q2 held at 62.41–62.46 °C from
  round 5, but the board's and the air's heat per tile differed by
  0.5–0.84 %, against the loop's 0.5 %: the buoyant flow settles to about
  1 % per round, and that much stays.

**Against the user's Mac (still air, LVEL):** with the obstacles the Mac
had (no `parts.json`: L5 5 mm, connectors 3 and 8.5 mm), every part
within 0.08 K:

| | Q2 | U1 | L1 | L2 | L3 | L4 |
|---|---|---|---|---|---|---|
| Mac | 73.19 | 71.85 | 65.50 | 65.74 | 61.72 | 61.66 |
| Container | 73.12 | 71.78 | 65.43 | 65.69 | 61.67 | 61.61 |

With the `parts.json` heights (L5 13.5 mm), Q2 reads 0.3 K cooler.

**Cost** (this container, CPU, 4 cores):
- buoyant: 58–161 min a run, 4–12 rounds, at 12 GB. The buoyant air box
  is taller (57 mm above the board against 24): 488 k nodes, 2.53 M tets.
- forced: 38–51 min, 3–4 rounds, at 9.4 GB (476 k nodes, 2.46 M tets).
- The Mac's GPU did still-air LVEL in 17 min, at 6.9 GB.

**How it was run:**

```bash
python case_studies/airflow_verification/buck_obstacles_sweep.py \
  --project <the project>.thermal.json --board "MHz inverter" --setup mhz \
  --key mhz_obstacles_a --speeds 0,0.1,0.25,0.5 --methods lvel,laminar \
  --fields drop --slots <dir> --budget 14 --need 1.5,11,10 \
  --expect-obstacles C11,C12,C3,C4,C6,C7,J1,J6,J8,J9,L5
python case_studies/airflow_verification/buck_obstacles_sweep.py --report --setup mhz
```

### Forced LVEL: pseudo-time steps

The flow's steady steps (Picard, with Anderson acceleration) took the
whole step each time. On the forced mesh at 2 m/s the change fell to
3.3 % and stayed there on the user's Mac. Now each forced LVEL step adds
a local pseudo-time step: dt per node = CFL × h / |u|, with CFL 5
(`airbox.FLOW_CFL_LVEL`; `KT_FLOW_CFL_LVEL=0` turns it off). The slow air
by the parts moves least per step. The term vanishes once the flow stops
changing, so the settled flow is the same.

| Step | 10 | 15 | 19 | 22 | 25 | 30 | 39 |
|---|---|---|---|---|---|---|---|
| Mac, no pseudo-time | 10.7 % | 4.9 % | 3.4 % | 3.3 % | 3.6 % (stopped) | – | – |
| Container, no pseudo-time | 10.3 % | 4.9 % | 3.3 % | 3.2 % | 3.5 % | 3.7 % | 5.2 % |
| Container, CFL 5 | 5.8 % | 3.4 % | 2.6 % | 2.1 % | 1.5 % | 1.0 % (settled) | – |

The control run (the old settings, allowed 60 steps, the early stop off)
followed the Mac's run to within half a percentage point at every step,
then grew: from 2.9 % at step 20 to 5.2 % at step 39, when it was stopped.
So the plain steps do not get there with more time; the pseudo-time steps
are what settles it.
