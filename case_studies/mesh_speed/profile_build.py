"""Stage-by-stage profile of a KiTherm build, without changing kitherm/model.py.

The build runs in a child process. The child wraps, by monkey-patching:
  - Gmsh API calls: occ.fragment, occ.importShapes, mesh.generate, mesh.optimize,
    mesh.getElementQualities (the degenerate-tet check), mesh.clear, gmsh.write
  - model helpers: kicad_step.export, _kicad_copper, _step_source,
    _drop_floating, _check_box_sources, _save_geometry, _load_geometry
and records (name, wall start, wall end, process CPU start, CPU end) for each
call, plus every log line with its time. It raises General.Verbosity to 4 so
Gmsh prints its own timers ("Done meshing 1D (Wall .., CPU ..)"). The parent
captures the child's stdout (Gmsh writes there from C), parses those timers
and merges everything into one JSON.

    python case_studies/mesh_speed/profile_build.py examples/buck_dcdc/buck_dcdc.thermal.json \
        --label buck_fresh --fresh --out-dir /tmp/runs/buck

Environment variables pass through (KT_THREADS, KT_ALGO3D, ...). Use --env K=V
to set them for the child only. `stages.py` turns the JSON into a stage table.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RESULTS = HERE / "results"

GMSH_TIMER = re.compile(r"Done (meshing|optimizing|tetrahedrizing|reconstructing|"
                        r"classifying|removing|recovering)\s*([^(]*)\(Wall ([\d.e+-]+)s, CPU ([\d.e+-]+)s\)")


# ----------------------------------------------------------------------------- child
def child(project: str, out_dir: str, events_path: str, mesh_json: str | None, size_map: str | None,
          adapt_json: str | None = None, hook: str | None = None, use_cache: bool = True):
    sys.path.insert(0, str(REPO))
    if os.environ.get("KT_STUDY_GMSH"):     # study only: another Gmsh (e.g. the 5.0 git SDK's lib/ folder);
        sys.path.insert(0, os.environ["KT_STUDY_GMSH"])   # import_gmsh returns an already imported module
        import gmsh  # noqa: F401
    from kitherm import project as P, model, kicad_step
    from kitherm.gmsh_loader import import_gmsh
    gmsh = import_gmsh()

    if hook:        # a prototype that replaces part of the build (e.g. proto_25d:install layers=0)
        sys.path.insert(0, str(HERE))
        spec, _, args = hook.partition(" ")
        mod, fn = spec.split(":")
        kw = {}
        for kv in args.split():
            k_, v_ = kv.split("=", 1)
            kw[k_] = int(v_) if v_.lstrip("-").isdigit() else (float(v_) if v_.replace(".", "", 1).isdigit() else v_)
        getattr(__import__(mod), fn)(gmsh, **kw)
    T0 = time.time()
    C0 = time.process_time()
    events: list[dict] = []
    logs: list[list] = []
    opts: dict = {}

    def rec(name, fn, extra=None):
        def w(*a, **k):
            t, c = time.time(), time.process_time()
            ok = True
            try:
                return fn(*a, **k)
            except BaseException:
                ok = False
                raise
            finally:
                e = dict(name=name, t0=round(t - T0, 3), t1=round(time.time() - T0, 3),
                         cpu=round(time.process_time() - c, 3), ok=ok)
                if extra:
                    e.update(extra(*a, **k))
                events.append(e)
        return w

    # Gmsh API
    gm = gmsh.model.mesh
    occ = gmsh.model.occ
    occ.fragment = rec("fragment", occ.fragment, lambda o, t, *a, **k: dict(n_obj=len(o)))
    occ.importShapes = rec("importShapes", occ.importShapes, lambda f, *a, **k: dict(file=Path(f).name))
    _gen = rec("generate", gm.generate, lambda dim=3, *a, **k: dict(dim=dim))

    def generate(dim=3):
        # generate(2) as generate(1) + generate(2): same mesh, two timed events
        # (the 1D time includes whatever Gmsh does before meshing curves, e.g.
        # setting up the background size field)
        if dim == 2 and os.environ.get("KT_STUDY_SPLIT", "1") == "1":
            _gen(1)
        return _gen(dim)
    gm.generate = generate
    gm.optimize = rec("optimize", gm.optimize, lambda method="", *a, **k: dict(method=method))
    gm.getElementQualities = rec("qualities", gm.getElementQualities)
    gm.clear = rec("mesh_clear", gm.clear)
    gmsh.write = rec("write", gmsh.write, lambda f, *a, **k: dict(file=Path(f).name))
    _set = gmsh.option.setNumber

    def set_number(name, v):
        if name == "General.Verbosity":
            v = max(v, 4)                      # Gmsh's own "Done meshing ..." timers
        opts[name] = v
        return _set(name, v)
    gmsh.option.setNumber = set_number

    # model helpers (looked up as module globals at call time, in each module
    # of the kitherm.model package that calls them)
    kicad_step.export = rec("kicad_export", kicad_step.export)
    import importlib
    import pkgutil
    subs = [importlib.import_module(f"kitherm.model.{m.name}") for m in pkgutil.iter_modules(model.__path__)]
    for nm in ("_kicad_copper", "_step_source", "_drop_floating", "_check_box_sources",
               "_save_geometry", "_load_geometry", "_pad_edge_fields"):
        wrapped = rec(nm.lstrip("_"), getattr(model, nm))
        for sm in subs:
            if getattr(sm, nm, None) is getattr(model, nm):
                setattr(sm, nm, wrapped)

    def log(msg):
        logs.append([round(time.time() - T0, 3), str(msg)])
        print(msg, flush=True)

    proj = P.load(project)
    override = json.loads(mesh_json) if mesh_json else None
    sm = None
    if size_map:
        import numpy as np
        d = np.load(size_map)
        sm = dict(X=d["X"], T=d["T"], h=d["h"])
    err = None
    info = {}
    try:
        info = model.build(proj, out_dir=Path(out_dir), log=log, mesh_override=override, size_map=sm,
                           adapt=json.loads(adapt_json) if adapt_json else None, _use_cache=use_cache)
    except BaseException as e:      # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
    import resource
    merged = []          # one summary event per run of per-volume quality checks
    for e in events:
        if e["name"] == "qualities" and merged and merged[-1]["name"] == "qualities":
            o = merged[-1]
            o.update(t1=e["t1"], cpu=round(o["cpu"] + e["cpu"], 3), calls=o["calls"] + 1, ok=o["ok"] and e["ok"])
        else:
            merged.append(dict(e, calls=1) if e["name"] == "qualities" else e)
    events[:] = merged
    res = dict(
        wall_s=round(time.time() - T0, 2), cpu_s=round(time.process_time() - C0, 2),
        peak_rss_mb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        error=err, events=events, logs=logs, options=opts, gmsh_version=gmsh.__version__,
        elements=info.get("elements"), nodes=info.get("nodes"),
        mesh=info.get("mesh"),
        volumes_count=len(info.get("volumes") or {}),
        tets_by_kind=_tets_by_kind(Path(out_dir)) if not err else None,
    )
    Path(events_path).write_text(json.dumps(res, indent=1))
    sys.stdout.flush()
    os._exit(0 if not err else 3)


def _tets_by_kind(out: Path) -> dict | None:
    """Tets per physical-group kind (cu_, via_, dielectric, src_, att_, ...),
    read from model.msh (2.2 ASCII) without Gmsh."""
    msh = out / "model.msh"
    if not msh.exists():
        return None
    names, counts = {}, {}
    with msh.open() as f:
        for line in f:
            if line.startswith("$PhysicalNames"):
                n = int(next(f))
                for _ in range(n):
                    d, t, nm = next(f).split(maxsplit=2)
                    if d == "3":
                        names[int(t)] = nm.strip().strip('"')
            elif line.startswith("$Elements"):
                n = int(next(f))
                for _ in range(n):
                    p = next(f).split(maxsplit=4)
                    if p[1] in ("4", "6"):          # tets; prisms count as 3 tets (mesh_io splits them)
                        counts[int(p[3])] = counts.get(int(p[3]), 0) + (1 if p[1] == "4" else 3)
                break
    out_ = {}
    for t, c in counts.items():
        nm = names.get(t, str(t))
        k = nm.split("_")[0] if "_" in nm else nm
        k = "dielectric" if nm.startswith(("dielectric", "diel", "core", "prepreg")) else k
        out_[k] = out_.get(k, 0) + c
    return out_


# ----------------------------------------------------------------------------- parent
def parse_gmsh(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        m = GMSH_TIMER.search(line)
        if m:
            out.append(dict(what=(m.group(1) + " " + m.group(2)).strip(), wall=float(m.group(3)),
                            cpu=float(m.group(4))))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--label", required=True)
    ap.add_argument("--out-dir", required=True, help="build output folder (kept outside the repo)")
    ap.add_argument("--fresh", action="store_true", help="delete the output folder first (no geometry cache)")
    ap.add_argument("--env", action="append", default=[], help="K=V for the child")
    ap.add_argument("--mesh", help="JSON mesh override (the adaptive pass-0 sizes, etc.)")
    ap.add_argument("--size-map", help="npz with X, T, h: a background size field (adaptive pass)")
    ap.add_argument("--adapt", help="JSON adapt info for model.json (adaptive passes)")
    ap.add_argument("--hook", help="module:function in this folder, called with gmsh before the build")
    ap.add_argument("--hook-args", default="", help="k=v ... for the hook")
    ap.add_argument("--no-cache", action="store_true", help="mesh the model in memory (model.build _use_cache=False)")
    ap.add_argument("--child", nargs=7, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.child:
        child(a.project, a.child[0], a.child[1], a.child[2] or None, a.child[3] or None, a.child[4] or None,
              a.child[5] or None, a.child[6] != "0")
        return
    out = Path(a.out_dir)
    if a.fresh and out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(exist_ok=True)
    ev = out / f"_events_{a.label}.json"
    logf = out / f"_stdout_{a.label}.log"
    env = dict(os.environ)
    for kv in a.env:
        k, v = kv.split("=", 1)
        env[k] = v
    t = time.time()
    with logf.open("w") as f:
        p = subprocess.run([sys.executable, __file__, a.project, "--label", a.label, "--out-dir", str(out),
                            "--child", str(out), str(ev), a.mesh or "", a.size_map or "", a.adapt or "",
                            (f"{a.hook} {a.hook_args}".strip() if a.hook else ""), "0" if a.no_cache else "1"],
                           stdout=f, stderr=subprocess.STDOUT, env=env, cwd=REPO)
    wall = time.time() - t
    text = logf.read_text(errors="replace")
    res = json.loads(ev.read_text()) if ev.exists() else dict(error=f"child exit {p.returncode}", events=[], logs=[])
    res.update(label=a.label, project=a.project, fresh=a.fresh, returncode=p.returncode,
               hook=a.hook, hook_args=a.hook_args, no_cache=a.no_cache,
               wall_parent_s=round(wall, 2), gmsh_timers=parse_gmsh(text),
               env={k: env[k] for k in env if k.startswith("KT_")},
               threads=res.get("options", {}).get("General.NumThreads"),
               cpu_count=os.cpu_count(), gmsh_version=res.get("gmsh_version") or _gmsh_version(),
               tail=text.splitlines()[-15:] if p.returncode else None)
    (RESULTS / f"{a.label}.json").write_text(json.dumps(res, indent=1))
    print(f"{a.label}: rc {p.returncode}, {wall:.0f} s, {res.get('elements')} tets -> results/{a.label}.json")


def _gmsh_version():
    try:
        sys.path.insert(0, str(REPO))
        from kitherm.gmsh_loader import import_gmsh
        return import_gmsh().__version__
    except Exception:       # noqa: BLE001
        return None


if __name__ == "__main__":
    main()
