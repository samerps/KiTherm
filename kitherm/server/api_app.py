"""Endpoints of the app itself: environment, settings, updates, files,
projects, documents, disk use, decks.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from .. import project as P
from .boards import board_json
from .decks import deck_catalog
from .env import browse_shortcuts, environment
from .jobs import CASES, JOB, mesh_state


# ---------------------------------------------------------------- handler
class AppApi:
    """The app's own endpoints: environment, settings, updates, files and
    folders, projects, packaged documents, disk use, the deck catalogue."""

    # ---- endpoints ------------------------------------------------------
    def api_env(self, q, body):
        return environment()

    def api_update(self, q, body):
        """Settings › Updates and the top bar. GET: is there a newer release
        (cached for a day; ?force=1 asks GitHub now) and the last update's
        outcome. POST {action: "install", project_path}: start the updater,
        then shut this server down; the updater installs the release and
        starts KiTherm again on the same port (update.py)."""
        from .. import update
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
        from .. import settings as cfg
        s = cfg.load_settings()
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
            f = cfg.features(s)
            f.update({k: bool(v) for k, v in body["features"].items() if k in cfg.FEATURES})
            s["features"] = f
        cfg.save_settings(s)
        return environment()

    def api_fetch(self, q, body):
        """Settings > Tool locations > Fetch SPARTA: download the pinned wheel
        from PyPI into KiTherm's cache (only when none was found)."""
        from .. import fetch, sparta_loader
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

    DOCS = {"INSTALL": "docs/INSTALL.md"}

    def api_doc(self, q, body):
        """One of the packaged documents, by name (nothing else is served)."""
        rel = self.DOCS.get(q.get("name", ""))
        if rel is None:
            raise KeyError(f"unknown document {q.get('name')!r}")
        return dict(name=q["name"], text=(Path(__file__).resolve().parents[1] / rel).read_text(encoding="utf-8"))   # kitherm/<rel>

    def api_disk(self, q, body):
        from .. import cleanup
        proj = P.load(q["project"])
        lst = cleanup.items(proj)
        return dict(items=lst, total=sum(i["size"] for i in lst), output=str(P.output_dir(proj)))

    def api_clean(self, q, body):
        from .. import cleanup
        if JOB.running():
            raise RuntimeError("a job is running; wait for it to finish")
        proj = P.load(body["project_path"])
        r = cleanup.clean(proj, ids=body.get("ids"), everything=bool(body.get("everything")))
        CASES.clear()
        return dict(r, mesh=mesh_state(proj))

    def api_decks(self, q, body):
        """Case studies: the PDF slide decks (docs/decks.json)."""
        return dict(decks=deck_catalog())
