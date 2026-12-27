"""The background job runner (build, solve, report... as child processes,
with a memory guard and Stop) and the state of a project's meshes, air
box and cases.
"""
from __future__ import annotations

import collections
import json
import os
import subprocess
import sys
import threading

from .. import project as P
from .paths import PKG_PARENT


class Job:
    """One background CLI process at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.lines = collections.deque(maxlen=5000)
        self.offset = 0          # number of lines dropped from the front
        self.stage = None
        self.returncode = None
        self.queue = []
        self.active = False
        self.mem = dict(rss=None, peak=None, available=None, total=None)
        self.guard_msg = None
        self.stopped = False

    def running(self):
        return self.active

    def start(self, stages, project_path, case, args=()):
        """args: more words for the command line of every stage."""
        with self.lock:
            if self.running():
                raise RuntimeError("a job is already running")
            self.lines.clear()
            self.offset = 0
            self.returncode = None
            self.queue = list(stages)
            self.stage = stages[0]
            self.mem = dict(rss=None, peak=None, available=None, total=None)
            self.guard_msg = None
            self.stopped = False
            self.active = True
        threading.Thread(target=self._run, args=(project_path, case, list(args)), daemon=True).start()

    def _emit(self, line):
        if len(self.lines) == self.lines.maxlen:
            self.offset += 1
        self.lines.append(line)

    def _run(self, project_path, case, args):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(PKG_PARENT) + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONUNBUFFERED"] = "1"
        retried = set()
        while self.queue:
            self.stage = self.queue.pop(0)
            cli = {"readapt": "adapt", "vias-all": "vias", "airflow-loop": "airflow", "gridcheck": "grid",
                   "airflow-frozen": "airflow", "airflow-mesh": "airflow"}.get(self.stage, self.stage)
            cmd = [sys.executable, "-m", "kitherm", cli, project_path] + \
                (["--again"] if self.stage == "readapt" else ["--all"] if self.stage == "vias-all"
                 else ["--check"] if self.stage == "gridcheck"
                 else ["--loop"] if self.stage == "airflow-loop"
                 else ["--frozen"] if self.stage == "airflow-frozen"
                 else ["--mesh-only"] if self.stage == "airflow-mesh" else [])
            if case and self.stage in ("solve", "report", "blender-export", "adapt", "readapt", "gridcheck",
                                       "coupling", "sweep", "report-pdf", "network", "airflow", "airflow-loop",
                                       "airflow-frozen"):
                cmd += ["--case", case]
            cmd += args
            self._emit(f"=== {self.stage} ===")
            try:
                grp = (dict(start_new_session=True) if os.name != "nt"
                       else dict(creationflags=subprocess.CREATE_NEW_PROCESS_GROUP))
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                             text=True, env=env, bufsize=1, **grp)
                threading.Thread(target=self._watch, args=(self.proc,), daemon=True).start()
                for line in self.proc.stdout:
                    self._emit(line.rstrip())
                self.proc.wait()
                rc = self.proc.returncode
            except Exception as e:      # noqa: BLE001
                self._emit(f"failed to start: {e}")
                rc = -1
            # a native crash inside Gmsh (abort / segfault; it happens now and
            # then in the multi-threaded volume mesher): run the stage once
            # more. The merged geometry is cached, so the retry starts meshing
            # within seconds. Not after Stop or the memory guard.
            crashed = rc in (-6, -11, 134, 139, 3221225477)
            if (crashed and self.stage in ("build", "adapt", "readapt") and self.stage not in retried
                    and not getattr(self, "stopped", False) and not self.guard_msg):
                retried.add(self.stage)
                self._emit(f"=== {self.stage} crashed inside Gmsh (exit code {rc}); trying once more with the "
                           "other volume mesher ===")
                env["KT_THREADS"] = "1"
                env["KT_ALGO3D_RETRY"] = "1"
                self.queue.insert(0, self.stage)
                continue
            if rc != 0:
                self._emit(f"=== {self.stage} failed (exit code {rc}) ===")
                self.returncode = rc
                self.queue = []
                break
            self.returncode = 0
        self.stage = None
        self.active = False

    def _watch(self, proc):
        """Memory guard: every second, read the job's memory and the
        computer's. When the computer's memory in use goes above the limit
        (Settings › Memory and meshing; default 90 %): "stop" (the default) stops
        the job before it starts swapping and freezes; "warn" writes one
        warning per crossing and lets it run (it may swap and slow down)."""
        import time
        from .. import sysmem
        self.mem["peak"] = 0
        self.mem["over"] = False
        while proc.poll() is None:
            rss = sysmem.tree_rss(proc.pid)
            sm = sysmem.system()
            avail, tot = sm.get("available"), sm.get("total")
            lim = sysmem.limit_pct()
            action = sysmem.guard_action()
            used_pct = 100.0 * (1 - avail / tot) if avail is not None and tot else None
            self.mem.update(rss=rss, available=avail, total=tot, used_pct=used_pct, limit_pct=lim, action=action)
            if rss:
                self.mem["peak"] = max(self.mem["peak"] or 0, rss)
            over = used_pct is not None and lim > 0 and used_pct > lim
            if over and action == "warn":
                if not self.mem["over"]:
                    self._emit(f"=== memory above the limit: the computer's memory use reached {used_pct:.0f} % "
                               f"(limit {lim:.0f} %; this job uses {sysmem.fmt(rss)} of {sysmem.fmt(tot)}). Keeping "
                               "going as set in Settings › Memory and meshing; the computer may slow down while it swaps. ===")
                self.mem["over"] = True
                time.sleep(1.0)
                continue
            self.mem["over"] = over
            if over:
                self.guard_msg = (f"=== stopped by the memory guard: the computer's memory use reached {used_pct:.0f} % "
                                  f"(limit {lim:.0f} %, set to stop the run; this job used {sysmem.fmt(rss)} of "
                                  f"{sysmem.fmt(tot)}). Use larger element sizes or crop the region (Materials & "
                                  "geometry), close other programs, or under Settings › Memory and meshing raise the "
                                  "limit or choose 'warn and keep going'. ===")
                self._emit(self.guard_msg)
                self.queue = []
                self._kill_tree(proc, grace=10)
                break
            time.sleep(1.0)

    @staticmethod
    def _kill_tree(proc, grace=3.0):
        """Stop a job and everything it started (Gmsh runs inside the build
        process; ElmerSolver is its child): terminate the
        process group, then kill it if it is still there after `grace` s."""
        import signal
        if proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=20)
            else:
                os.killpg(proc.pid, signal.SIGTERM)
        except (OSError, subprocess.SubprocessError):
            proc.terminate()
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            pass
        if os.name != "nt":
            try:
                os.killpg(proc.pid, signal.SIGKILL)      # whatever is left of the group (e.g. ElmerSolver)
            except OSError:
                pass
        if proc.poll() is None:
            proc.kill()

    def stop(self):
        self.queue = []
        self.stopped = True
        proc = self.proc
        if proc and proc.poll() is None:
            what = {"build": "Gmsh (meshing)", "solve": "ElmerSolver (solving)"}.get(self.stage, self.stage)
            self._emit(f"=== stopped by user: {what} killed ===")
            threading.Thread(target=self._kill_tree, args=(proc,), daemon=True).start()

    def status(self, since=0):
        start = max(0, since - self.offset)
        lines = list(self.lines)[start:]
        return dict(running=self.running(), stage=self.stage, returncode=self.returncode,
                    next=self.offset + len(self.lines), lines=lines, mem=self.mem)


JOB = Job()
CASES = {}            # (out_dir, case, mtime) -> results.Case


def _result_files(out, case):
    """The files a case's results come from, newest last: the solver's VTU
    (mesh method) or voxel.npz (voxel method)."""
    from ..voxel.case import FILE
    vox = out / case / FILE
    return [vox] if vox.exists() else sorted((out / case).rglob("case*.vtu"))


def get_case(proj, case):
    from .. import results
    out = P.output_dir(proj)
    vtus = _result_files(out, case)
    if not vtus:
        raise FileNotFoundError(f"case '{case}' has no results")
    key = (str(out), case, vtus[-1].stat().st_mtime)
    if key not in CASES:
        CASES.clear()
        CASES[key] = results.open_case(out, case)
    return CASES[key]


def mesh_state(proj):
    from ..model import geometry_hash
    info = P.output_dir(proj) / "model.json"
    if not info.exists() or not (P.output_dir(proj) / "model.msh").exists():
        # no board mesh yet: still say whether the air box needs one, so the
        # Mesh step's job builds the board and the air in one go
        return dict(exists=False, fresh=False, air=air_state(proj, {}))
    m = json.loads(info.read_text())
    try:
        fresh = bool(m.get("elements")) and m.get("hash") == geometry_hash(proj, P.board_path(proj))
    except OSError:
        fresh = False
    ad = None
    if fresh:
        from ..adapt import adapted_mesh
        st = adapted_mesh(proj)
        if st:
            ad = dict(passes=len(st.get("history") or []) - 1, converged=st.get("converged"), case=st.get("case"),
                      steps=[r.get("elements") for r in st.get("history") or []])
    return dict(exists=True, fresh=fresh, nodes=m.get("nodes"), elements=m.get("elements"),
                surfaces=m.get("surfaces"), volumes=m.get("volumes"), seconds=m.get("seconds"), adapted=ad,
                air=air_state(proj, m))


def air_state(proj, model=None):
    """The forced-air box mesh for the Mesh step: needed (the airflow
    simulation is on), exists (air/<key>/mesh.npz for the current board and
    settings), and its size."""
    from .. import airbox
    if model is None:
        f = P.output_dir(proj) / "model.json"
        model = json.loads(f.read_text()) if f.exists() else {}
    st = airbox.settings(proj, model if model.get("outline") else None)
    needed = bool(st.get("enabled")) and st.get("method") in ("simulation", None)
    if not model.get("outline"):
        return dict(needed=needed, exists=False)
    try:
        key = airbox.mesh_key(model, st)
    except Exception:      # noqa: BLE001 - e.g. invalid settings
        return dict(needed=needed, exists=False)
    d = P.output_dir(proj) / "air" / key
    meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
    return dict(needed=needed, exists=(d / "mesh.npz").exists() and bool(meta), key=key, nodes=meta.get("nodes"),
                tets=meta.get("tets"), seconds=meta.get("mesh_s"))
