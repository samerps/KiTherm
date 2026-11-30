# Airflow verification: the board ↔ air loop

This study checks the method behind forced-air cooling
(`kitherm/docs/AIRFLOW_PLAN.md`, phase 1) before it goes into the tool.
The detailed board model and a simplified air model are solved separately and
coupled through **tiles**: patches of the surface the two meshes share. The
loop passes the board's tile temperatures to the air and the air's tile heat
back to the board until the two agree.

> **The real board.** The real-board runs use the 50 × 46 mm 4-layer buck
> DC-DC board in [`../../examples/buck_dcdc`](../../examples/buck_dcdc) (3.5 W,
> four heat sources U1, L4, Q1, Q2). Their results are kept in `results.json`
> and `boards.json`, and the scripts take any project with `--project`. The TI AN-1520 runs use the boards in
> [`../ti_an1520_htssop`](../ti_an1520_htssop).

The study asks four questions:
1. Does the air solve give the right h where the answer is known (a flat plate)?
2. Does the converged loop give the same answer as one coupled run of air and
   board together?
3. Does the starting h matter?
4. When does leaving out buoyancy matter?

It also checks two things:
- **Tile size.**
- **Mesh refinement.**

Code:
- `kitherm/airflow.py` (the loop, tiling, Elmer case files);
- `kitherm/fem.py` (`assemble_advection` / `solve_advection`: the own
  solver's air temperature, solved with SPARTA's unsymmetric LU or SciPy).

Deck: `docs/airflow/airflow_loop_slides.pdf`.

```bash
python case_studies/airflow_verification/run.py --work <scratch> --only A,B,C,D,E,F
```

```bash
python case_studies/airflow_verification/plots.py --work <scratch>
```

```bash
python docs/airflow/make_deck.py
```

Laminar, steady, constant air properties (300 K). Elmer 26.2 (FlowSolve,
HeatSolve) and SPARTA 0.3.9 (CPU) in a cloud container, 2026-11-21.

## The cases

- **Plate (check A):** air over a 60 mm plate on the floor of a 2 mm thin slab
  of air. The side walls are slip, so the flow is 2D. The floor upstream and
  downstream is slip and insulated; the top is slip, 30 mm up. Two heating
  cases:
  - **uniform flux:** 100 W/m² over the plate;
  - **isothermal:** tiles held 20 K above the air.
- **Block (checks B–F):**
  - **Board:** 50 × 50 × 1.6 mm, k = 10 / 10 / 0.4 W/mK (FR-4 with copper
    planes, smeared).
  - **Block:** 10 × 10 × 3 mm, k = 20 W/mK, dissipating 1 W, 20–30 mm from the
    leading edge, on the centreline.
  - **Air box:** air in a box with the plan's default margins: 1 L upstream,
    2 L downstream, 0.5 W at the side, 20 mm above, 10 mm below. Slip walls,
    air at 25 °C.
  - **Half model:** the symmetry plane is y = 0.
  - **Meshes:** one conforming mesh of air, board and block (Gmsh), 0.5 mm at
    the board and 0.4 mm at the block, 4 mm far away: 410 k tets, 318 k of
    them air.
    - The coupled run uses it whole.
    - The loop's board and air meshes are its two halves (`airflow.submesh`),
      so the loop and the coupled run use the same elements and differ only
      in the coupling.

## Check A: heated plate against the laminar correlations

Local h along the uniform-flux plate against Nu_x = 0.453 Re_x^½ Pr^⅓, and the
isothermal plate's mean h against 0.664 Re_L^½ Pr^⅓:

![plate](figs/plate_h.png)

| Air | Size at the plate | Local h, mean error beyond 10 mm (max) | Own solver | Mean h, isothermal | Air energy, flux / isothermal |
|---|---|---|---|---|---|
| 1 m/s | 0.5 / 0.3 / 0.2 mm | +2.5 (8.2) / +4.1 (9.4) / +4.8 (9.7) % | +2.3 / +4.0 / +4.8 % | −1.5 / +0.5 / +1.9 % | +3.1 / +0.9 / +1.3 %, +5.6 / +2.6 / +2.1 % |
| 2 m/s | 0.5 / 0.3 / 0.2 mm | +0.3 (5.1) / +1.5 (6.7) / +2.8 (7.5) % | −0.2 / +1.4 / +2.7 % | −4.6 / −2.9 / −0.9 % | +5.1 / +1.9 / +2.8 %, +8.6 / +4.5 / +4.2 % |
| 5 m/s | 0.5 / 0.3 / 0.2 mm | −1.4 (4.6) / −1.5 (4.5) / −0.2 (4.2) % | −2.6 / −2.1 / −0.5 % | −6.8 / −7.0 / −4.9 % | +9.1 / +4.9 / +6.5 %, +14.1 / +8.7 / +8.9 % |

- **Local h** is within 5 % on average at every speed and mesh (worst single
  tile 10 %, near the leading edge). The air solve is right.
- **The own solver** (SPARTA LU, SciPy before SPARTA was installed) agrees with
  Elmer's air solve within 1.2 % on the coarsest mesh and within 0.3 % on the
  finest.
- **The isothermal mean** at 5 m/s is low by 5–7 %. Most of its heat goes in
  through the first tile, where the leading-edge singularity (h ∝ x^−½) needs
  more resolution than 3 mm tiles at 0.2–0.5 mm elements give.
- **Air energy** is the heat carried out of the box against the heat put in.
  - It is off by a few %, more at higher speed. Elmer's stabilised P1/P1 flow
    is not exactly divergence-free, and the convective form then does not
    conserve energy exactly.
  - It shrinks from the 0.5 mm to the finer meshes but not steadily, so it is
    set by the coarse far-field mesh downstream as much as by the plate.
  - The heat at the walls, which is what the loop uses, is right: see the
    local h.

## Check B: the loop against one coupled run (no buoyancy)

![loop vs coupled](figs/loop_vs_coupled.png)

Block Tmax, °C; in brackets loop − coupled as % of the rise above the inlet
air (3 mm tiles, 310 of them):

| Air | Coupled run | Loop, Elmer | Loop, own (SPARTA) | Board top mean: coupled / Elmer / own |
|---|---|---|---|---|
| 2 m/s | 46.16 | 46.07 (−0.39 %), 4 rounds | 46.28 (+0.61 %), 4 rounds | 32.19 / 32.22 / 32.35 |
| 0.5 m/s | 54.54 | 54.46 (−0.29 %), 4 rounds | 54.52 (−0.07 %), 4 rounds | 38.85 / 38.86 / 38.92 |
| 0.1 m/s | 69.30 | 69.23 (−0.15 %), 3 rounds | 69.22 (−0.18 %), 3 rounds | 52.56 / 52.57 / 52.56 |

- **The loop matches one coupled run within 0.6 % of the rise.** What is left
  is the tiles (check D).
- **The own solver differs from Elmer's loop by up to 1 % of the rise at
  2 m/s.** The two air solves stabilise convection differently (SUPG with the
  Tezduyar element length, against Elmer's own scheme). The difference shrinks
  at lower speed and with mesh refinement (check A, check F).
- **Cost per round** (the flow solved once, about 3–5 min, then cached):

  | Engine | Air heat | Board | Per round |
  |---|---|---|---|
  | Elmer | about 10 s | 2.4 s | about 12 s |
  | Own (SPARTA) | 2 s to factor, then 0.2 s | 0.8 s | about 1 s |

  On this 318 k-tet air mesh, SPARTA factors the air matrix in 3.0 s against
  SciPy's 12.4 s.

## Check C: the starting h does not matter

The loop started from 0.1×, 1× and 10× the flat-plate h at each tile's
distance from the leading edge (2 m/s, Elmer):

![starting h](figs/starting_h.png)

| Start | Rounds | Block Tmax |
|---|---|---|
| 0.1 × | 5 | 46.068 °C |
| 1 × | 4 | 46.072 °C |
| 10 × | 7 | 46.051 °C |

- **Same answer within 0.1 % of the rise:** the tolerance the loop stops at
  (heat mismatch < 0.5 %, Tmax change < 0.5 % of the rise).
- **No relaxation is needed.** On a coarse test mesh, relaxing by 0.5 took 15
  rounds where none took 4.
- **Why the start cannot matter:** at convergence the board and the air agree
  on every tile's temperature and heat. The Robin condition q = h_f (T − T_ext),
  with T_ext = T − q / (A h_f), is exact at that point whatever h_f is.

## Check D: tile size

![tile size](figs/tile_size.png)

| Tile | Tiles | Block Tmax | Board top mean |
|---|---|---|---|
| 1.5 mm | 1145 | −0.23 % | +0.33 % |
| 3 mm | 310 | −0.39 % | +0.41 % |
| 6 mm | 97 | −0.53 % | +0.68 % |

Loop − coupled run as % of the rise, 2 m/s. The error is small at any of these
sizes and shrinks with the tile. The plan's 3 mm stays as the default; a part's
faces get their own tiles anyway.

What the loop found, per 3 mm tile:

![tiles](figs/tile_map.png)

Air comes from the left, and the two half models are mirrored into a whole
board.
- **Leading edge:** about 55 W/m²K.
- **Middle of the board:** 20–30 W/m²K.
- **The block's wake:** close to 0. The air there is slow and already warm;
  h is measured against the inlet air.

One h for the whole board would be one colour.

![section](figs/section.png)

## Check E: when buoyancy matters

One coupled run with buoyancy (Boussinesq, gravity −z, horizontal board)
against the same run without it (check B):

![buoyancy](figs/buoyancy.png)

| Air | Ri = Gr / Re² (L = 50 mm, ΔT = block rise) | Block Tmax without / with | Change (% of the rise) |
|---|---|---|---|
| 2 m/s | 0.009 | 46.155 / 46.155 °C | 0.00 % |
| 0.5 m/s | 0.19 | 54.544 / 54.528 °C | −0.05 % |
| 0.1 m/s | 7.2 | 69.297 / 67.524 °C | −4.0 % |

- **Every buoyant run reached a steady state** (4–7 iterations).
- **On a horizontal board, buoyancy barely matters down to 0.5 m/s.** Even at
  0.1 m/s (Ri ≈ 7, where buoyancy dominates on paper) leaving it out costs 4 %,
  on the safe side (hotter).
- **Why it is small:** the warm air rises at right angles to the fan's flow, so
  it mostly lifts the plume rather than changing the flow along the board.
- **A vertical board,** where buoyancy and the fan act along the same line,
  behaves differently. On the 4-layer buck DC-DC board standing, at 0.25 m/s buoyancy takes
  2.4 K off blowing up and adds 5.6 K blowing down (check L).
- **The rule for the tool, for now:** forced-air mode from about 0.3 m/s up
  (Ri < 1); below that, natural convection, or the loop with a warning.

## Check F: mesh

The block case at 2 m/s on three meshes (sizes at the board / the block; 4 mm
far away in all three). Each mesh runs the coupled run and both loops:

![mesh](figs/mesh.png)

| Board / block | Tets | Coupled Tmax | Loop, Elmer / own | Loop − coupled | Air energy | Flow solve |
|---|---|---|---|---|---|---|
| 1.0 / 0.8 mm | 93 k | 44.51 °C | 44.33 / 44.71 °C | −0.89 / +1.07 % | +31.8 % | 33 s |
| 0.5 / 0.4 mm | 410 k | 46.16 °C | 46.07 / 46.28 °C | −0.39 / +0.61 % | +21.4 % | 286 s |
| 0.35 / 0.28 mm | 984 k | 46.67 °C | 46.60 / 46.75 °C | −0.29 / +0.37 % | +19.8 % | 862 s |

- **The loop stays within about 1 % of the rise of the coupled run on every
  mesh,** and gets closer as the mesh is refined. The coupling is not what
  limits the accuracy.
- **The answer itself still moves with the mesh,** about first order in the
  element size near the surfaces. Fitting T = T∞ − c·h gives T∞ ≈ 47.8 °C:
  - the nominal mesh reads about 7 % of the rise low;
  - the fine mesh about 5 % low.

  The heated air layer on the block is about a millimetre thick, and linear
  tets across it underestimate the wall gradient a little, so the block runs a
  little cool. The plate (check A) showed the same size of error on h.
- **The air energy balance hardly improves** (32 → 21 → 20 %). It is set by
  the coarse 4 mm air downstream, where the warm wake crosses large
  elements, not by the mesh at the surfaces.
- **Cost of the own solver's air solve** (SPARTA, CPU): factor 0.5 / 2.1 /
  4.5 s; each later round 0.1 / 0.2 / 0.4 s. The Elmer flow solve (once)
  grows from 33 s to 862 s.

**For phase 2:** the air mesh at the surfaces sets the accuracy (about 5–7 %
of the rise at 0.35–0.5 mm), not the loop (under 1 %). Better than refining
everywhere:
- thin boundary-layer cells on the board and part faces (Gmsh's BoundaryLayer
  field: a few layers, 0.05–0.1 mm first cell);
- a finer band in the wakes, to also bring the air energy balance down.

## Checks H and I: surface cells and boundary layers

Check F showed the answer still moving with the air mesh at the surfaces. Two
ways to refine only there, at the nominal sizes (0.5 mm at the board, 0.4 mm
at the block):
- **Check H:** finer tets at the faces, a Gmsh Distance field restricted to the
  air.
- **Check I:** thin boundary-layer prisms extruded from the solid's faces
  (`gmsh.model.geo.extrudeBoundaryLayer`), split into tets by `mesh_io`.

![surface cells](figs/surface_cells.png)

| Recipe | Tets | Block Tmax | Loop − coupled |
|---|---|---|---|
| Nominal (check F) | 410 k | 46.16 °C | +0.61 % |
| + 0.2 mm cells on the block's faces | 498 k | 46.74 °C | +0.23 % |
| + 0.12 mm cells on the block's faces | 723 k | 46.78 °C | +0.05 % |
| + 0.2 mm cells on the block and the board within 12 mm | 1.44 M | 46.55 °C | +0.10 % |
| Uniform 0.35 / 0.28 mm (check F) | 984 k | 46.67 °C | +0.37 % |
| Full model, nominal air (check I, own loop) | 708 k air | 46.24 °C | – |
| Full model, 3 prism layers 0.03 mm / 1.3 (check I) | 1.18 M air | 48.13 °C | not usable |

Loop − coupled is the own (SPARTA) loop, as % of the rise. H's coupled runs are
at 2 m/s.

- **Cells on the part's faces raise the block's Tmax** (less heat leaves the
  part); **cells on the board around it lower it** (more heat leaves through the
  board). Uniform refinement mixes the two, so check F's extrapolation (≈ 47.8 °C)
  is not a firm reference. The tested meshes span 46.2–46.8 °C, about 3 % of the
  rise, and the converged value may be higher still.
- **0.2 mm cells on the parts' faces gave the most per tet:** +22 % tets moved
  Tmax by +0.6 K. Halving them again gained 0.04 K. This is the air-box default
  (`airbox.DEFAULTS["mesh"]["wall"]`).
- **Boundary-layer prisms are not usable as they are:**
  - They build only thin (≤ about 0.12 mm in total). Thicker layers
    self-intersect at the concave edge where the block meets the board ("PLC
    Error: a segment and a facet intersect").
  - They never build together with the solid volumes, so the check uses the air
    alone, which is all the loop needs.
  - Split into tets, the very flat cells break Elmer's stabilised P1/P1 flow:
    2.1 % more air leaves than enters (0.0 % on the plain mesh), and the air
    energy balance is +179 %. The 48.13 °C is not trusted.
  - Native prisms (Elmer 706 elements, and prisms in the own solver) would be
    the way to try again, as a follow-up.

## Can SPARTA solve the flow? (feasibility test, `flow_feasibility.py`)

In this study Elmer FlowSolve solved every airflow; SPARTA did only the
temperature solves. This test assembles one Picard (Oseen) step of the flow on
the same air meshes:
- P1/P1, SUPG + PSPG;
- advection velocity = Elmer's converged flow;
- the same boundary conditions.

It factors that step with SPARTA's unsymmetric LU (CPU, double precision) and
estimates a whole flow solve as Elmer's number of nonlinear iterations ×
(assembly + refactorisation + solve). Two runs each; the second in brackets:

| Air mesh | Free unknowns | Assembly | Factor / refactor | Solve | Peak memory | Own flow (estimate) | Elmer FlowSolve |
|---|---|---|---|---|---|---|---|
| 1.0 mm | 54 k | 1.2 s | 1.0 / 1.0 s | 0.04 s | 1.0 GB | 26 s | 33 s (11 iterations) |
| 0.5 mm | 205 k | 5.1 (5.3) s | 10.3 (8.0) / 7.9 (7.1) s | 0.19 s | 5.2 GB | 140 (132) s | 286 s (10 iterations), 0.75 GB |
| 0.35 mm | ≈ 490 k | – | ≈ 30 s per refactor (extrapolated) | – | ≈ 15–17 GB (extrapolated) | ≈ 600 s | 862 s (15 iterations), 1.6 GB |

- **The step is right:**
  - SPARTA's residual is 4e-15, and it matches SciPy's SuperLU to 8e-15 on
    the coarse mesh (SciPy took 30 s against SPARTA's 1 s).
  - Mass is conserved.
  - From Elmer's solution, one step gives back Elmer's velocity within 4–5 % of
    the inlet speed (RMS) and its pressure within 0.01–0.03 Pa of a 3–4 Pa
    range. The two codes stabilise differently.
- **Speed:** about 2× faster than Elmer at 0.5 mm. Elmer's times were measured
  with two other solves running at the same time, so the real gap may be
  smaller.
- **Memory decides it:** the LU factor grows about as (unknowns)^1.3:
  - 0.8 GB at 54 k unknowns, 4.9 GB at 205 k;
  - extrapolated, about 15 GB at the fine mesh;
  - 15–30 GB for a real board's air box, which is 2–3 × the nominal mesh.

  Elmer's iterative solver (BiCGStabl + ILU1) needs 0.75–1.6 GB for the same
  meshes.

**Verdict then: keep Elmer FlowSolve for the airflow.** A direct LU is about
2× faster on small air meshes but does not fit in memory on real boards. An own
flow solver would need an iterative method, Krylov with a good preconditioner.
That is what the next section built.

## The flow without Elmer (`flow_sparta_check.py`, `flow_unsteady_check.py`)

`kitherm/flow.py` solves the air's flow with our own assembly and
SPARTA, so the airflow needs no Elmer. Choose it in Settings › Experimental ›
*Airflow solver* (settings.json `flow_engine: "sparta"`; a project's
`airflow.flow_engine` wins).

**The equations are Elmer FlowSolve's:**
- linear tets, equal-order velocity and pressure;
- SUPG/PSPG with Franca–Frey τ on the element diameter (mK = 1/3);
- the div-div term and the stress form.

Matching these took the difference from Elmer, one step from Elmer's own
answer, from 4.8 % to 2 % of the inlet speed.

**How it solves them:**
- **The nonlinear iteration:** Picard steps with Anderson acceleration.
- **The linear solver:** each step goes to FGMRES with a block
  preconditioner, so the coupled 4-unknown system is never factored:
  - one SPARTA LU of the momentum operator, shared by the three velocity
    components (block Gauss–Seidel over them);
  - a SIMPLEC Schur complement kept on the mesh's own stencil, symmetrised,
    factored with LDLᵀ.
- **Loose linear solves (η = 0.2)** while the flow is still changing.
- **A final accurate solve,** so the returned flow conserves mass exactly.
- **Apple's GPU:** used when SPARTA has one. The factors only precondition,
  so single precision costs nothing.

**Against Elmer on the same meshes:**

| Case | Ours | Elmer | Velocity RMS against Elmer | Peak memory |
|---|---|---|---|---|
| Block, coarse, 2 m/s | 21 s, 9 steps | 45 s | 1.9 % of U | 0.37 GB |
| Block, coarse, 0.5 m/s | 15 s | 43 s | 1.45 % | 0.36 GB |
| Block, coarse, 0.1 m/s | 16 s | 43 s | 0.91 % | 0.36 GB |
| Block, nominal, 2 m/s | 174 s, 17 steps | 280 s | 1.84 % | 1.27 GB |
| The 4-layer buck DC-DC board, 2 m/s, obstacles off (0.86 M tets) | 327–392 s, 17 steps | 504 s | – | 3.3 GB (Elmer 2.2) |

**The 4-layer buck DC-DC board's loop on our flow:** the parts are within 0.16 K of the loop on
Elmer's flow (U1 −0.16, L4 −0.06, Q1 −0.07, Q2 −0.09 K), and the energy
balances exactly.

- **The stop:** the flow stops at a 1 % change of the velocity field. On
  The 4-layer buck DC-DC board that puts the parts within 0.09 K of a fully converged flow:
  - stopped at 2 %: 0.26 K off; at 0.5 %: 0.01 K.
  - Elmer's usual stop (a 0.2 % change of the solution's *norm*) leaves
    0.17 K. Run tighter, Elmer's own flow moves its parts by up to that.
- **What's left between the two converged flows is about 0.3 K:** the
  discretisation (τ per element here, per integration point in Elmer), under
  1 % of the rise.
- **Speed:** a first version took 922 s. What closed the gap:
  - loose linear solves (η 0.1, then 0.2);
  - building each step's blocks from index maps instead of slicing;
  - the geometry-only parts once;
  - one SIMPLEC product;
  - Newton off: it diverged twice on the 4-layer buck DC-DC board's wake;
  - the 1 % stop.

  `results.json` `flow_sparta.speed` has each step.

### When the air sheds eddies: no steady flow

With the **obstacles on** (C1 10.5 mm, J1 and J2 9 mm tall), the 4-layer buck DC-DC board's air at
2 m/s has no steady state (air key `81a…`, 210 k nodes).
- **None of these settled in 20–30 steps:** Picard ± Anderson, relaxation 0.7,
  local pseudo-time (CFL 10 and 30), and averaging the iterates.
- **The iterates stay 12–17 % of U** (RMS) from Elmer's flow and do not
  approach it.
- **It isn't the GPU:** the CPU here behaves as an Apple M6 did.

**The loop on unsettled iterates puts the parts 2–3 K cool:**

| Flow | U1 | L4 | Q1 | Q2 (°C) |
|---|---|---|---|---|
| Elmer's (its loose stop) | 58.82 | 63.28 | 62.89 | 71.06 |
| Relaxation 0.7, steps 12 / 18 / 24 | 56.0–56.9 | 60.2–61.0 | 59.9–60.7 | 68.0–68.8 |
| Pseudo-time CFL 10, step 15 / 25 | 57.9 / 58.3 | 62.0 / 63.0 | 61.7 / 62.4 | 69.9 / 70.6 |

So **a flow that does not settle is an error, not a result.**
- The run stops before the board solve, removes the case's results and caches
  nothing.
- The Run step shows the message, with what to try.
- This holds for our flow, for Elmer's when it reaches its 60 iterations, and
  for buoyant rounds.

### First try: the time-averaged flow (set aside)

Behind a shedding part, one physically right answer is the time-mean flow.
`flow.solve(unsteady=...)` steps the flow in time and averages it:
- **Each step** is one Oseen solve with the time term (BDF1), with η 0.02
  and the factors reused for 5 steps.
- **The time step:** dt = 4 · h_part / u_max, about 0.6 ms on the 4-layer buck DC-DC board.
- **Development:** half a flow-through of the box.
- **The average:** at least 4 shedding periods of the widest part, accepted
  when the means of the window's two halves agree within 1 %.

**Where a steady flow exists** (the block, coarse, 2 m/s), the steps keep it:
the mean equals the steady flow within 0.07 % of U, and mass out/in is
0.99995.

**On the 4-layer buck DC-DC board with its obstacles it didn't settle:**
- after 659 steps (371 ms of air, 74 min on 4 cores) the window's halves
  still differed by 8.7 %;
- each surface's heat at fixed board temperatures differed by 4–5 % between
  them;
- the wake wanders on time scales longer than 100–250 ms, so settling would
  take about 1 s of air (about 3 h here).

The code stays, off (`airbox.UNSTEADY_ON`), with `flow_unsteady_check.py`.

### Turbulence: LVEL

Electronics-cooling codes solve such boards steady, with a simple turbulence
model. **LVEL** (Agonafer, Gan-Li and Spalding 1996) is the usual one: an
eddy viscosity at each point from its distance L to the nearest wall and its
speed, through Spalding's law of the wall (`flow.lvel_nut`; Re_L = |u|L/ν =
u⁺y⁺). The air's conductivity rises with it, k_t = ρ·c_p·ν_t / Pr_t,
Pr_t 0.9 (`airbox.air_k`).

Two things were needed before it settled:
- **ν_t under-relaxed** at 0.5 between steps (without that, it oscillated
  at 7–9 %);
- **a fresh start,** not the stalled laminar flow.

Then the obstacles-on flow settles in 24 steps.

**But plain LVEL reads cool,** because it also puts eddy viscosity inside the
laminar boundary layers on the board (Re ≈ 10⁴ over a board, laminar in
reality), roughly doubling their conductivity:
- on the 4-layer buck DC-DC board obstacles off, the parts come out 4.2 K cooler than laminar;
- on TI's measured board it is 5 % low (the table below).

### Wake-only LVEL, and the decision

The eddy viscosity was then kept out of the boundary layers:
- ν_t ← ν_t · clip(L/(cδ) − 1, 0, 1);
- δ = 5·√(νL_board/U) is the laminar layer's thickness at the board's
  trailing edge (the 4-layer buck DC-DC board 3.2 mm, AN-1520 at 200 LFPM 5.8 mm);
- c is the cut-off.

TI AN-1520 Ideal, θJA °C/W against measured; the 4-layer buck DC-DC board at 2 m/s (Q2 °C; laminar
without obstacles 70.94):

| Model | AN-1520 200 LFPM (18.3) | AN-1520 400 LFPM (16.8) | the 4-layer buck DC-DC board obstacles off | the 4-layer buck DC-DC board obstacles on |
|---|---|---|---|---|
| laminar | 18.42 (+0.6 %) | 16.97 (+1.0 %) | 70.94 | no steady flow |
| wake-only, c = 1 | 18.39 (+0.5 %) | 16.95 (+0.9 %) | 70.33 (−0.6 K) | stalls at 3.5 % |
| wake-only, c = 0.5 | 18.34 (+0.2 %) | 16.84 (+0.2 %) | – | stalls at 2.0 % |
| wake-only, c = 0.25 | 17.92 (−2.1 %) | 16.34 (−2.7 %) | 67.96 (−3.0 K) | levels off at 1.1–1.2 % |
| plain LVEL | 17.46 (−4.6 %) | 15.88 (−5.5 %) | 66.77 (−4.2 K) | settles: U1 54.9, Q2 67.4 |

Elmer laminar, for reference: 18.44 / 16.97.

- **Only plain LVEL settles the obstacles-on board.** Any cut-off small
  enough to settle it also cools the 4-layer buck DC-DC board's own board by several K where
  laminar flow is right and matches Elmer.
- **On the 4-layer buck DC-DC board the cut-off protects less than on AN-1520:** its boundary
  layers are thinner, so c = 0.25 is 0.8 mm there and 1.45 mm on AN-1520.

**Decision: the tool stays laminar (`airflow.turbulence: "auto"`).**
- A board whose laminar flow does not settle stops early, after about 12
  steps (the change not halved in 8), with the message and no results. The
  message suggests leaving the tallest obstacles out, the quick method, or
  LVEL.
- **LVEL is an explicit opt-in:** Forced air › *Turbulence*,
  `lvel` or the experimental `lvel-wake`. Results says which model ran,
  and that LVEL reads cool.
- The automatic fall-backs (`airbox.TURB_ON`, `UNSTEADY_ON`) are in the
  code, off.

### Buoyancy with our flow

`buoyancy.py --flow own` runs check L with `flow.py` in place of Elmer. Each
round solves the flow with the Boussinesq force from the air's temperature,
re-solved every iteration. Below 0.3 m/s it uses pseudo-time steps. Each round
restarts from the last.

| Study block, Tmax °C | Ours | Elmer loop | Coupled run | Time, ours | Time, Elmer |
|---|---|---|---|---|---|
| fan 0.5 m/s | 54.12 | 54.20 | 54.53 | 319 s | 453 s |
| fan 0.1 m/s | 67.32 | 67.34 | 67.52 | 333 s | 1140 s |
| still air | 74.53 | 74.58 | 74.83 | 418 s | 1756 s |

**The 4-layer buck DC-DC board, flat, in still air** (0.89 M air tets, `flow_engine: sparta`,
`buoyancy: true`):
- 3 rounds;
- U1 86.14, L4 92.72, Q1 91.35, Q2 99.65 °C, against Elmer's 86.26 /
  92.80 / 91.47 / 99.73;
- the flow took 27 min against Elmer's 66 min, at 4.2 GB.

The first round needed 60 pseudo-time steps (its limit is now 90).
results.json: `flow_buoyant`, and `L` `…_own`.

**A buoyant round aims for a 1 % change, but also ends once the change levels off below 2 %**
(it hasn't halved in 8 steps; `flow.solve(level_tol=…)`, `airbox.BUOY_LEVEL_TOL`):
- **What happened:** on a user's 4-layer buck DC-DC board (four parts at 0.5 W, Q1 and Q2
  from their STEP models, the board's mask) in still air, the change fell to
  about 1–1.5 % per step after about 50 pseudo-time steps. From there it
  drifted down slowly, with flutter on top.
- **The step where it first dipped under 1 % was chance:**
  - LVEL: 45 steps here, but over 90 on a Mac M4 Air, so it stopped with
    "did not settle";
  - laminar: 83 here, 75 on the Mac.
- **Averaging those steps failed:** the two halves of a 16-step window
  differed by 2.8 %. It was still a drift, not a wander around a fixed flow.
- **A flat 2 % stop worked on that case.** Both runs converged in 4 rounds,
  within 0.03 K of a 1 % run:

  | Still air, U1 / Q2 / L4 / Q1 (°C) | Steps per round | Result |
  |---|---|---|
  | LVEL, 1 % (dipped under 1 % by chance) | 45 / 22 / 22 / 19 | 67.33 / 67.27 / 66.30 / 66.05 |
  | LVEL, flat 2 % | 41 / 20 / 18 / 16 | 67.35 / 67.30 / 66.33 / 66.07 |
  | Laminar, flat 2 % (1 %: 83 steps in round 1) | 45 / 17 / 15 / 15 | 67.37 / 67.30 / 66.33 / 66.08 |

- **But the flat 2 % failed on the sweep's still-air case** (3.5 W): Tmax
  held at 100.60 ± 0.01 °C, while the loop's heat mismatch wandered at
  0.6–1.3 % from round 5 on (it must reach 0.5 %). Each round's air was a
  different snapshot of the drift.
- **Hence the rule:** aim for 1 %, and accept a change that has levelled off
  below 2 %. Round 1 no longer waits for a lucky dip; later rounds start
  close and usually reach 1 %, so the loop's mismatch settles. Both cases
  now converge in 4 rounds:
  - **The user's setup, laminar:** round 1 levelled off at 52 steps (was
    83), rounds 2–4 reached 1 % in 17–19. U1 67.37 / Q2 67.30 / L4 66.33 /
    Q1 66.08 °C.
  - **The sweep's still-air case:** round 1 levelled off at 47. Q2 100.55
    against 100.56 °C, every part within 0.02 K.

**Restarted rounds start from the last round's pressure, not only its
velocity** (`flow.solve(p0=)`; `airbox.air_solve_buoyant_own` keeps each
round's pressure).
- **Why it was slow:** the first guess had its pressure zeroed. With
  buoyancy the pressure holds up the warm air's weight. The first restarted
  step's linear solve stops at 20 % of its initial residual, so it knocked
  the settled velocity out by about 28 %, and the round took another 8–24
  steps to settle again.
- **With the pressure:** the first change is 0.4–4 % and the round settles
  in 1–4 steps.

| Buoyant rounds 2, 3, … | Before | With the last pressure |
|---|---|---|
| Study block, still air | 8 / 8 / 8 steps, 441–492 s in all, 74.526 °C | 4 / 1 / 1 steps, 376 s, 74.507 °C |
| User's 4-layer buck DC-DC board, still air, laminar | 19 / 17 / 17 steps (about 500 s each), 4 rounds, U1 67.37 °C | 1 / 1 steps (about 100 s each), 3 rounds, U1 67.34 °C |
| User's 4-layer buck DC-DC board, 0.25 m/s, laminar | 10 / 10 steps (about 460 s each), U1 62.61 °C | 1 / 1 steps (about 220 s each), U1 62.57 °C |

A one-step round now spends much of its time in the final mass-exact solve
(GMRES to 1e-6). Round 1 is unchanged.

**The final solve is looser in the middle rounds.**
- **The rule:** GMRES stops at 1e-5 (`airbox.BUOY_POLISH_LOOSE`) unless the
  tile temperatures moved under 0.5 % of the rise since the last round;
  then it goes to 1e-6, as before.
- **The guarantee:** the loop only stops on a tightly solved round
  (`run_loop(accept=)`). If it agrees on a loose round, it runs one more,
  tight.
- **The air's heat in = out stays exact either way**, because the air's
  temperature solve conserves heat for any velocity. What the loose solve
  changes is the flow, and with it the heat each tile gives off.
- **At 1e-4 that was about 1 %**, twice the loop's 0.5 % tolerance. The
  loop chased it: 7 rounds instead of 3 at 0.25 m/s, and slower overall.

| User's 4-layer buck DC-DC board, laminar, buoyancy (each run alone) | Rounds | Air time per round | Total | U1 |
|---|---|---|---|---|
| 0.25 m/s, tight throughout | 3 | 497 / 160 / 145 s | 862 s | 62.57 °C |
| 0.25 m/s, 1e-5 in the middle rounds | 3 | 460 / 129 / 151 s | 800 s | 62.58 °C |
| Still air, 1e-5 in the middle rounds | 3 | 1523 / 88 / 100 s | – | 67.34 °C |

So it gains about 7 % with a fan and 1–2 % in still air, where the tight
solve takes only about 35 iterations anyway.

LVEL works in buoyant rounds too (`airflow.turbulence: "lvel"` with
`buoyancy: true`). The eddy viscosity also raises the air's conductivity in
every heat solve of the round: k + ρ·c_p·ν_t / 0.9.

### The 4-layer buck DC-DC board with its obstacles, still air to 2 m/s (`buck_obstacles_sweep.py`)

**Setup (the study board, 3.5 W):**
- The 4-layer buck DC-DC board, air from −x, the board flat;
- Q2 at 2 W, U1, L4 and Q1 at 0.5 W;
- obstacles on (C1 10.5 mm, J1 and J2 9 mm, L2 on top; L1 and L3 below);
- solder mask *none*;
- our solver (SPARTA), laminar and with LVEL, plus the quick method;
- buoyancy on at 0.5 m/s and below (Ri ≥ about 0.2), off above.

To separate the effects, every speed also has forced runs (no buoyancy) on
the same settings: with the obstacles, and without them. One CLI run per
cell. results.json: `buck_obstacles`, `buck_obstacles_forced` (with
obstacles, no buoyancy) and `buck_obstacles_off` (without obstacles).

![the 4-layer buck DC-DC board with its obstacles, still air to 2 m/s](figs/buck_obstacles_sweep.png)

Hottest point, °C, U1 / L4 / Q1 / Q2, obstacles on:

| Air | Laminar, buoyant | LVEL, buoyant | Laminar, forced | LVEL, forced | Quick |
|---|---|---|---|---|---|
| 2 m/s | – | – | did not settle (12 steps) | 54.9 / 59.9 / 59.2 / 67.4 | 53.4 / 58.9 / 58.0 / 66.1 |
| 1 m/s | – | – | did not settle (12 steps) | 63.4 / 68.5 / 67.7 / 76.0 | 58.6 / 64.1 / 63.2 / 71.3 |
| 0.5 m/s | 76.0 / 80.8 / 80.2 / 88.5 | 73.0 / 78.1 / 77.4 / 85.7 | did not settle (15 steps) | 72.2 / 77.2 / 76.5 / 84.8 | 63.3 / 68.8 / 67.9 / 75.9 |
| 0.25 m/s | 81.8 / 86.9 / 86.1 / 94.4 | 80.6 / 85.8 / 85.0 / 93.3 | 81.7 / 86.6 / 85.9 / 94.2 | 80.2 / 85.3 / 84.5 / 92.8 | 66.9 / 72.2 / 71.4 / 79.4 |
| 0.1 m/s | 85.5 / 91.4 / 90.3 / 98.6 | 85.2 / 91.1 / 90.0 / 98.3 | 89.6 / 94.9 / 93.9 / 102.3 | – | 69.8 / 75.0 / 74.2 / 82.3 |
| still | 87.2 / 93.5 / 92.3 / 100.6 | 87.1 / 93.5 / 92.2 / 100.5 | – | – | 71.5 / 76.5 / 75.9 / 83.9 |

Without the obstacles: our solver against Elmer on the same air mesh, and
Q2 offsets in K. Each offset is a forced pair on the same settings. With the
obstacles, the box also reaches 6 mm further below the board, to clear L1
and L3.

| Air | Laminar, ours | Elmer laminar | Obstacles' effect | LVEL − laminar |
|---|---|---|---|---|
| 2 m/s | 58.7 / 63.3 / 62.6 / 70.9 | 58.9 / 63.4 / 62.7 / 71.1 | +0.6 (LVEL pair) | −4.2 |
| 1 m/s | 65.5 / 70.0 / 69.4 / 77.8 | 65.8 / 70.3 / 69.6 / 78.1 | +1.6 (LVEL pair) | −3.4 |
| 0.5 m/s | 72.0 / 76.7 / 76.0 / 84.4 | 72.2 / 76.9 / 76.1 / 84.6 | +2.6 (LVEL pair) | −2.1 |
| 0.25 m/s | 78.5 / 83.5 / 82.6 / 91.0 | 78.6 / 83.6 / 82.7 / 91.1 | +3.2 (laminar), +3.0 (LVEL) | −1.2 |
| 0.1 m/s | 86.4 / 91.7 / 90.7 / 99.1 | 86.5 / 91.8 / 90.8 / 99.2 | +3.1 (laminar) | – |

Every loop converged, in 3–5 rounds. Every board energy balance is within
0.0013 %.

- **Where laminar settles with the obstacles: slow fans only.**
  - Forced, it settles at 0.25 m/s and below. It stops ("did not settle") at
    0.5 m/s (2.2 % change after 15 steps), 1 m/s and 2 m/s (7–11 % after 12
    steps).
  - With buoyancy it also settles at 0.5 m/s (17–24 steps a round): the
    rising warm air steadies the wake.
  - Without the obstacles it settles at every speed.
  - So on the 4-layer buck DC-DC board the eddies start between 0.25 and 0.5 m/s, a Reynolds
    number of about 140–280 on J1 and J2's 9 mm height.
- **The obstacles cost most at slow fans:** Q2 +3 K at 0.1–0.25 m/s, +2.6 K
  at 0.5, +1.6 K at 1 and +0.6 K at 2 m/s. In still air the effect is about
  +0.9 K, against our run without obstacles (`flow_buoyant`), which used the
  board's mask.
  - At 2 m/s this agrees with Elmer's ≤ 0.22 K ("Parts in the air's way",
    below). There, the gap between J1 and J2 speeds the air onto U1 and Q2,
    which offsets their blockage.
  - In slow air the blockage wins: the connectors at the leading edge
    shelter the board.
- **LVEL's cool bias grows with the fan.** Against laminar without
  obstacles: −1.2 K at 0.25 m/s, −2.1 K at 0.5, −3.4 K at 1 and −4.2 K at
  2 m/s. With the obstacles and buoyancy: −2.8 K at 0.5 m/s, −1.1 K at 0.25,
  −0.3 K at 0.1, and −0.05 K in still air.
  - The eddy viscosity follows the speed: its maximum is 21× the air's at
    0.1 m/s, 77× at 0.5 and 268× at 2 m/s.
  - So at slow fans LVEL is nearly laminar, and a safe choice there.
- **Our solver against Elmer without obstacles: within 0.3 K at every speed
  from 0.1 to 2 m/s.** The mask accounts for about 0.2 K: these runs had
  none, Elmer's had the board's.
- **The quick method reads 10–17 K cooler than the simulation at slow
  fans.** The correlations read cool on this small board (see "Still air:
  every method side by side"). At 2 m/s it is 1.3 K under LVEL.
- **Cost:**
  - forced cells: 2–12 min, at 3.3–4.5 GB;
  - buoyant cells: 24–66 min, at 5.9 GB.

  A buoyant round restarted from the last one used to take 15–24 steps
  (8–14 min). It restarted from the last velocity but from zero pressure.
  With the last round's pressure too (`flow.solve(p0=)`), restarted rounds
  take 1–4 steps (see "Buoyancy with our flow").

#### The same sweep on the user's setup (2 W)

**Setup:** the user's 4-layer buck DC-DC board project (`--setup user`; results.json
`buck_obstacles_user_*`):
- U1, L4, Q1 and Q2 at 0.5 W each (2 W);
- Q1 and Q2 from the TDSON-8-1 STEP model, L4 and U1 as boxes;
- the board's solder mask;
- mesh source 0.23 mm, grade 3–15 mm;
- the same six obstacles, every part 2 mm or taller (`--expect-obstacles
  C1,J1,J2,L2,L1,L3`).

**How it was run:** three or four runs at once. They share a memory budget
(`--slots`, `--budget 13`): each cell reserves its peak (buoyant 6 GB,
forced 4.6 GB, quick 1.5 GB) and waits for room. An earlier attempt with a
free-memory check at launch had three runs killed for lack of memory.

![The user's 4-layer buck DC-DC board with its obstacles, still air to 2 m/s](figs/buck_obstacles_sweep_user.png)

Hottest point, °C, U1 / L4 / Q1 / Q2, obstacles on:

| Air | Laminar, buoyant | LVEL, buoyant | Laminar, forced | LVEL, forced | Quick |
|---|---|---|---|---|---|
| 2 m/s | – | – | did not settle (12 steps) | 45.0 / 43.0 / 43.4 / 44.5 | 44.4 / 43.0 / 43.0 / 44.1 |
| 1 m/s | – | – | did not settle (13 steps) | 50.2 / 48.1 / 48.5 / 49.7 | 47.7 / 46.3 / 46.2 / 47.4 |
| 0.5 m/s | 58.4 / 56.1 / 56.5 / 57.7 | 56.4 / 54.3 / 54.6 / 55.8 | did not settle (16 steps) | 55.8 / 53.7 / 54.0 / 55.2 | 50.9 / 49.5 / 49.4 / 50.5 |
| 0.25 m/s | 62.6 / 60.5 / 60.8 / 61.9 | 61.7 / 59.6 / 59.9 / 61.0 | 62.1 / 59.9 / 60.3 / 61.4 | 61.1 / 59.0 / 59.3 / 60.5 | 53.5 / 51.9 / 51.9 / 53.0 |
| 0.1 m/s | 65.8 / 64.2 / 64.3 / 65.5 | 65.7 / 64.1 / 64.1 / 65.3 | 67.7 / 65.7 / 65.9 / 67.1 | – | 55.6 / 54.0 / 54.0 / 55.1 |
| still | 67.4 / 66.3 / 66.1 / 67.3 | 67.3 / 66.3 / 66.0 / 67.3 | – | – | 57.0 / 55.2 / 55.4 / 56.5 |

Without the obstacles (laminar and LVEL, forced) and the Q2 offsets in K,
each from a forced pair on the same settings:

| Air | Laminar, no obstacles | LVEL, no obstacles | Obstacles' effect | LVEL − laminar |
|---|---|---|---|---|
| 2 m/s | 47.3 / 44.9 / 45.3 / 46.5 | 44.7 / 42.4 / 42.8 / 44.0 | +0.5 (LVEL pair) | −2.5 |
| 1 m/s | 51.5 / 49.0 / 49.4 / 50.7 | 49.2 / 47.0 / 47.4 / 48.6 | +1.0 (LVEL pair) | −2.1 |
| 0.5 m/s | 55.6 / 53.3 / 53.6 / 54.9 | 54.1 / 52.0 / 52.3 / 53.5 | +1.7 (LVEL pair) | −1.4 |
| 0.25 m/s | 59.9 / 57.8 / 58.0 / 59.2 | 59.0 / 57.0 / 57.2 / 58.4 | +2.2 (laminar), +2.1 (LVEL) | −0.8 |
| 0.1 m/s | 65.4 / 63.5 / 63.6 / 64.9 | 65.0 / 63.2 / 63.3 / 64.5 | +2.2 (laminar) | −0.4 |

Every loop converged in 3–4 rounds.

- **Where laminar settles with the obstacles:** as on the study board.
  Forced, at 0.25 m/s and below; with buoyancy, also at 0.5 m/s. It does not
  settle at 0.5 m/s forced, 1 or 2 m/s. Without the obstacles it settles at
  every speed.
- **The obstacles cost:** Q2 +2.2 K at 0.1–0.25 m/s, +1.7 K at 0.5, +1.0 K
  at 1 and +0.5 K at 2 m/s. That's about two-thirds of the study board's
  (+3.1 / +2.6 / +1.6 / +0.6 K), in line with less power.
- **LVEL − laminar:**
  - forced, without obstacles: −0.4 K at 0.1 m/s, −0.8 at 0.25, −1.4 at 0.5,
    −2.1 at 1 and −2.5 K at 2 m/s (study board: −1.2 to −4.2 K);
  - with the obstacles and buoyancy: −1.9 K at 0.5 m/s, −0.9 K at 0.25,
    −0.15 K at 0.1 and −0.04 K in still air.
- **The quick method** reads 7–10 K cool at slow fans and 2.6 K at 1 m/s.
- **Still air** under the new buoyant stop rule: laminar's round 1 levelled
  off at 52 steps, LVEL's reached 1 % at 45. The parts match the check runs
  above to the hundredth (U1 67.37 / 67.33 °C).

## Real boards (phase 2): the air box, the flow, a one-way check

`kitherm/airbox.py` builds the air around a built board from its
`model.json`:
- the board outline extruded, with holes cut and a region crop applied;
- each heat source as its box;
- margins of 1 L / 2 L / 0.5 W, at least 10 / 20 / 10 mm;
- 0.2 mm surface cells on the parts' faces.

It tiles the air, solves the flow once (Elmer, Picard, stopping at a 0.2 %
change) and, with a solved board case, runs the one-way check. That check holds
every tile at the board's temperature there, does one air heat solve (SPARTA)
and gives the heat and h per tile. Run it with
`python -m kitherm airflow <project> [--mesh-only] [--case <case>]`.
Numbers: `boards.json`.

| Board | Air tets | Mesh | Flow (once) | Peak memory | Mass out / in |
|---|---|---|---|---|---|
| The 4-layer buck DC-DC board (50 × 46 mm; U1, L4, Q1, Q2), surface cells | 860 k | 131 s | 536 s, 9 iterations | 1.9 GB | 1.00000 |
| The 4-layer buck DC-DC board, without surface cells | 576 k | 71 s | 701 s (other runs alongside) | 1.3 GB | 1.00000 |

![the 4-layer buck DC-DC board section](figs/board4l_section.png)

![the 4-layer buck DC-DC board h](figs/board4l_hmap.png)

- **The flow:** the boundary layer on the board and a wake behind L4 of about
  40 mm, with Q2 and U1 inside it.
- **Newton's step stalled:** with Newton after 6 iterations, the ILU(1) of the
  Newton system ran 18 min without a line, where every Picard factorisation took
  3 s. The air-box flows are Picard-only now, and the runs have a watchdog
  (`elmer.run(stall_s=)`, 10 min).
- **The flow never settles below about 0.1 %:** the change wanders between
  0.06 and 0.5 % after 9 iterations, consistent with the unsteady wake of a
  4 mm part at 2 m/s. The stop is 0.2 %, and each run records its last changes.
- **The one-way check on the 4-layer buck DC-DC board** used the still-air case (natural h, 3.5 W,
  up to 84 °C):
  - At those temperatures a 2 m/s fan takes 4.4 W, more than the 3.5 W
    dissipated, so with the loop closed (phase 3) the board will run cooler.
  - h: board top / bottom / edges have medians of 16 / 18 / 41 W/m²K.
  - The edge facing the fan and L4's face to the fan (106 W/m²K) are high; L4's
    back face (6) and the wake behind it are low.
  - U1, downstream, gets 6–11 W/m²K.
  - The air energy balance is +31 %, again the coarse air downstream (the next
    item for phase 3: a finer wake band).

## Check J: the energy-conserving air solve (phase 3)

**The problem.** The air's heat equation was solved in the convective form,
`ρcp u·∇T`, by both Elmer and the own solver. With Elmer's stabilised P1/P1
flow, which is not divergence-free cell by cell, `∫ρcp T' div u` acts as a
heat source wherever the air is warm. On the 4-layer buck DC-DC board's one-way check the air
carried 12 % more heat than the board gave it at the trailing edge, 30 % more
15 mm behind it, and 32 % more at the outlet.

**The fix.** The own solver now uses the divergence form, `div(ρcp u T)`, with
the outflow term on the open faces (`fem.assemble_advection(conservative=True)`,
the default). It solves for the rise above the inlet air. The heat put in at
the tiles then equals the heat carried out, to round-off. Elmer's HeatSolver
(the `air_engine="elmer"` path) keeps the convective form.

| Plate (uniform flux) | Local h, convective → conservative | Mean h (isothermal) | Energy (outlet quadrature) |
|---|---|---|---|
| 0.5 mm, 2 m/s | −0.2 → +3.1 % | −5.3 → +2.1 % | +5.2 → −2.5 % |
| 0.5 mm, 5 m/s | −2.6 → +2.0 % | −8.0 → +2.0 % | +9.3 → −3.9 % |
| 0.3 mm, 2 m/s | +1.4 → +3.2 % | −3.3 → +1.7 % | +2.0 → −2.9 % |
| 0.3 mm, 5 m/s | −2.1 → +1.1 % | −7.9 → −0.2 % | +5.1 → −5.0 % |

The energy column uses an approximate outlet quadrature; the solver's own
balance (`heat_out_W` against `heat_in_W`) closes exactly.

| Block | Coupled (Elmer, convective) | Loop, convective | Loop, conservative |
|---|---|---|---|
| 2 m/s | 46.16 °C | 46.28 (+0.61 %) | 45.97 (−0.88 %), air energy +24 → −1.5 % |
| 0.5 m/s | 54.54 °C | 54.52 (−0.07 %) | 54.22 (−1.10 %) |
| 0.1 m/s | 69.30 °C | 69.22 (−0.18 %) | 69.13 (−0.37 %) |

In brackets: % of the rise from the coupled run, which uses the convective
form itself.

- **On the plate,** the conservative form brings the mean h within ±2 % at
  every speed (it was 3–8 % low), and the local h stays within the check A band.
- **On the 4-layer buck DC-DC board** (`board_energy.py`, the one-way check at the still-air
  temperatures):
  - the heat carried through planes 0.5–60 mm behind the board equals the heat
    in within 0.4 %, where it was 12–32 % over;
  - the board gives the air 4.67 W instead of 4.41 W;
  - h rises 2.5–5.5 % per part, most on U1 (+5.5 %), the part furthest down
    the others' wakes.
- **What it means:** the convective form had warmed the air near the surfaces,
  so parts read a little hot. The air's energy balance was the symptom.

## The loop on a real board: the 4-layer buck DC-DC board with a 2 m/s fan (phase 3)

`python -m kitherm airflow <project> --loop` (`airbox.run_board_loop`):
1. **Board case:** solved once with its own (still-air) boundaries.
2. **Tiles:** its mesh is split into tiles named as the air's, plus the original
   group, so each keeps its emissivity (`tile_case_mesh`).
3. **Per-tile Robin conditions:** each tile gets h and T_ext in `case.sif`
   (`write_sif(tile_bcs=)`), with radiation still to the ambient (`T_rad`).
4. **Loop:** the case is re-solved (SPARTA here) against the cached flow and the
   conservative air solve, until they agree.

The result is a normal case (`results.json`) plus `air/<key>/loop_<case>.json`.

| Part | Still air (natural h + radiation) | 2 m/s fan, the loop | Rise above 25 °C |
|---|---|---|---|
| U1 | 71.5 °C | 58.9 °C | −27 % |
| L4 | 76.5 °C | 63.4 °C | −25 % |
| Q1 | 75.9 °C | 62.7 °C | −26 % |
| Q2 | 83.9 °C | 71.1 °C | −22 % |

![the 4-layer buck DC-DC board loop h](figs/board4l_loop_hmap.png)

- **Convergence:** 4 rounds (heat mismatch 37 → 2.0 → 0.24 → 0.03 %).
- **Balances:** the board's energy balance closes to 0.001 %. The air takes
  2.744 W and carries out 2.744 W, the same heat the board's tiles give it
  (2.744 W); the rest of the 3.5 W (0.756 W) leaves by radiation. The outlet
  air is 0.40 K warmer on average.
- **Time per round:** board about 21 s (SPARTA, 909 k elements), air about 1 s
  (7 s for the first factorisation); 99 s for the 4 rounds. The flow is solved
  once (8.5 min) and cached.
- **Elmer for the board instead:** the same temperatures to 1 mK, at about
  120 s a round.
- **Tiles:** 1012 board tiles (split per group) and 620 air tiles; 14 board
  tiles take the nearest air tile.
- **Run from the browser** (phase 4): the same case from the Run step with the
  fan ticked in Boundary conditions.
- **Tile areas (fixed in phase 4):** the board's faces under an air tile are
  larger than the tile, because the air sees boxes and the board the real
  STEP parts and mask openings. Overall it is 1.079×: the top 1.08×, the
  bottom 1.03×, small parts up to 1.22×. The loop used to give each board tile
  h_f, which is worked out per air-tile area, so the board handed the air
  2.79 W while the air carried 2.58 W, and the parts read 1.6–2.2 K low
  (57.3 / 61.2 / 60.8 / 69.2 °C). Each board tile now gets
  h_f × A_air / A_board: the board gives exactly what the air carries.
- **Q2 cools least:** it sits in L4's wake (the dark band in the map), washed
  by air L4 has already slowed and warmed.
- **A bug the first run exposed:** `elmer.solve` saves each boundary
  triangle's surface id (`boundary.npz`), which `results.Case` prefers over the
  mesh. After tiling it still named the original groups, so no tile had a
  temperature. Every air tile fell back to the inlet air and the board kept the
  flat-plate h. Now `tile_case_mesh` rewrites it, and the loop stops if under
  90 % of the board tiles have a temperature.

## Check K: against measurement, TI AN-1520 Table 2 (phase 3)

**Setup** (`an1520_airflow.py`):
- The LM2652 (HTSSOP-28 with the die inside, as in `case_studies/ti_an1520_htssop`)
  at 1 W, on two of TI's measured boards: Ideal and modified JEDEC (67.3 ×
  86.4 mm).
- The still-air study's base-case boundaries: per-surface emissivity (copper
  0.15, laminate 0.9, package 0.7). Convection from the board rise in still
  air; with a fan, the loop replaces all convection, and radiation stays.
- θJA = (T_die,max − 25 °C) / 1 W, against AN-1520 Table 2. 200 / 400 LFPM is
  1.02 / 2.03 m/s.
- AN-1520 does not say how the air met the board: the runs are along the long
  side (86 mm), plus the short side at 400 LFPM.

![AN-1520](figs/an1520.png)

| Board | Air | Measured | Ours | Difference | Rounds |
|---|---|---|---|---|---|
| Ideal | still air | 26.7 | 25.13 | −5.9 % | – |
| Ideal | still air, buoyant simulation (phase 6) | 26.7 | 28.58 | +7.0 % | 4 |
| Ideal | 200 LFPM | 18.3 | 18.44 | **+0.8 %** | 3 |
| Ideal | 400 LFPM | 16.8 | 16.99 | **+1.1 %** | 3 |
| Ideal | 400 LFPM, short side | 16.8 | 16.57 | −1.4 % | 3 |
| Modified JEDEC | still air | 32.4 | 30.40 | −6.2 % | – |
| Modified JEDEC | still air, buoyant simulation (phase 6) | 32.4 | 32.25 | −0.5 % | 4 |
| Modified JEDEC | 200 LFPM | 27.0 | 26.70 | **−1.1 %** | 4 |
| Modified JEDEC | 400 LFPM | 25.5 | 25.37 | **−0.5 %** | 5 |
| Modified JEDEC | 400 LFPM, short side | 25.5 | 25.11 | −1.5 % | 4 |

θJA in °C/W. With the tile-area fix of phase 4; before it the fan points read
0.3–1.5 % lower (Ideal 18.21 / 16.74 / 16.33, modified JEDEC 26.28 / 24.87 /
24.60). Run from the browser, Ideal at 400 LFPM gives the same 16.99.

- **With a fan the loop is within 1.1 % of the measured θJA** on both boards,
  along the long side. That is closer than the same model
  in still air with the study's fixed h (−6 % on both at 1 W; the study's 2 W runs were within 2 %).
- **Still air, several ways** (all the tool's still-air methods are compared
  under "Still air: every method side by side", after check L):
  - the plain "still air" rows are the AN-1520 study's base case: a fixed h
    per surface (7.18 up / 3.59 down W/m²K, the plate correlation at the
    solved 15 K rise), 6 % low;
  - the tool's own *natural from the solved temperature* reads lower still,
    −11.4 / −9.1 %;
  - the buoyant simulation (`an1520_airflow.py --buoyancy`) reads +7.0 %
    (Ideal) and −0.5 % (modified JEDEC), the closest of the tool's
    still-air methods;
  - but it puts the boards 3.7 °C/W apart, against 5.7 measured (natural
    5.8): it sees less of the Ideal board's extra copper.
  - **Cost:** 1.53 M air tets; the first round 100 min (pseudo-time from
    rest), then 25–35 min; 4 rounds, 3.2–3.3 h a board. The two ran side by
    side (about 4 GB each). Energy closes (board within 0.00001 %, air heat
    in = out).
- **The flow direction moves θJA by 1–2.5 %.** Along the short side the air
  meets the package earlier and cools a little more.
- **Laminar flow did not leave the results hot here:** the wind tunnel's air
  was evidently close enough to a clean laminar stream over a 67–86 mm board
  at 1–2 m/s.
- **Cost per point:** a flow of 1.32 M air tets in 11–13 min (Elmer, once per
  speed and direction, cached), then 3–5 rounds of about 12–17 s each
  (SPARTA board solve plus the air).

### Without the airflow solver: one textbook h

What one would have run before the loop: the same board model with a fixed h
from the laminar flat-plate correlation (`an1520_airflow.py --textbook`,
`results.json` "K_textbook"):
- **The correlation:** h = 0.664 Re_L^½ Pr^⅓ k / L, the mean over the board's
  length L along the flow, with the loop's air properties.
- **Two variants:**
  - *one h* on every face (the usual hand calculation);
  - the *package's own h*: the package top and sides get h over the package's
    own length along the flow (its box: 9.7 mm along the long side, 6.4 mm
    with the leads along the short side).
- **Radiation and emissivities** as in the loop's runs.
- **Cost:** one board solve per point, 6–23 s.

| Board | Air | h board (package) W/m²K | Measured | One h | Package's own h | Airflow loop |
|---|---|---|---|---|---|---|
| Ideal | 200 LFPM | 13.4 (39.9) | 18.3 | 18.56 (+1.4 %) | 17.99 (−1.7 %) | 18.44 (+0.8 %) |
| Ideal | 400 LFPM | 18.9 (56.5) | 16.8 | 16.95 (+0.9 %) | 16.35 (−2.7 %) | 16.99 (+1.1 %) |
| Ideal | 400 LFPM, short side | 21.4 (69.5) | 16.8 | 16.46 (−2.0 %) | 15.78 (−6.1 %) | 16.57 (−1.4 %) |
| Modified JEDEC | 200 LFPM | 13.4 (39.9) | 27.0 | 26.80 (−0.7 %) | 25.64 (−5.0 %) | 26.70 (−1.1 %) |
| Modified JEDEC | 400 LFPM | 18.9 (56.5) | 25.5 | 25.44 (−0.2 %) | 24.10 (−5.5 %) | 25.37 (−0.5 %) |
| Modified JEDEC | 400 LFPM, short side | 21.4 (69.5) | 25.5 | 24.97 (−2.1 %) | 23.40 (−8.2 %) | 25.11 (−1.5 %) |

- **On this test one textbook h does as well as the loop** (within 1.4 %
  along the long side, against 1.1 % for the loop). AN-1520 is the
  correlation's own case: a flat 67 × 86 mm board, one low package (1.2 mm),
  clean flow. The loop's mean h on the board faces is the flat plate's
  (check J: within ±2 %), and θJA here is set by the board spreading heat to
  its faces.
- **The hand calculation's choices move it by 2–6 %.** Giving the package
  its own (shorter, so higher) h reads 2–8 % low. The loop needs no such
  choice: it works out each face's h.
- **What AN-1520 cannot show:** boards where h varies from part to part, as
  on the 4-layer buck DC-DC board below. No measurement of such a board is in the repo yet.

### The 4-layer buck DC-DC board: one textbook h against the loop

`board4l_textbook.py --project <board project>` (`results.json`
"buck_textbook"): the same board model at 2 m/s from −x, with one textbook h
(24.7 W/m²K over its 50 mm length) or each part's own textbook h, against
the loop. No measurement exists for this board.

![the 4-layer buck DC-DC board textbook h](figs/board4l_textbook.png)

| Part | Still air | One textbook h | Parts' own h | Airflow loop | One h − loop |
|---|---|---|---|---|---|
| U1 | 71.5 °C | 54.7 °C | 49.9 °C | 58.9 °C | −4.2 K (−12 % of the rise) |
| L4 | 76.5 °C | 60.1 °C | 53.8 °C | 63.4 °C | −3.3 K (−9 %) |
| Q1 | 75.9 °C | 59.3 °C | 53.9 °C | 62.7 °C | −3.4 K (−9 %) |
| Q2 | 83.9 °C | 67.5 °C | 61.6 °C | 71.1 °C | −3.6 K (−8 %) |

- **Here one textbook h is optimistic:** every part 3–4 K cooler than the
  loop. The parts' own h (53–93 W/m²K) is 9–15 K cooler.
- **Why:** the loop's h per face is 19.7 on the board top, 23.4 on the bottom
  and 56 on the edges. On the parts it is 7–24 W/m²K: L4 24, Q1 16, Q2 9 and
  U1 7. The parts sit low in the board's slow near-wall air, and Q1, Q2 and U1
  are in L4's wake. The correlation assumes every face sees the free stream.
- **Against AN-1520:** there one h was as good as the loop (a flat board, one
  low package). On a board with a tall part upstream it is not, and nothing in
  the hand calculation says which case you are in.

## Slowing the fan: 2 m/s to 0 (`low_speed.py`)

The 4-layer buck DC-DC board, air from −x, at seven speeds. The same board model, four ways (`results.json` "low_speed"):
- **Airflow simulation:** the board ↔ air loop. Forced flow, no buoyancy; at 0 m/s the air is at rest and
  heat crosses it by conduction only.
- **One textbook h:** the quick method, forced only. At 0 m/s h is 0, so only radiation is left.
- **Mixed:** per surface h = (h_N³ + h_F³)^(1/3), Churchill–Usagi with n = 3. h_N is the natural-convection
  correlations at each surface's solved temperature (`natural.py`) and h_F the flat-plate h; `natural.mixed`,
  set by `h_forced` on a natural-convection boundary.
- **Natural convection:** the calculations alone, the same at every speed. This is the answer with no fan.

![Slowing the fan](figs/low_speed.png)

Hottest point, °C, U1 / L4 / Q1 / Q2:

| Air | Ri | Airflow simulation | One textbook h | Mixed | Into the air / radiation (simulation) |
|---|---|---|---|---|---|
| 2 m/s | 0.01 | 58.9 / 63.4 / 62.7 / 71.1 | 54.7 / 60.1 / 59.3 / 67.5 | 53.4 / 58.9 / 58.0 / 66.1 | 2.74 / 0.76 W |
| 1 m/s | 0.04 | 65.8 / 70.3 / 69.6 / 78.1 | 61.4 / 67.1 / 66.1 / 74.3 | 58.6 / 64.1 / 63.2 / 71.3 | 2.50 / 1.00 W |
| 0.5 m/s | 0.18 | 72.2 / 76.9 / 76.1 / 84.6 | 68.9 / 74.7 / 73.6 / 81.9 | 63.3 / 68.8 / 67.9 / 75.9 | 2.25 / 1.25 W |
| 0.25 m/s | 0.81 | 78.6 / 83.6 / 82.7 / 91.1 | 76.7 / 82.6 / 81.5 / 89.8 | 66.9 / 72.2 / 71.4 / 79.4 | 1.98 / 1.52 W |
| 0.1 m/s | 5.56 | 86.5 / 91.8 / 90.8 / 99.2 | 86.5 / 92.6 / 91.4 / 99.7 | 69.8 / 75.0 / 74.2 / 82.3 | 1.61 / 1.89 W |
| 0.05 m/s | 22.87 | 91.6 / 97.1 / 96.1 / 104.4 | 93.1 / 99.2 / 97.9 / 106.3 | 70.8 / 75.9 / 75.2 / 83.2 | 1.36 / 2.14 W |
| 0 m/s | – | 113.8 / 119.7 / 118.5 / 126.9 | 115.5 / 121.7 / 120.4 / 128.8 | 71.5 / 76.5 / 75.9 / 83.9 | 0.09 / 3.41 W |
| natural convection (no fan) | | | | 71.5 / 76.5 / 75.9 / 83.9 | |

Ri = Gr/Re² over the board's length at its mean rise. Every loop converged in 3–5 rounds, and every energy
balance is within 0.0013 %.

- **Fast fan, 1–2 m/s (Ri < 0.05):** forced flow dominates.
  - The simulation reads 3–7 K hotter than one textbook h. That gap is L4's wake (see the 4-layer buck DC-DC board
    textbook comparison above).
  - Mixed is 1–3 K cooler still, because natural convection adds a little on top.
- **About 0.5 m/s (Ri ≈ 0.2):** the simulation reaches the no-fan natural-convection temperatures (U1 72.2
  against 71.5 °C). Below this it reads hotter than having no fan at all. That is not physical: it leaves out
  buoyancy, which carries the heat away once the fan is weak.
- **0.25 m/s and slower (Ri ≈ 0.8 to 23):**
  - The simulation and one textbook h both climb steeply, to 114–129 °C at 0 m/s. With no air moving, the
    simulation's air only conducts. The forced h goes to zero, leaving radiation alone (3.4 of the 3.5 W at
    0 m/s).
  - Mixed tends smoothly to natural convection and equals it at 0 m/s (71.5 / 76.5 / 75.9 / 83.9 °C).
- **The choice for slow fans:** the airflow simulation as built (forced, no buoyancy) holds while Ri stays
  below about 0.1–0.2. For this board that means 0.5–0.7 m/s and faster. Below that the tool has to:
  - warn or stop;
  - fall back on calculations that include natural convection (the mixed blend);
  - or solve the buoyant flow (phase 6).

- **Decision:**
  - the quick method is now the mixed blend;
  - the airflow simulation and saved h warn above Ri ≈ 0.2 and are refused at
    0 m/s;
  - the buoyancy mode (phase 6) comes later.
- **Phase 6 since** (check L below): with buoyancy, the simulation agrees
  with the run without it down to 0.25 m/s. In still air it comes down from
  127 to 100 °C (Q2), still about 15 K above the correlations. Most of the
  gap at slow fans is the correlations reading cool on this small board.
  On TI AN-1520's measured boards (67 × 86 mm) still air with buoyancy is
  within 7 % of the measurement; the tool's natural convection reads 9–11 %
  low there (check K), though +3 % on average over 22 measured boards
  (`case_studies/natural_check`).

## Parts in the air's way: obstacles (phase 4d)

Parts that make no heat still block and steer the air: tall capacitors,
connectors, inductors that aren't modelled as heat sources.
- **Which parts** (`airbox.obstacle_boxes`): footprints with a 3D model that
  are not heat sources and stand taller than 2 mm (`airflow.obstacles`:
  enabled, min_height_mm, exclude).
- **Height sources, in order:**
  - the 3D model (`parts.json`, Board step › *Read sizes from 3D models*);
  - else the model's name (`CP_Elec_10x10.5` → 10.5 mm);
  - else the estimate.

  Parts without a 3D model (mounting holes) are skipped.
- **In the air:** solid, no-slip, adiabatic boxes (`obst_<REF>`) with the
  near-board cell size. With the heat sources' 0.2 mm surface cells,
  The 4-layer buck DC-DC board's air went from 0.86 to 2.3 M tets; with the near size, 1.10 M.
- **The board under them:** board tiles fully under an obstacle get no air
  (insulated). That leaves out the part's own small cooling, so it errs
  pessimistic. Partly covered tiles keep the area scaling.

**The 4-layer buck DC-DC board at 2 m/s from −x** (`results.json` "obstacles_check"):
- **The obstacles found:** C1 10.5 mm (model name) on top; J1 and J2 9.0 mm
  (3D models) on top; L2 2.0 mm (estimate) on top; L1 3.9 mm and L3 5.6 mm
  (3D models) underneath.
- **Board tiles insulated:** 19.

![obstacles, air speed 2 mm above the board](figs/ui_obstacles_level_speed.png)

| | U1 | L4 | Q1 | Q2 |
|---|---|---|---|---|
| Tmax without obstacles | 58.89 °C | 63.40 °C | 62.67 °C | 71.08 °C |
| Tmax with obstacles | 58.82 °C | 63.28 °C | 62.89 °C | 71.06 °C |
| h without → with (W/m²K) | 7.4 → 15.1 | 24.1 → 27.4 | 15.9 → 14.6 | 8.9 → 13.5 |

- **The air changes a lot locally.** J1 and J2 at the board's leading edge
  speed the air up between them and steer it onto U1 and Q2: U1's h
  doubles, Q2's rises by half. The board's bottom loses some (h 23.4 → 21.1)
  behind L1 and L3.
- **The parts' temperatures barely move (≤ 0.22 K).** These parts lose most
  of their heat into the board by conduction; U1's own faces carry
  0.013–0.026 W of its 0.5 W. On a board where a part cools mostly through
  its own faces (a heatsink, a tall part), obstacles upstream would matter
  more.
- **Cost:** the air mesh 161 s (1.10 M tets); the flow 680 s, 10 iterations,
  2.2 GB; the loop 4 rounds.
- **In the container,** C1's KiCad library model isn't available, so its
  height comes from the model's name. On a machine with KiCad's 3D models,
  *Read sizes from 3D models* gives the real boxes.

## Particle animations (phases 5 and 5b, removed)

Results › 3D once had a *Motion* row with two particle animations:
- **the air in motion** (phase 5, #33): the case's air resampled on a grid,
  particles carried through it, recorded to webm;
- **the heat in motion** (phase 5b): particles following the solution's
  node-to-node heat flow from each source to the surfaces.

Both passed their checks: the flux within 0.2 %, and the heat paths
reproduced each surface's share of the heat within 0.5 points. In use they
were confusing, though, and they were removed on 2026-11-23.

The static views stay: Results › 3D › Air (the air's temperature and
speed on a section or a level, with arrows) and the h map. To bring the
animations back, see #33 (`anim_check.py`, `airview.build_grid`,
`view3d.airParticles`) and commit `a636536` (`heatflow.py`, `heat_check.py`).

## Check L: buoyancy, still air and slow fans (phase 6, `buoyancy.py`)

**The idea:** with buoyancy, the flow depends on the air's temperature, so
it can't be solved once and reused.
- **Each round:** Elmer solves the air's flow and temperature together
  (Boussinesq), with the tiles held at the board's temperatures and a
  restart from the last round.
- **The tile heats** come from the energy-conserving air solve on that
  flow, as without buoyancy. Elmer's own air temperature only drives the
  buoyancy.
- **The board solve and the stopping test** are unchanged.
- **The reference:** one coupled buoyant run of air, board and block
  together (check E's runs with a fan, a new one in still air).

**Still air needed two fixes:**
- **Pseudo-time steps.** From rest, the steady iterations' first flow solve
  has only viscosity against the buoyancy (no inlet velocity anywhere).
  - The iterative solver diverged (3 m/s) or stalled.
  - A direct solve ran out of memory, even on the block.
  - Implicit time steps (BDF1, 0.25 s) give every flow solve a time term:
    about 4 iterations each, settled in 15–20 steps.
  - The loop takes 24 steps in round 1 and 8 from each restart.
- **No initial updraft.** A first attempt started the air at 0.05 m/s
  upward to carry the first heat as a plume.
  - With the box open at the top and the bottom, and Boussinesq's pressure
    without the hydrostatic part, a uniform updraft costs nothing to keep.
    It stayed as a draft through the box, 8× the plume's own flow.
  - It cooled the block to 69.9 °C, against 74.8 °C in the coupled run.
  - Removed.
- **The coupled reference in still air** ramps its power (10 %, 30 %,
  100 %). Its first pass, with the air at rest, made the board far too hot
  by conduction alone, and the next flow solve diverged.

**The block** (`results.json` "L"):

| Air | Coupled buoyant run | Buoyant loop | Difference (% of the rise) | Rounds, time |
|---|---|---|---|---|
| 0.5 m/s | 54.53 °C | 54.21 °C | −1.09 % | 3, 7.5 min |
| 0.1 m/s | 67.52 °C | 67.34 °C | −0.44 % | 4, 19 min |
| still air (box open on every side) | 74.83 °C | 74.58 °C | −0.50 % | 4, 29 min |

- **All within about 1 %,** as the loop without buoyancy against its
  coupled run (check B; −1.1 % at 0.5 m/s is the conservative air form,
  check J).
- **Restarts make later rounds cheap:** 568 → 152 s with the 0.1 m/s fan;
  950 → 250 s in still air.

**Still air against the natural-convection correlations** (the tool's
still-air model, `natural.py`). These are the loop's h per face; the coupled
run agrees on the temperatures:

| Face | Simulated h | Correlation | Ratio |
|---|---|---|---|
| Board top (up, L = 12.5 mm) | 4.3 W/m²K | 9.7 | 0.44 |
| Board bottom (down) | 5.7 | 4.9 | 1.18 |
| Block top (up, L = 2.5 mm) | 4.7 | 16.0 | 0.29 |
| Block sides (vertical, 3 mm) | 5.0 | 21.0 | 0.24 |
| Board edge (vertical, 1.6 mm) | 16.8 | 28.3 | 0.59 |

- **On this small geometry the correlations read high,** so the tool's
  still-air model reads cool.
  - The board top's Ra is about 5,000, under the up-facing correlation's
    range (10⁴–10⁷).
  - The block sits in the board's own warm, slow air, not in open air, as
    the correlations assume.
- **The same direction as TI AN-1520's still air:** the tool reads 6 %
  cool there against measurement (check K).
**The 4-layer buck DC-DC board with buoyancy, still air to 2 m/s** (`buoyancy_check.py`,
`results.json` "buoyancy_buck"):
- **Setup:** air from −x, obstacles off (as in the low-speed sweep it is set
  against), the buoyant box 40 mm above and 20 mm below, 0.89 M air tets.
- **Solve:** below 0.3 m/s the air goes in pseudo-time steps. At 0.1 m/s
  (Ri about 5) the steady iterations diverged on their fourth pass.

| Air | Ri | U1 / L4 / Q1 / Q2 with buoyancy | without (sweep) | mixed quick | Rounds, time |
|---|---|---|---|---|---|
| 2 m/s | 0.01 | 59.8 / 64.4 / 63.7 / 72.1 | 58.9 / 63.4 / 62.7 / 71.1 | 53.4 / 58.9 / 58.0 / 66.1 | 3, 33 min |
| 0.5 m/s | 0.18 | 72.7 / 77.5 / 76.7 / 85.1 | 72.2 / 76.9 / 76.1 / 84.6 | 63.3 / 68.8 / 67.9 / 75.9 | 3, 30 min |
| 0.25 m/s | 0.81 | 78.6 / 83.7 / 82.8 / 91.2 | 78.6 / 83.6 / 82.7 / 91.1 | 66.9 / 72.2 / 71.4 / 79.4 | 3, 44 min |
| 0.1 m/s | 5.6 | 83.4 / 89.2 / 88.1 / 96.4 | 86.5 / 91.8 / 90.8 / 99.2 | 69.8 / 75.0 / 74.2 / 82.3 | 3, 71 min |
| still air | – | 86.3 / 92.8 / 91.5 / 99.7 | 113.8 / 119.7 / 118.5 / 126.9 | 71.5 / 76.5 / 75.9 / 83.9 | 3, 69 min |
| natural convection (correlations, no fan) | | | | 71.5 / 76.5 / 75.9 / 83.9 | |

![slowing the fan, with buoyancy](figs/low_speed.png)

- **Down to 0.25 m/s buoyancy changes almost nothing** on this flat board.
  - At 2 m/s, the same box without buoyancy reads 59.5 / 64.1 / 63.4 /
    71.8 °C. So buoyancy adds 0.3 K and the larger box and its mesh 0.65 K.
  - The warm air rises at right angles to the fan, as check E found on the
    block.
- **Below that it matters:** 3 K at 0.1 m/s, and 27 K in still air, where
  without it the air only conducts.
- **It does not come down to the correlations:**
  - In still air the simulation reads about 15 K above natural convection
    (Q2 99.7 against 83.9 °C).
  - The board's faces get h ≈ 4.4 (top) and 6.1 W/m²K (bottom).
  - It is the same pattern as the block, where a much larger box changed
    nothing (below).
- **Against measurement** (TI AN-1520, check K; larger boards, 67 × 86 mm,
  one low package): the buoyant simulation reads +7.0 / −0.5 %, the tool's
  natural convection −11.4 / −9.1 %. There the measurement sides with the
  simulation and puts the correlations on the cool side, as here. But over
  22 measured boards natural averages +3 % (LM1117 +1 %, Nexperia +11 %;
  `case_studies/natural_check`), so whether the 4-layer buck DC-DC board's 15 K is the correlations
  reading cool, no measurement says.
- **So the low-speed sweep's "hotter than no fan" was mostly the
  correlations reading cool,** not buoyancy left out.
  - The mixed quick method inherits that, since it is built on them.
  - Energy closes in every run (board within 0.001 %, air heat in = out).

**The 4-layer buck DC-DC board standing** (`buoyancy_check.py --vertical`, `results.json`
"buoyancy_buck_vertical"):
- **Setup:** gravity along the board's height (−y), the box 25 mm in front
  and behind, 0.88 M air tets. Obstacles off, as above.
- **Reference:** the tool's natural convection for a vertical board
  (the vertical-plate correlation over the board's height).

| Air | U1 / L4 / Q1 / Q2 with buoyancy | without (same box) | Rounds, time |
|---|---|---|---|
| 0.25 m/s blowing up | 73.6 / 79.7 / 79.1 / 86.9 | 75.9 / 82.1 / 81.4 / 89.2 | 6, 78 min |
| 0.25 m/s blowing down | 83.1 / 89.5 / 88.3 / 96.4 | 77.5 / 83.7 / 82.3 / 90.9 | 4, 109 min |
| still air | 81.3 / 87.6 / 86.6 / 94.7 | – | 6, 108 min |
| natural convection, vertical (correlations, no fan) | 76.3 / 81.9 / 81.0 / 89.2 | | |

- **Blowing up, buoyancy helps the fan:** 2.4 K off Q2 at 0.25 m/s.
  - On the flat board it changed 0.1 K at the same speed.
  - This answers check E's open question: when gravity runs along the flow,
    buoyancy matters at speeds where it doesn't on a flat board.
- **Blowing down, buoyancy fights the fan:** 5.6 K onto Q2 at 0.25 m/s
  (96.4 against 90.9 °C).
  - That is hotter than still air (94.7 °C): the warm air rising off the
    board meets the fan's air coming down, and the two partly cancel along
    the board. Opposing mixed convection is known to cool worse than either
    alone near Ri ≈ 1.
  - The fastest air in the box is 0.46 m/s, against 0.33 m/s blowing up.
  - Without buoyancy, down reads 1.6 K hotter than up (the air reaches
    the parts from the other end); with it, 9.5 K.
  - 4 rounds; the first took 60 min (longer pseudo-time to settle), later
    rounds 14–16 min.
- **Still air reads 5.5 K above the vertical correlations** (Q2 94.7
  against 89.2 °C). The flat board read 15.8 K above.
- **The two disagree on which way round is cooler:**
  - the correlations put the standing board 5.3 K hotter than the flat one;
  - the simulation puts it 5.0 K cooler (94.7 against 99.7 °C).
  - The up-facing correlation is the one that reads cool. The board top's
    Ra is under its range, as on the block.
- **Convergence is slower standing:** 6 rounds, the mismatch halving each
  round, against 3 rounds flat. With gravity along the flow, the air and
  the board are more tightly coupled.
  - The first round takes about 41 min, later rounds 11–14 min.
  - Energy closes as on the flat board (board within 0.001 %, air heat in =
    out).

- **Not the box:** in a box 2.5× higher and twice as wide (150 mm above,
  80 mm around, 0.75 M tets), the block reads 74.579 against 74.584 °C, with
  every face's h the same to 0.01 W/m²K.
- **Not tested:** the mesh (the near size 0.5 mm). Elsewhere in the study the
  mesh moved answers 3–7 % of the rise, not factors of 2–4 in h.

## Still air: every method side by side (`still_air_methods.py`)

The tool's still-air methods on the same board meshes (`results.json`
"still_air_methods"):

| Method | What it does | Cost |
|---|---|---|
| Fixed h | the h typed in per boundary; radiation as set | one solve, about 1 min |
| Natural from the solved temperature | each face's h from the natural-convection correlations at its own solved temperature, iterated | about 1 min |
| Quick, forced + natural | (h_F³ + h_N³)^⅓; at 0 m/s h_F = 0, so it is natural | the same |
| Airflow simulation, no buoyancy | the air only conducts at 0 m/s; refused at 0 m/s | – |
| Airflow simulation with buoyancy | Elmer solves the air's flow and temperature each round, the board ↔ air loop until they agree | 1.5–3.5 h |
| Saved h | the h each tile got in a simulation case; one solve, while the powers stay close | about 1 min |

**TI AN-1520, θJA at 1 W (°C/W):**

| Method | Ideal | Modified JEDEC | Ideal − JEDEC |
|---|---|---|---|
| **Measured** | **26.7** | **32.4** | **5.7** |
| Fixed h, 7.18 up / 3.59 down (the study's base case) | 25.13 (−5.9 %) | 30.40 (−6.2 %) | 5.3 |
| Natural from the solved temperature | 23.67 (−11.4 %) | 29.45 (−9.1 %) | 5.8 |
| Quick at 0 m/s | 23.67 (−11.4 %) | 29.45 (−9.1 %) | 5.8 |
| Simulation with buoyancy | 28.58 (+7.0 %) | 32.25 (−0.5 %) | 3.7 |
| Saved h from it | 28.55 (+6.9 %) | 32.20 (−0.6 %) | 3.7 |

**The 4-layer buck DC-DC board flat, hottest point °C (no measurement):**

| Method | U1 | L4 | Q1 | Q2 |
|---|---|---|---|---|
| Natural from the solved temperature | 71.5 | 76.5 | 75.9 | 83.9 |
| Quick at 0 m/s | 71.5 | 76.5 | 75.9 | 83.9 |
| Fixed h, 10 W/m²K | 73.6 | 79.5 | 78.4 | 86.7 |
| Simulation with buoyancy | 86.3 | 92.8 | 91.5 | 99.7 |
| Saved h from it | 86.2 | 92.7 | 91.3 | 99.6 |
| Simulation without buoyancy (refused at 0 m/s) | 113.8 | 119.7 | 118.5 | 126.9 |

- **Quick at 0 m/s is natural convection,** to the mK on all three boards.
- **On these two boards the buoyant simulation is the closest** (+7.0 /
  −0.5 %, mean 3.8 %). The tool's natural convection reads 9–11 % low
  (mean 10.3 %) here. A fixed h worked out at the right rise does better
  (−6 %).
  - The study's base case and the tool's natural mode use the same plate
    correlations; the natural mode works h out per face (the package's own
    small faces get a high h), so it reads cooler.
  - **But AN-1520 is one set.** Over 22 measured boards
    (`case_studies/natural_check`) natural averages +3.1 %, mean |error| 11.4 %,
    the same as the studies' hand-set h. Giving the small faces the
    board's h made it worse (14.9 %). The simulation hasn't run on the
    other 20.
- **The copper's worth** (Ideal − JEDEC) is right with the correlations
  (5.3–5.8 against 5.7) and short with the simulation (3.7).
- **Saved h reproduces its buoyant source** within 0.05 °C/W and 0.13 K, in
  one solve of 20–50 s instead of 3 h. Its energy balance is −0.2 to −0.3 %
  (the loop's 0.001 %).
- **The simulation without buoyancy** keeps the air still, which then only
  conducts: 27 K above with buoyancy on the 4-layer buck DC-DC board. The tool refuses it at
  0 m/s.
- **A fixed h** depends on the number typed: 10 W/m²K puts the 4-layer buck DC-DC board 2.8 K
  above natural, 13 K below the simulation.
- **What to use in still air:** natural convection for a fast first look
  (about ±11 % against 22 measured boards, +3 % on average); the buoyant
  simulation when it matters, then saved h for small changes.
  - Natural stays: a fixed h needs a number from somewhere (AN-1520's good
    one came from the same correlations), and natural is the only fast one
    for sweeps, the adaptive mesh and the network studies.
  - The tool says both: the natural-convection hint gives its record
    against the measured boards; with buoyancy ticked, a ⏱ *Long run* warning gives the time for
    the air mesh (from 0.9 M tets → 30–110 min, 1.53 M → 3.3 h) and the
    memory, and the Run button the upper end.

## Three methods in the tool (phase 4b)

The Forced-air card offers three methods (`airflow.method`):
- **Quick: textbook h** (one flat-plate h on every face, one solve);
- **Airflow simulation** (the loop);
- **Saved h** (a loop case's per-tile h, one solve).

**The quick method** (since phase 4d: forced + natural). Every convection
face gets the flat plate's h blended with its natural convection,
(h_N³ + h_F³)^(1/3), applied inside `elmer.write_sif`, so it works with every
study:

| Run | Forced-only one h (4b) | Quick, mixed (4d) | Measured |
|---|---|---|---|
| AN-1520 Ideal, 200 / 400 LFPM, long side | 18.56 / 16.95 °C/W | 18.09 / 16.74 °C/W | 18.3 / 16.8 |
| AN-1520 mod. JEDEC, 200 / 400 LFPM, long side | 26.80 / 25.44 °C/W | 26.12 / 25.03 °C/W | 27.0 / 25.5 |
| AN-1520, 400 LFPM, short side (Ideal / mod. JEDEC) | 16.46 / 24.97 °C/W | 16.31 / 24.63 °C/W | 16.8 / 25.5 |
| The 4-layer buck DC-DC board, 2 m/s: U1 / L4 / Q1 / Q2 | 54.67 / 60.12 / 59.30 / 67.46 °C | 53.4 / 58.9 / 58.04 / 66.08 °C | – |
| The 4-layer buck DC-DC board, 0 m/s | radiation only, 115–129 °C | 71.5 / 76.5 / 75.89 / 83.90 °C (= natural) | – |

- **AN-1520:** the mixed quick method reads 0.4–3.4 % below the measured θJA;
  the forced-only h was −2.1 to +1.4 %.
- **The 4-layer buck DC-DC board:** natural convection adds 8 % of h³ at 2 m/s.
- **Why the change:** the forced-only h goes to zero as the fan stops; the
  mixed one becomes natural convection (see *Slowing the fan*).
- **AN-1520 runs:** `an1520_airflow.py --textbook`, variant "mixed".

A coupling study with quick h on the 4-layer buck DC-DC board runs. Its superposition check
differs from the case by 0.42 K, from radiation (ε 0.9).

**The tall-part check** (`tall_check.py`, `results.json` "tall_check";
`airbox.tall_parts`) decides when the quick method needs a warning:
- **The rule:** a heat source is tall when its height above the board face
  exceeds the laminar layer δ = 5 x / √Re_x at its upstream face.
- **Its wake:** the parts downstream whose band across the flow overlaps its
  own, widened by its height.

| Board | Air | Flagged | Wake |
|---|---|---|---|
| The 4-layer buck DC-DC board | 2 m/s from −x | L4: 4.05 mm against δ 1.56 mm | U1, Q1, Q2 |
| The 4-layer buck DC-DC board | along y | L4: 4.05 mm against δ 1.1–1.6 mm | none |
| AN-1520 Ideal / mod. JEDEC | 200 / 400 LFPM, both directions | none (package 1.25 mm against δ 2.5–3.9 mm) | – |

It flags the 4-layer buck DC-DC board, where one h was 3–4 K cool, and not AN-1520, where one h
matched the measured θJA.

![The quick method's warning on the 4-layer buck DC-DC board](figs/ui_quick_card.png)

Since phase 4d the parts in the air's way (obstacles) are checked too. On
The 4-layer buck DC-DC board, J1 and J2 (9 mm, at the leading edge) are flagged with their wakes.

**Saved h against full loops** (`board4l_frozen.py`, `results.json`
"frozen_check"):
- the h of one loop on the 4-layer buck DC-DC board at 1× power (`fz_sim_1x`), kept;
- each power change solved both ways: a full loop, and one solve with the
  saved h.

| Powers | U1 | L4 | Q1 | Q2 | Time: saved h / loop |
|---|---|---|---|---|---|
| 1× (the source case) | −0.01 K | −0.01 K | −0.01 K | −0.01 K | 61 s / – |
| all 0.5× | −0.00 K | −0.00 K | −0.01 K | −0.00 K | 48 s / 151 s |
| all 2× | −0.01 K | −0.00 K | −0.01 K | −0.00 K | 63 s / 161 s |
| Q2 2× | −0.11 K | −0.04 K | −0.04 K | −0.00 K | 61 s / 162 s |
| L4 off | +0.19 K | +0.07 K | +0.15 K | +0.15 K | 61 s / 164 s |

Saved h minus the loop, hottest point of each part. All are within 0.6 % of
the rise.
- **Scaling every power:** keeps the saved h exact. Without buoyancy the air
  equation is linear, so q/ΔT per tile does not change.
- **Changing the split between parts:** moves the warm air in the wakes, by
  0.2 K at most here.
- **Cost:** the saved-h run is two board solves (the case's own boundaries,
  for the mesh and the tiles, then the saved h). A loop is 4 rounds plus that
  first solve. The flow was cached for all of them; without the cache, a loop
  adds the 8.5 min flow.

## Testing locally

`local_check.py --project <project>` runs every method (fan off, quick,
simulation, saved h, optionally AN-1520) with PASS / FAIL checks; see
`docs/airflow/TESTING.md`. In the container on the 4-layer buck DC-DC board: 21 checks passed.

## Regression check (phase 3)

`regression.json` holds main (56574f4) against the airflow branch.
- **Cases:** LM1117 layout 6 (convection and radiation), and the same with
  natural h.
  LM1117 ran with U1 as its box part, because KiCad's TO-252 STEP is not in the
  container.
- **Method:** each case is built once with main's code and solved by both trees
  on that same mesh, with Elmer and with the own solver.
- **Result:** all identical (every part temperature to 0.0 K; the energy
  balances to round-off). The airflow work does not change ordinary solves.
- **Gmsh is not bit-repeatable:** two builds of the same project gave 101,570
  and 101,553 nodes, and 0.003 K differences. Compare on a shared mesh.

## What phase 2 takes from this

- **Air mesh:** 0.5 mm at the board, 0.4 mm at the parts, 4 mm far away, a
  finer band in the wakes, plus 0.2 mm surface cells on the parts' faces
  (check H). The remaining mesh uncertainty is about 3–7 % of the rise
  (checks F, H). FlowSolve converges in about 10 nonlinear
  iterations with BiCGStabl(4) + ILU1, relaxation 0.7 and Newton after 6
  iterations.
  - The flow takes 3–5 min for 318 k air tets (single core); the coupled run peaked at about 0.75 GB.
  - A real board's box is 2–3 × larger.
- **Tiles:** 3 mm on the board, one per face per part.
- **The loop:** no relaxation; stop on the heat mismatch (< 0.5 %) and the Tmax
  change (< 0.5 % of the rise); 3–7 rounds.
- **The own solver (SPARTA)** makes each round about 1 s instead of about 12 s.
- **Divergence:** a diverged flow solve is now caught (the norm blowing up),
  not taken as a result. Elmer's "Bubbles" stabilisation diverged on the plate;
  keep "Stabilized".
