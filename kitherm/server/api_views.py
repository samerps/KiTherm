"""Endpoints for the steps' views: board, nets, part models, air box, mesh
previews, 3D views, solder mask, via types, voxel grid.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

from .. import kicad, project as P
from .boards import board_json
from .jobs import air_state, get_case, mesh_state
from .paths import PKG_PARENT


class ViewApi:
    """The board and its parts as the steps show them: the board, nets, part
    models, the air box, mesh previews and 3D views, the solder mask, via
    types, the voxel grid."""

    def api_airbox(self, q, body):
        """The air box for the Forced-air card and the 3D preview (no
        meshing): the box, board and part boxes in model mm (the mesh
        preview's frame), the flow axis and sign, the inlet speed."""
        from .. import airbox
        if body.get("project"):                  # the unsaved project from the page
            proj = dict(body["project"], _path=body["project_path"])
        else:
            proj = P.load(q["project"])
        if proj.get("method") == "voxel":       # no mesh: the box from the board (voxel.air.box_info)
            from ..voxel import air as VA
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
        from .. import airview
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
        from ..preview import MeshPreview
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

    def api_mesh3d(self, q, body):
        from ..preview import MeshPreview
        proj = P.load(q["project"])
        if not mesh_state(proj).get("exists"):
            raise FileNotFoundError("no mesh yet: build it in step 6 (Mesh)")
        return ("application/octet-stream", MeshPreview(P.output_dir(proj)).shells())

    def api_view3d(self, q, body):
        proj = P.load(q["project"])
        field = "h" if q.get("field") == "h" else "T"
        return ("application/octet-stream", get_case(proj, q["case"]).surface3d(field=field))

    def api_parts(self, q, body):
        from .. import models3d
        proj = P.load(q["project"])
        r = models3d.load_parts(proj)
        r["vars"] = {k: v for k, v in models3d.path_vars(P.board_path(proj).parent).items() if k != "KIPRJMOD"}
        return r

    def api_part_info(self, q, body):
        """Solids of a heat source's STEP model (read with Gmsh in a separate
        process the first time; cached after that)."""
        from .. import parts3d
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
        from .. import parts3d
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

    def api_mask(self, q, body):
        """Solder-mask openings of the board (board mm), mask thickness from the
        stack-up and the finish presets (kitherm/mask.py)."""
        from .. import mask as M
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
        from .. import via_cell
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
        from ..voxel import gridview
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
