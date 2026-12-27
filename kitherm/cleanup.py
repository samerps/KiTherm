"""Free disk space taken by a project's simulation files.

Everything lives in the project's output folder (thermal_sim/). The small
files that hold the results (results.json, case.json, model.json,
parts.json) are always kept, so the tables in the UI stay. The large files
can be rebuilt by meshing / solving again:

  per case      result VTU (needed for the temperature maps and the 3D view)
                Elmer mesh files linked or copied into the case
  shared        model.msh (needed for previews and results views)
                elmer_mesh/ (model.msh in Elmer's format; made again on the next solve)
                mesh.npz (model.msh as one binary file for the own solver; made again)
                geometry.brep / .json (merged geometry cache; made again on the next build)
                preview/, blender/ (images and exports; made again on request)

Only paths inside the output folder are ever deleted; symbolic links are
removed, never followed.

    python -m kitherm clean project.thermal.json          # safe items
    python -m kitherm clean project.thermal.json --all    # whole thermal_sim/
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import project as P


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _files(paths, root):
    """Regular files below the given paths (no link following), inside root."""
    for p in paths:
        if p.is_symlink() or p.is_file():
            if _inside(p.parent, root):
                yield p
        elif p.is_dir():
            for dirpath, dirnames, filenames in os.walk(p, followlinks=False):
                for f in filenames:
                    q = Path(dirpath) / f
                    if _inside(q.parent, root):
                        yield q


def _size(files, seen):
    """Bytes freed if these files go: each inode counted once, and only if no
    other link to it remains outside the selection (counted after the fact)."""
    total = 0
    for f in files:
        try:
            st = f.lstat()
        except OSError:
            continue
        key = (st.st_dev, st.st_ino)
        if key in seen:
            continue
        seen.add(key)
        total += st.st_size
    return total


def items(proj: dict) -> list[dict]:
    out = P.output_dir(proj)
    if not out.exists():
        return []
    res = []
    seen = set()

    def add(id_, paths, label, needed_for="", safe=True):
        paths = [p for p in paths if p.exists() or p.is_symlink()]
        if not paths:
            return
        files = list(_files(paths, out))
        res.append(dict(id=id_, label=label, needed_for=needed_for, safe=safe,
                        size=_size(files, seen), paths=[str(p.relative_to(out)) for p in paths]))

    for case in sorted(d for d in out.iterdir() if (d / "case.json").exists() and not d.name.startswith("_")):
        mesh = case / "mesh"
        add(f"case:{case.name}:mesh", [p for p in mesh.glob("*") if not p.name.startswith("case")] if mesh.exists() else [],
            f"{case.name}: Elmer mesh files", "nothing after the solve (made again when re-solving)")
        add(f"case:{case.name}:vtu", list(mesh.glob("case*.vtu")) + list(mesh.glob("case*.pvd")) if mesh.exists() else [],
            f"{case.name}: result field (VTU)", "temperature maps, sections and the 3D results view", safe=False)
        add(f"case:{case.name}:report", [case / "report"], f"{case.name}: report (PNG / PDF)",
            "nothing (exported again on request)")
    # working cases the analyses left behind (normally removed as they go)
    add("analysis_tmp", sorted(d for d in out.iterdir() if d.is_dir() and d.name.startswith("_")),
        "Leftover analysis working cases", "nothing")
    add("elmer_mesh", [out / "elmer_mesh"], "Elmer-format mesh (shared)", "nothing (made again on the next solve)")
    add("mesh_npz", [out / "mesh.npz"], "Binary mesh for the own solver (shared)", "nothing (made again on the next solve)")
    add("current", [out / "current"], "Copper of the nets with a current (KiCad export) and the last copper check",
        "nothing (made again on the next Check copper)")
    add("preview", [out / "preview"], "Mesh preview images", "nothing (painted again on request)")
    add("blender", [out / "blender"], "Blender export", "nothing (exported again on request)")
    add("geometry", [out / "geometry.brep", out / "geometry.json"], "Merged geometry cache",
        "re-meshing at new sizes without rebuilding the board (made again on the next mesh build)")
    add("model_msh", [out / "model.msh"], "Gmsh mesh (model.msh)",
        "mesh previews, results views and solving new cases (rebuild the mesh)", safe=False)
    return res


def clean(proj: dict, ids: list[str] | None = None, everything: bool = False) -> dict:
    """Delete the chosen items (default: the safe ones). Returns bytes freed."""
    out = P.output_dir(proj)
    if not out.exists():
        return dict(freed=0, removed=[])
    if everything:
        freed = _size(list(_files([out], out)), set())
        shutil.rmtree(out)
        return dict(freed=freed, removed=[str(out)])
    lst = items(proj)
    chosen = [i for i in lst if (i["id"] in ids if ids is not None else i["safe"])]
    freed, removed = 0, []
    for it in chosen:
        for rel in it["paths"]:
            p = out / rel
            if not _inside(p if p.is_symlink() else p, out):
                continue                         # never outside thermal_sim/
            if p.is_symlink() or p.is_file():
                p.unlink()
            elif p.is_dir():
                shutil.rmtree(p)
            removed.append(rel)
        freed += it["size"]
    return dict(freed=freed, removed=removed)
