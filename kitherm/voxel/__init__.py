"""The voxel method: a project solved on a rectilinear grid on the GPU, without Gmsh.

The second way to solve a KiTherm project, alongside the mesh method (Gmsh +
Elmer or SPARTA). A project picks it with ``"method": "voxel"`` (or
``kitherm run --method voxel``); the mesh method stays the default.

How it works (case_studies/voxel_gpu has the study behind it):

    raster.py     the board (KiTherm's own reader), vias, parts and their STEP
                  models onto a grid whose z planes follow the stack-up;
                  per-cell conductivities, sub-row copper conductances
    surfaces.py   the boundary faces in KiTherm's surface groups (top_cu,
                  bottom_bare, src_<ref>_top ...) and the mask split, so the
                  project's boundary conditions apply unchanged (elmer.bc_parts)
    fv.py         cell-centred finite volumes: the 7-point operator
    mg.py         geometric multigrid set-up (host)
    msl.py        the GPU kernels, in Metal Shading Language
    metal.py      Metal from plain Python (ctypes onto macOS's own libraries)
    native.py     the GPU solve on that, no PyTorch, no PyObjC
    solve.py      natural convection and radiation loops (KiTherm's rules)
    case.py       the case folder: results.json, voxel.npz, grid.vtr, and the
                  views the app's Results step asks for

The solve runs only on the GPU (Sam, Dec 2026): Metal on Apple Silicon now,
CUDA later. There is no CPU solve path; msl_host compiles the same kernels as
C++ so the tests can check them on machines without a GPU.
"""


class VoxelUnavailable(RuntimeError):
    """The voxel method cannot run here (no supported GPU, or a missing package)."""


def available() -> tuple[bool, str]:
    """(True, "") when a Metal GPU is usable, else (False, why)."""
    from . import native
    try:
        native.backend()
    except VoxelUnavailable as e:
        return False, str(e)
    return True, ""


def unsupported(proj: dict) -> list[str]:
    """Project features the voxel method does not handle yet: each one stops
    the run with a message (never a quiet simplification). Empty = OK."""
    out = []
    if (proj.get("airflow") or {}).get("enabled"):
        out.append("Voxel method: the airflow simulation is not in the voxel method yet; "
                   "turn Airflow off (Boundary conditions) or use the mesh method")
    if (proj.get("geometry") or {}).get("region"):
        out.append("Voxel method: a cropped region is not supported yet; simulate the whole board "
                   "or use the mesh method")
    st = (((proj.get("solver") or {}).get("study") or {}).get("type")) or "general"
    if st != "general":
        out.append(f"Voxel method: only the general study runs on the voxel grid so far (not '{st}'); "
                   "pick the general study (Solve step) or use the mesh method")
    if ((proj.get("solver") or {}).get("adapt") or {}).get("enabled"):
        out.append("Voxel method: the adaptive mesh belongs to the mesh method; turn it off for a voxel project")
    return out


def notes(proj: dict) -> list[str]:
    """What the voxel method does differently from the mesh method on this project (shown with the results)."""
    out = []
    if ((proj.get("geometry") or {}).get("copper_source") or "kicad") == "kicad":
        out.append("Copper was read by KiTherm's own board reader (the voxel method does not use the "
                   "KiCad STEP export yet)")
    return out
