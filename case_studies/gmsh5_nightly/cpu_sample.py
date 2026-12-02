"""Run a command and record how many cores it keeps busy: the CPU seconds of
its whole process tree, sampled every second, and each output line with the
time it appeared. Linux (/proc) and macOS (ps).

    python case_studies/gmsh5_nightly/cpu_sample.py OUT -- kitherm build board.thermal.json
    python case_studies/gmsh5_nightly/cpu_stages.py OUT        # cores busy per build stage

Writes OUT.json (samples, lines, cpu count). Environment variables pass
through, e.g. KT_ALGO3D=hxt, KT_THREADS=12, KT_GMSH_NIGHTLY=1.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time


def _proc_table() -> dict:
    """{pid: (ppid, cpu seconds)} for every process."""
    out = {}
    if os.path.isdir("/proc"):
        tck = os.sysconf("SC_CLK_TCK")
        for p in os.listdir("/proc"):
            if not p.isdigit():
                continue
            try:
                f = open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()
            except OSError:
                continue
            out[int(p)] = (int(f[1]), (int(f[11]) + int(f[12])) / tck)
        return out
    r = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,time="], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        try:
            pid, ppid, t = line.split()
        except ValueError:
            continue
        days, _, t = t.rpartition("-")
        parts = [float(x) for x in t.split(":")]
        sec = sum(v * 60 ** i for i, v in enumerate(reversed(parts))) + (float(days) * 86400 if days else 0)
        out[int(pid)] = (int(ppid), sec)
    return out


def tree_cpu(root: int) -> float | None:
    tab = _proc_table()
    if root not in tab:
        return None
    kids: dict = {}
    for pid, (ppid, _) in tab.items():
        kids.setdefault(ppid, []).append(pid)
    tot, todo = 0.0, [root]
    while todo:
        p = todo.pop()
        tot += tab[p][1]
        todo += kids.get(p, [])
    return tot


def main(argv):
    if "--" in argv:
        i = argv.index("--")
        out, cmd = argv[i - 1], argv[i + 1:]
    else:
        out, cmd = argv[0], argv[1:]
    t0 = time.time()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    samples, lines = [], []

    def watch():
        while p.poll() is None:
            c = tree_cpu(p.pid)
            if c is not None:
                samples.append((time.time() - t0, c))
            time.sleep(1)

    threading.Thread(target=watch, daemon=True).start()
    for ln in p.stdout:
        lines.append((time.time() - t0, ln.rstrip()))
        print(ln, end="", flush=True)
    p.wait()
    with open(out + ".json", "w") as f:
        json.dump(dict(cmd=cmd, samples=samples, lines=lines, ncpu=os.cpu_count(), exit=p.returncode), f)
    return p.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
