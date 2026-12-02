"""Profile a full adaptive run (kitherm adapt) with every pass's build timed
by profile_build.py. adapt.run is the production code; only adapt._build (the
child-process build) is replaced by one that runs the profiler. Each pass's
size map is kept as runs/<name>_sizes_pass<i>.npz for the sizing-field
prototypes.

    python case_studies/mesh_speed/profile_adapt.py <project.thermal.json> --label buck_adapt [--passes 3]
        -> results/<label>_pass<i>.json (builds), results/<label>.json (history)
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
RESULTS = HERE / "results"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--label", required=True)
    ap.add_argument("--passes", type=int)
    a = ap.parse_args()
    from kitherm import project as P, adapt
    import numpy as np
    proj = P.load(a.project)
    out = P.output_dir(proj)
    counter = {"i": 0}

    def _build(proj_, out_, log, mesh_override=None, smap=None, adapt=None):
        i = counter["i"]
        counter["i"] += 1
        label = f"{a.label}_pass{i}"
        cmd = [sys.executable, str(HERE / "profile_build.py"), a.project, "--label", label, "--out-dir", str(out_)]
        if mesh_override:
            cmd += ["--mesh", json.dumps(mesh_override)]
        if smap is not None:
            f = out_.parent / f"{a.label}_sizes_pass{i}.npz"
            np.savez(f, X=smap["X"], T=smap["T"], h=smap["h"])
            cmd += ["--size-map", str(f)]
        if adapt:
            cmd += ["--adapt", json.dumps(adapt)]
        r = subprocess.run(cmd, cwd=REPO)
        if r.returncode:
            raise RuntimeError(f"profiled build failed ({r.returncode})")
        res = json.loads((RESULTS / f"{label}.json").read_text())
        if res.get("returncode"):
            raise RuntimeError(f"build child failed: {res.get('error')}")
        return json.loads((Path(out_) / "model.json").read_text())

    adapt._build = _build
    t = time.time()
    hist = adapt.run(proj, passes=a.passes, log=lambda m: print(m, flush=True), again=True)
    res = dict(label=a.label, total_s=round(time.time() - t, 1), history=hist)
    (RESULTS / f"{a.label}.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
