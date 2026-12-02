"""Export to Colab: merge, mesh and solve a project on Google Colab, import the results.

The export writes, in thermal_sim/cloud/<project>_<case>/:
  - <board>_embedded.kicad_pcb: the board with the STEP part models of the
    heat sources embedded (models3d.embed_models), since Colab has no 3D
    libraries;
  - <project>.thermal.json: the project, pointing at that board;
  - kitherm_colab.ipynb: the notebook, with a Job settings cell (case, stages,
    solver, the KiCad and KiTherm versions to install) and the runtime it asks
    Colab for (GPU type, High RAM) in its metadata;
  - <project>_<case>_colab.zip: the three files together.
Nothing is merged, meshed or exported here. In Colab the notebook installs
KiCad (kicad-cli, for the copper), KiTherm with Gmsh and SPARTA, the NVIDIA
Vulkan part SPARTA needs for the GPU, asks for the board and project files,
and runs the job (cloud-run): merge, mesh and the study chosen in the Solve
step. The results zip comes back into thermal_sim/ with *Import results*
(or cloud-unpack).

    python -m kitherm cloud-pack project.thermal.json [--case NAME] [--engine own|elmer] [--backend auto|gpu|cpu]
    python -m kitherm cloud-run JOB_DIR              # on the cloud machine: the job's stages
    python -m kitherm cloud-collect JOB_DIR results.zip
    python -m kitherm cloud-unpack project.thermal.json results.zip

On Colab, KT_REQUIRE_KICAD_COPPER=1 (for a project that takes its copper from
KiCad) stops a build that cannot run kicad-cli, instead of switching to the
built-in reader (another model). Results zip: result.json (machine, GPU,
stages, times, kicad-cli version) and every file the job wrote under
thermal_sim/: the mesh (model.msh, model.json, mesh.npz or elmer_mesh/), the
merged geometry, the case folder with its analysis/ and report/, run.log.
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
NOTEBOOK = COLAB_DIR / "kitherm_colab.ipynb"           # the template; the export adds the Job settings
GPU_TYPES = ("T4", "L4", "A100", "G4", "H100", "cpu")  # Colab's runtime choices (metadata colab.gpuType)
CASE_STAGES = ("solve", "report", "adapt", "readapt", "coupling", "sweep", "report-pdf", "network")
GEOMETRY_FILES = ("geometry.brep", "geometry.json")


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
    """Stages a cloud job runs: the build (merge + mesh) there, then the study."""
    if (proj.get("airflow") or {}).get("enabled"):
        raise ValueError("the airflow simulation (experimental) cannot run on Google Colab yet: "
                         "switch it off in Boundary conditions, or run it here")
    return study_stages(proj, ["build", "solve", "report"])


# --- export -------------------------------------------------------------------------

def export_dir(proj: dict, case: str | None = None) -> Path:
    case = P.safe(case or proj.get("case") or "baseline")
    return P.output_dir(proj) / "cloud" / f"{Path(proj['_path']).name.removesuffix('.thermal.json')}_{case}"


def export_files(proj: dict, case: str | None = None) -> dict:
    """{name: path} of the export of this project and case that exist."""
    d = export_dir(proj, case)
    return {f.name: f for f in sorted(d.iterdir()) if f.is_file()} if d.is_dir() else {}


def _git(*args) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(PKG.parent), *args], capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def kitherm_ref(log=print) -> str:
    """The KiTherm commit Colab installs: this checkout's HEAD when it is on
    GitHub, else main (with a note)."""
    sha = _git("rev-parse", "HEAD")
    if not sha:
        log("KiTherm on Colab: installed from GitHub (main), as this copy is not a git checkout")
        return "main"
    if _git("status", "--porcelain", "--", "kitherm"):
        log("note: this KiTherm has changes that are not committed; Colab runs the last commit")
    if not _git("branch", "-r", "--contains", sha):
        log(f"note: commit {sha[:7]} is not on GitHub yet; Colab installs main instead (push it to run this version)")
        return "main"
    return sha


def _board_kicad_major(board_file: Path) -> int:
    """KiCad major version that saved the board (generator_version), for the kicad-cli Colab installs."""
    import re
    head = board_file.read_text(encoding="utf-8", errors="replace")[:600]
    m = re.search(r'\(generator_version "(\d+)', head)
    return int(m[1]) if m else 10


def _notebook(settings: dict, gpu: str, high_ram: bool) -> dict:
    """The template with the Job settings cell, and the runtime asked of Colab
    (metadata colab.gpuType, colab.machine_shape "hm" = High RAM)."""
    nb = json.loads(NOTEBOOK.read_text())
    src = ["# Job settings, written by KiTherm's export (Export to Colab). The board and project files are uploaded\n",
           "# in cell 2; Run all runs everything.\n",
           "import json\n",
           'JOB = json.loads(r"""\n'] + [ln + "\n" for ln in json.dumps(settings, indent=1).splitlines()] + ['""")\n']
    nb["cells"].insert(1, dict(cell_type="code", metadata={}, execution_count=None, outputs=[], source=src))
    md = nb.setdefault("metadata", {})
    colab = md.setdefault("colab", {})
    colab["provenance"] = []
    colab.pop("gpuType", None)
    colab.pop("machine_shape", None)
    md.pop("accelerator", None)
    if gpu and gpu != "cpu":
        md["accelerator"] = "GPU"
        colab["gpuType"] = gpu
    if high_ram:
        colab["machine_shape"] = "hm"
    return nb


def pack(proj: dict, case: str | None = None, engine: str = "own", backend: str = "auto", gpu: str = "T4",
         high_ram: bool = True, log=print) -> Path:
    """Write the export folder (embedded board, project, notebook, zip of the three).
    Nothing is merged, meshed or exported here. Returns the folder."""
    from . import models3d
    from .version import text
    case = P.safe(case or proj.get("case") or "baseline")
    stages = job_stages(proj)
    errs = P.validate(proj)
    if errs:
        raise ValueError("Fix these first:\n" + "\n".join(errs))
    if engine not in ("own", "elmer") or backend not in ("auto", "gpu", "cpu") or gpu not in GPU_TYPES:
        raise ValueError(f"engine {engine!r} / backend {backend!r} / GPU {gpu!r}")
    out = export_dir(proj, case)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    ppath = Path(proj["_path"])
    board_file = P.board_path(proj)
    board_out = out / f"{board_file.stem}_embedded.kicad_pcb"
    models3d.embed_models(proj, board_out, log=log)
    # the project as saved, pointing at the embedded board, default output folder
    data = json.loads(ppath.read_text()) if ppath.exists() else {k: v for k, v in proj.items() if not k.startswith("_")}
    data["board"] = board_out.name
    data["output_dir"] = "thermal_sim"
    (out / ppath.name).write_text(json.dumps(data, indent=1))
    kicad_copper = (proj.get("geometry") or {}).get("copper_source", "kicad") == "kicad"
    settings = dict(format=JOB_FORMAT, project=ppath.name, board=board_out.name, case=case, stages=stages,
                    engine=engine, backend=backend, kicad=_board_kicad_major(board_file), kicad_copper=kicad_copper,
                    kitherm_ref=kitherm_ref(log), kitherm=text(), colab=dict(gpu=gpu, high_ram=high_ram),
                    created=time.strftime("%Y-%m-%d %H:%M:%S"))
    nb = out / NOTEBOOK.name
    nb.write_text(json.dumps(_notebook(settings, gpu, high_ram), indent=1))
    bundle = out / f"{out.name}_colab.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
        for f in (nb, board_out, out / ppath.name):
            z.write(f, f.name)
    log(f"export: {out}")
    log(f"  {nb.name}, {board_out.name} ({board_out.stat().st_size / 1e6:.1f} MB), {ppath.name}; all three in "
        f"{bundle.name}")
    log(f"In Colab: File > Upload notebook ({nb.name}); it asks for {gpu if gpu != 'cpu' else 'a CPU'} runtime"
        f"{' with High RAM' if high_ram else ''}; Run all, and upload the board and project files when cell 2 asks")
    copper = f"KiCad {settings['kicad']} for the copper" if kicad_copper else "the built-in copper reader"
    log(f"stages on Colab: {', '.join(stages)}; case {case}; solver {'SPARTA' if engine == 'own' else 'Elmer'} "
        f"({backend}); {copper}")
    return out


# --- on the cloud machine -----------------------------------------------------------------

def _job(job_dir: Path) -> dict:
    job = json.loads((Path(job_dir) / "job.json").read_text())
    if job.get("format") != JOB_FORMAT:
        raise SystemExit(f"{job_dir}: not a KiTherm cloud job")
    return job


def job_env(job_dir: Path, job: dict) -> dict:
    env = dict(os.environ, PYTHONUNBUFFERED="1", KT_SOLVER=job["engine"])
    if job.get("kicad_copper"):
        env["KT_REQUIRE_KICAD_COPPER"] = "1"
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
    from . import kicad_step
    m = dict(host=platform.node(), python=platform.python_version(), cores=os.cpu_count(),
             kicad_cli=kicad_step.version_key())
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
    """Zip what the job wrote under thermal_sim/ (files newer than the run's start)."""
    job_dir = Path(job_dir).resolve()
    job = _job(job_dir)
    od = job_dir / "project" / "thermal_sim"
    run = json.loads((od / "run.json").read_text()) if (od / "run.json").exists() else {}
    t_run = float(run.get("started") or (job_dir / "job.json").stat().st_mtime) - 0.01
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
            if f.stat().st_mtime < t_run:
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


def _cloud_keys(proj: dict, board: Path, kicad_cli: str | None) -> tuple[str, str]:
    """(mesh hash, geometry key) the cloud machine computed: the project on the
    embedded board, with its kicad-cli version."""
    from . import kicad_step, model
    real = kicad_step.version_key
    kicad_step.version_key = lambda: kicad_cli or "none"
    try:
        pe = dict(proj, board=str(board))
        return model.geometry_hash(pe, board), model.geometry_key(pe, board)
    finally:
        kicad_step.version_key = real


def _adopt_mesh(proj: dict, od: Path, case: str, job: dict, kicad_cli: str | None, log) -> bool:
    """The imported mesh carries the cloud machine's hash (the embedded board's
    bytes and its kicad-cli version). When that is the hash this project gives
    on the exported board, it is this project's mesh: its hashes (model.json,
    the case's copy, the adaptive state, the geometry cache key) become this
    computer's, so the Mesh and Solve steps show it as current. Returns fresh."""
    from .adapt import STATE
    from .model import geometry_hash, geometry_key
    local_h, local_k = geometry_hash(proj, P.board_path(proj)), geometry_key(proj, P.board_path(proj))
    try:
        got = json.loads((od / "model.json").read_text()).get("hash")
    except (OSError, ValueError):
        return False
    if got == local_h:
        return True
    board = export_dir(proj, case) / str(job.get("board") or "")
    if not board.is_file():
        log(f"  note: the export folder ({board.parent.name}) is gone, so the imported mesh cannot be matched to "
            "this project")
        return False
    cloud_h, cloud_k = _cloud_keys(proj, board, kicad_cli)
    if got != cloud_h:
        return False
    from . import kicad_step
    here = kicad_step.version_key()
    for f in (od / "model.json", od / case / "model.json", od / STATE):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if d.get("hash") == cloud_h:
            d["hash"] = local_h
            if f.name == "model.json":
                d["cloud"] = dict(kicad_cli_there=kicad_cli, kicad_cli_here=here, board=board.name)
            f.write_text(json.dumps(d, indent=1))
    try:
        g = json.loads((od / "geometry.json").read_text())
        if g.get("key") == cloud_k:
            g["key"] = local_k
            (od / "geometry.json").write_text(json.dumps(g, indent=1))
    except (OSError, ValueError):
        pass
    if (kicad_cli or "none") != here:
        log(f"  the copper came from kicad-cli {kicad_cli} on Colab (here: {here})")
    return True


def unpack(proj: dict, results: Path, log=print) -> dict:
    """Results zip -> thermal_sim/. The case folder replaces an earlier one of the
    same name (kept as <case>.old); the shared mesh files replace the local ones
    (kept in mesh.old/). Returns {case, fresh, files}."""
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
    mach = meta.get("machine") or {}
    fresh = _adopt_mesh(proj, od, case, job, mach.get("kicad_cli"), log)
    log(f"imported case {case} ({len(names)} files) from {mach.get('host')} "
        f"(GPU: {mach.get('gpu') or 'none'}; SPARTA on the GPU: {'yes' if mach.get('sparta_gpu') else 'no'})")
    for m_ in moved:
        log(f"  kept the earlier {m_}")
    log("  the mesh matches this project" if fresh else
        "  note: the project changed after the export, so the imported mesh shows as out of date")
    return dict(case=case, fresh=fresh, files=len(names), machine=mach, run=meta.get("run"))


def main(cmd: str, path: str, extra: str | None, case: str | None, engine: str | None, backend: str | None,
         no_mesh: bool = False, gpu: str | None = None, low_ram: bool = False):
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
            pack(proj, case, engine or "own", backend or "auto", gpu or "T4", not low_ram)
        except ValueError as e:
            sys.exit(str(e))
    elif cmd == "cloud-unpack":
        if not extra:
            sys.exit("cloud-unpack: give the results zip after the project")
        try:
            unpack(proj, Path(extra))
        except ValueError as e:
            sys.exit(str(e))
