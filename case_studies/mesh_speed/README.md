# Mesh speed: where the time goes, and what could make it faster

A feasibility study, report only: **`kitherm/model.py` is unchanged.** Every
measurement runs the production build and solver; the prototypes replace
parts of the build by interception (monkey-patching) from the scripts in
this folder, and are checked against the production mesh: the same Tmax
per part within 0.02 K.

- **Boards:** `examples/buck_dcdc` (4-layer buck DC-DC, 50 × 46 mm, 278 vias,
  4 box heat sources; mesh fine 0.1 / copper 0.5 / max 2.265 mm; 1.96 M tets)
  for everything, and `examples/mhz_inverter` (as shipped: box sources, its
  STEP body models are switched off) for the build stages.
- **Machine:** cloud container, 4 vCPU, 15 GB, **no GPU**. Gmsh 4.15.2 (PyPI;
  the newest release), copper from `kicad-cli` 10.0.8 (the projects ask for
  `copper_source: "kicad"`), SPARTA 0.3.9 for the solves.
- **Noise:** repeat builds vary by about ±10 % in time; two "identical"
  uniform rebuilds differ by up to 0.011 K in Tmax (Gmsh 4.15's
  multi-threaded 1D/2D is not reproducible). Savings and ΔTmax are judged
  against that.
- **Log:** [`LOG.md`](LOG.md), written as the study went (including a run I
  contaminated by overlapping two jobs, and how it was re-measured).
- **Deck:** [`mesh_speed_slides.pdf`](mesh_speed_slides.pdf).

## Summary

| Option | Saving (buck) | Tmax check | Effort / risk |
|---|---|---|---|
| **Gmsh 5.0** (measured on today's nightly; not released) | rebuild 106–116 → **49–56 s**; fresh 279 → **170 s**; adaptive pass 163 → **91 s** | ≤ 0.019 K | small code change, needs the release and a regression run |
| Curve size-integration precision 1e-5 (one option line) | **−18 to −20 s per adaptive pass**, −5 s per rebuild | 0.0012 K | trivial, low |
| Run the tet optimiser once, not twice (one option line) | **−7 s per build** (−10 s+ on the inverter) | 0.0075 K | trivial, low |
| 2.5D per-layer stack-up build | first build only: fragment 132 s → est. 40–90 s | not built | large new geometry code, medium–high |
| GPU meshing (gDel3D / gQM3D, CUDA or Metal) | ≤ 4.6 s (gDel3D); ≤ 58 s bound (gQM3D, 4.15), ≤ 17 s with Gmsh 5 | not built | months, AGPL TetGen, NVIDIA only; Metal: rewrite + no fp64 |
| Octree-wrapped size field, Gmsh 5 parallel Delaunay, HXT, OCC parallel / no simplify | none (slower, or Tmax off by 0.04–0.07 K) | ✗ | — |

**Recommendation:** take the two one-line Gmsh options now; move to Gmsh 5
when it is released (widen `fetch.ACCEPT`/`PINS`, then run the case-study
regressions); revisit the 2.5D builder only if first builds still matter
after that; leave GPU meshing. Section 5 ranks them.

## 1. Where the time goes (task 1)

`profile_build.py` times every stage of `model.build` in a child process
(wrapped Gmsh calls and model helpers, Gmsh's own "Done meshing …" timers);
`stages.py` turns that into the stage table (`results/stages.json`).

![Stage breakdown](fig_stages.png)

| Stage (s) | buck fresh | buck cached | adaptive pass 1 / 2 / 3 | inverter fresh / cached |
|---|---|---|---|---|
| copper + construction | 24.5 | — | — | 56.7 / — |
| **OCC fragment** | **132.4** | — | — | **133.4** / — |
| ownership, save, read back, classify | 13.5 | 6.1 | 9 / 8 / 8 | 9.6 / 4.9 |
| 1D curves | 9.4 | 8.5 | **37.6 / 45.8 / 67.5** | — |
| 2D surfaces | 4.7 | 4.5 | 5.5 / 6.3 / 7.0 | 19.6 / 22.6 (1D + 2D) |
| 3D Delaunay of the surface nodes | 5.5 | 4.6 | 5.3 / 5.8 / 7.4 | 2.6 / 2.9 |
| 3D boundary recovery | 16.5 | 14.2 | 17.0 / 21.5 / 25.5 | 27.1 / 27.7 (recovery + refine) |
| 3D refinement | 46.6 | 43.9 | 37.5 / 48.5 / 58.8 | |
| optimise (in `generate(3)` + explicit) | 18.3 | 16.8 | 19.7 / 18.0 / 20.5 | 19.1 / **20.1** |
| degenerate check, volumes, write | 8.1 | 7.3 | 6 / 7 / 11 | 3.6 / 3.3 |
| **total** | **279** | **106** (116 repeat) | **140 / 163 / 206** | **272 / 82** |
| tets | 1.96 M | 1.96 M | 1.47 / 1.99 / 2.37 M | 0.86 M |

- **First build:** the fragment of 403 solids is half of it (47 % buck, 49 %
  inverter). With KiCad's fused copper the fragment is 132 s, not the 516 s
  recorded in SKILL.md (807 solids, built-in copper reader, STEP parts).
- **Rebuild:** Gmsh's 3D step, after the Delaunay itself: boundary recovery
  + refinement 58 s (55 %), then the optimiser (17 s, which runs twice:
  inside `generate(3)` with `Mesh.Optimize=1`, then `optimize("")`). All of
  it is single-threaded in Gmsh 4.15 (CPU ≈ wall); 1D/2D use ~3.7 cores.
- **Adaptive passes:** the extra time is **1D curve meshing**: 37–67 s vs
  9 s uniform. Gmsh integrates the size along each curve to
  `Mesh.LcIntegrationPrecision` (default 1e-9), and every quadrature point
  is a PostView lookup in the previous mesh. (SKILL.md's "surface mesh
  54–65 s vs 26 s" is this 1D cost.)
- **Bodies:** copper 34 % of the tets, dielectric 35 %, the box sources 23 %
  (meshed at the near-source 0.1 mm since the example sets no
  `mesh.source`; 0.3 mm there saves 22 % of the tets but moves Tmax by
  0.38 K, because it also coarsens the 50 µm attach layers).
- **Whole adaptive run** (`results/buck_adapt.json`): 4 passes, 0.89 →
  2.37 M tets, converged (predicted rest 0.09 K), 1,145 s; adapted Tmax ~1 K
  above the uniform mesh (Q2 94.51 vs 93.50 °C), as SKILL.md says.
- **Found on the way:** the adaptive coarse start failed once in three
  attempts: "Could not recover boundary mesh: error 2" from Delaunay, then
  "HXT … produced no tetrahedra". `adapt._build` retries only on crash exit
  codes, so `kitherm adapt` stops. A retry on this `RuntimeError` (with the
  sizes nudged) would make it robust.

## 2. Amdahl bounds (task 2)

`amdahl.py` → `results/amdahl.json`: the whole job (build + one SPARTA
solve, 92 s on the uniform mesh) if one stage cost nothing.

![Amdahl bounds](fig_amdahl.png)

| Stage | first build + solve (372 s) | rebuild + solve (198 s) | one adaptive pass (335 s) | whole adaptive run (936 s) |
|---|---|---|---|---|
| geometry (copper, solids) | ×1.07 | — | — | — |
| OCC fragment | **×1.55** | — | — | — |
| 1D + 2D mesh | ×1.04 | ×1.07 | ×1.29 | ×1.24 |
| 3D Delaunay of the nodes (gDel3D's job) | **×1.01** | **×1.02** | ×1.02 | ×1.02 |
| 3D recovery + refinement (gQM3D's job) | ×1.20 | ×1.41 | ×1.34 | ×1.34 |
| optimise | ×1.05 | ×1.09 | ×1.07 | ×1.08 |
| solve | ×1.33 | **×1.87** | ×1.63 | ×1.64 |

The fastest possible GPU Delaunay can speed the job up by 1–2 %. Removing
the fragment is worth up to ×1.55 on a first build only. On rebuilds and
adaptive runs the solve is the largest single term (the GPU already helps
there through SPARTA). With Gmsh 5 (section 4e) the meshing terms shrink
further and the solve dominates more.

## 3. GPU meshing (task 3)

Details: [`gpu/README.md`](gpu/README.md). No NVIDIA GPU in this container:
the codes were read, compiled with CUDA 13.5 (compile-only,
`gpu/build_check.sh`), and set against the measured stages; build and
benchmark steps for a GPU machine are given there.

- **gDel3D** (Delaunay of a point set, CUDA, BSD-3-Clause): replaces only the
  4.6 s Delaunay step (×1.02 bound); it has no constraints, so it cannot
  replace recovery or refinement. Feeding it needs a patched Gmsh (no API for
  an external initial tetrahedralisation). **CUDA 13.5:** 1 of 12 files compile as
  published; with three mechanical fixes (the removed `cudaDeviceProp::clockRate`,
  explicit Thrust headers for CCCL 3, `int_as_float` → `__int_as_float`) all
  12 compile. gQM3D: 11 of 16 as published, all 16 with explicit Thrust and
  standard headers, `-fpermissive` (GCC 13) and `-DNDEBUG` (an assert on an
  undeclared variable). Compile only: nothing linked or run.
- **gQM3D** (constrained Delaunay refinement, CUDA; TetGen 1.5 on the CPU for
  the CDT): aims at recovery + refinement (58 s on 4.15, but only 17 s on
  Gmsh 5). It refines on radius-edge ratio only: **no size field**, **no
  region tags** (TetGen called without `A`), no facet markers through
  splits, no sliver removal. All four would have to be added before its tets
  could be read back with KiTherm's ownership. Bundles **TetGen 1.5:
  AGPL-3.0-or-later** (compatible with GPL-3.0 via §13, as SPARTA is; it
  would be a separately installed program), ~1,000 Thrust calls, VS2017/CUDA
  9 project only.
- **Metal:** no fp64 in Metal (both codes run their predicates and exact
  arithmetic in double). Options: a float filter on the GPU with exact
  double predicates on the CPU (unified memory makes the hand-off copy-free,
  but KiTherm's coplanar layered geometry sends many cases to the CPU), or
  float expansion arithmetic on float-rounded inputs (±1.5 nm at 25 mm).
  Either way 8.6 k (gDel3D) to 21 k (gQM3D) lines of CUDA and all Thrust use
  to rewrite.
- **Verdict:** not worth it. The stage gDel3D replaces is 1–5 % of a build;
  the stage gQM3D replaces drops from 58 s to 17 s with Gmsh 5.

## 4. CPU alternatives (task 4)

Every variant below is a full production build (cached geometry unless
noted) plus a production solve, compared per part with the matching
reference (`results/tmax_*.json`).

### (a) 2.5D stack-up instead of one fragment — prototyped, not viable as built

- **Global overlay** (`proto_25d.py`, mode `full`): every solid's footprint
  in one 2D fragment, cells extruded interval by interval (conformal by
  construction), handed to the unchanged build. Works end to end on a small
  board (hdi_microvia: 928 k tets meshed). **Fails on buck:** 640 s, then OCC
  "Could not fix wire". Stacking all four copper layers' pours in one plane
  intersects every layer's outline with every other's, which the 3D
  fragment never does.
- **Per-layer arrangements** are what a 2.5D build needs: each copper layer
  with the via octagons and the outline. Measured (mode `layer2d_scratch`):
  **12.7 s for all four layers** in fresh models (74 s inside the build's
  model: OCC booleans cost what the model holds). Not built: joining the
  layers conformally (extrude each layer's cells, then one OCC glue-mode
  fragment, or sew dielectric and via volumes from shared faces).
  **Estimate: 40–90 s instead of the 132 s fragment**, first builds only.
- **What it would change:** the geometry cache stays (still a BREP + owners,
  but owners known by construction, no signature matching needed); via cells
  unchanged (prisms as now); adaptive passes unaffected (they use the cache);
  STEP part models (curved, not prisms) still need a 3D fragment with the top
  of the stack (a hybrid).

### (b) Prism layers in copper and dielectric — blocked by (a)

Gmsh's extruded (prism) meshes need the volumes to be built by `extrude` in
the same model; the cached BREP path loses that, and the 2.5D build that
would provide it failed. `mesh_io.py` already reads prisms and splits each
into 3 tets, so the solver would see more tets, not fewer; the gain would
come only from larger in-plane sizes in copper at the same thickness
resolution (copper is 34 % of the tets). Not measured.

### (c) Splitting or parallelising the fragment

| Fragment of the 403 buck solids | Time | |
|---|---|---|
| Gmsh 4.15.2, defaults | 132 s | |
| `Geometry.OCCParallel=1`, 4 threads | 118 s | ~1.1 cores busy; within noise |
| `Geometry.OCCBooleanSimplify=0` | 133 s | no gain |
| Gmsh 5.0-git (OpenCASCADE 8.0.1) | **111 s** | −16 %, same topology |

Spatial tiling was already slower (SKILL.md: tiling the slabs, pre-cut
holes); per-layer splitting is (a).

### (d) A faster sizing field for adaptive passes

On the pass-2 size map (`buck_pass2_*`):

| Variant | 1D (s) | Build (s) | Tets | ΔTmax max |
|---|---|---|---|---|
| production PostView, `LcIntegrationPrecision` 1e-9 | 45.8 | 163 | 1,985,484 | reference |
| **precision 1e-5** | **27.5** | 161 | 1,985,290 | **0.0012 K** ✓ |
| **precision 1e-3** | **24.3** | 152 | 1,984,304 | **0.0017 K** ✓ |
| PostView wrapped in Gmsh's `Octree` field | (octree build 460 s) | 569 | 1,904,280 | 0.041 K ✗ |
| whole background field in an `Octree` | (octree build 500 s) | 611 | 1,934,017 | 0.039 K ✗ |

The Octree field makes size queries 5× cheaper but takes 7–8 min to build
and smooths the field. The curve-integration precision is the lever:
**one `gmsh.option.setNumber("Mesh.LcIntegrationPrecision", 1e-5)`** saves
~20 s per pass and ~5 s on a uniform rebuild (1D 9 → 4.4 s at 1e-3).

### (e) Gmsh version and options

![Gmsh 5 vs 4.15.2](fig_gmsh5.png)

- **Gmsh 5.0** — not released: KiTherm pins 4.15.2 and accepts only
  4.11 ≤ v < 5 (`kitherm/fetch.py`); 4.15.2 is the newest release. Measured
  here with the gmsh.info nightly `5.0.0-git-1c3b42586` (2026-12-01,
  OpenCASCADE 8.0.1), loaded by the study only (`KT_STUDY_GMSH`), same
  KiTherm code:

  | Run | 4.15.2 | 5.0-git | ΔTmax max |
  |---|---|---|---|
  | buck cached rebuild | 106 / 116 s | **48.6 / 55.7 s** | 0.012 K |
  | buck fresh build | 279 s | **170 s** | 0.019 K |
  | buck adaptive pass 2 | 163 s | **91 s** | 0.0001 K |
  | inverter cached rebuild | 82 s | **53 s** | (not solved) |

  The gain is in its default algorithms: 3D refinement 44 → 5.6 s, 2D
  4.7 → 1.5 s, optimise 16 → 5 s, fragment −16 %. Its 1D/2D is reproducible
  (two rebuilds: the identical tet count). Ownership survives its changed
  boolean return values on the fresh build (same tets per body, energy
  balance −0.0009 %). The changelog lists other breaking changes
  (transforming a face that bounds a volume is an error; option renames);
  STEP part models were not tested on it.
- **Gmsh 5 parallel Delaunay** (`Mesh.Algorithm3D = 11`): 53 s, little
  parallelism on this board, 8.5 % fewer tets, ΔTmax 0.074 K ✗.
- **HXT:** 10 of 10 runs clean (5 on 4.15.2, 5 on 5.0): the ~2-in-5 heap
  corruption of SKILL.md (older geometry) was **not reproduced** here, which
  5 runs cannot call fixed. HXT is slower than Delaunay in both versions
  (~150 s vs 106–116 s on 4.15.2; ~140 s vs 49 s on 5.0). Keep Delaunay
  first.
- **One optimiser pass** (`Mesh.Optimize=0`; the explicit `optimize("")`
  stays): −7 s on buck, ΔTmax 0.0075 K, no degenerate tets, same solve time.

## 5. Recommendation (task 5)

| # | Option | Expected speed-up | Effort | Risk | What it touches |
|---|---|---|---|---|---|
| 1 | `Mesh.LcIntegrationPrecision = 1e-5` | −20 s per adaptive pass build (~12 % of it), −5 s per rebuild | 1 line | low | meshes change within noise; old meshes stay valid (hash unchanged) |
| 2 | `Mesh.Optimize = 0` (keep the explicit `optimize("")`) | −7 s per build (buck), −10 s (inverter) | 1 line | low | as 1 |
| 3 | **Gmsh 5.0, when released** | rebuild ×2.2, fresh ×1.6, adaptive pass ×1.8 | `fetch.ACCEPT`/`PINS`, then fix what the case-study regressions show | medium (new major version: boolean returns, option renames) | loader, `kitherm setup`, STEP parts to re-test; cache format unchanged |
| 4 | 2.5D per-layer stack-up builder | first build −40 to −90 s (fragment only) | weeks | medium–high | geometry construction, cache key (builder version), ownership (simpler); STEP parts need a hybrid |
| 5 | Prism layers in copper | unknown; needs 4 | after 4 | medium | sizing (2D), `mesh_io` already splits prisms |
| — | GPU meshing (gDel3D, gQM3D, Metal) | ≤ 2 % (gDel3D); ≤ ~15 % with Gmsh 5 (gQM3D bound) | months | high | not recommended |
| — | Octree size field, parallel Delaunay, HXT, OCC parallel/simplify, coarser source boxes | none, or fails 0.02 K | — | — | not recommended |

Also worth fixing (found here): retry the adaptive coarse start when the
volume mesher fails to recover the boundary, as is already done for crash
exit codes.

## Reproducing

All runs used scratch copies of the example projects (absolute board path,
output outside the repository) and `kicad-cli` from the KiCad 10.0.8 Docker
image through a chroot wrapper that mounts the repository and the scratch
folder at their own paths (`.claude/skills/cloud-cad-tools`).

```bash
python case_studies/mesh_speed/profile_build.py <project> --label buck_fresh --fresh --out-dir <dir>
python case_studies/mesh_speed/profile_build.py <project> --label buck_cached --out-dir <dir>
python case_studies/mesh_speed/solve_tmax.py <project> --label buck_uniform
python case_studies/mesh_speed/profile_adapt.py <project> --label buck_adapt
python case_studies/mesh_speed/stages.py && python case_studies/mesh_speed/amdahl.py
python case_studies/mesh_speed/plots.py && python case_studies/mesh_speed/slides.py
```

- Variants: `--hook proto_options:install --hook-args "set=Mesh.Optimize:0"`,
  `--hook proto_sizefield:install --hook-args mode=octree_pv`,
  `--hook proto_25d:install --hook-args "mode=layer2d_scratch" --no-cache`,
  `--env KT_STUDY_GMSH=<gmsh-git-Linux64-sdk/lib>` for Gmsh 5.
- The run order is in `queue_a.sh`, `queue_b.sh`, `queue_c.sh` (one job at a
  time); HXT stability: `hxt_stability.py`; CUDA compile check:
  `gpu/build_check.sh`.
- Results: `results/*.json` (one per build; `tmax_*` per solve;
  `stages.json`, `amdahl.json`, `options.json`, `hxt_stability.json`,
  `proto25d_*`).

| File | What |
|---|---|
| `profile_build.py` | the profiler (child process, wrapped calls, Gmsh timers, hooks) |
| `stages.py`, `amdahl.py` | stage table, Amdahl bounds |
| `solve_tmax.py` | production solve + Tmax per part, compared with a reference |
| `profile_adapt.py` | `adapt.run` with every pass's build profiled |
| `proto_options.py` | (e) Gmsh option pins (re-applied after `gmsh.initialize`) |
| `proto_sizefield.py` | (d) Octree-wrapped size fields |
| `proto_25d.py` | (a)/(b) 2.5D construction and the per-layer diagnostics |
| `proto_layer2d_scratch.py` | a first per-layer probe from KiCad's STEP (measured the wrong thing; see LOG) |
| `hxt_stability.py` | repeated HXT builds |
| `gpu/` | GPU assessment, CUDA 13.5 compile check |
| `plots.py`, `slides.py` | figures and the deck |
