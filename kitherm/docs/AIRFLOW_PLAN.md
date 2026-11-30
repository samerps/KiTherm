# Plan: forced-air cooling (a fan) with the board ↔ air loop

Status (all merged into main):
- **Phase 1 done** (#26): the core (`kitherm/airflow.py`,
  the convection-diffusion solve in `fem.py`) and its verification study,
  `case_studies/airflow_verification`.
- **Phase 2 done** (#27): the air box around a real board
  (`kitherm/airbox.py`), its mesh and tiles, the flow solved once and
  cached, a one-way air check against a solved board case, and
  `python -m kitherm airflow`. It has run on the 4-layer buck DC-DC board and the gate
  driver. The mesh recipe comes from checks H and I in the study.
- **Phase 3 done** (#29):
  - the energy-conserving air temperature solve (divergence form, the own
    solver's default);
  - the loop on the board's own mesh (`airbox.run_board_loop`,
    `python -m kitherm airflow --loop`), first run on the 4-layer buck DC-DC board at 2 m/s;
  - the measured comparison with TI AN-1520 Table 2 (the study's check K).
- **Phase 4 done** (#30): the UI.
  - A *Forced air (fan)* card (now *Airflow around the board*: Off · Still air · Fan) in Boundary conditions (inlet side, speed or
    CFM, walls, advanced box / mesh / tile), checked by `project.validate`.
  - The air box drawn in the Mesh step's 3D view (`GET/POST /api/airbox`).
  - Run starts the `airflow-loop` job stage (`airflow <project> --loop
    --case <case>`), then the report.
  - Results: a *Forced air* card (rounds, heat into the air, outlet air
    rise, per round and per face), the boundary table summed per face, the
    h map per tile with an airflow note.
  - Found while building it: the board's faces under an air tile are larger
    than the tile (STEP shapes against boxes: +8 % on the 4-layer buck DC-DC board top, up to
    +22 % on a small part). Each board tile now gets h_f × A_air / A_board,
    so the board hands the air exactly the heat the air carries.
- **Phase 4b done** (#31): three methods in the card.
  - **Quick:** one textbook flat-plate h, a normal solve, every study works.
  - **Airflow simulation:** the loop.
  - **Saved h:** a loop case's per-tile h, one solve.
  - **The tall-part check** (`airbox.tall_parts`): a heat source higher than
    the laminar layer δ = 5 x / √Re_x sheds a wake. The card warns for the
    quick method.
  - **Study** (`case_studies/airflow_verification`):
    - quick against the study's textbook runs (identical);
    - the tall check on the 4-layer buck DC-DC board and AN-1520;
    - saved h against full loops (within 0.2 K for 0.5× / 2× power, Q2 ×2,
      L4 off).
- **Phase 4c done** (#31):
  - all meshing in the Mesh step: the air mesh is built with the board's, and
    the air mesh shows in the Mesh step's 3D view (walls, board and part
    faces, a cut);
  - the air in Results › 3D: sections of the air's temperature or speed with
    arrows, with the board (`airview.py`, `/api/air3d`);
  - the case keeps the air's temperature (`air_field.npz`); a saved-h case
    gets one air solve for it.
- **Phase 4d done:**
  - **The low-speed sweep** (study, *Slowing the fan*): the forced-only
    methods read hotter than natural convection below about 0.5 m/s on
    The 4-layer buck DC-DC board (Ri > ~0.2). The mixed blend (h_N³ + h_F³)^(1/3) tends to natural
    convection. The decision:
    - the quick method is now the mixed blend;
    - the simulation and saved h warn above Ri 0.2 and are refused at
      0 m/s.
  - **Parts that make no heat as obstacles** in the air (`obstacle_boxes`):
    - on the 4-layer buck DC-DC board, U1's h doubles and Q2's rises by half;
    - the parts' Tmax moves ≤ 0.22 K.
- **Phases 5 and 5b (removed 2026-11-23):** particle animations of the air
  (#33) and of the heat flow (`a636536`). Both passed their checks, but in
  use they were confusing. The static air sections and the h map stay.
- **Phase 6 (done):** buoyancy for still air and slow fans
  (`airflow.buoyancy`).
  - **How:** each round Elmer solves the air's flow and temperature
    together (Boussinesq), restarting from the last round; the tile heats
    come from the energy-conserving air solve, as without buoyancy.
  - **Still air** needed pseudo-time steps (the steady solve from rest
    diverged or stalled) and no initial updraft (it stayed as a draft
    through the open box).
  - **The study's block** (check L): within about 1 % of the rise of one
    coupled buoyant run at 0.5 and 0.1 m/s and in still air; a 2.5× larger
    box changes nothing.
  - **The 4-layer buck DC-DC board, 0–2 m/s:** down to 0.25 m/s the same as without buoyancy on a
    flat board. Below, it matters (still air Q2 99.7 against 126.9 °C). Pseudo-
    time steps below 0.3 m/s (0.1 m/s diverged in the steady iterations).
  - **Found on the way:** still air reads about 15 K above the
    natural-convection correlations (Q2 83.9 °C). The correlations read cool
    on small boards; that was most of the low-speed sweep's gap.
  - **Against measurement (AN-1520, check K):** still air with buoyancy
    reads θJA +7.0 % (Ideal) and −0.5 % (modified JEDEC); the tool's natural
    convection −11.4 / −9.1 % (quick at 0 m/s the same; a fixed h at the
    right rise −6 %). The simulation is the closest still-air method there;
    the correlations read cool, as on the 4-layer buck DC-DC board. Saved h from the buoyant case
    reproduces it in one solve (`still_air_methods.py`).
  - **Natural convection against 22 measured boards** (`case_studies/natural_check`):
    +3.1 % on average, mean |error| 11.4 %, the same as the studies'
    hand-set h (11.1 %). Giving the small faces the board's h is worse
    (14.9 %), so the rule stays; AN-1520's −11 % is that set, not a
    general bias.
  - **A standing board (the 4-layer buck DC-DC board):** blowing up at 0.25 m/s, buoyancy takes
    2.4 K off (0.1 K flat), so it matters at higher speeds than on a flat
    board. Still air reads 5.5 K above the vertical correlations (15.8 K
    flat). Blowing down (opposing) it adds 5.6 K, hotter than still air.
    4–6 rounds instead of 3.
- **Phase 7:** planned (transient: warm-up and pulses), a separate feature
  from the airflow; checked against datasheet Zth(t) curves.

## Goal

Cool a board with a fan: the user sets a box around the board and air
entering one face at a speed (or a fan flow rate). Get board and part
temperatures with that cooling, and show the heat leaving the board into
the airflow (h map, sections).

The airflow side is kept simple. There is no single mesh of air wrapped
around every pin and fillet; the detailed board model stays as it is.

## The loop

```
            ┌───────────── loop until the board and the air agree (4–7 rounds) ─────────────┐
            ▼                                                                                │
 [1] board solve (existing model)  ── mean surface temperature per tile ──▶  [2] air heat solve │
     full STEP parts, copper, vias;                                          box minus slab +   │
     Robin per tile: h_f (T − T_ext)                                         part boxes; the    │
     Elmer or the own solver (SPARTA)                                        velocity from one  │
            ▲                                                                flow solve         │
            └──── h_f = q / (A (T_tile − T_in)),  T_ext = T_tile − q / (A h_f) ◀── heat q per tile ┘
```

- **Tiles:** patches of the solid's surface facing the air, the same patches in
  both meshes. They are tagged by centroid after meshing, with no imprinting:
  - board faces: a square grid (3 mm);
  - part faces: one tile per part and face direction (±x, ±y, top), never
    shared with the board.
- **Air heat solve:** each tile is held at the board's mean temperature for that
  tile. Elmer's nodal reaction loads (or the own solver's, the same formula),
  summed per tile, give the heat each tile hands to the air.
- **The Robin form makes the converged answer exact:**
  - With h_f = q/(A(T − T_in)), the condition is the familiar h(T − T_in)
    (T_ext = T_in).
  - On tiles where that is ill-defined (T close to T_in, or warm air heating a
    cool tile), h_f keeps its last value and T_ext takes up the difference.
  - At the fixed point the board and the air agree on every tile's temperature
    and heat, so the result does not depend on the starting h. The study checks
    this: 0.1×, 1× and 10× the flat-plate h give the same Tmax within the
    tolerance.
- **Stopping:** stop when the board and the air agree on the heat,
  Σ |q_air − q_board| < 0.5 % of the total, and Tmax moves by < 0.5 % of its
  rise. A relative change of h per tile is a poor test: tiles barely warmer
  than the air carry no heat, but their h jumps. No relaxation is needed: it
  converges in 4 rounds from the flat-plate start and 7 from 10× it.
- **The airflow is solved once:** forced convection, constant air properties, no
  buoyancy. Each round is one air heat solve and one board solve.
  - With the own solver, the air matrix is factored once; every later round is
    a back-substitution (0.1 s on the study's coarse mesh).
- **Where buoyancy matters:** see the study's check E for the Richardson-number
  limit.

## What the user sets (new "Airflow" settings on the Boundary conditions step)

| Setting | Default | Notes |
|---|---|---|
| Enable airflow | off | When on, it replaces the convection boundaries on the faces it covers |
| Domain box | margins around the board: upstream 1 × L (≥ 10 mm), downstream 2 × L (≥ 20 mm), sides 0.5 × W (≥ 10 mm), above 20 mm, below 10 mm | Or explicit x / y / z limits; the 3D preview shows the box |
| Inlet face | −x (air flows +x) | ±x, ±y |
| Inlet speed | 2 m/s | Or a fan flow rate in CFM / m³/h, converted to speed over the inlet face |
| Inlet air temperature | ambient | |
| Side / top walls | slip (open air) | Or no-slip (a duct or enclosure wall) |
| Board under / on a floor | air both sides | Or the board bottom on an insulated floor |
| Other tall parts as obstacles | on | Parts that are not heat sources but have a 3D model taller than 1 mm become adiabatic boxes in the air |
| Air mesh size near / far | 0.5 / 4 mm plus boundary-layer cells (from the study) | The board's own mesh is unchanged |
| Tile size | 3 mm | From the study's check D |
| Solver | the project's engine for the board (Elmer or own / SPARTA); Elmer or own for the air heat; Elmer FlowSolve for the flow | |

Saved under `project["airflow"]`. The air mesh has its own fingerprint and
cache, separate from the board mesh.

## Phases

| # | Phase | Done when |
|---|---|---|
| 1 | **Core + verification** (done): `airflow.py` (Elmer case writers for the flow, the air heat and one coupled run; tiling; per-tile loads; the loop), `fem.assemble_advection` / `solve_advection` (SUPG; SPARTA's unsymmetric LU or SciPy), `case_studies/airflow_verification` | See the study: plate against the correlation, loop against one coupled run, starting h, tile size, buoyancy, mesh |
| 2 | **Board air geometry (done):** box minus the board slab (holes cut, region crop) and the heat sources' boxes; 0.2 mm surface cells on the parts' faces (check H: the most per tet). Boundary-layer prisms (check I) only build thin, never together with solids, and split into tets they break FlowSolve's mass balance (2 %): not used; native prisms are a follow-up. Obstacle parts (not heat sources) are a follow-up too | the 4-layer buck DC-DC board meshes; flow time and memory logged; the one-way check gives a plausible h map |
| 3 | **(done) The loop on a real board.** Done as planned, plus: the air temperature in divergence form (`fem.assemble_advection(conservative=True)`): the convective form over-heated the air by 12–32 % on the 4-layer buck DC-DC board. Board tiles are named `<air tile>@<group>`, so each keeps its emissivity; radiation goes to the ambient (`T_rad`). The case's `boundary.npz` must be rewritten after tiling. Boards with a cold plate on an air-facing face are not covered yet. Original plan: **the loop on a real board:** the board mesh's exposed groups (`top_*`, `bottom_*`, `edges`, `src_<REF>_top/sides`) split into tiles by centroid (rewriting the boundary ids of the cached mesh, no re-meshing); `airflow.run_loop` with the board's `elmer.solve` / own solver as the solid solve | Converges on the 4-layer buck DC-DC board; the board energy balance holds; results like any case plus `air/` |
| 4 | **(done) UI:** the Airflow settings, the box in the 3D preview, the Results additions (h map from the loop, air outlet rise, per-round table, heat into air per part) | Settings saved and fingerprinted; Stop and the memory guard work on the air solves |
| 5 | **(removed 2026-11-23) Animation** of the air with particles (#33): confusing in use. | – |
| 5b | **(removed 2026-11-23) Heat flow animation** (`a636536`): confusing in use. | – |
| 6 | **Buoyancy mode** for still air and slow fans: the flow re-solved each round with Boussinesq (the same loop) | Compared with one coupled buoyant run (the study's check E) and with the natural-convection h |
| 7 | **Transient** (warm-up, pulses): density and heat capacity per material, time steps (the own solver factors the matrix once; Elmer's transient as the reference), natural h updated per step, the air quasi-steady (saved h or quick); the Results' time slider and animation of the temperatures | A part's thermal impedance Zth(t) against its datasheet curve; the last step equals the steady solve |

## Limits (stated in the UI and the README)

- **Laminar flow.** Air from a fan is partly turbulent, so cooling is likely
  under-estimated (temperatures pessimistic). Elmer's `KESolver` (k-ε) could be
  an option later.
- **Simplified part shapes in the air.** The air sees part boxes, not pins or
  fins. Conduction inside the parts still uses the full STEP models.
- **Steady state, no buoyancy** (until phase 6). Below the study's fan-speed
  limit, use natural convection instead.
- **Uniform inlet.** No fan curve: the speed or flow rate is imposed.
- **The flow is Elmer only** (FlowSolve, once per case). The board and the air
  heat can use the own solver (SPARTA). A feasibility test (the study's
  `flow_feasibility.py`) found SPARTA's direct LU on the flow about 2× faster
  than FlowSolve at 0.5 mm, but at 5.2 GB, growing to 15–30 GB on real board
  boxes, against Elmer's iterative 0.75–1.6 GB. Kept on Elmer.
- **Discretisation:** the stabilised P1/P1 flow is not exactly divergence-free.
  So the air's energy balance (outlet enthalpy against the heat in) is off by a
  few % on fine meshes and more on coarse ones. The study reports it per mesh.
  The board's own balance closes exactly.

## Files (phases 2–5b)

| File | Change |
|---|---|
| `kitherm/airflow.py` | Board air geometry, board tiling, the loop on a real case, resampling |
| `kitherm/elmer.py`, `fem.py` | Tiled Robin BCs from the loop (the SIF writer already supports per-boundary h and T_ext) |
| `kitherm/project.py` | `airflow` defaults and validation, fingerprint |
| `kitherm/server.py` | Airflow job stage (same process group, memory guard and Stop), API for the air blob and the h map |
| `kitherm/__main__.py` | `run --airflow` |
| `kitherm/web/` | Airflow settings, box preview, Results additions (air sections, h map) |
