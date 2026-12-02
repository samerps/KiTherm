"""Mesh and solve a project on another machine (Google Colab): pack, run, collect, unpack.

The board is merged here (the slow, single-threaded OpenCASCADE fragment
that needs kicad-cli and the STEP part models) and kept in KiTherm's
geometry cache, thermal_sim/geometry.brep. A job zip carries that geometry,
the project, the board and this kitherm package to the cloud machine, which
builds the volume mesh from the cached geometry and runs the study chosen in
the Solve step (SPARTA on the GPU when it can use one). The results zip
comes back into thermal_sim/ with *Import results* (or cloud-unpack).

    python -m kitherm cloud-pack project.thermal.json [--case NAME] [--engine own|elmer] [--backend auto|gpu|cpu]
        -> thermal_sim/cloud/<project>_<case>_job.zip (+ kitherm_colab.ipynb next to it)
    python -m kitherm cloud-run JOB_DIR              # on the cloud machine: the job's stages
    python -m kitherm cloud-collect JOB_DIR --out results.zip
    python -m kitherm cloud-unpack project.thermal.json results.zip

Job zip: job.json, kitherm/ (this package), project/<name>.thermal.json,
project/<board>, project/thermal_sim/{geometry.brep, geometry.json,
via_cells/, mask_openings.json}. On the cloud machine every build runs with
KT_GEOMETRY_CACHE_ONLY=1 (a geometry that does not match stops the job; the
board is never rebuilt there) and KT_KICAD_CLI_KEY set to this computer's
kicad-cli version, which is part of the geometry key.
Results zip: result.json (machine, GPU, stages, times) and every file the
job wrote under thermal_sim/: the mesh (model.msh, model.json, mesh.npz or
elmer_mesh/), the case folder with its analysis/ and report/, run.log.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from . import project as P

JOB_FORMAT = "kitherm-cloud-job/1"
RESULT_FORMAT = "kitherm-cloud-result/1"
PINS = {"gmsh": "gmsh==4.15.2", "sparta": "sparta-solver==0.3.9"}
PKG = Path(__file__).resolve().parent
COLAB_DIR = PKG / "colab"
NOTEBOOK = COLAB_DIR / "kitherm_colab.ipynb"
NOTEBOOK_URL = "https://colab.research.google.com/github/samerps/KiTherm/blob/main/kitherm/colab/kitherm_colab.ipynb"
CASE_STAGES = ("solve", "report", "adapt", "readapt", "coupling", "sweep", "report-pdf", "network")
GEOMETRY_FILES = ("geometry.brep", "geometry.json")
SMALL_CACHES = ("mask_openings.json",)
SKIP_PKG = ("web", "docs", "blender", "__pycache__")       # not needed to mesh and solve


# --- what to run ------------------------------------------------------------------

def study_stages(proj: dict, stages: list[str]) -> list[str]:
    """The Solve step's choices on top of a [build,] solve, report run: the
    adaptive mesh (general study) or the study after the case (coupling,
    network, sweep). Shared with server.api_run."""
    solver = proj.get("solver") or {}
    study = (solver.get("study") or {}).get("type") or "general"
    if study == "general" and (solver.get("adapt") or {}).get("enabled"):
        return ["adapt", "report"]               # meshes and solves itself, pass by pass
    if study in ("coupling", "network", "sweep"):
        return stages + [study]                  # after the case itself (its reference and check)
    return stages


def job_stages(proj: dict) -> list[str]:
    """Stages a cloud job runs: always mesh there (from the shipped geometry)."""
    if (proj.get("airflow") or {}).get("enabled"):
        raise ValueError("the airflow simulation (experimental) cannot run on Google Colab yet: "
                         "switch it off in Boundary conditions, or run it here")
    return study_stages(proj, ["build", "solve", "report"])


# --- pack ---------------------------------------------------------------------------

def geometry_current(proj: dict) -> bool:
    """Is thermal_sim/geometry.brep the merged geometry of the project as it stands?"""
    from .model import geometry_key
    out = P.output_dir(proj)
    try:
        meta = json.loads((out / "geometry.json").read_text())
    except (OSError, ValueError):
        return False
    return (out / "geometry.brep").exists() and meta.get("key") == geometry_key(proj, P.board_path(proj))


def _pkg_files():
    for f in sorted(PKG.rglob("*")):
        rel = f.relative_to(PKG)
        if f.is_file() and not (set(rel.parts[:-1]) & set(SKIP_PKG)) and (
                f.suffix in (".py", ".sh") or f.name in ("build.json", "requirements.txt")):
            yield f, rel


def job_path(proj: dict, case: str | None = None) -> Path:
    """Where cloud-pack writes the job zip of this project and case."""
    case = P.safe(case or proj.get("case") or "baseline")
    name = Path(proj["_path"]).name.removesuffix(".thermal.json")
    return P.output_dir(proj) / "cloud" / f"{name}_{case}_job.zip"


def pack(proj: dict, case: str | None = None, engine: str = "own", backend: str = "auto",
         out: Path | None = None, log=print) -> Path:
    """Merge the board if the cached geometry is not current, then write the job zip."""
    from . import kicad_step
    from .version import text
    case = P.safe(case or proj.get("case") or "baseline")
    stages = job_stages(proj)
    errs = P.validate(proj)
    if errs:
        raise ValueError("Fix these first:\n" + "\n".join(errs))
    if engine not in ("own", "elmer") or backend not in ("auto", "gpu", "cpu"):
        raise ValueError(f"engine {engine!r} / backend {backend!r}")
    od = P.output_dir(proj)
    if not geometry_current(proj):
        log("merging the board into the geometry cache first (this is the slow part; it runs here) ...")
        from .model import build
        build(proj, log=log, geometry_only=True)
        if not geometry_current(proj):
            raise RuntimeError("the geometry cache was not written; see the log above")
    else:
        log("geometry cache is current: the board is not merged again")
    ppath = Path(proj["_path"])
    board = P.board_path(proj)
    out = Path(out) if out else job_path(proj, case)
    out.parent.mkdir(parents=True, exist_ok=True)
    # the project as saved, with the board next to it and the default output folder
    data = json.loads(ppath.read_text()) if ppath.exists() else {k: v for k, v in proj.items() if not k.startswith("_")}
    data["board"] = board.name
    data["output_dir"] = "thermal_sim"
    job = dict(format=JOB_FORMAT, project=ppath.name, board=board.name, case=case, stages=stages,
               engine=engine, backend=backend, kicad_cli_key=kicad_step.version_key(), pip=PINS,
               kitherm=text(), local_project=str(ppath), created=time.strftime("%Y-%m-%d %H:%M:%S"))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("job.json", json.dumps(job, indent=1))
        for f, rel in _pkg_files():
            z.write(f, f"kitherm/{rel.as_posix()}")
        z.writestr(f"project/{ppath.name}", json.dumps(data, indent=1))
        z.write(board, f"project/{board.name}")
        for name in GEOMETRY_FILES + SMALL_CACHES:
            if (od / name).exists():
                z.write(od / name, f"project/thermal_sim/{name}")
        for f in sorted((od / "via_cells").glob("*.json")) if (od / "via_cells").exists() else []:
            z.write(f, f"project/thermal_sim/via_cells/{f.name}")
    if NOTEBOOK.exists():
        shutil.copy(NOTEBOOK, out.parent / NOTEBOOK.name)
    log(f"job: {out} ({out.stat().st_size / 1e6:.1f} MB); stages on Colab: {', '.join(stages)}; "
        f"case {case}; solver {'SPARTA' if engine == 'own' else 'Elmer'} ({backend})")
    return out


# --- on the cloud machine -----------------------------------------------------------------

def _job(job_dir: Path) -> dict:
    job = json.loads((Path(job_dir) / "job.json").read_text())
    if job.get("format") != JOB_FORMAT:
        raise SystemExit(f"{job_dir}: not a KiTherm cloud job")
    return job


def job_env(job_dir: Path, job: dict) -> dict:
    env = dict(os.environ)
    env.update(PYTHONPATH=str(Path(job_dir).resolve()) + os.pathsep + env.get("PYTHONPATH", ""),
               PYTHONUNBUFFERED="1", KT_GEOMETRY_CACHE_ONLY="1", KT_KICAD_CLI_KEY=job["kicad_cli_key"],
               KT_SOLVER=job["engine"])
    if job["engine"] == "own":
        env["KT_SPARTA_BACKEND"] = job["backend"]
    return env


def run(job_dir: Path, log=print) -> int:
    """Run the job's stages (python -m kitherm STAGE project [--case]); a log in
    project/thermal_sim/run.log and the times in run.json. Returns the exit code."""
    job_dir = Path(job_dir).resolve()
    job = _job(job_dir)
    proj_file = job_dir / "project" / job["project"]
    out = job_dir / "project" / "thermal_sim"
    out.mkdir(parents=True, exist_ok=True)
    env = job_env(job_dir, job)
    times, rc, started = [], 0, time.time()
    with open(out / "run.log", "a") as lf:
        def emit(line):
            log(line)
            lf.write(line + "\n")
            lf.flush()
        for st in job["stages"]:
            cli = {"readapt": "adapt"}.get(st, st)
            cmd = [sys.executable, "-m", "kitherm", cli, str(proj_file)] + (["--again"] if st == "readapt" else [])
            if st in CASE_STAGES:
                cmd += ["--case", job["case"]]
            emit(f"=== {st} ===")
            t0 = time.time()
            p = subprocess.Popen(cmd, cwd=job_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in p.stdout:
                emit(line.rstrip())
            rc = p.wait()
            if rc in (-6, -11, 134, 139) and st in ("build", "adapt"):      # Gmsh crash now and then: once more
                emit(f"{st} crashed (exit {rc}); running it once more")
                p = subprocess.Popen(cmd, cwd=job_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True)
                for line in p.stdout:
                    emit(line.rstrip())
                rc = p.wait()
            times.append(dict(stage=st, seconds=round(time.time() - t0, 1), exit=rc))
            emit(f"--- {st}: exit {rc} after {time.time() - t0:.0f} s")
            if rc:
                break
    (out / "run.json").write_text(json.dumps(dict(stages=times, exit=rc, started=started,
                                                  seconds=round(time.time() - started, 1)), indent=1))
    return rc


def machine() -> dict:
    """Cores, memory, GPU and whether SPARTA can use it."""
    m = dict(host=platform.node(), python=platform.python_version(), cores=os.cpu_count())
    try:
        mem = {ln.split(":")[0]: int(ln.split()[1]) for ln in open("/proc/meminfo")}
        m["ram_GB"] = round(mem["MemTotal"] / 1024 ** 2, 1)
    except (OSError, KeyError, ValueError):
        pass
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=20)
        m["gpu"] = r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        m["gpu"] = None
    try:
        from .sparta_loader import import_sparta
        sp = import_sparta()
        m["sparta_gpu"] = bool(sp.gpu_available())
        m["sparta_gpu_status"] = str(sp.gpu_status())
    except Exception as e:     # noqa: BLE001
        m["sparta_gpu"], m["sparta_gpu_status"] = False, f"SPARTA not loaded: {e}"
    return m


def collect(job_dir: Path, out: Path, with_mesh: bool = True) -> Path:
    """Zip what the job wrote under thermal_sim/ (not the shipped geometry and caches)."""
    job_dir = Path(job_dir).resolve()
    job = _job(job_dir)
    od = job_dir / "project" / "thermal_sim"
    run = json.loads((od / "run.json").read_text()) if (od / "run.json").exists() else {}
    # what the run wrote: newer than its start (unzipping does not keep file times,
    # so the shipped files are told apart by name as well)
    t_run = float(run.get("started") or (job_dir / "job.json").stat().st_mtime) - 1.0
    shipped = set(GEOMETRY_FILES + SMALL_CACHES)
    mesh_names = ("model.msh", "mesh.npz", "elmer_mesh")
    case_dir = od / job["case"]
    if not (case_dir / "case.json").exists():
        raise SystemExit("no solved case found: did the run cell finish? See its output above")
    names = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(od.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(od)
            if rel.as_posix() in shipped or f.stat().st_mtime < t_run:
                continue
            if not with_mesh and rel.parts[0] in mesh_names:
                continue
            z.write(f, f"thermal_sim/{rel.as_posix()}")
            names.append(rel.as_posix())
        fem = {}
        if (case_dir / "fem_stats.json").exists():
            fem = json.loads((case_dir / "fem_stats.json").read_text())
        z.writestr("result.json", json.dumps(dict(
            format=RESULT_FORMAT, job=job, case=job["case"], remote_dir=str(od), files=len(names),
            mesh=with_mesh, run=run, fem_stats=fem, machine=machine(),
            created=time.strftime("%Y-%m-%d %H:%M:%S")), indent=1))
    return out


# --- back home -----------------------------------------------------------------------------

def _set_json_field(path: Path, key: str, value: str):
    """Replace a cloud machine's path in a result file by this computer's (when the key is there)."""
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    if key in d:
        d[key] = value
        path.write_text(json.dumps(d, indent=1))


def unpack(proj: dict, results: Path, log=print) -> dict:
    """Results zip -> thermal_sim/. The case folder replaces an earlier one of the
    same name (kept as <case>.old); the shared mesh files replace the local ones
    (kept in mesh.old/). Returns {case, fresh, files}."""
    from .model import geometry_hash
    od = P.output_dir(proj)
    results = Path(results)
    with zipfile.ZipFile(results) as z:
        try:
            meta = json.loads(z.read("result.json"))
        except KeyError:
            raise ValueError(f"{results.name} is not a KiTherm Colab result (no result.json)") from None
        if meta.get("format") != RESULT_FORMAT:
            raise ValueError(f"{results.name} is not a KiTherm Colab result")
        job = meta["job"]
        here = Path(proj["_path"]).name
        if job.get("project") != here:
            raise ValueError(f"{results.name} holds results of {job.get('project')}, not of {here}")
        case = job["case"]
        names = [n for n in z.namelist() if n.startswith("thermal_sim/") and not n.endswith("/")]
        tops = {Path(n).relative_to("thermal_sim").parts[0] for n in names}
        old_mesh = od / "mesh.old"
        moved = []
        for t in sorted(tops):
            p = od / t
            if not p.exists():
                continue
            if t == case:
                bak = od / f"{case}.old"
                shutil.rmtree(bak, ignore_errors=True)
                p.rename(bak)
                moved.append(f"{case} -> {bak.name}")
            elif t in ("model.msh", "model.json", "mesh.npz", "elmer_mesh"):
                if not moved or not old_mesh.exists():
                    shutil.rmtree(old_mesh, ignore_errors=True)
                    old_mesh.mkdir(parents=True)
                p.rename(old_mesh / t)
                moved.append(f"{t} -> mesh.old/")
        if any(m_.endswith("mesh.old/") for m_ in moved):
            shutil.rmtree(od / "preview", ignore_errors=True)      # images of the replaced mesh
        for n in names:
            dest = od / Path(n).relative_to("thermal_sim")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
    board = str(P.board_path(proj))
    for mj in (od / "model.json", od / case / "model.json"):
        _set_json_field(mj, "board", board)
    vtus = sorted((od / case).glob("mesh/case*.vtu"))
    if vtus:
        _set_json_field(od / case / "results.json", "vtu", str(vtus[-1]))
    fresh = False
    try:
        m = json.loads((od / "model.json").read_text())
        fresh = m.get("hash") == geometry_hash(proj, P.board_path(proj))
    except (OSError, ValueError):
        pass
    mach = meta.get("machine") or {}
    log(f"imported case {case} ({len(names)} files) from {mach.get('host')} "
        f"(GPU: {mach.get('gpu') or 'none'}; SPARTA on the GPU: {'yes' if mach.get('sparta_gpu') else 'no'})")
    for m_ in moved:
        log(f"  kept the earlier {m_}")
    log("  the mesh matches this project" if fresh else
        "  note: the project changed after packing, so the imported mesh shows as out of date")
    return dict(case=case, fresh=fresh, files=len(names), machine=mach, run=meta.get("run"))


def main(cmd: str, path: str, extra: str | None, case: str | None, engine: str | None, backend: str | None,
         no_mesh: bool = False):
    if cmd == "cloud-run":
        sys.exit(run(Path(path)))
    if cmd == "cloud-collect":
        out = Path(extra or "kitherm_results.zip")
        collect(Path(path), out, with_mesh=not no_mesh)
        print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")
        return
    proj = P.load(path)
    if cmd == "cloud-pack":
        try:
            out = pack(proj, case, engine or "own", backend or "auto", Path(extra) if extra else None)
        except ValueError as e:
            sys.exit(str(e))
        print(f"Open {NOTEBOOK_URL} (or {out.parent / NOTEBOOK.name}) in Google Colab, choose a GPU runtime, "
              f"Run all, and upload {out.name} when asked.")
    elif cmd == "cloud-unpack":
        if not extra:
            sys.exit("cloud-unpack: give the results zip after the project")
        try:
            unpack(proj, Path(extra))
        except ValueError as e:
            sys.exit(str(e))
