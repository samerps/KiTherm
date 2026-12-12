# GPU meshing: gDel3D, gQM3D and a Metal port

Part of the [mesh speed study](../README.md). This container has **no NVIDIA
GPU** (no `nvidia-smi`, no `/dev/nvidia*`), so nothing here is a GPU timing.
What was done instead: the sources were read, compiled with the current CUDA
toolkit (compile-only, `build_check.sh`), and set against the measured CPU
stage times. The steps to benchmark on a machine with a GPU are at the end.

## What each code replaces in a KiTherm build

Gmsh's 3D step on the buck DC-DC board (cached rebuild, 1.96 M tets, Gmsh
4.15.2, `results/buck_cached.json`):

| Part of Gmsh's 3D step | Time | What could replace it |
|---|---|---|
| Delaunay tetrahedralisation of the 288 k surface nodes | 4.6 s | **gDel3D** (Delaunay of a point set) |
| Boundary recovery (make the surface triangles faces of the mesh) | 14.2 s | TetGen's CDT (CPU), inside gQM3D |
| Refinement (insert points until sizes and quality are met) | 43.9 s | **gQM3D**'s GPU refinement |
| Optimisation (two passes) | 16.8 s | nothing in either code |

The whole build is 106 s. If the Delaunay step cost nothing, the build would
take 101 s (×1.05). gDel3D, on the fastest GPU, cannot do better than that,
and it would add two copies of 288 k points / ~1.7 M tets plus a patched Gmsh
that accepts an external initial tetrahedralisation (Gmsh has no API for one).

gQM3D aims at the 58 s of recovery + refinement, the largest single block in
a rebuild (55 %). Its bound is ×2.2 for that block, but it does not do what
KiTherm's refinement does (next section).

## gDel3D (github.com/ashwin/gDel3D)

- **What it is:** Delaunay triangulation of a 3D point set on the GPU
  (I3D 2014): parallel insertion + flipping, star splaying on the CPU for the
  flips the GPU could not finish. No constraints: the result does not respect
  KiTherm's surfaces, so it cannot replace recovery or refinement.
- **Code:** 8.6 k lines of CUDA (GPU side), 5.7 k lines of C++ (CPU side,
  exact predicates, star splaying); CMake; last commit 2018-03-26.
  `RealType` is `double` (a `REAL_TYPE_FP32` switch exists); exact
  Shewchuk predicates are implemented on the GPU in double (`KerShewchuk.h`).
- **Builds with CUDA 13.5?** See *Build check* below.
- **Licence:** BSD-3-Clause style (NUS, with the non-endorsement clause);
  Shewchuk's predicates are public domain. Compatible with KiTherm's
  GPL-3.0-or-later.

## gQM3D (github.com/chenzhenghai/GPU_3D_CDT_Refine)

- **What it is:** constrained Delaunay refinement on the GPU (ICPP 2019).
  TetGen 1.5 computes the CDT of the input PLC on the CPU (mode 1), or the CDT
  plus the splitting of encroached segments and subfaces (mode 2); the GPU then
  inserts Steiner points until no tet has a radius-edge ratio above B (1.6).
- **Code:** 21 k lines of CUDA, ~1,000 Thrust calls (955 in
  `CudaInsertPoint.cu`), TetGen 1.5 bundled (36 k lines), Visual Studio 2017
  project only (no CMake), CUDA 9.0, `helper_timer.h` from NVIDIA's CUDA
  Samples. Prebuilt Windows binaries and `.obj` files are committed. Last
  commit 2020-08-21.
- **What KiTherm would need that it lacks:**
  1. **A size field.** The only criterion is the radius-edge ratio; there is
     no sizing function. KiTherm's mesh is defined by sizes: fine near
     sources, 0.025 mm along pad edges, graded copper, `max` in the
     dielectric, and the PostView field of the adaptive passes. A size test
     would have to be added to the GPU's bad-element check, with KiTherm's size
     field evaluated on the GPU (a background grid or octree uploaded once).
  2. **Region tags.** TetGen is called with `VQGpnLO0/0` (mode 1) or
     `VQGpnLq…D2O0/0` (mode 2): no `A` switch, so tets carry no region
     attribute, and the GPU output is a bare tet list. KiTherm's ownership
     (1,348 volumes on the buck board, each with an owner such as `cu_F_Cu`)
     would have to be recovered afterwards: a flood fill across tet faces that
     are not subfaces, seeded from one tet per volume (cheap, O(n), CPU).
  3. **Surface markers.** Refinement splits encroached subfaces and segments,
     so the surface mesh changes. The boundary groups (top_cu, src_Q2_top, …)
     need facet markers carried through the splits; the output `trifacelist`
     has none.
  4. **Sliver removal.** A radius-edge bound allows slivers; Gmsh's
     optimiser (17 s) would still run.
  5. **Input.** A multi-region PLC: the Gmsh surface mesh of all internal and
     external faces (616 k triangles on the buck board, many 71 µm copper side
     walls) written as `.poly` (one facet per triangle, a facet marker per
     Gmsh surface, one region point per volume). TetGen's CDT of that PLC is
     itself single-threaded CPU work, of the same nature as Gmsh's recovery.
- **Licence:** gQM3D's own code is BSD-3-Clause style (NUS). The bundled
  **TetGen 1.5 is AGPL-3.0-or-later** (WIAS), and its licence file is not in
  the repository. AGPL-3.0 code may be combined with GPL-3.0 code (GPL-3.0 §13,
  AGPL-3.0 §13); the combination is conveyed with the AGPL part under the AGPL,
  including its network-use clause. SPARTA (AGPL-3.0) is on that footing:
  it comes with KiTherm with its licence, notices and source alongside
  (`kitherm/licenses/sparta/`), so gQM3D could come the same way, or as a
  separately installed program. NVIDIA's CUDA runtime is proprietary (CUDA
  EULA): a GPL program should talk to it through a separate process, not by
  linking. (Not legal advice.)

## Build check (CUDA 13.5, compile-only)

`build_check.sh` compiles every source file of both codes with nvcc 13.5
(PyPI `nvidia-cuda-nvcc` 13.5.37, CCCL from `nvidia-cuda-cccl`), host GCC
13.3, `-std=c++17 -arch=sm_89`, compile only (`-c`, nothing linked or run).
Logs: `build_check.log` (passes 1-2), `build_check_pass3.log`.

| Pass | gDel3D (12 files) | gQM3D (16 files) |
|---|---|---|
| 1: as published | **1** compile | **11** compile |
| 2: + `clockRate` replaced, Thrust headers force-included | 11 | 11 |
| 3: + `__int_as_float`, `<iostream>` / `<sstream>` / `<algorithm>`, `-fpermissive`, `-DNDEBUG` | **12 of 12** | **16 of 16** |

What broke, and the fix each needs:

- **`cudaDeviceProp::clockRate`** (gDel3D `CudaWrapper.h:180`, the device
  picker): removed in CUDA 13. Use `cudaDeviceGetAttribute(&v,
  cudaDevAttrClockRate, dev)`, or drop the clock from the ranking.
- **Thrust headers** (`thrust::device_malloc`, `thrust::tuple`,
  `thrust::pair`): CCCL 3 no longer includes them transitively; add
  `#include <thrust/device_malloc.h>`, `<thrust/tuple.h>`, `<thrust/pair.h>`,
  `<thrust/iterator/zip_iterator.h>` where used.
- **`int_as_float`** (gDel3D `KerPredicates.cu:147`): an old intrinsic name,
  now `__int_as_float`.
- **Standard headers** (gQM3D): `std::cerr`, `std::ostringstream` and
  `std::find` used without `<iostream>`, `<sstream>`, `<algorithm>`; MSVC's
  headers had pulled them in.
- **GCC 13 `-Wchanges-meaning`** (gQM3D `MeshStructure.h:291/297`): members
  named like their own type (`tristatus* tristatus`), accepted by MSVC; rename
  the members (or `-fpermissive`).
- **A latent bug** (gQM3D `MeshReconstruct.cpp:770`): `assert(neigh1 != -1)`
  on an undeclared variable (the code has `neigh`); it builds only with asserts
  off (`-DNDEBUG`, as their Release build), and the check it meant to make
  never ran.
- **Build files:** gDel3D's CMake uses the removed `FindCUDA` /
  `cuda_add_executable` and `-gencode compute_30/35` (Kepler, dropped in CUDA
  12); gQM3D has only a VS2017 project and needs a CMake file.

So both still build against current CUDA with about a dozen line changes
each; whether they *run* correctly on a current GPU, and how fast, needs a
machine with an NVIDIA GPU (steps below).

## A Metal (Apple Silicon) port

- **No fp64.** Metal Shading Language has no `double`; Apple GPUs have no
  64-bit float units. gDel3D's GPU predicates run in double, and its exact
  fallback (Shewchuk expansions) is double too.
- **Ways round it:**
  1. **float filter on the GPU, exact predicates on the CPU in double.**
     Unified memory (`MTLStorageModeShared`) lets the CPU read and write the
     GPU's point and tet arrays without a copy, so the fallback costs only the
     CPU predicate and a command-buffer sync. gDel3D already has a CPU repair
     stage (star splaying) for what the GPU leaves. The catch is the
     *number* of fallbacks: a float filter is ~2^29 times looser than a double
     one, and KiTherm's geometry is full of the degenerate cases that land in
     the fallback (coplanar layer faces, cospherical points on the structured
     faces of thin copper).
  2. **Exact arithmetic in float expansions.** Shewchuk's expansion arithmetic
     works in any IEEE binary format with round-to-nearest, so it can run in
     float on the GPU, if the inputs are floats. Board coordinates in mm span
     ±25 mm; float carries 24 bits, about 3 nm at 25 mm. Rounding the surface
     nodes to float moves them by up to ~1.5 nm, which is harmless for 71 µm
     layers, but every input point must be rounded *before* the mesher sees it
     and the rounded mesh written back. Fast-math must be off (FMA contraction
     breaks the error-free transforms; `MTLCompileOptions.mathMode = .safe`).
     Expansions need more terms in float, so the exact path is slower.
- **How much to rewrite:** gDel3D: ~8.6 k lines of CUDA kernels and host code
  to Metal Shading Language + Objective-C++/metal-cpp host code, plus a
  replacement for its 28 Thrust calls (sort-by-key, scans, compaction,
  gather): Metal has no Thrust, and MPS has no general sort-by-key, so radix
  sort and scan kernels would have to be written. 32-bit atomics map directly.
  gQM3D: 21 k lines and ~1,000 Thrust calls, plus everything listed above.
- **Worth it?** For gDel3D, no: the stage it replaces is 4–5 % of a build.
  For gQM3D, no: on top of the missing sizes, regions and markers, the
  Gmsh 5.0 nightly's *classic* Delaunay already cuts recovery + refinement on
  the CPU from 58 s to 17 s (refinement 44 → 5.6 s; see the main README,
  section 4e), which leaves a GPU refiner at most ~17 s to save of a 49 s
  rebuild.

## Steps to benchmark on a machine with an NVIDIA GPU

1. CUDA 12.x or 13.x toolkit, a recent GCC (13/14), CMake.
2. gDel3D: in `CMakeLists.txt` replace `find_package(CUDA)` /
   `cuda_add_executable` with `project(gflip3d LANGUAGES CXX CUDA)` and
   `add_executable`, and set `CMAKE_CUDA_ARCHITECTURES` to the GPU's (e.g.
   `89` for Ada); `-gencode compute_30/35` no longer exist (dropped in CUDA
   12). Then apply the source fixes from *Build check*. Run `gflip3d` on the
   288 k surface nodes of the buck board (export below) and on random points;
   compare with `Info: Done tetrahedrizing … (Wall …)` from Gmsh (4.6–5.4 s).
3. gQM3D: write a CMake file for the `.cu`/`.cpp` files listed in
   `build_check.sh` (drop `Viewer.cpp`, `CudaAnimation.cu`, `Experiment*.cpp`
   and freeglut), stub `helper_timer.h` as in `build_check.sh`, and build.
   Feed it the buck board's PLC (export below) in mode 1 and 2 and record
   TetGen's CDT time, the GPU refinement time and the tet count, against
   Gmsh's recovery (14.2 s) + refinement (43.9 s).
4. **Export the buck board's surface mesh from Gmsh**: run a cached build
   with `KT_STOP_AFTER` unset, stop after `generate(2)` (e.g. a profile_build
   hook that raises after the first `mesh.generate(2)`), then write the nodes
   and the triangles of every surface with its tag (facet marker) and one
   interior point per volume (region attribute) as a TetGen `.poly`. For
   gDel3D only the node list is needed (`.node`).
5. Check against the Tmax reference (`results/tmax_buck_uniform.json`) after
   reading the tets back with owners recovered by flood fill, written as
   `model.msh` (2.2 ASCII) with the physical groups `model.py` writes.
