"""Cores busy per stage of a KiTherm build, from cpu_sample.py's record.

    python case_studies/gmsh5_nightly/cpu_stages.py OUT [OUT2 ...]

A stage runs from one build-log line to the next (the export, the copper
conversion, the fragment, tags and sizes, the surface mesh, the volume mesh,
checks and write). "cores busy" = CPU seconds of the process tree / wall
seconds. A child process (kicad-cli) drops out of the tree when it exits,
so the stage just after it can read low.
"""
from __future__ import annotations

import bisect
import json
import sys

MARKS = [("copper export", "copper: exported"), ("copper conversion", "heat sources:"),
         ("fragment", "fragment done"), ("tags and sizes", "meshing surfaces"),
         ("surface mesh", "surface mesh:"), ("volume mesh", "volume mesh done"), ("checks and write", "] mesh:")]


def stages(rec: dict) -> list[tuple[str, float, float]]:
    """[(stage, seconds, cores busy)] for the stages found in the log."""
    s = rec["samples"]
    ts = [a for a, _ in s]

    def cpu_at(t):
        i = min(max(bisect.bisect_left(ts, t), 1), len(s) - 1)
        (t0, c0), (t1, c1) = s[i - 1], s[i]
        return c0 + (c1 - c0) * (t - t0) / max(t1 - t0, 1e-9)

    times = [0.0] + [next((t for t, ln in rec["lines"] if key in ln), None) for _, key in MARKS]
    out = []
    for (name, _), a, b in zip(MARKS, times, times[1:]):
        if a is None or b is None:
            continue
        out.append((name, b - a, (cpu_at(b) - cpu_at(a)) / max(b - a, 1e-9)))
    return out


def main(paths):
    for path in paths:
        rec = json.load(open(path if path.endswith(".json") else path + ".json"))
        print(f"== {path} ({rec['ncpu']} CPUs)")
        for name, sec, cores in stages(rec):
            print(f"  {name:18s} {sec:7.1f} s   cores busy {cores:4.2f}")


if __name__ == "__main__":
    main(sys.argv[1:])
