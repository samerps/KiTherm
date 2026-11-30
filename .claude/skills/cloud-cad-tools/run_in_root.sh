#!/bin/bash
# Run a command inside an unpacked image folder (made by pull_image.py).
#
#   run_in_root.sh <rootfs> <dir-inside-repo> <command> [args...]
#   run_in_root.sh /opt/elmerroot build/thermal/baseline ElmerSolver case.sif
#   run_in_root.sh /opt/kicad10root . kicad-cli version
#
# The repository (REPO, default: git top-level of the current directory) is
# bind-mounted at /work inside the rootfs and the command runs in
# /work/<dir-inside-repo>. Mounts disappear when the session's worker
# restarts, so they are (re)created on every call. Needs root (cloud
# sessions run as root). Several arguments are quoted one by one; a single
# argument is run as a shell command line, e.g. "ElmerGrid 14 2 m.msh -out m".
set -euo pipefail
ROOT=${1:?rootfs}; DIR=${2:?dir inside repo}; shift 2
REPO=${REPO:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}
mkdir -p "$ROOT/work" "$ROOT/proc"
mountpoint -q "$ROOT/work" || mount --bind "$REPO" "$ROOT/work"
mountpoint -q "$ROOT/proc" || mount -t proc proc "$ROOT/proc"
if [ $# -eq 1 ]; then
  cmd=$1            # one string: run as a shell command line (ELMER_CMD style)
else
  cmd=""
  for a in "$@"; do cmd+=" $(printf '%q' "$a")"; done
fi
exec chroot "$ROOT" /usr/bin/env HOME=/root /bin/bash -c "cd /work/$(printf '%q' "$DIR") && $cmd"
