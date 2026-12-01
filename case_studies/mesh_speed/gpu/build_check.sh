#!/bin/bash
# Do gDel3D and gQM3D still compile with a current CUDA toolkit?
# Compile-only check (no GPU needed): every .cu / .cpp file of each project is
# compiled with nvcc for a current architecture; errors are collected per file.
#
#   NVCC=/path/to/nvcc CCCL=/path/to/include/cccl SRC=/path/to/clones \
#       bash case_studies/mesh_speed/gpu/build_check.sh > gpu/build_check.log
#
# SRC holds the clones:  git clone --depth 1 https://github.com/ashwin/gDel3D gdel3d
#                        git clone --depth 1 https://github.com/chenzhenghai/GPU_3D_CDT_Refine gqm3d
# In the study: CUDA 13.5 from PyPI (nvidia-cuda-nvcc, nvidia-cuda-runtime,
# nvidia-cuda-crt, nvidia-cuda-cccl) in a venv, host compiler g++ of the container.
set -u
NVCC=${NVCC:?nvcc}; SRC=${SRC:?clones}; CCCL=${CCCL:-}
ARCH=${ARCH:-sm_89}
INC=""; [ -n "$CCCL" ] && INC="-I$CCCL"
echo "nvcc: $($NVCC --version | tail -1)"; echo "host: $(g++ --version | head -1)"; echo "arch: $ARCH"
check() {   # project dir, include flags, files...
  local name=$1; shift; local incs=$1; shift
  local ok=0 bad=0
  for f in "$@"; do
    out=$($NVCC -std=c++17 -arch=$ARCH -O2 -c $INC $incs "$f" -o /dev/null 2>&1)
    if [ $? -eq 0 ]; then ok=$((ok+1)); echo "OK    $name $(basename $f)"
    else bad=$((bad+1)); echo "FAIL  $name $(basename $f): $(echo "$out" | grep -E 'error' | head -4 | tr '\n' ' ')"; fi
  done
  echo "== $name: $ok compiled, $bad failed"
}
if [ "${ONLY:-}" != 3 ]; then
G=$SRC/gdel3d/GDelFlipping
check gDel3D "-I$G/Main -I$G/src" \
  $G/src/gDel3D/GpuDelaunay.cu $G/src/gDel3D/GPU/KerDivision.cu $G/src/gDel3D/GPU/KerPredicates.cu \
  $G/src/gDel3D/GPU/ThrustWrapper.cu $G/src/gDel3D/CPU/predicates.cpp $G/src/gDel3D/CPU/PredWrapper.cpp \
  $G/src/gDel3D/CPU/Splaying.cpp $G/src/gDel3D/CPU/Star.cpp $G/src/DelaunayChecker.cpp $G/src/Demo.cpp \
  $G/src/InputCreator.cpp $G/src/RandGen.cpp
Q=$SRC/gqm3d/GPU_Refine_3D
# helper_timer.h comes from NVIDIA's CUDA Samples (not in the toolkit): a stub is used
STUB=$(mktemp -d); cat > $STUB/helper_timer.h <<'EOF'
#pragma once
#include <chrono>
struct StopWatchInterface { std::chrono::steady_clock::time_point t0; float ms = 0; };
inline void sdkCreateTimer(StopWatchInterface **t) { *t = new StopWatchInterface; }
inline void sdkDeleteTimer(StopWatchInterface **t) { delete *t; *t = nullptr; }
inline void sdkStartTimer(StopWatchInterface **t) { (*t)->t0 = std::chrono::steady_clock::now(); }
inline void sdkStopTimer(StopWatchInterface **t) { (*t)->ms += std::chrono::duration<float, std::milli>(std::chrono::steady_clock::now() - (*t)->t0).count(); }
inline void sdkResetTimer(StopWatchInterface **t) { (*t)->ms = 0; }
inline float sdkGetTimerValue(StopWatchInterface **t) { return (*t)->ms; }
EOF
check gQM3D "-I$Q -I$STUB -DTETLIBRARY" \
  $Q/CudaRefine.cu $Q/CudaMesh.cu $Q/CudaInsertPoint.cu $Q/CudaSplitBadtet.cu $Q/CudaSplitEncseg.cu \
  $Q/CudaSplitEncsubface.cu $Q/CudaSplitBadElement.cu $Q/CudaCompactMesh.cu $Q/CudaThrust.cu \
  $Q/MeshRefine.cpp $Q/Mesh.cpp $Q/MeshReconstruct.cpp $Q/MeshChecker.cpp $Q/InputPredicates.cpp \
  $Q/predicates.cpp $Q/tetgen.cpp
rm -rf "$STUB"

# ---- pass 2: the same files with the minimal fixes the pass-1 errors call for
#   - cudaDeviceProp::clockRate is gone in CUDA 13 (it only ranks GPUs in
#     gDel3D's device picker): replaced by a constant in a scratch copy
#   - CCCL 3 no longer pulls in thrust/device_malloc.h, tuple.h, pair.h, ...
#     transitively: force-included
echo; echo "== pass 2: minimal fixes (scratch copies of the sources) =="
FIX=$(mktemp -d); cp -r "$SRC/gdel3d" "$SRC/gqm3d" "$FIX/"
sed -i 's/\* deviceProp\.clockRate/* 1/' "$FIX/gdel3d/GDelFlipping/src/gDel3D/GPU/CudaWrapper.h"
cat > "$FIX/compat.h" <<'EOH'
#pragma once
#ifdef __cplusplus
#include <thrust/device_malloc.h>
#include <thrust/device_free.h>
#include <thrust/device_ptr.h>
#include <thrust/tuple.h>
#include <thrust/pair.h>
#include <thrust/iterator/zip_iterator.h>
#include <thrust/host_vector.h>
#include <thrust/device_vector.h>
#endif
EOH
SRC0=$SRC; SRC=$FIX; INC="$INC -include $FIX/compat.h"
G=$SRC/gdel3d/GDelFlipping
check gDel3D-fixed "-I$G/Main -I$G/src" \
  $G/src/gDel3D/GpuDelaunay.cu $G/src/gDel3D/GPU/KerDivision.cu $G/src/gDel3D/GPU/KerPredicates.cu \
  $G/src/gDel3D/GPU/ThrustWrapper.cu $G/src/gDel3D/CPU/predicates.cpp $G/src/gDel3D/CPU/PredWrapper.cpp \
  $G/src/gDel3D/CPU/Splaying.cpp $G/src/gDel3D/CPU/Star.cpp $G/src/DelaunayChecker.cpp $G/src/Demo.cpp \
  $G/src/InputCreator.cpp $G/src/RandGen.cpp
Q=$SRC/gqm3d/GPU_Refine_3D
STUB=$(mktemp -d); cp "$FIX/compat.h" "$STUB/"; cat > $STUB/helper_timer.h <<'EOH'
#pragma once
#include <chrono>
struct StopWatchInterface { std::chrono::steady_clock::time_point t0; float ms = 0; };
inline void sdkCreateTimer(StopWatchInterface **t) { *t = new StopWatchInterface; }
inline void sdkDeleteTimer(StopWatchInterface **t) { delete *t; *t = nullptr; }
inline void sdkStartTimer(StopWatchInterface **t) { (*t)->t0 = std::chrono::steady_clock::now(); }
inline void sdkStopTimer(StopWatchInterface **t) { (*t)->ms += std::chrono::duration<float, std::milli>(std::chrono::steady_clock::now() - (*t)->t0).count(); }
inline void sdkResetTimer(StopWatchInterface **t) { (*t)->ms = 0; }
inline float sdkGetTimerValue(StopWatchInterface **t) { return (*t)->ms; }
EOH
check gQM3D-fixed "-I$Q -I$STUB -DTETLIBRARY" \
  $Q/CudaRefine.cu $Q/CudaMesh.cu $Q/CudaInsertPoint.cu $Q/CudaSplitBadtet.cu $Q/CudaSplitEncseg.cu \
  $Q/CudaSplitEncsubface.cu $Q/CudaSplitBadElement.cu $Q/CudaCompactMesh.cu $Q/CudaThrust.cu \
  $Q/MeshRefine.cpp $Q/Mesh.cpp $Q/MeshReconstruct.cpp $Q/MeshChecker.cpp $Q/InputPredicates.cpp \
  $Q/predicates.cpp $Q/tetgen.cpp
rm -rf "$FIX" "$STUB"; SRC=$SRC0
fi   # ONLY=3 runs pass 3 alone

# ---- pass 3: the last errors of pass 2, on the files they hit
#   - int_as_float (an old CUDA intrinsic) is __int_as_float now
#   - std::cerr / ostringstream / std::find without <iostream>, <sstream>,
#     <algorithm> (MSVC's headers pulled them in)
#   - GCC 13 rejects members named like their own type (-Wchanges-meaning,
#     MeshStructure.h); -fpermissive downgrades it (renaming them is the fix)
echo; echo "== pass 3: + __int_as_float, standard headers, -fpermissive =="
FIX=$(mktemp -d); cp -r "$SRC/gdel3d" "$SRC/gqm3d" "$FIX/"
sed -i 's/\* deviceProp\.clockRate/* 1/' "$FIX/gdel3d/GDelFlipping/src/gDel3D/GPU/CudaWrapper.h"
cat > "$FIX/compat.h" <<'EOH'
#pragma once
#ifdef __cplusplus
#include <iostream>
#include <sstream>
#include <algorithm>
#include <thrust/device_malloc.h>
#include <thrust/device_free.h>
#include <thrust/device_ptr.h>
#include <thrust/tuple.h>
#include <thrust/pair.h>
#include <thrust/iterator/zip_iterator.h>
#include <thrust/host_vector.h>
#include <thrust/device_vector.h>
#endif
#define int_as_float __int_as_float
EOH
cat > "$FIX/helper_timer.h" <<'EOH'
#pragma once
#include <chrono>
struct StopWatchInterface { std::chrono::steady_clock::time_point t0; float ms = 0; };
inline void sdkCreateTimer(StopWatchInterface **t) { *t = new StopWatchInterface; }
inline void sdkDeleteTimer(StopWatchInterface **t) { delete *t; *t = nullptr; }
inline void sdkStartTimer(StopWatchInterface **t) { (*t)->t0 = std::chrono::steady_clock::now(); }
inline void sdkStopTimer(StopWatchInterface **t) { (*t)->ms += std::chrono::duration<float, std::milli>(std::chrono::steady_clock::now() - (*t)->t0).count(); }
inline void sdkResetTimer(StopWatchInterface **t) { (*t)->ms = 0; }
inline float sdkGetTimerValue(StopWatchInterface **t) { return (*t)->ms; }
EOH
INC3="$INC -include $FIX/compat.h"
G=$FIX/gdel3d/GDelFlipping; Q=$FIX/gqm3d/GPU_Refine_3D
INC0=$INC; INC=$INC3
check gDel3D-pass3 "-I$G/Main -I$G/src" $G/src/gDel3D/GPU/KerPredicates.cu
# -DNDEBUG as their Release build: MeshReconstruct.cpp:770 asserts on an undeclared
# variable (neigh1; the code has neigh), which only compiles with asserts off
check gQM3D-pass3 "-I$Q -I$FIX -DTETLIBRARY -DNDEBUG -Xcompiler -fpermissive" \
  $Q/CudaInsertPoint.cu $Q/MeshRefine.cpp $Q/Mesh.cpp $Q/MeshReconstruct.cpp $Q/MeshChecker.cpp
INC=$INC0; rm -rf "$FIX"
