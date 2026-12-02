# Mesh speed study: running log

Newest entries at the bottom. Times are wall-clock seconds on the cloud
container described below.

## 2026-12-01: setup

- **Machine:** 4 vCPU, 15 GB RAM, no swap, **no NVIDIA GPU** (`nvidia-smi`
  absent, no `/dev/nvidia*`). Python 3.13.
- **Tools:** Gmsh 4.15.2 (PyPI; also the newest on PyPI today), SciPy 1.18,
  sparta-solver 0.3.9, KiCad 10.0.8 `kicad-cli` from the `kicad/kicad:10.0.8-amd64`
  Docker image (chroot; see README "Reproducing"). The examples ask for
  `copper_source: "kicad"`, so the copper comes from KiCad's STEP export, as it
  would on a machine with KiCad installed.
- **Profiler:** `profile_build.py` runs `model.build` in a child process and
  wraps Gmsh API calls and model helpers with wall/CPU timers by
  monkey-patching. `kitherm/model.py` is unchanged. Gmsh's verbosity is raised
  to 4 so its own "Done meshing 1D/2D/3D (Wall, CPU)" timers are captured.
- Smoke test (`lm1117_to252_L1`): 151 k tets in 8 s; all wrapped calls seen,
  nested calls (e.g. `write` inside `save_geometry`) recorded.

## Task 1: profile, buck_dcdc fresh build (`results/buck_fresh.json`)

- 279 s wall, 302 s CPU, 4 threads, Delaunay (Algorithm3D 1), 1,964,693 tets,
  374,358 nodes, peak RSS 1.8 GB. Copper from kicad-cli 10.0.8 (fused per net):
  **403 solids** into the fragment (the recorded 807 was the built-in reader).
- Stages: copper 21.5 s (kicad-cli export + read), other construction 2.8,
  **fragment 132.4 (47 %)**, ownership 2.7, save 2.0, read back 4.9, classify +
  sizes 3.6, 1D 9.4, 2D 4.7 (616 k triangles), **Delaunay core 5.5 (288 k
  nodes), boundary recovery 16.5, refinement 46.6**, optimise 11.2 + 7.1,
  degenerate check 1.2, volumes 1.3, write 4.1.
- Gmsh's 3D (tetrahedrize, recover, refine, optimise) runs on one core
  (CPU ≈ wall); 1D/2D use ~3.7 of 4 cores.
- Tets by body: copper 667 k (34 %), dielectric 686 k (35 %), **source boxes
  444 k (23 %)**, attach 94 k, vias 75 k. The source boxes are meshed at the
  near-source size (0.1 mm) because the example sets no `mesh.source`.
- Differs from the SKILL.md record (162 / 516 / 244 s, 848 k tets): that run
  had 4 STEP parts and the built-in copper reader; pad-edge fields (0.025 mm)
  were added since, which explains the larger tet count.

## Task 1: cached rebuild, reference solve, adaptive run

- **Cached rebuild** (`results/buck_cached.json`): 106 s, 1,964,414 tets
  (fresh: 1,964,693; 1D/2D are multi-threaded and not reproducible in Gmsh
  4.15, so the counts differ slightly). Read-back 4.9 s, classify 3.6, 1D/2D
  13.0, Delaunay core 4.6, recovery + refinement 58.1 (55 %), optimise 16.8,
  write 4.1. Matches the 110 s recorded in SKILL.md.
- **Reference solve** (`results/tmax_buck_uniform.json`, SPARTA, 3 natural
  convection solves): 92 s. Q2 93.50, Q1 86.68, L4 88.16, U1 76.17 °C, as in
  `examples/buck_dcdc/README.md`. This is the 0.02 K reference for the
  prototypes.
- **Adaptive coarse start fails intermittently.** First profiled attempt,
  pass 0 (sizes doubled: near 0.2, copper 1.0, pad edges 0.05): "Could not
  recover boundary mesh: error 2" from Delaunay, then "HXT volume mesher
  produced no tetrahedra"; the build raises, and `adapt._build` retries only on
  crash exit codes, so `kitherm adapt` stops. The stock CLI then passed pass 0,
  and so did the second profiled attempt. Not a harness effect: the harness
  only times calls. The surface mesh differs from run to run (multi-threaded
  1D/2D), and some surface meshes defeat boundary recovery in both 3D meshers.
- A stock `kitherm adapt` run was lost to my own 15-min `timeout` wrapper; the
  profiled run (`profile_adapt.py`) was restarted with no timeout.
- **Gmsh 5.0.0-git** (SDK snapshot from gmsh.info, built 2026-12-01, OCC
  8.0.1): its changelog lists a new **parallel 3D Delaunay
  (Mesh.Algorithm3D = 11)**, reproducible multi-threaded 1D/2D, and changed
  return values of boolean operations (relevant to the fragment mapping that
  ownership relies on). KiTherm's loader takes Gmsh < 5 only; the study loads
  the snapshot with `KT_STUDY_GMSH` (profile_build.py) without changing KiTherm.

## Adaptive run (in progress) and a contamination note

- Pass 0 (coarse start): 893 k tets, mesh 62.7 s, solve 51.1 s.
- **Pass 2's timing is contaminated (corrected).** A 2.5D prototype "smoke
  test" on `via_validation/fixtures/hdi_microvia` ran at the same time; I
  expected a few seconds, it built 928 k tets in 283 s (09:55:48–10:00:31).
  I first wrote that it overlapped pass 1; the timestamps show it overlapped
  **pass 2's build** (09:56:28–10:01:08) and not pass 1's (ended 09:54:47).
  Pass 2 reported mesh 281.7 s for 1.99 M tets, with 91 s inside
  `generate(2)` outside Gmsh's own 1D/2D timers: an artefact of two 4-thread
  jobs on 4 cores, not a PostView cost. Pass 2's build is re-profiled alone
  (queue A, `buck_pass2_plain`). Tet counts and Tmax are unaffected.
- Pass 1: 1.47 M tets, mesh 141.6 s (clean), solve 81.9 s (its last ~20 s
  overlapped the start of the smoke run, then single-threaded: small effect).
- 2.5D prototype, first run (hdi_microvia, 298 solids): works end to end
  (owners, groups, sizes and meshing by the production code), but face copies
  one by one took 26 s and the 9 extrusions 52 s: per-call OCC cost grows with
  the model's size, as the SKILL.md notes for booleans. 120 coincident face
  pairs where a cell restarts above an air gap (source boxes over the gaps
  between pads). Fixes: batch the copies; extrude every cell through every
  interval of the board (air included) and delete the air volumes afterwards,
  so every interface stays shared.

## Adaptive run done (`results/buck_adapt.json`, `buck_adapt_pass*.json`)

| Pass | Tets | Mesh (s) | Solve (s) | Q2 | Q1 | L4 | U1 (°C) |
|---|---|---|---|---|---|---|---|
| 0 coarse | 893 k | 62.7 | 51.1 | 93.09 | 86.34 | 87.81 | 76.08 |
| 1 | 1.47 M | 141.6 | 81.9 | 94.02 | 87.17 | 88.68 | 76.41 |
| 2 | 1.99 M | 281.7 (contaminated) | 102.4 | 94.37 | 87.50 | 89.02 | 76.55 |
| 3 | 2.37 M | 208.0 | 129.0 | 94.51 | 87.61 | 89.15 | 76.60 |

- Converged after pass 3 (predicted rest 0.09 K); 1,145 s in all. The
  adapted Tmax is ~1.0 K above the uniform 1.96 M-tet mesh (93.50 / 86.68 /
  88.16 / 76.17), as SKILL.md says: the uniform mesh reads low.
- **Where an adaptive pass's extra time goes: 1D curve meshing.** Pass 1:
  1D 37 s (uniform 9 s), 2D 5.5 s (4.7). Pass 3 (split timing, generate(1)
  measured on its own): 1D 67 s, 2D 7 s, no set-up gap. Gmsh integrates the
  size along every curve to `Mesh.LcIntegrationPrecision` (default 1e-9),
  and each quadrature point is a PostView lookup in the previous mesh.
  Variants added to the queues: PostView wrapped in an Octree field,
  LcIntegrationPrecision 1e-3 / 1e-5.
- Recovery + refinement grows with the tet count as in uniform builds
  (54.5 s at 1.47 M, 84.3 s at 2.37 M).
- Fixed on the way: `proto_options` pins are re-applied after
  `gmsh.initialize()` (model.build calls it, which resets every option).

## Task 4(d) sizing field: first results (pass 2 size map, queue A)

- **Pass 2 alone, production PostView** (`buck_pass2_plain`): 163 s,
  1,985,484 tets (adaptive run's pass 2: 1,985,334), Tmax equal to the
  adaptive run's pass 2 within 0.001 K: repeat builds agree far inside the
  0.02 K tolerance. 1D + 2D 52 s, recovery + refine 70 s.
- **Pass 1 alone** (`buck_adapt_pass1_alone`): 119 s vs 140 s in the adaptive
  run, same tet count, nothing else running in either: run-to-run spread is
  about ±10 % on this container. Savings below are judged against that.
- **PostView wrapped in Gmsh's Octree field** (`buck_pass2_octpv`): building
  the octree took 460 s (single-threaded, before 1D starts); after it, 1D +
  2D took 10 s instead of 52 s. But the octree smooths the field: 1,904,280
  tets (−4 %) and Tmax −0.041 K (Q1) vs the plain pass: **fails the 0.02 K
  check and costs 3.5× the time.** Not viable; it shows that a precomputed
  lookup would save ~40 s per pass if it were built quickly and exactly.

## Queue A results (uniform variants, 2.5D)

- **Noise floor.** A repeat plain cached rebuild (`buck_cached2`): 116 s
  (first: 106 s), 1,964,454 tets, Tmax within **0.011 K** of the reference.
  Gmsh 4.15's multi-threaded 1D/2D is not reproducible, so two "identical"
  uniform meshes differ by up to 0.011 K: half the 0.02 K tolerance.
- **Octree around the whole background field** (`buck_pass2_octall`): 500 s
  to build the octree, 611 s in all, Tmax −0.039 K. Same verdict as the
  PostView-only octree: not viable.
- **One optimiser pass** (`buck_opt1`, `Mesh.Optimize=0` so only model.py's
  explicit `optimize("")` runs): optimise 9.3 s vs 16.8 / 15.5 s, i.e.
  **~7 s saved** per build; Tmax within 0.0075 K (inside the noise floor); no
  degenerate tets; solve time unchanged (102.6 vs 103.0 s).
- **`mesh.source` 0.3 mm** (`buck_src03`): 1.50 M tets (source boxes 444 k →
  26 k, attach 94 k → 51 k), build 95 s, solve 75 s, but Tmax **−0.38 K**
  (Q2). The setting also coarsens the 50 µm attach layers. A settings trade-
  off, not a meshing speed-up; not recommended as is.
- **2.5D, global overlay** (`proto_25d_buck`): **failed** after 640 s inside
  the hook: OCC "Could not fix wire in surface 9860" after
  `BOPAlgo_AlertBadPositioning` warnings. Overlaying all four copper layers'
  KiCad pours (fused per net, hundreds of clearance holes, arcs) in one plane
  intersects every layer's outline with every other's, which the 3D fragment
  never has to do (layers meet only through the slabs). The prism variant
  (A9) uses the same overlay; it was stopped rather than left to fail.
- What a working 2.5D build needs instead: per-layer arrangements (each
  copper layer with the via octagons and the outline), copper layers
  extruded as prisms, and dielectric and via volumes **sewn from the shared
  faces** of their neighbours (`addSurfaceLoop(sewing)` + `addVolume`), so
  that no two copper layers are ever intersected. Not cheap to prototype; its
  2D part is measured in queue C (per-layer 2D fragments, diagnostic).
- Fixed: the hook's stats file was named like the profiler's result file
  (`proto_<label>.json`); now `proto25d_<label>.json`, written after every
  phase.

## Task 4(d): curve size-integration precision (queue B)

`Mesh.LcIntegrationPrecision` (Gmsh default 1e-9, not set by model.py) is
the relative precision of the integral of 1/h along each curve that decides
how many 1D points a curve gets. Each quadrature point is a size-field
evaluation, i.e. a PostView lookup in an adaptive pass.

| Run | 1D (s) | 2D (s) | Build (s) | Tets | ΔTmax max (K) |
|---|---|---|---|---|---|
| pass 2, default 1e-9 (`buck_pass2_plain`) | 45.8 | 6.3 | 163 | 1,985,484 | reference |
| pass 2, 1e-5 | 27.5 | 8.5 | 161 | 1,985,290 | 0.0012 |
| pass 2, 1e-3 | 24.3 | 6.5 | 152 | 1,984,304 | 0.0017 |
| uniform cached, default | 8.5 / 9.6 | 4.5 / 4.8 | 106 / 116 | 1,964,414 / 454 | 0.011 (repeat) |
| uniform cached, 1e-3 | 4.4 | 4.7 | 110 | 1,964,571 | (not solved) |

- **~20 s saved per adaptive pass** (1D −40 to −47 %), Tmax within 0.002 K,
  tet count within 0.06 %: the cheapest real gain found so far (one
  `gmsh.option.setNumber` line). ~5 s on a uniform rebuild.
- 1e-5 already gives most of it; 1e-3 a little more.

## Task 4(c)/(e): fragment variants and Gmsh 5.0 (queue B)

Fragment of the 403 buck solids (stopped after it with
`KT_STOP_AFTER=fragment_stats`; baseline 132 s in the fresh build):

| Variant | Fragment (s) | CPU (s) | Volumes / faces |
|---|---|---|---|
| Gmsh 4.15.2, defaults (fresh build) | 132.4 | ~132 | 1,348 / 14,950 |
| `Geometry.OCCParallel=1`, 4 threads | 118.3 | 131 | same |
| `Geometry.OCCBooleanSimplify=0` | 133.1 | 132 | same |
| **Gmsh 5.0.0-git (OCC 8.0.1)** | **111.4** | 111 | same |

- OCC's parallel mode keeps ~1.1 cores busy: no real help, as recorded in
  SKILL.md for the built-in copper. OCC 8 is 16 % faster on the same input.
- **Gmsh 5.0-git, cached rebuild, production code path (Delaunay first):
  48.6 s vs 106 / 116 s on 4.15.2**, 1,963,879 tets (same count), no
  degenerate tets, peak 1.8 GB. Per stage: 1D 5.9 s (9), 2D 1.5 s (4.7),
  Delaunay core 4.3 s (4.6), recovery 11.6 s (14.2), 3D total 21.5 s (68),
  optimise 3.1 + 2.2 s (8.6 + 7.0). The 5.0 changelog's "improved performance
  of default meshing algorithms" is real for this board. Tmax check and a
  repeat run added to queue C.

## Gmsh 5.0-git: parallel Delaunay, HXT, fresh build (queue B)

- **Parallel 3D Delaunay, `Mesh.Algorithm3D = 11`** (`g5_pdel`, pinned, no
  fallback): 53.4 s, but 3D CPU 35.6 s for 31.0 s wall, so little parallelism
  on this board, and 1,797,600 tets (−8.5 %: fewer in sources and
  dielectric). Tmax **−0.074 K**: fails the check. Not faster than 5.0's
  classic Delaunay (48.6 s) either. Not recommended.
- **HXT on 5.0** (`g5_hxt`, pinned): ran (no crash this time), 126 s: 3D
  102 s wall on 3.3 cores, 1,794,586 tets. Slower than 5.0 Delaunay even
  when it works.
- **Gmsh 5 fresh build** (`g5_fresh`, production path, KiCad export reused):
  170 s vs 279 s on 4.15.2 (fragment 108.8 s, 3D 23 s, optimise 6.5 s).
  Ownership survives the changed boolean return values: 18 groups, the same
  tets per body type (cu 666,799, att 93,788, src 444,093, dielectric
  684,882, via 74,554), energy balance −0.0009 %. Tmax within **0.019 K** of
  the 4.15.2 reference (noise floor between 4.15.2 repeats: 0.011 K).
- Under 5.0 the fragment is **64 %** of a first build: it becomes the
  dominant first-build stage.

## HXT stability (`results/hxt_stability.json`)

- `KT_ALGO3D=hxt` (HXT first, Delaunay fallback), cached buck rebuilds, one
  at a time: **Gmsh 4.15.2: 5 of 5 clean** (149–167 s, ~1.795 M tets);
  **Gmsh 5.0-git: 5 of 5 clean** (136–149 s). No crash, no fallback.
- The ~2-in-5 heap corruption recorded in SKILL.md (built-in copper, STEP
  parts, 807 solids) was **not reproduced** on today's geometry (KiCad copper,
  403 solids, box sources). Five runs cannot rule out a lower crash rate, so
  this is "not reproduced here", not "fixed".
- HXT is slower than Delaunay on this board in both versions (4 threads:
  ~150 s vs 106–116 s on 4.15.2; ~140 s vs 49 s on 5.0), so even a stable
  HXT is not worth switching to here.

## Framing note (after the user's question)

KiTherm runs Gmsh 4.15.2 (`fetch.PINS`) and accepts 4.11 ≤ v < 5
(`fetch.ACCEPT`); 4.15.2 is the newest release on PyPI and the newest tag on
Gmsh's GitLab. "5.0.0" exists only as a work-in-progress nightly build. All
5.0 numbers here are from the 2026-12-01 nightly (`5.0.0-git-1c3b42586`),
loaded by the study through `KT_STUDY_GMSH` (profile_build.py only),
not by KiTherm.

## MHz inverter (`results/inv_fresh.json`, `inv_cached.json`)

As shipped: 6 box sources (its STEP body models are switched off in the
project), fine 0.35 / copper 0.5 / max 2.7, per-part sizes, graded copper.
Board build only (its solve is the airflow simulation, hours; not run).

- **Fresh: 272 s**, 862,617 tets, peak 1.2 GB: copper + construction 56.7 s
  (kicad-cli export and read), **fragment 133.4 s (49 %)**, 1D + 2D 19.6,
  recovery + refine 27.1, optimise 19.1.
- **Cached: 82 s**, 862,610 tets: 1D + 2D 22.6, recovery + refine 27.7,
  **optimise 20.1 (25 %)**: the double optimiser pass costs relatively more
  here than on buck.
- Same picture as buck: the fragment rules the first build, the 3D mesher
  and the optimiser rule the rebuild.

## Gmsh 5.0-git confirmation runs (queue C)

| Run | 4.15.2 | 5.0-git | Tets (4.15.2 / 5.0) | ΔTmax max vs 4.15.2 reference |
|---|---|---|---|---|
| buck cached rebuild | 106 / 116 s | **48.6 / 55.7 s** | 1,964,414 / 1,963,879 | 0.012 K (r1), 0.019 K (fresh) |
| buck fresh build | 279 s | **170 s** | 1,964,693 / 1,964,116 | 0.019 K |
| buck adaptive pass 2 | 163 s | **91 s** | 1,985,484 / 1,985,311 | **0.0001 K** |
| inverter cached rebuild | 82 s | **53 s** | 862,610 / 862,763 | (not solved) |

- 5.0's two buck rebuilds gave the **identical** tet count (1,963,879): its
  multi-threaded 1D/2D is reproducible, as the changelog says; 4.15.2 never
  repeats a count.
- The 0.019 K of the fresh 5.0 build vs 0.012 K of the cached one (opposite
  sign on Q2) is mesh-to-mesh spread, the same size as between two 4.15.2
  rebuilds (0.011 K), not a systematic shift.
- In the 5.0 adaptive pass, 1D + 2D is still 35 s of 91 s: the curve-size
  precision change would still pay with 5.0.
- The 5.0 solve of the same-size mesh took 117 s once vs 92–104 s on 4.15.2
  meshes; solver time varies by ±10 % here too, so no conclusion from one run.

## Task 4(a): cost of the per-layer 2D arrangement

- **Inside the build's model** (`proto25d_layer2d_buck.json`, mode
  `layer2d`): copying the 403 bottom faces to z = 0 took **92.6 s** (one
  `occ.copy` + `translate` per z level), and the four per-layer 2D fragments
  (each layer's copper + the via octagons touching it + the outline) took
  **74 s**: 10.7, 15.4, 22.3, 25.7 s, rising as the model grew (303–332 faces
  in, 317–380 cells out). 167 s of 2D work vs the 132 s 3D fragment: as
  written inside Gmsh's build model, a 2.5D build would not be faster.
- The rise per layer is the "booleans cost what the model holds" effect
  SKILL.md measured (a 2D fuse: 0.03 s in an empty model, 6.7 s in one with
  ~58 k entities). A first probe in near-empty models
  (`proto_layer2d_scratch.py`, from KiCad's STEP) measured the wrong thing:
  KiCad's fused export joins a net across layers through the barrels, so its
  solids span layers and the "faces at a solid's bottom" selection found only
  2 levels (fragments 0.04 s, trivial). Kept for the record; superseded by
  mode `layer2d_scratch` (the same 403 faces, written to one BREP and
  imported layer by layer into fresh models).
- **In fresh models** (`proto25d_layer2d_scratch_buck.json`, mode
  `layer2d_scratch`): the same four per-layer arrangements took **2.5, 2.6,
  3.4, 4.2 s = 12.7 s** (all 1,236 faces matched, cell counts identical to
  the in-model run). The 2D part of a 2.5D build is ~10× cheaper than the 3D
  fragment (132 s) when each layer is done in its own model. The 90 s copy
  and ~6 s per-layer selection are artefacts of how the prototype gets the
  faces (from the build's model); a real builder would make each layer's
  faces in its own model, as `_kicad_copper` already does.
- Not measured: joining the layers (extrude each layer's cells, then make
  the interfaces conformal, e.g. one OCC fragment in glue mode,
  `Geometry.OCCBooleanGlue`, valid because layers then only touch; SKILL.md
  measured glue "full" at 27 s on a 144-via synthetic case). Estimate for a
  full 2.5D build: copper faces (~20 s, as now) + arrangements ~13 s + glue
  20–60 s ≈ **40–90 s vs 132 s** (4.15.2) / 109 s (5.0). A real but moderate
  first-build saving for a large piece of new geometry code.

## Task 3: CUDA 13.5 compile check (`gpu/build_check*.log`)

nvcc 13.5.37 (PyPI wheels in a venv), host GCC 13.3, sm_89, compile only.
The queue-B job was stopped by its 2-hour background limit during this step;
the check was rerun on its own afterwards.

| Pass | gDel3D (12 files) | gQM3D (16 files) |
|---|---|---|
| as published | 1 | 11 |
| + clockRate replaced, Thrust headers | 11 | 11 |
| + `__int_as_float`, std headers, `-fpermissive`, `-DNDEBUG` | **12** | **16** |

- Causes: `cudaDeviceProp::clockRate` removed in CUDA 13; CCCL 3 no longer
  includes `thrust/device_malloc.h`, `tuple.h`, `pair.h` transitively;
  `int_as_float` renamed `__int_as_float`; MSVC-only habits in gQM3D (missing
  `<iostream>`/`<sstream>`/`<algorithm>`, members named like their type, which
  GCC 13 rejects).
- A latent gQM3D bug: `MeshReconstruct.cpp:770` asserts on `neigh1`, which
  does not exist (the code has `neigh`); it compiles only with asserts off.
- Both still build against current CUDA with about a dozen line changes each.
  Whether they run correctly, and how fast, needs an NVIDIA GPU (not here).

## Wrap-up

- Deck entry added to `docs/decks.json` (kind "case study", steps [5]),
  inserted as text so the other entries keep their formatting. Checked in the
  UI (server on this container, Playwright): the deck shows on the Case
  Studies & Educational page (12 slides, "7 · Mesh") and at the bottom of the
  Mesh step under "Case studies and further reading".
