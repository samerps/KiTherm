#!/bin/bash
# Queue A of the mesh speed study: one heavy job at a time, in this order.
#   S=<scratch> KICAD_CLI=<kicad-cli wrapper> bash case_studies/mesh_speed/queue_a.sh
# Builds: profile_build.py (results/<label>.json); solves: solve_tmax.py
# (results/tmax_<label>.json, compared with the reference where it applies).
set -u
cd "$(dirname "$0")/../.."
M=case_studies/mesh_speed
PB="python3 $M/profile_build.py"
SV="python3 $M/solve_tmax.py"
V=$S/proj/buckvar.thermal.json; OV=$S/runs/buckvar
A2='{"pass_": 2, "passes": 3}'
log() { echo "[$(date +%H:%M:%S)] $*"; }

log "A1 adaptive pass 1 alone (clean timing)"
$PB $V --label buck_adapt_pass1_alone --out-dir $OV --size-map $S/runs/buck_adapt_sizes_pass1.npz --adapt '{"pass_": 1, "passes": 3}'

log "A2 adaptive pass 2, PostView as in production (noise baseline for (d))"
$PB $V --label buck_pass2_plain --out-dir $OV --size-map $S/runs/buck_adapt_sizes_pass2.npz --adapt "$A2"
$SV $V --label buck_pass2_plain

log "A3 pass 2, PostView wrapped in an Octree field"
$PB $V --label buck_pass2_octpv --out-dir $OV --size-map $S/runs/buck_adapt_sizes_pass2.npz --adapt "$A2" \
   --hook proto_sizefield:install --hook-args "mode=octree_pv"
$SV $V --label buck_pass2_octpv --compare buck_pass2_plain

log "A4 pass 2, whole background field wrapped in an Octree field"
$PB $V --label buck_pass2_octall --out-dir $OV --size-map $S/runs/buck_adapt_sizes_pass2.npz --adapt "$A2" \
   --hook proto_sizefield:install --hook-args "mode=octree_all"
$SV $V --label buck_pass2_octall --compare buck_pass2_plain

log "A5 cached rebuild, plain (noise baseline for uniform variants)"
$PB $V --label buck_cached2 --out-dir $OV
$SV $V --label buck_cached2 --compare buck_uniform

log "A6 cached rebuild, one optimiser pass (Mesh.Optimize=0 inside generate(3))"
$PB $V --label buck_opt1 --out-dir $OV --hook proto_options:install --hook-args "set=Mesh.Optimize:0"
$SV $V --label buck_opt1 --compare buck_uniform

log "A7 cached rebuild, mesh.source 0.3 mm in the source boxes"
$PB $V --label buck_src03 --out-dir $OV --mesh '{"fine": 0.1, "copper": 0.5, "max": 2.265, "source": 0.3}'
$SV $V --label buck_src03 --compare buck_uniform

log "A8 2.5D stack-up (tets)"
$PB $S/proj/buck25d.thermal.json --label proto_25d_buck --out-dir $S/runs/buck25d --no-cache \
   --hook proto_25d:install --hook-args "label=25d_buck"
$SV $S/proj/buck25d.thermal.json --label proto_25d_buck --compare buck_uniform

log "A9 2.5D stack-up, 1 prism layer per interval (option b)"
$PB $S/proj/buck25dL.thermal.json --label proto_25dL1_buck --out-dir $S/runs/buck25dL --no-cache \
   --hook proto_25d:install --hook-args "label=25dL1_buck layers=1"
$SV $S/proj/buck25dL.thermal.json --label proto_25dL1_buck --compare buck_uniform
log "queue A done"
