# Testing forced air on your own machine

Forced air (phases 1–5) is on main. It was merged as:

| PR | Phase | What |
|---|---|---|
| #26 | 1 | the board ↔ air loop and its verification study |
| #27 | 2 | the air box around a real board |
| #29 | 3 | the loop on a real board, TI AN-1520 |
| #30 | 4 | the user interface |
| #31 | 4b–4d | quick textbook h, saved h, the tall-part check; the air mesh in the Mesh step, the air in Results; slow fans, obstacles |
| #33 | 5 | the air in motion: particles in Results › 3D (removed since, on the buoyancy branch) |

## 1. Get it

```bash
git checkout main
```

```bash
git pull
```

For step 2's comparison, check out main as it was before forced air
(`ee85232`, #28, the last commit before #26) next to it:

```bash
git worktree add ../ket-before ee85232
```

Remove it afterwards with `git worktree remove ../ket-before`.

**What the airflow needs:**
- your Elmer, as it is: the flow uses FlowSolve, which every Elmer build has;
- SciPy in the Python you run the tool with: `python3 -m pip install scipy`;
- SPARTA, optional: faster.

## 2. Fan off: the same answers as before forced air

Solve one or two projects you know (e.g. a board in still air) in
your main checkout and in `../ket-before`, with the same case name and on the
same mesh. Copy `thermal_sim/model.*` across, or build once and solve in both. The parts'
Tmax and the energy balance should be identical. A mesh rebuilt in each can
differ by a few mK, because Gmsh is not bit-repeatable.

## 3. The scripted check

From your main checkout:

```bash
python3 case_studies/airflow_verification/local_check.py --project <path>/<board>.thermal.json
```

**Run time:** 20–30 min, of which the air mesh and the flow take about 10 min
the first time. Later runs reuse them.

**Files:** it writes nothing into the repository. It uses a copy of your
project (`<name>_lc.thermal.json`, same output folder, so the mesh is
reused) and cases named `lc_*`. It prints PASS / FAIL per check and writes
`local_check_report.md` next to the project: paste that back.

| Step | What runs | Passes when |
|---|---|---|
| 1 | environment | numpy, Gmsh, SciPy and Elmer found (SPARTA reported) |
| 2 | fan off, your boundaries | it solves; energy balance < 0.1 % |
| 3 | quick: one textbook h | it solves; energy balance < 0.1 %; every part cooler than in step 2; on the 4-layer buck DC-DC board the tall-part check flags L4, with U1, Q1 and Q2 in its wake |
| 4 | airflow simulation | converged in ≤ 8 rounds; board energy < 0.1 %; air heat in = out within 0.5 %; the board's heat into the air = the air's within 0.5 %; quick 0.5–8 K cooler behind tall parts (the 4-layer buck DC-DC board: 3–4 K) |
| 5 | saved h | equal to the simulation within 0.05 K; with the biggest source at 2×, within 0.3 K of a full loop |
| 6 | `--an1520` (optional, 1–1.5 h) | TI AN-1520's measured θJA within 2 % along the board's long side (into a scratch results file) |
| 7 | `--buoyancy` (optional, 1–1.5 h on the 4-layer buck DC-DC board) | still air with buoyancy: converged in ≤ 8 rounds; board energy < 0.1 %; air heat in = out within 0.5 %; flat the 4-layer buck DC-DC board within 3 K of the container (U1 86.3, L4 92.8, Q1 91.5, Q2 99.7 °C) |

`--quick-only` runs steps 1–3 in a few minutes. `--speed` and `--inlet`
change the fan; the default is the project's, else 2 m/s from −x.

**Container reference** (the study's 4-layer buck DC-DC board at 2 m/s from −x, hottest
point; yours will be close, not identical):

| | U1 | L4 | Q1 | Q2 |
|---|---|---|---|---|
| Still air (natural h) | 71.47 | 76.54 | 75.89 | 83.90 |
| Quick | 54.67 | 60.12 | 59.30 | 67.46 |
| Airflow simulation | 58.89 | 63.40 | 62.67 | 71.08 |

## 4. In the browser (about 15 min, after step 3 so the flow is cached)

```bash
python3 -m kitherm ui <path>/<board>.thermal.json
```

- **Settings** (⚙, under the steps):
  - with no board open it opens; Theme Dark / Light / System switches the
    whole page, and the theme and the text size survive a reload;
  - **Experimental features** are all off at first. Then, in *Airflow around the board*,
    only *Quick* shows, with "Airflow simulation and saved h: experimental,
    Settings ›". Choosing *Fan* saves the quick method. There is
    no buoyancy row and no *Dense via arrays* row in Vias.
  - A board that uses the simulation and buoyancy while they're off (for
    example a copy of the 4-layer buck DC-DC board project with `airflow.method:
    "simulation"` and `buoyancy: true`):
    - Airflow (Fan) shows only *Quick*, plus a notice with *Turn it on in
      Settings ›* and *Switch this board to the quick method*;
    - Mesh and Run stop with that message; the save pill says "1 issue";
    - *Switch…* saves `method: "quick"` without buoyancy, and the issue
      clears;
    - with the simulation on but buoyancy off, the notice offers *Run this
      board without buoyancy* instead.
  - A board with the airflow on (*Fan*) but no method saved opens as
    *Quick* (and saves it). One with `via_mode: "blocks"` shows a notice in
    Vias.
  - **Turn on the airflow simulation and buoyancy here before the checks
    below.** Buoyancy is greyed out until the simulation is on.
  - **Tool locations** are here now, not in the Solve step. *Save* keeps
    the paths.
  - **Airflow solver** (under Experimental features, shown while the
    airflow simulation is on): *Elmer FlowSolve* or *SPARTA (no Elmer)*.
    Each keeps its own cached flow. With SPARTA:
    - **The 4-layer buck DC-DC board at 2 m/s, obstacles off:** the log shows `flow it 1 … 17`
      and then `flow final solve`. About 5–7 min here (faster on Apple's
      GPU). The parts are within about 0.2 K of the Elmer-flow run, and
      Results › Airflow says "Flow: SPARTA, steady".
    - **Obstacles on** (the default):
      - the laminar steps stall at about 12 ("the change has not halved in 8
        steps");
      - the run stops with the red box, which suggests leaving the tallest
        obstacles out, the quick method, or LVEL. No results.
    - **Airflow › Turbulence: LVEL** (SPARTA only), obstacles on:
      - it settles in about 24 steps (about 13 min here);
      - Results says "SPARTA, steady with the LVEL turbulence model", with the
        note that it reads cool (about 5 % on a measured board);
      - the parts are about 4 K below the Elmer-flow run.
    - **LVEL with buoyancy** (0.5 m/s, obstacles on, *Include buoyancy*):
      - each buoyant round settles in 11–13 steps;
      - expect U1 73.0 / Q2 85.7 °C, against laminar's 76.0 / 88.5;
      - Results says "steady with the LVEL turbulence model".
    - **Slow fans with the obstacles:** laminar settles at 0.25 m/s, even
      without buoyancy (Q2 about 94 °C). At 0.5 m/s it settles only with
      buoyancy.
    - **A flow that does not settle stops the run.** A red box in the Run
      step says why, and no results are written (old ones for that case
      are removed). To see it: start the UI with `KT_FLOW_MAX_IT=3` in
      the environment and run a board whose flow isn't cached.
- **Boundary conditions › Airflow around the board:** choose *Fan* (or *Still air* for the simulated still air).
  - **Quick:** a warning that L4 rises above the slow air, with U1, Q1, Q2 in
    its wake. Its link switches to the simulation.
  - **Airflow simulation:** the air box size and flow rate. Advanced has the
    margins, air mesh and tile size.
  - **Saved h:** the list holds `lc_sim` from step 3.
  - **Solder mask** (Boundary conditions › *Read the solder mask from the
    board*):
    - its hint (ⓘ, or *Show explanations*) says every method takes the mask;
    - after an airflow-simulation or saved-h run, Results › Airflow
      shows a *Solder mask* card ("in series on N tiles");
    - the parts read 0.2–0.3 K warmer than with *No mask* at 2 m/s.
  - **Slow fans:**
    - set 0.25 m/s with the simulation: a warning that buoyancy is about as
      strong as the fan, with *Include buoyancy* and a link to the quick
      method;
    - set 0 m/s without buoyancy: the save pill shows an issue (no fan);
    - quick at 0 m/s is fine (natural convection).
  - **Buoyancy** (simulation; phase 6):
    - *Include buoyancy* ticks the Buoyancy row. The text names the gravity
      from the Board step's orientation.
    - At 0 m/s: "still air, the box open on every side", and no issue.
    - A ⏱ *Long run* warning: the time for the air mesh once built (the 4-layer buck DC-DC board,
      0.89 M tets: about 40 min–1.8 h), else 1–2 h on a small board and 3–4 h
      on a 67 × 86 mm one; about 4 GB; and that Saved h reuses the result.
    - The Run button reads *Run airflow simulation with buoyancy (long: up
      to 1.8 h)*; the Run step's line gives the range.
    - A run takes 30–110 min on the 4-layer buck DC-DC board. The log shows each round's Elmer
      time; below 0.3 m/s the air goes in pseudo-time steps.
    - **With the SPARTA airflow solver** each buoyant round prints a start
      line, then one line per step: `round 1 flow it 3 of at most 120:
      change … (stops at 1e-02); pseudo-time step 0.25 s; …`, with the
      body-force (the air's temperature) and flow timings. On the 4-layer buck DC-DC board a step
      takes about 30–60 s here. Round 1 is the longest: about 10–15 steps
      with a fan, 40–50 in still air. Later rounds restart from the last
      round's flow and pressure and take 1–4 steps.
    - A buoyant round stops at a 1 % change, or once the change has levelled
      off below 2 %. Then the log says "the change has stopped falling … taken
      as settled", and the round's line ends "levelled off". A still-air run
      should not stop with "did not settle" any more.
  - **Natural convection** (a convection boundary, h: natural): the hint
    (ⓘ, or *Show explanations*) gives its record against 22 measured boards (+3 % on average; AN-1520
    −11 %, LM1117 +1 %, Nexperia +11 %).
    - **Results:** the Air card says "with buoyancy" (or "still air, with
      buoyancy"); no Ri warning; the air sections work on it.
    - **Expect, on the 4-layer buck DC-DC board:**
      - in still air, Q2 about 100 °C, against 84 °C with natural
        convection (the correlations read cool on small boards);
      - at 2 m/s, about 1 K above the run without buoyancy (mostly the
        larger box).
  - **Parts in the air's way** (simulation): the 4-layer buck DC-DC board lists C1, J1, J2, L2
    (top) and L1, L3 (bottom), with heights and where they came from. A
    checkbox each, and a minimum height (2 mm).
  - An air speed of 0 shows an issue in the save pill.
- **Mesh step:**
  - With the airflow simulation on, the button reads *Build mesh (board +
    air box)*. The log shows `=== build ===` then `=== airflow-mesh ===`, and
    the pill gives both tetrahedra counts.
  - Change the inlet side and the pill says the air box needs its mesh.
- **Mesh › 3D (painted):** the dashed air box, the shaded inlet face and the
  arrows; the *air box* checkbox hides them, and nothing is drawn for quick.
  - **Obstacles:** with the simulation, grey boxes for the parts in the air's
    way (the 4-layer buck DC-DC board: C1, J1, J2, L2; L1, L3 underneath).
    - **Same heights as the Board view:** hover a box ("C1 · in the air's
      way, 10.5 mm (model name)") and compare with Board › 3D. Type a height
      in the parts table: both views change, and the pill asks for the air
      mesh again. MHz inverter (`examples/mhz_inverter`): L5 13.5 mm after
      *Read sizes from 3D models*.
  - **Tick *air mesh*:** grey box walls, the board's faces in teal, the
    parts' in orange (fine cells), and a blue cut through the volume.
  - **Section y, slider moved:** the cut follows.
- **Run:** the button says *Run (forced air, quick h)*, *Run with airflow
  simulation* or *Run with saved h*.
  - The log streams; for the simulation, each round's Tmax and heat mismatch.
  - Results opens on its own.
- **Results:**
  - the *Airflow* card per method: rounds, the per-round and per-face
    tables for the simulation; the h and the warning for quick; the source
    case for saved h;
  - *Where the heat leaves*: per face, not hundreds of tiles;
  - the *h map*: the dark wake behind L4 for the simulation, one colour for
    quick;
  - **3D › Air** (simulation and saved h):
    - *section along the flow* through Q2: the warm plume from Q2 trailing
      downstream, arrows along the flow;
    - *air speed*: slow air in L4's wake;
    - *level*, 1 mm above the board: the warm air over the board;
    - hover gives the air's temperature or speed;
    - for a quick case: a note instead of the controls.
  - **No Motion row:** the particle animations were removed; Results › 3D
    has only the Air row.
- **Stop:** start a simulation run and press Stop during the flow. The job
  ends with "stopped by user", and nothing is left running:

  ```bash
  pgrep -fl ElmerSolver
  ```

- **Case Studies & Educational** (left column, under *Help & reading*): *Cooling a board with a fan* opens
  (32 slides). It is also listed at the bottom of the Boundary conditions,
  Run and Results steps.

## 5. Report back

Send the `local_check_report.md`, plus anything that looked wrong: a
screenshot and the end of the log. The logs of each run are in
`thermal_sim/local_check_logs/`. Fixes go into a new pull request against
main.
