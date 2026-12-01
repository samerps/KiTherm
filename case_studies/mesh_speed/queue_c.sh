#!/bin/bash
# Queue C: per-layer 2D arrangement cost for a 2.5D build (diagnostic, stops after it).
set -u
G5=${G5:-$S/gmshgit/gmsh-git-Linux64-sdk/lib}   # the Gmsh 5.0 git SDK
cd "$(dirname "$0")/../.."
M=case_studies/mesh_speed
log() { echo "[$(date +%H:%M:%S)] $*"; }
G=$S/proj/buck5.thermal.json; OG=$S/runs/buck5
for i in 1 2; do
  log "C0 Gmsh 5 cached rebuild, production order, run $i (+ solve on run 1)"
  python3 $M/profile_build.py $G --label g5_cached_r$i --out-dir $OG --env KT_STUDY_GMSH=$G5
  [ $i = 1 ] && python3 $M/solve_tmax.py $G --label g5_cached_r1 --compare buck_uniform
done
log "C0 Gmsh 5 adaptive pass 2 (PostView), + solve"
python3 $M/profile_build.py $G --label g5_pass2 --out-dir $OG --env KT_STUDY_GMSH=$G5 \
   --size-map $S/runs/buck_adapt_sizes_pass2.npz --adapt '{"pass_": 2, "passes": 3}'
python3 $M/solve_tmax.py $G --label g5_pass2 --compare buck_pass2_plain
log "C0 Gmsh 5 MHz inverter cached rebuild"
python3 $M/profile_build.py $S/proj/inverter.thermal.json --label inv_g5_cached --out-dir $S/runs/inv --env KT_STUDY_GMSH=$G5
log "C1 2.5D per-layer 2D fragments (diagnostic)"
python3 $M/profile_build.py $S/proj/buck25d.thermal.json --label proto_layer2d_buck --out-dir $S/runs/buck25d --no-cache \
   --hook proto_25d:install --hook-args "label=layer2d_buck mode=layer2d"
cat $M/results/proto25d_layer2d_buck.json
log "queue C done"
