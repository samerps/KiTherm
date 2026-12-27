"""Endpoints that run and read cases: jobs, results, analyses, reports."""
from __future__ import annotations

import json
import sys

from .. import project as P
from .jobs import get_case, JOB, mesh_state, _result_files


class RunApi:
    """Running and reading cases: jobs (build, solve, mesh), cases, results,
    analyses and sweeps, reports, result views."""
    _COPPER = (None, None)      # (key, fields): the copper pictures shown last (api_copper_view)

    def api_run(self, q, body):
        proj = body["project"]
        proj["_path"] = body["project_path"]
        P.save(proj, proj["_path"])
        stage = body.get("stage", "all")
        if stage == "current":                # Heat sources > Current in copper > Check copper (current/view.py)
            JOB.start(["current"], proj["_path"], None, ["--save", "--temp", f"{float(body.get('T', 20)):g}"])
            return dict(started=["current"])
        if stage not in ("parts", "blender"):
            errs = P.validate(proj)
            if errs:
                raise ValueError("Fix these first:\n" + "\n".join(errs))
        ms_ = mesh_state(proj)
        air_ = ms_.get("air") or {}
        board_mesh = [] if ms_.get("fresh") else ["build"]
        air_mesh = ["airflow-mesh"] if air_.get("needed") and not (ms_.get("fresh") and air_.get("exists")) else []
        stages = {"parts": ["parts"], "blender": ["blender-export"],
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
        from .. import results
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
        from ..current import view
        r["copper_view"] = (out / q["case"] / view.FILE).exists()     # current density and voltage per layer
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
        from .. import analysis, report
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
            from .. import report
            if not report.available():
                raise RuntimeError("the report needs matplotlib, which is not installed for this Python. "
                                   f"Install it with:  {sys.executable} -m pip install matplotlib")
        JOB.start([kind], body["project_path"], case)
        return dict(started=[kind])

    def api_sweep_params(self, q, body):
        from .. import analysis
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

    def api_current(self, q, body):
        """Heat sources > Current in copper: the last Check copper (None: none
        yet; fresh: the project is still as it was) and what is wrong with the
        currents as they are in the browser."""
        from ..current import spec, view
        proj = body["project"]
        proj["_path"] = body["project_path"]
        return dict(check=view.last_check(proj), problems=spec.validate(proj, P.load_board(proj)))

    def api_copper_view(self, q, body):
        """Current density and voltage of one copper layer (view.payload), of
        a solved case or, without a case, of the last Check copper."""
        from ..current import view
        proj = P.load(q["project"])
        f = P.output_dir(proj) / P.safe(q["case"]) / view.FILE if q.get("case") else view.check_files(proj)[1]
        if not f.exists():
            raise FileNotFoundError("no current density here: solve the case (or press Check copper) first")
        key = (str(f), f.stat().st_mtime_ns)
        have = RunApi._COPPER
        if have[0] != key:
            have = RunApi._COPPER = (key, view.load(f))
        return ("application/octet-stream", view.payload(have[1], q.get("layer")))

    def api_view(self, q, body):
        proj = P.load(q["project"])
        c = get_case(proj, q["case"])
        kind = q.get("kind", "top")
        if kind in ("top", "bottom"):
            return c.surface_view(kind)
        return c.slice_view(q.get("axis", "x"), float(q["pos"]) if q.get("pos") else None)
