"""The voxel method: a project solved on a rectilinear grid, without Gmsh.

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
    gridview.py   the grid for the app's Voxel grid step (lines, cell classes)
    case.py       the case folder: results.json, voxel.npz, grid.vtr, and the
                  views the app's Results step asks for

The solve runs on a GPU through Metal or CUDA, or a CPU/GPU through OpenCL. The C++ CPU shim is
retained for kernel tests only.
"""


class VoxelUnavailable(RuntimeError):
    """The voxel method cannot run here (no supported compute device, or a missing package)."""


def available() -> tuple[bool, str]:
    """(True, "") when the selected compute backend is usable, else (False, why)."""
    from . import native
    try:
        native.backend()
    except VoxelUnavailable as e:
        return False, str(e)
    return True, ""


_GPU: dict = {}


def gpu_info() -> dict:
    """GPU availability for the app, without compiling kernels
    (cached). working_set_bytes: the GPU's recommended
    budget (0 when unknown; the automatic cell size's
    cell budget, autosize.gpu_cells)."""
    if _GPU:
        return _GPU
    import os
    import platform
    requested = os.environ.get("KITHERM_VOXEL_BACKEND", "auto").lower()
    if requested in (None, "auto"):
        requested = "metal" if platform.system() == "Darwin" else "cuda"
    if requested == "shim":
        _GPU.update(available=True, device="CPU shim (tests only)", why="")
    elif requested == "cuda":
        try:
            from .cuda import Cuda
            m_ = Cuda()
            _GPU.update(available=True, device=m_.name, backend="cuda", why="",
                        working_set_bytes=m_.working_set)
        except Exception as e:          # noqa: BLE001
            _GPU.update(available=False, device=None, backend="cuda", why=f"the CUDA GPU could not be used: {e}")
    elif requested == "metal":
        try:
            from .metal import Metal
            m_ = Metal()
            _GPU.update(available=True, device=m_.name, backend="metal", why="",
                        working_set_bytes=getattr(m_, "working_set", 0) or 0)
        except Exception as e:          # noqa: BLE001
            _GPU.update(available=False, device=None, backend="metal",
                        why=f"the Metal GPU could not be used: {e}")
    elif requested != "opencl":
        _GPU.update(available=False, device=None, backend=requested,
                    why=f"unknown voxel backend {requested!r}; choose CUDA, Metal or OpenCL")
    try:
        from .opencl import OpenCL
        o = OpenCL()
        _GPU.update(opencl_available=True, opencl_device=o.name, opencl_why="",
                    opencl_devices=o.devices, opencl_device_index=o.index,
                    opencl_device_type=o.device_type,
                    opencl_working_set_bytes=o.working_set)
    except Exception as e:
        _GPU.update(opencl_available=False, opencl_why=str(e))
    if requested == "opencl":
        _GPU.update(available=_GPU["opencl_available"], device=_GPU.get("opencl_device"),
                    backend="opencl", why=_GPU["opencl_why"],
                    working_set_bytes=_GPU.get("opencl_working_set_bytes", 0))
    return _GPU


def unsupported(proj: dict) -> list[str]:
    """Project features the voxel method does not handle yet: each one stops
    the run with a message (never a quiet simplification). Empty = OK.
    Mesh-only settings (element sizes, adaptive mesh, solver engine and
    tolerance, via blocks, part mesh sizes) have no meaning on the grid and
    are not used; the app hides them for a voxel project."""
    out = []
    backend = ((proj.get("voxel") or {}).get("backend") or "auto")
    if not isinstance(backend, str) or backend.lower() not in ("auto", "opencl", "cuda", "metal"):
        out.append(f"Voxel method: backend '{backend}' is not known (auto, opencl, cuda or metal)")
    device = (proj.get("voxel") or {}).get("opencl_device", "auto")
    if backend == "opencl" and not (device == "auto" or
            isinstance(device, int) and not isinstance(device, bool) and device >= 0):
        out.append("Voxel method: opencl_device must be 'auto' or a nonnegative device index")
    air = proj.get("airflow") or {}
    if air.get("enabled"):
        if air.get("walls") not in (None, "slip", "wall"):
            out.append(f"Voxel method: air box walls '{air.get('walls')}' are not known (slip or wall)")
    st = (((proj.get("solver") or {}).get("study") or {}).get("type")) or "general"
    if air.get("enabled") and ((proj.get("solver") or {}).get("adapt") or {}).get("enabled"):
        out.append("Voxel method: the grid check (finer grids until Tmax settles) does not refine the air yet; "
                   "turn the grid check off (Solve step) or the airflow off")
    if st != "general" and air.get("enabled"):
        out.append(f"Voxel method: with the air simulated, only the general study runs (not '{st}'): board, "
                   "parts and air together are not linear in the powers. Pick the general study (Solve step)")
    return out


def notes(proj: dict) -> list[str]:
    """What the voxel method does differently from the mesh method on this project (shown with the results)."""
    out = []
    air = proj.get("airflow") or {}
    if air.get("enabled"):
        if (air.get("method") or "simulation") != "simulation":
            out.append("The voxel method always simulates the air: the quick and saved-h airflow methods belong to "
                       "the mesh method")
        if any(b.get("type") == "convection" for b in proj.get("boundaries") or []):
            out.append("With the airflow simulation the air takes the place of the convection boundaries' h "
                       "(their emissivity still applies), as in the mesh method")
    if ((proj.get("geometry") or {}).get("copper_source") or "kicad") == "kicad" and _kicad_cli():
        # only where the mesh method would have used kicad-cli; without it both read the board the same way
        out.append("Copper was read by KiTherm's own board reader (the voxel method does not use the "
                   "KiCad export, kicad-cli, yet)")
    return out


def _kicad_cli() -> bool:
    """Whether kicad-cli is there (the mesh method's KiCad copper export would run)."""
    try:
        from ..kicad_step import find_cli
        return bool(find_cli().get("cmd"))
    except Exception:          # noqa: BLE001
        return False
