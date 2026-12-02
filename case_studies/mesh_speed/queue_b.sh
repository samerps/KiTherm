#!/bin/bash
# Queue B of the mesh speed study (after queue A): fragment variants, Gmsh 5,
# HXT stability, the MHz inverter, the CUDA compile check. One job at a time.
#   S=<scratch> KICAD_CLI=<wrapper> G5=<gmsh-git-Linux64-sdk/lib> NVCC=... CCCL=... SRC=<clones> \
#       bash case_studies/mesh_speed/queue_b.sh
set -u
cd "$(dirname "$0")/../.."
M=case_studies/mesh_speed
PB="python3 $M/profile_build.py"
SV="python3 $M/solve_tmax.py"
log() { echo "[$(date +%H:%M:%S)] $*"; }
V=$S/proj/buckvar.thermal.json; OV=$S/runs/buckvar
A2='{"pass_": 2, "passes": 3}'
for prec in 1e-3 1e-5; do
  log "B0 adaptive pass 2, Mesh.LcIntegrationPrecision=$prec (curve size integration)"
  $PB $V --label buck_pass2_lc$prec --out-dir $OV --size-map $S/runs/buck_adapt_sizes_pass2.npz --adapt "$A2" \
     --hook proto_options:install --hook-args "set=Mesh.LcIntegrationPrecision:$prec"
  $SV $V --label buck_pass2_lc$prec --compare buck_pass2_plain
done
log "B0 cached uniform rebuild, Mesh.LcIntegrationPrecision=1e-3"
$PB $V --label buck_lc1e-3 --out-dir $OV --hook proto_options:install --hook-args "set=Mesh.LcIntegrationPrecision:1e-3"

F=$S/proj/buckfrag.thermal.json; OF=$S/runs/buckfrag

log "B1 fragment only: OCCParallel=1 (4 threads)"
$PB $F --label frag_occpar --out-dir $OF --no-cache --env KT_STOP_AFTER=fragment_stats --env KT_OCC_PARALLEL=1
log "B2 fragment only: OCCBooleanSimplify=0"
$PB $F --label frag_nosimp --out-dir $OF --no-cache --env KT_STOP_AFTER=fragment_stats --env KT_OCC_SIMPLIFY=0
log "B3 fragment only: Gmsh 5.0-git / OCC 8.0.1"
$PB $F --label frag_g5 --out-dir $OF --no-cache --env KT_STOP_AFTER=fragment_stats --env KT_STUDY_GMSH=$G5

G=$S/proj/buck5.thermal.json; OG=$S/runs/buck5
log "B4 Gmsh 5 cached rebuild, production order (Delaunay first)"
$PB $G --label g5_cached --out-dir $OG --env KT_STUDY_GMSH=$G5
log "B5 Gmsh 5 cached rebuild, parallel Delaunay (Algorithm3D 11) pinned"
$PB $G --label g5_pdel --out-dir $OG --env KT_STUDY_GMSH=$G5 --hook proto_options:install --hook-args "set=Mesh.Algorithm3D:11"
$SV $G --label g5_pdel --compare buck_uniform
log "B6 Gmsh 5 cached rebuild, HXT pinned"
$PB $G --label g5_hxt --out-dir $OG --env KT_STUDY_GMSH=$G5 --hook proto_options:install --hook-args "set=Mesh.Algorithm3D:10"
log "B7 Gmsh 5 fresh build (fragment mapping under the new boolean return values)"
$PB $S/proj/buck5f.thermal.json --label g5_fresh --out-dir $S/runs/buck5f --no-cache --env KT_STUDY_GMSH=$G5
$SV $S/proj/buck5f.thermal.json --label g5_fresh --compare buck_uniform

log "B8 HXT stability, 5 runs each"
python3 $M/hxt_stability.py $S/proj/buckvar.thermal.json --out-dir $S/runs/buckvar --runs 5 \
   --variant g415_hxt:KT_ALGO3D=hxt --variant g50_hxt:KT_ALGO3D=hxt,KT_STUDY_GMSH=$G5

log "B9 MHz inverter fresh + cached builds"
$PB $S/proj/inverter.thermal.json --label inv_fresh --out-dir $S/runs/inv --fresh
$PB $S/proj/inverter.thermal.json --label inv_cached --out-dir $S/runs/inv

log "B10 CUDA 13.5 compile check of gDel3D and gQM3D"
NVCC=$NVCC CCCL=$CCCL SRC=$SRC bash $M/gpu/build_check.sh > $M/gpu/build_check.log 2>&1
tail -3 $M/gpu/build_check.log
log "queue B done"
