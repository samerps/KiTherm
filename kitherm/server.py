"""Local web server for the step-by-step UI (standard library only).

Binds to 127.0.0.1. The meshing and solving run as a separate process
(``python -m kitherm build|solve|report``) whose output is streamed to
the browser, so a crash in Gmsh or Elmer cannot take the UI down.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import traceback
import urllib.parse
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import kicad, project as P

WEB = Path(__file__).resolve().parent / "web"
REPO = Path(__file__).resolve().parents[1]
DECKS = REPO / "docs" / "decks.json"      # Help & reading › Case studies: the PDF decks shown in the tool
DECK_THUMBS = REPO / "docs" / "deck_thumbs"  # <id>.jpg, a preview slide (manual/tools/deck_thumbs.py)
DOCS_SITE = "https://samerps.github.io/KiTherm/"


# an installed copy (uv tool install / pip) has no docs/ or examples/: the deck
# list then comes from the repository on GitHub, and /decks/<id>.pdf redirects
# to GitHub's PDF viewer (online only; an offline install shows no decks)
GITHUB_REPO = "samerps/KiTherm"
_REMOTE_DECKS = {"t": 0.0, "decks": None}


def _remote_decks() -> list[dict]:
    """docs/decks.json from GitHub, cached; after a failure, tried again in 10 min."""
    import time
    c = _REMOTE_DECKS
    if c["decks"] is not None or time.time() - c["t"] < 600:
        return c["decks"] or []
    c["t"] = time.time()
    try:
        url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/docs/decks.json"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "kitherm"}), timeout=4) as r:
            c["decks"] = json.loads(r.read().decode())["decks"]
    except Exception:          # noqa: BLE001 - offline, blocked or private: no decks
        c["decks"] = None
    return c["decks"] or []


def deck_url_remote(d: dict) -> str:
    """A deck's PDF in GitHub's viewer (the browser shows it, not a download)."""
    return f"https://github.com/{GITHUB_REPO}/blob/main/{d['file']}"


def _deck_links(d: dict, remote: bool) -> dict:
    """The deck's preview picture and its page on the documentation site."""
    has_thumb = remote or (DECK_THUMBS / f"{d['id']}.jpg").is_file()
    return dict(thumb=f"/decks/{d['id']}.jpg" if has_thumb else None,
                docs_url=DOCS_SITE + d["docs"] if d.get("docs") else None)


def deck_catalog() -> list[dict]:
    """The decks of docs/decks.json, each with whether its PDF is here (a pip
    install may not have examples/), its size and page count. Without the
    repository's docs/ (an installed copy) the list comes from GitHub
    ("remote": the PDF opens there)."""
    try:
        decks = json.loads(DECKS.read_text())["decks"]
    except (OSError, ValueError, KeyError):
        decks = None
    if decks is None:
        return [dict(d, present=True, remote=True, size=None, pages=None, url=f"/decks/{d['id']}.pdf",
                     **_deck_links(d, True))
                for d in _remote_decks() if d.get("id") and d.get("file")]
    out = []
    for d in decks:
        f = (REPO / d["file"]).resolve()
        ok = REPO in f.parents and f.is_file() and f.suffix.lower() == ".pdf"
        pages = None
        if ok:
            data = f.read_bytes()
            pages = len(re.findall(rb"/Type\s*/Page(?!s)", data)) or None
        out.append(dict(d, present=ok, size=f.stat().st_size if ok else None, pages=pages,
                        url=f"/decks/{d['id']}.pdf" if ok else None, **_deck_links(d, False)))
    return out
PKG_PARENT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- helpers
def _nightly_env() -> dict:
    """Settings › Experimental › Gmsh nightly: the fetched copy and whether
    there is one for this computer."""
    from . import fetch, gmsh_loader
    try:
        nxt = gmsh_loader.planned()
    except Exception:      # noqa: BLE001
        nxt = {}
    return dict(info=fetch.nightly_info(), available=bool(fetch.nightly_asset()),
                stale_days=fetch.NIGHTLY_STALE_DAYS, on=fetch.gmsh_nightly(), next=nxt)


def _meshing_env() -> dict:
    """Settings › Meshing: the volume mesher tried first and Gmsh's threads, as
    a build would use them now (environment variables included)."""
    from . import model
    return dict(algo3d=model.algo3d(), threads=model.gmsh_threads(),
                env_algo3d=bool(os.environ.get("KT_ALGO3D")), env_threads=bool(os.environ.get("KT_THREADS")))


def _voxel_gpu():
    from .voxel import gpu_info
    return gpu_info()


def environment():
    from . import elmer
    from .gmsh_loader import describe
    from .pyenv import status as py_status
    # before describe(): finding Gmsh can add another Python's site-packages to the path
    py = py_status()
    np_ok = importlib.util.find_spec("numpy") is not None
    gm, gm_where = describe()
    from .gmsh_loader import source as gmsh_source
    from .version import build_info, text
    b = build_info()
    from . import kicad_step
    kc = kicad_step.find_cli()
    mpl_ok = importlib.util.find_spec("matplotlib") is not None
    return dict(python=sys.version.split()[0], executable=sys.executable, py=py, gmsh=gm, gmsh_where=gm_where,
                gmsh_source=gmsh_source() if gm else {},
                can_fetch=dict(sparta=__import__("kitherm.fetch", fromlist=["can_fetch"]).can_fetch("sparta")[0]),
                numpy=np_ok,
                matplotlib=mpl_ok,
                own=elmer.own_status(), voxel=_voxel_gpu(),
                defaults=dict(solver=elmer.default_engine(), flow_engine=__import__("kitherm.airbox", fromlist=["default_flow_engine"]).default_flow_engine()),
                elmer=elmer.find_elmer(), settings=elmer.load_settings(), features=elmer.features(), gmsh_nightly=_nightly_env(),
                cpus=os.cpu_count(), meshing=_meshing_env(), build=b, version_text=text(b),
                kicad_cli=dict(found=bool(kc["cmd"]), version=kc.get("version"), path=kc.get("path"), note=kc.get("note")),
                memory=dict(__import__("kitherm.sysmem", fromlist=["system"]).system(),
                            limit_pct=__import__("kitherm.sysmem", fromlist=["limit_pct"]).limit_pct(),
                            action=__import__("kitherm.sysmem", fromlist=["guard_action"]).guard_action()))


def browse_shortcuts(current: Path | None = None) -> list[dict]:
    """[{label, path}] for step 1's file dialog: the folders that exist, in
    order: the current folder, home, Desktop, Documents, Downloads, KiCad's
    projects and demos, KiTherm's examples."""
    import glob
    home = Path.home()
    out, seen = [], set()

    def add(label, path):
        try:
            path = Path(path).expanduser()
            if path.is_file():
                path = path.parent
            path = path.resolve()
        except OSError:
            return
        if path.is_dir() and str(path) not in seen:
            seen.add(str(path))
            out.append(dict(label=label, path=str(path)))
    if current:
        add("Current folder", current)
    add("Home", home)
    for name in ("Desktop", "Documents", "Downloads"):
        add(name, home / name)

    def ver(p):                  # KiCad's version folders, newest first ("10.0" > "9.0")
        try:
            return tuple(int(x) for x in Path(p).parent.name.split("."))
        except ValueError:
            return (0,)
    projects = sorted(glob.glob(str(home / "Documents" / "KiCad" / "*" / "projects")), key=ver, reverse=True)
    add("KiCad projects", projects[0] if projects else home / "Documents" / "KiCad")
    demos = ["/Applications/KiCad/KiCad.app/Contents/SharedSupport/demos", "/usr/share/kicad/demos",
             "/usr/local/share/kicad/demos", *sorted(glob.glob("C:/Program Files/KiCad/*/share/kicad/demos"), reverse=True)]
    for d in demos:
        if Path(d).is_dir():
            add("KiCad demos", d)
            break
    add("KiTherm examples", REPO / "examples")
    return out


def part_height(f: kicad.Footprint) -> float:
    """Rough body height (mm) for drawing a component as a box: KiCad does
    not store heights outside the 3D models, so this is only an estimate."""
    import re
    lib = f.lib_id.lower()
    x0, y0, x1, y1 = f.local_box()
    w, h = abs(x1 - x0), abs(y1 - y0)
    if "mountinghole" in lib or "testpoint" in lib or "fiducial" in lib:
        return 0.0
    if "die" in lib:
        return 0.27
    if "wire_bond" in lib:
        return 0.02
    if "pinheader" in lib or "pinsocket" in lib:
        return 8.5
    if "terminalblock" in lib:
        return 10.0
    if "conn" in lib or "u.fl" in lib or "samtec" in lib or "keystone" in lib:
        return 3.0
    m = re.search(r"_(\d{4})_\d{4}metric", lib)
    if m:                          # chip passives by imperial size code
        return {"0201": 0.3, "0402": 0.35, "0603": 0.45, "0805": 0.6, "1206": 0.7,
                "1210": 1.0, "1812": 1.2, "2010": 0.6, "2512": 0.6}.get(m.group(1), 0.8)
    if lib.split(":")[-1].startswith("l_"):
        return round(min(10.0, max(1.0, 0.55 * min(w, h))), 2)
    if "sot" in lib or "tsot" in lib or "sod" in lib:
        return 1.0
    return round(min(5.0, max(0.4, 0.25 * min(w, h) + 0.3)), 2)


def estimate_height(f: kicad.Footprint) -> tuple[float, str]:
    """A body height before (or without) Read sizes from 3D models: the 3D
    model's name when it holds one (CP_Elec_10x10.5, ..._LxWxH), else
    part_height's estimate. The Board step and the air box's obstacles both
    use this, so they draw the same height."""
    from .airbox import _name_height
    paths = [m.get("path", "") if isinstance(m, dict) else str(m) for m in (getattr(f, "models", None) or [])]
    nh = _name_height(paths) if paths else None
    return (nh, "model name") if nh else (part_height(f), "estimate")


def board_json(b: kicad.Board):
    flat = lambda pts: [round(c, 4) for p in pts for c in p]   # noqa: E731
    cu, cu3, cu_nets = {}, {}, {}
    area = {}
    for z in b.zones + b.graphics:
        cu.setdefault(z.layer, []).append(flat(z.pts))
        cu_nets.setdefault(z.layer, []).append(z.net)
        o, hs = kicad.unfracture(z.pts)
        o = kicad.simplify_loop(o, 2e-3)
        hs = [kicad.simplify_loop(h, 2e-3) for h in hs]
        cu3.setdefault(z.layer, []).append(dict(o=flat(o), h=[flat(h) for h in hs if len(h) >= 3], n=z.net))
        area[z.layer] = area.get(z.layer, 0.0) + abs(kicad.poly_area(o)) - sum(abs(kicad.poly_area(h)) for h in hs)
    tracks = {}
    for t in b.tracks:
        tracks.setdefault(t[0], []).append([round(v, 4) for v in t[2:]] + [t[1]])      # x0 y0 x1 y1 w net
    fps = []
    for f in b.footprints:
        box = f.local_box()
        eh = estimate_height(f)
        fps.append(dict(ref=f.ref, value=f.value, lib=f.lib_id, side=f.side, x=f.x, y=f.y, angle=f.angle,
                        box=flat(f.box_board(box)), local_box=box, body_box=f.body_box(), body_from=f.body_from(), local_from=f.body_from("courtyard"),
                        height=eh[0], height_src=eh[1],
                        pads=[dict(layers=p.layers, pts=flat(q), drill=p.drill, net=p.net, num=p.number)
                              for p in f.pads for q in kicad.pad_polygons(p)]))
    W, H = b.size
    board_area = abs(kicad.poly_area(b.outline[0])) - sum(abs(kicad.poly_area(l)) for l in b.outline[1:])
    layer_stats = []
    for c in b.copper_layers():
        pads = sum(1 for f in b.footprints for p in f.pads if c in p.layers)
        layer_stats.append(dict(name=c, zone_area_mm2=round(area.get(c, 0.0), 2),
                                zone_fill_pct=round(100 * area.get(c, 0.0) / board_area, 1) if board_area else 0,
                                zones=len(cu.get(c, [])), tracks=len(tracks.get(c, [])), pads=pads))
    return dict(path=str(b.path), name=b.path.name, bbox=b.bbox, size=b.size, thickness=b.thickness,
                outline=[flat(l) for l in b.outline], board_area_mm2=round(board_area, 2),
                stackup=[dict(name=l.name, type=l.type, thickness=l.thickness, material=l.material,
                              thickness_file=l.file_thickness if l.file_thickness is not None else l.thickness)
                         for l in b.stackup],
                layer_z={k: [round(v[0], 5), round(v[1], 5)] for k, v in b.layer_z().items()},
                copper_layers=b.copper_layers(), layer_stats=layer_stats,
                zones=cu, zone_nets=cu_nets, zones3=cu3, tracks=tracks,
                vias=[[v.x, v.y, v.size, v.drill, v.layers[0], v.layers[1], v.net] for v in b.vias],
                # plated holes of the footprints (modelled like through vias): x, y, drill, ref, net
                holes=[[p.x, p.y, p.drill, f.ref, p.net] for f in b.footprints for p in f.pads
                       if p.type == "thru_hole" and p.drill > 0],
                footprints=fps, warnings=b.warnings, summary=kicad.summary(b))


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

    def start(self, stages, project_path, case):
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
        threading.Thread(target=self._run, args=(project_path, case), daemon=True).start()

    def _emit(self, line):
        if len(self.lines) == self.lines.maxlen:
            self.offset += 1
        self.lines.append(line)

    def _run(self, project_path, case):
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
            if case and self.stage in ("solve", "report", "blender-export", "vdb-export", "adapt", "readapt", "gridcheck",
                                       "coupling", "sweep", "report-pdf", "network", "airflow", "airflow-loop",
                                       "airflow-frozen"):
                cmd += ["--case", case]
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
        from . import sysmem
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
    from .voxel.case import FILE
    vox = out / case / FILE
    return [vox] if vox.exists() else sorted((out / case).rglob("case*.vtu"))


def get_case(proj, case):
    from . import results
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
    from .model import geometry_hash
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
        from .adapt import adapted_mesh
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
    from . import airbox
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


# ---------------------------------------------------------------- handler
class Handler(BaseHTTPRequestHandler):
    server_version = "kitherm"

    def log_message(self, fmt, *args):   # quiet
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, bytes):
            data = body
        else:
            try:
                data = json.dumps(body, allow_nan=False).encode()
            except ValueError:          # inf / NaN (an older results.json): JSON.parse rejects them
                from .airbox import finite
                data = json.dumps(finite(body)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if u.path.startswith("/api/"):
            return self._api("GET", u.path[5:], q, {})
        if u.path.startswith("/decks/") and u.path.endswith(".jpg"):   # a deck's preview picture
            did = u.path[len("/decks/"):].removesuffix(".jpg")
            d = next((x for x in deck_catalog() if x["id"] == did and x.get("thumb")), None)
            if d is None:
                return self._send(404, {"error": "not found"})
            if d.get("remote"):
                self.send_response(302)
                self.send_header("Location", f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/docs/deck_thumbs/{did}.jpg")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(200, (DECK_THUMBS / f"{did}.jpg").read_bytes(), "image/jpeg")
        if u.path.startswith("/decks/"):           # only files listed in docs/decks.json
            did = u.path[len("/decks/"):].removesuffix(".pdf")
            d = next((x for x in deck_catalog() if x["id"] == did and x["present"]), None)
            if d is None:
                return self._send(404, {"error": "not found"})
            if d.get("remote"):                    # an installed copy: the PDF on GitHub
                self.send_response(302)
                self.send_header("Location", deck_url_remote(d))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(200, (REPO / d["file"]).read_bytes(), "application/pdf")
        rel = u.path.lstrip("/") or "index.html"
        f = (WEB / rel).resolve()
        if WEB not in f.parents or not f.is_file():
            return self._send(404, {"error": "not found"})
        self._send(200, f.read_bytes(), mimetypes.guess_type(str(f))[0] or "application/octet-stream")

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._send(404, {"error": "not found"})
        if self.headers.get("Origin") not in (None, f"http://{self.headers.get('Host')}"):
            return self._send(403, {"error": "cross-origin request refused"})
        try:
            body = self._body()
        except ValueError:
            return self._send(400, {"error": "bad JSON"})
        self._api("POST", u.path[5:], {}, body)

    def _api(self, method, name, q, body):
        try:
            fn = getattr(self, f"api_{name}", None)
            if fn is None:
                return self._send(404, {"error": f"unknown API {name}"})
            res = fn(q, body)
            if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], (bytes, bytearray)):
                self._send(200, bytes(res[1]), res[0])           # (content type, bytes)
            else:
                self._send(200, res)
        except (FileNotFoundError, ValueError, KeyError, RuntimeError) as e:
            self._send(400, {"error": str(e)})
        except Exception as e:          # noqa: BLE001
            traceback.print_exc()
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    # ---- endpoints ------------------------------------------------------
    def api_env(self, q, body):
        return environment()

    def api_update(self, q, body):
        """Settings › Updates and the top bar. GET: is there a newer release
        (cached for a day; ?force=1 asks GitHub now) and the last update's
        outcome. POST {action: "install", project_path}: start the updater,
        then shut this server down; the updater installs the release and
        starts KiTherm again on the same port (update.py)."""
        from . import update
        if body.get("action") != "install":
            r = update.check(force=bool(q.get("force")))
            r["last"] = update.last_result(consume=bool(q.get("seen")))
            return r
        if JOB.running():
            raise RuntimeError("a mesh or solve is running: stop it or let it finish, then update")
        r = update.check()
        lt = r.get("latest") or {}
        if not r["newer"]:
            raise RuntimeError(f"KiTherm {r['current']} is already the latest release")
        pp = body.get("project_path") or None
        res = update.start(lt["tag"], relaunch=update.relaunch_command(pp, self.server.server_address[1]))
        threading.Timer(0.5, self.server.shutdown).start()     # after this answer has gone out
        print(f"Updating KiTherm to {lt['tag']}: this server stops, and KiTherm starts again when it is "
              f"installed (log: {res['log']})", flush=True)
        return res

    def api_settings(self, q, body):
        from . import elmer
        s = elmer.load_settings()
        for k in ("elmer_bin", "elmer_cmd", "gmsh_python", "kicad_cli", "sparta_path"):
            if k in body:
                s[k] = body[k].strip()
        if body.get("mesh_algo3d") in ("delaunay", "hxt"):      # Settings › Meshing
            s["mesh_algo3d"] = body["mesh_algo3d"]
        if "gmsh_threads" in body:                              # 0 or empty: every core
            try:
                s["gmsh_threads"] = max(0, min(1024, int(float(body["gmsh_threads"] or 0))))
            except (TypeError, ValueError):
                pass
        if body.get("memory_guard_action") in ("stop", "warn"):   # Settings › Memory guard
            s["memory_guard_action"] = body["memory_guard_action"]
        if body.get("solver_memory") in ("direct", "lowmem"):      # Settings › own solver: direct or low memory
            s["solver_memory"] = body["solver_memory"]
        if "memory_limit_pct" in body:
            try:
                s["memory_limit_pct"] = max(0.0, min(99.0, float(body["memory_limit_pct"])))
            except (TypeError, ValueError):
                pass
        if "model_dirs" in body:            # "NAME=/path" lines -> dict
            md = {}
            for line in str(body["model_dirs"]).splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip():
                        md[k.strip().strip("${}")] = v.strip()
            s["model_dirs"] = md
        if body.get("flow_engine") in ("elmer", "sparta"):      # who solves the airflow (airbox.FLOW_ENGINES)
            s["flow_engine"] = body["flow_engine"]
        if "update_check" in body:                              # Settings › Updates
            s["update_check"] = bool(body["update_check"])
        if isinstance(body.get("features"), dict):      # experimental UI features: known keys, booleans
            f = elmer.features(s)
            f.update({k: bool(v) for k, v in body["features"].items() if k in elmer.FEATURES})
            s["features"] = f
        elmer.save_settings(s)
        return environment()

    def api_fetch(self, q, body):
        """Settings > Tool locations > Fetch SPARTA: download the pinned wheel
        from PyPI into KiTherm's cache (only when none was found)."""
        from . import fetch, sparta_loader
        if body.get("kind") == "gmsh-nightly":          # Settings › Experimental › Gmsh nightly: fetch / update
            try:
                fetch.fetch_gmsh_nightly(log=lambda m: print(m, flush=True), force=bool(body.get("force")))
            except RuntimeError as e:
                return {"error": str(e)}
            return environment()
        if body.get("kind") != "sparta":
            return {"error": "only SPARTA can be fetched from here (Gmsh: kitherm setup)"}
        try:
            fetch.fetch("sparta", log=lambda m: print(m, flush=True))
        except RuntimeError as e:
            return {"error": str(e)}
        sparta_loader.search_again()
        fetch.forget("sparta")
        return environment()

    def api_browse(self, q, body):
        """Step 1's file dialog: the folders and boards / projects in a
        folder (with size and date), and the shortcut folders that exist."""
        p = Path(q.get("path") or self.server.start_dir).expanduser()
        try:
            p = p.resolve()
        except OSError:
            pass
        if p.is_file():
            p = p.parent
        if not p.is_dir():          # a typed path that isn't there: its nearest existing parent
            p = next((a for a in p.parents if a.is_dir()), Path.home())
        dirs, files, error = [], [], None
        try:
            for c in sorted(p.iterdir(), key=lambda x: x.name.lower()):
                if c.name.startswith("."):
                    continue
                try:
                    if c.is_dir():
                        dirs.append(c.name)
                    elif c.suffix == ".kicad_pcb" or c.name.endswith(".thermal.json"):
                        st = c.stat()
                        files.append(dict(name=c.name, size=st.st_size, mtime=st.st_mtime))
                except OSError:
                    continue
        except OSError as e:
            error = f"this folder can't be read ({e.strerror or e})"
        cur = Path(q.get("current") or self.server.start_dir).expanduser()
        return dict(path=str(p), parent=str(p.parent), sep=os.sep, dirs=dirs, files=files, error=error,
                    shortcuts=browse_shortcuts(cur))

    def api_open(self, q, body):
        path = Path(body["path"]).expanduser().resolve()
        if path.name.endswith(".thermal.json"):
            proj = P.load(path)
            bp = P.board_path(proj)
        elif path.suffix == ".kicad_pcb":
            bp = path
            pp = P.project_path_for(bp)
            if pp.exists():
                proj = P.load(pp)
            else:
                proj = P.default_project(bp)
                proj["_path"] = str(pp)
        else:
            raise ValueError("choose a .kicad_pcb or .thermal.json file")
        board = P.load_board(proj, bp)            # stack-up overrides applied
        # keep dielectric list in sync with the board
        dk = proj["materials"].setdefault("dielectric_k", {})
        for l in board.stackup:
            if l.type == "dielectric":
                dk.setdefault(l.name, 0.3)
        return dict(project=proj, project_path=proj["_path"], saved=Path(proj["_path"]).exists(),
                    board=board_json(board), board_stamp=P.board_stamp(proj), presets=P.SOURCE_PRESETS, materials=P.MATERIALS, material_groups=P.MATERIAL_GROUPS,
                    surfaces=P.SURFACES, mesh=mesh_state(proj))

    def api_save(self, q, body):
        proj = body["project"]
        proj["_path"] = body["project_path"]
        P.save(proj, proj["_path"])
        return dict(saved=True, errors=P.validate(proj), mesh=mesh_state(proj))

    def api_validate(self, q, body):
        proj = body["project"]
        proj["_path"] = body["project_path"]
        return dict(errors=P.validate(proj), mesh=mesh_state(proj))

    def api_run(self, q, body):
        proj = body["project"]
        proj["_path"] = body["project_path"]
        P.save(proj, proj["_path"])
        stage = body.get("stage", "all")
        if stage not in ("parts", "blender", "vdb"):
            errs = P.validate(proj)
            if errs:
                raise ValueError("Fix these first:\n" + "\n".join(errs))
        ms_ = mesh_state(proj)
        air_ = ms_.get("air") or {}
        board_mesh = [] if ms_.get("fresh") else ["build"]
        air_mesh = ["airflow-mesh"] if air_.get("needed") and not (ms_.get("fresh") and air_.get("exists")) else []
        stages = {"parts": ["parts"], "blender": ["blender-export"], "vdb": ["vdb-export"],
                  "mesh": ["build"] + (["airflow-mesh"] if air_.get("needed") else []), "solve": ["solve", "report"],
                  "readapt": ["readapt", "report"], "gridcheck": ["gridcheck", "report"],
                  "coupling": ["coupling"], "sweep": ["sweep"], "report-pdf": ["report-pdf"],
                  "vias": ["vias"], "vias-all": ["vias-all"],
                  "all": (["solve", "report"] if mesh_state(proj)["fresh"] else ["build", "solve", "report"])}[stage]
        if P.method(proj) == "voxel":         # the voxel method: no mesh; the grid is built with each solve
            if stage == "mesh":
                raise ValueError("A voxel project has no mesh to build: the grid is made when it solves")
            if stage == "gridcheck":          # Voxel grid step: is this cell size fine enough? (voxel.refine.check)
                JOB.start(["gridcheck", "report"], proj["_path"], body.get("case") or proj.get("case"))
                return dict(started=["gridcheck", "report"])
            if stage in ("all", "solve"):
                sv_ = proj.get("solver") or {}
                st_ = ((sv_.get("study") or {}).get("type")) or "general"
                # the grid check (finer grids until Tmax settles) solves the case itself, pass by pass
                first = ["adapt"] if st_ == "general" and (sv_.get("adapt") or {}).get("enabled") else ["solve"]
                stages = first + ["report"] + ([st_] if st_ in ("coupling", "network", "sweep") else [])
                JOB.start(stages, proj["_path"], body.get("case") or proj.get("case"))
                return dict(started=stages)
        if stage == "gridcheck":
            raise ValueError("The grid check of one cell size is for the voxel method (Board › Method)")
        study = (((proj.get("solver") or {}).get("study") or {}).get("type")) or "general"
        af = proj.get("airflow") or {}
        method = af.get("method") or "simulation"
        if stage in ("all", "solve") and af.get("enabled") and method == "frozen":
            JOB.start(["airflow-frozen", "report"], proj["_path"], body.get("case") or proj.get("case"))
            return dict(started=["airflow-frozen", "report"])
        if stage in ("all", "solve") and af.get("enabled") and method == "simulation":
            # forced air: the board <-> air loop builds a stale mesh itself,
            # solves the board, then board and air in turn (validate allows
            # the general study only)
            st_ = (board_mesh + air_mesh if stage == "all" else []) + ["airflow-loop", "report"]
            JOB.start(st_, proj["_path"], body.get("case") or proj.get("case"))
            return dict(started=st_)
        if stage in ("all", "solve") and study == "general" and ((proj.get("solver") or {}).get("adapt") or {}).get("enabled"):
            stages = ["adapt", "report"]          # meshes and solves itself, pass by pass
        if stage in ("all", "solve") and study in ("coupling", "network", "sweep"):
            stages = stages + [study]             # after the case itself (its reference and check)
        JOB.start(stages, proj["_path"], body.get("case") or proj.get("case"))
        return dict(started=stages)

    def api_airbox(self, q, body):
        """The air box for the Forced-air card and the 3D preview (no
        meshing): the box, board and part boxes in model mm (the mesh
        preview's frame), the flow axis and sign, the inlet speed."""
        from . import airbox
        if body.get("project"):                  # the unsaved project from the page
            proj = dict(body["project"], _path=body["project_path"])
        else:
            proj = P.load(q["project"])
        if proj.get("method") == "voxel":       # no mesh: the box from the board (voxel.air.box_info)
            from .voxel import air as VA
            try:
                return VA.box_info(proj)
            except Exception as e:      # noqa: BLE001 - no board file, etc.
                return dict(box=None, errors=[str(e)], note="no board to size it from", obstacles=[], method="voxel")
        mf = P.output_dir(proj) / "model.json"
        m = json.loads(mf.read_text()) if mf.exists() else {}
        st = airbox.settings(proj, m if m.get("outline") else None)
        errs = airbox.validate(st)
        if not m.get("outline"):
            # no mesh yet: no box to draw, but the parts in the air's way are
            # known from the board, so the card can list them already
            obs = []
            if st.get("enabled") and st.get("method") in ("simulation", "frozen", None):
                try:
                    obs = airbox.obstacle_list(proj, st)
                except Exception:      # noqa: BLE001 - no board file, etc.: no list
                    obs = []
            return dict(box=None, errors=errs, note="build the mesh (step 5) to see the air box", obstacles=obs,
                        method=st.get("method"))
        boxes = airbox.part_boxes(m)
        box, bbx, L, W = airbox.domain(m, st, boxes)
        ax, sg = airbox.flow_axis(st)
        try:                                     # the speed, unless it is itself what is wrong
            U = airbox.inlet_speed(st, box) if (st.get("cfm") or float(st.get("speed_m_s") or 0) > 0) else None
        except (TypeError, ValueError):
            U = None
        o = 1 - ax
        area = (box[o + 3] - box[o]) * (box[5] - box[2]) * 1e-6
        extra = dict(method=st.get("method"), frozen_case=st.get("frozen_case"))
        try:
            extra["textbook"] = airbox.textbook_h(m, st) if U is not None else None
            extra["tall"] = airbox.tall_parts(m, st) if U else []
            extra["Ri_30K"] = airbox.richardson_est(m, st) if U is not None else None
            key = airbox.mesh_key(m, st)
            extra["saved"] = [r for r in airbox.frozen_sources(P.output_dir(proj), key)
                              if U is not None and abs(float(r["U"]) - U) <= 1e-6 * max(U, 1e-9)]
        except Exception as e:      # noqa: BLE001 - advice only
            extra.setdefault("tall", [])
            extra["check_error"] = str(e)
        extra["obstacles"] = st.get("_obstacles") or []
        extra["frame"] = m.get("frame")             # model mm -> board mm (the results view)
        return dict(**extra, box=list(box), board=list(bbx), thickness=float(m["thickness"]), L=L, W=W,
                    parts=[dict(ref=b["ref"], box=list(b["box"])) for b in boxes], axis=ax, sign=sg,
                    inlet=st["inlet"], speed_m_s=U, inlet_area_m2=area,
                    volume_flow_m3_s=(U * area if U else None), walls=st["walls"], T_in_C=st["T_in"],
                    fresh=mesh_state(proj).get("fresh", False), errors=errs)

    _AIR3D = {}

    def api_air3d(self, q, body):
        """Forced-air views (airview.py): field "shell" (the air mesh's
        surfaces) or "mesh" (a cut through it) for the Mesh step, from the
        current air mesh; "T" or "speed" on a section of a solved case's air
        for Results."""
        from . import airview
        proj = P.load(q["project"])
        out = P.output_dir(proj)
        field = q.get("field", "T")
        frame = "board" if q.get("frame") == "board" else "model"
        if field not in ("shell", "mesh") and (out / P.safe(q["case"]) / "air.npz").exists():
            # the voxel method's air: a section of the grid (kitherm.voxel.case.VoxelCase.air_payload)
            c = get_case(proj, P.safe(q["case"]))
            src = c.air_file
            ck = (str(src), src.stat().st_mtime, field, q.get("plane", "along"), q.get("pos", ""), frame)
            if ck not in self._AIR3D:
                if len(self._AIR3D) > 40:
                    self._AIR3D.pop(next(iter(self._AIR3D)))
                self._AIR3D[ck] = c.air_payload(q.get("plane", "along"), q.get("pos"), "speed" if field == "speed" else "T",
                                                frame)
            return ("application/octet-stream", self._AIR3D[ck])
        model = json.loads((out / "model.json").read_text())
        if field in ("shell", "mesh"):
            st = air_state(proj, model)
            if not st.get("exists"):
                raise FileNotFoundError("no air mesh yet: build the mesh (Mesh step) with the airflow simulation on")
            src = out / "air" / st["key"] / "mesh.npz"
        else:
            src = out / P.safe(q["case"]) / "air_field.npz"
            if not src.exists():
                raise FileNotFoundError("no air field for this case: it was not run with the airflow simulation")
        ck = (str(src), src.stat().st_mtime, field, q.get("plane", "along"), q.get("pos", ""), frame)
        if ck not in self._AIR3D:
            if len(self._AIR3D) > 40:
                self._AIR3D.pop(next(iter(self._AIR3D)))
            if field == "shell":
                data = airview.shell_payload(out, st["key"], model, frame)
            elif field == "mesh":
                data = airview.mesh_payload(out, st["key"], model, q.get("plane", "along"), q.get("pos"), frame)
            else:
                data = airview.field_payload(out, P.safe(q["case"]), model, q.get("plane", "along"), q.get("pos"),
                                             "speed" if field == "speed" else "T", frame)
            self._AIR3D[ck] = data
        return ("application/octet-stream", self._AIR3D[ck])

    def api_mesh_png(self, q, body):
        from .preview import MeshPreview
        proj = P.load(q["project"])
        out = P.output_dir(proj)
        if not mesh_state(proj).get("exists"):
            raise FileNotFoundError("no mesh yet: build it in step 6 (Mesh)")
        mp = MeshPreview(out)
        kind = q.get("kind", "top")
        vias = q.get("vias", "1") != "0"
        if kind in ("top", "bottom"):
            f, meta = mp.surface(kind, vias=vias)
        elif kind == "layer":
            f, meta = mp.layer(q["name"], vias=vias)
        elif kind == "levels":            # the stack-up the 3D stack needs
            return dict(levels=mp.info["levels"], thickness=mp.info["thickness"])
        else:
            f, meta = mp.section(q.get("axis", "x"), float(q["pos"]) if q.get("pos") else None,
                                 float(q.get("zscale") or 0), vias=vias)
        if q.get("meta"):
            return meta
        return ("image/png", f.read_bytes())

    DOCS = {"INSTALL": "docs/INSTALL.md"}

    def api_doc(self, q, body):
        """One of the packaged documents, by name (nothing else is served)."""
        rel = self.DOCS.get(q.get("name", ""))
        if rel is None:
            raise KeyError(f"unknown document {q.get('name')!r}")
        return dict(name=q["name"], text=(Path(__file__).resolve().parent / rel).read_text(encoding="utf-8"))

    def api_mesh3d(self, q, body):
        from .preview import MeshPreview
        proj = P.load(q["project"])
        if not mesh_state(proj).get("exists"):
            raise FileNotFoundError("no mesh yet: build it in step 6 (Mesh)")
        return ("application/octet-stream", MeshPreview(P.output_dir(proj)).shells())

    def api_view3d(self, q, body):
        proj = P.load(q["project"])
        field = "h" if q.get("field") == "h" else "T"
        return ("application/octet-stream", get_case(proj, q["case"]).surface3d(field=field))

    def api_disk(self, q, body):
        from . import cleanup
        proj = P.load(q["project"])
        lst = cleanup.items(proj)
        return dict(items=lst, total=sum(i["size"] for i in lst), output=str(P.output_dir(proj)))

    def api_clean(self, q, body):
        from . import cleanup
        if JOB.running():
            raise RuntimeError("a job is running; wait for it to finish")
        proj = P.load(body["project_path"])
        r = cleanup.clean(proj, ids=body.get("ids"), everything=bool(body.get("everything")))
        CASES.clear()
        return dict(r, mesh=mesh_state(proj))

    def api_parts(self, q, body):
        from . import models3d
        proj = P.load(q["project"])
        r = models3d.load_parts(proj)
        r["vars"] = {k: v for k, v in models3d.path_vars(P.board_path(proj).parent).items() if k != "KIPRJMOD"}
        return r

    def api_part_info(self, q, body):
        """Solids of a heat source's STEP model (read with Gmsh in a separate
        process the first time; cached after that)."""
        from . import parts3d
        proj = P.load(q["project"])
        ref = q["ref"]
        file_ = q.get("file")
        split = json.loads(q["split"]) if q.get("split") else None
        try:
            return parts3d.part_info(proj, ref, file_, split, cached_only=True)
        except parts3d.NeedsInspect:
            pass
        cmd = [sys.executable, "-m", "kitherm", "part-inspect", proj["_path"], ref]
        if file_ is not None:
            cmd += ["--file", file_]
        if split is not None:
            cmd += ["--split", json.dumps(split)]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(PKG_PARENT) + os.pathsep + env.get("PYTHONPATH", "")
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=600)
        if r.returncode != 0:
            tail = (r.stderr or r.stdout).strip().splitlines()[-3:]
            if tail and not tail[-1].startswith(("Traceback", " ")) and "Error" not in tail[-1].split(":")[0]:
                tail = tail[-1:]        # a message for the user (part-inspect prints only that)
            raise RuntimeError(f"reading the 3D model of {ref} failed: " + " ".join(tail))
        return json.loads(r.stdout.strip().splitlines()[-1])

    def api_part_mesh(self, q, body):
        from . import parts3d
        name = q.get("cache", "")
        if not name.isalnum():
            raise ValueError("bad cache name")
        info = json.loads((parts3d.CACHE / f"{name}.json").read_text())
        return ("application/octet-stream", parts3d.mesh_blob(info))

    def api_nets(self, q, body):
        """Copper nets of the board with their statistics, and the nets the
        heat sources touch (all their pads / only their large pads)."""
        proj = body["project"]
        proj["_path"] = body["project_path"]
        board = P.load_board(proj)
        return dict(stats=kicad.net_stats(board), **P.source_nets(proj, board))

    def api_decks(self, q, body):
        """Case studies: the PDF slide decks (docs/decks.json)."""
        return dict(decks=deck_catalog())

    def api_mask(self, q, body):
        """Solder-mask openings of the board (board mm), mask thickness from the
        stack-up and the finish presets (kitherm/mask.py)."""
        from . import mask as M
        proj = body["project"]
        proj["_path"] = body["project_path"]
        op = M.openings(P.board_path(proj))
        area = {s: round(sum(abs(kicad.poly_area(p)) for p in op[s]), 2) for s in ("F", "B")}
        return dict(F=op["F"], B=op["B"], t=op["t"], count=op["count"], area_mm2=area,
                    finishes={k: dict(label=v[0], emissivity=v[1]) for k, v in M.FINISHES.items()},
                    mask_k=M.MASK_K, mask_t=M.MASK_T)

    def api_via_types(self, q, body):
        """Via types of the design with the model each gets (materials.via_model)
        and, if already computed, its 2D-cell conductivity."""
        from . import via_cell
        proj = body["project"]
        proj["_path"] = body["project_path"]
        return dict(types=via_cell.table(proj))

    def api_voxel_grid(self, q, body):
        """The voxel grid of the project as it is in the browser (Grid step):
        {project, project_path} -> grid lines, levels, parts and sizes (and the grid's key);
        with plane {ax: x|y|z, index} (and key: the grid on show) -> the cell classes on that
        plane, or {stale} if the project or board file changed since; with stamp: 1 -> the key
        the grid would have now and the board file's stamp, no grid made (the step checks this
        while it is on show, so a board saved again in KiCad shows at once)."""
        from .voxel import gridview
        proj = body["project"]
        proj["_path"] = body["project_path"]
        if body.get("stamp"):
            return gridview.stamp(proj)
        pl = body.get("plane")
        if pl:
            return gridview.plane(proj, pl["ax"], int(pl["index"]), body.get("key"))
        return gridview.describe(proj)

    def api_board(self, q, body):
        """The board again, as api_open gives it (for the project as it is in the browser):
        after the .kicad_pcb was saved again in KiCad."""
        proj = body["project"]
        proj["_path"] = body["project_path"]
        return dict(board=board_json(P.load_board(proj)), board_stamp=P.board_stamp(proj))

    def api_mesh_auto(self, q, body):
        """Suggested element sizes for the project as it is in the browser."""
        proj = body["project"]
        proj["_path"] = body["project_path"]
        return P.auto_mesh(proj, P.load_board(proj))

    def api_job(self, q, body):
        return JOB.status(int(q.get("since", 0)))

    def api_stop(self, q, body):
        JOB.stop()
        return JOB.status()

    def api_mesh(self, q, body):
        return mesh_state(P.load(q["project"]))

    def api_cases(self, q, body):
        from . import results
        proj = P.load(q["project"])
        return dict(cases=results.list_cases(P.output_dir(proj)), mesh=mesh_state(proj))

    def api_result(self, q, body):
        proj = P.load(q["project"])
        out = P.output_dir(proj)
        f = out / q["case"] / "results.json"
        r = json.loads(f.read_text()) if f.exists() else get_case(proj, q["case"]).analyse()
        # which solve these results are from: the browser keys its cached 3D
        # surface on it, so re-running a case under the same name refreshes it
        vtus = _result_files(out, q["case"])
        r["stamp"] = vtus[-1].stat().st_mtime if vtus else None
        af = out / q["case"] / "air_field.npz"
        if not af.exists() and (out / q["case"] / "air.npz").exists():
            af = out / q["case"] / "air.npz"   # the voxel method's air (kitherm.voxel.air)
        r["air_view"] = af.exists()            # Results › 3D can show the air
        if af.exists():
            r["stamp"] = max(r["stamp"] or 0, af.stat().st_mtime)
            if (r.get("airflow") or {}).get("method") == "voxel":   # the parts and obstacles of that solve
                a_ = r["airflow"]
                r["air_obstacles"] = a_.get("obstacles") or []
                r["air_parts"] = dict(parts=a_.get("parts") or [], frame=a_.get("frame"), axis=a_.get("axis"))
            mf = out / "air" / str((r.get("airflow") or {}).get("key") or "-") / "meta.json"
            try:                               # the obstacles this air was solved with (not today's)
                r["air_obstacles"] = json.loads(mf.read_text()).get("obstacles") or []
            except (OSError, ValueError):
                pass
        return r

    # ---- analyses (Results step > Analysis); the long ones run as jobs
    def api_analysis(self, q, body):
        from . import analysis, report
        proj = P.load(body["project_path"])
        case = P.safe(body.get("case") or proj.get("case") or "baseline")
        kind = body.get("kind")
        if kind == "load":
            r = analysis.load(proj, case)
            rp = P.output_dir(proj) / case / "report" / "report.json"
            if rp.exists():
                r["report"] = json.loads(rp.read_text())
            return dict(results=r, sweep_params=analysis.sweep_params(proj), matplotlib=report.available(),
                        cases=[c["case"] for c in __import__("kitherm.results", fromlist=["x"]).list_cases(
                            P.output_dir(proj)) if c["solved"]])
        if kind == "whatif":
            return analysis.whatif(proj, case, body.get("powers") or {})
        if kind == "profile":
            return analysis.profile(proj, case, body.get("lines") or [])
        if kind == "components":
            return analysis.components(proj, case)
        if kind == "compare":
            return analysis.compare(proj, case, P.safe(body["other"]))
        if kind == "heatpaths":
            return analysis.heatpaths(proj, case)
        raise ValueError(f"unknown analysis {kind}")

    def api_analysis_start(self, q, body):
        """The PNG / PDF report as a background job (log in the panel). The
        studies that solve again (coupling, network, sweep) run from the Solve
        step (api_run, solver.study)."""
        proj = P.load(body["project_path"])
        case = P.safe(body.get("case") or proj.get("case") or "baseline")
        kind = body.get("kind")
        if kind != "report-pdf":
            raise ValueError(f"{kind} runs from the Solve step (What to run)")
        if kind == "report-pdf":
            from . import report
            if not report.available():
                raise RuntimeError("the report needs matplotlib, which is not installed for this Python. "
                                   f"Install it with:  {sys.executable} -m pip install matplotlib")
        JOB.start([kind], body["project_path"], case)
        return dict(started=[kind])

    def api_sweep_params(self, q, body):
        from . import analysis
        # the page sends its project (reading the file could catch it mid-save)
        proj = body.get("project") if body and body.get("project") else P.load(q["project"])
        return dict(params=analysis.sweep_params(proj))

    def api_report_file(self, q, body):
        proj = P.load(q["project"])
        d = (P.output_dir(proj) / P.safe(q["case"]) / "report").resolve()
        f = (d / q["name"]).resolve()
        if f.parent != d or not f.is_file() or f.suffix not in (".png", ".pdf"):
            raise FileNotFoundError("no such report file")
        return ("application/pdf" if f.suffix == ".pdf" else "image/png", f.read_bytes())

    def api_view(self, q, body):
        proj = P.load(q["project"])
        c = get_case(proj, q["case"])
        kind = q.get("kind", "top")
        if kind in ("top", "bottom"):
            return c.surface_view(kind)
        return c.slice_view(q.get("axis", "x"), float(q["pos"]) if q.get("pos") else None)


def serve(path=None, port=8765, open_browser=True):
    start = Path(path).expanduser().resolve() if path else Path.cwd()
    srv = None
    for p in range(port, port + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    if srv is None:
        sys.exit(f"no free port in {port}..{port + 19}")
    srv.start_dir = str(start.parent if start.is_file() else start)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if path and start.is_file():
        url += "?open=" + urllib.parse.quote(str(start))
    print(f"KiTherm UI at {url}  (Ctrl+C to stop)", flush=True)
    try:                         # SPARTA comes with KiTherm: fetched now if it's not on this computer
        from . import fetch
        fetch.ensure_in_background("sparta")
    except Exception as e:          # noqa: BLE001  (the solver falls back to SciPy)
        print(f"SPARTA: {e}", flush=True)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        JOB.stop()
        srv.server_close()
