"""Write the Elmer case for a meshed model and run ElmerSolver (the mesh is
converted by mesh_io; ElmerGrid only on request, setting "mesh_converter").

Steady-state heat conduction (HeatSolver). Temperatures are solved in kelvin
(needed for radiation) and reported in degrees C. Each heat source body gets
a uniform volumetric heat source P / V. Boundary conditions:

  fixed       Temperature = T
  convection  h (W/m2K) to an ambient T, optional radiation (emissivity)
  flux        heat flux into the board (W/m2)

Surfaces not assigned to any boundary are insulated (adiabatic).

Where Elmer is found, in order: the ELMER_CMD environment variable or the
"elmer_cmd" setting (a command prefix that takes a directory and a command
line, for unusual installs), the "elmer_bin" setting, the PATH, then common
install folders (~/elmer/bin, /usr/local/bin, /opt/elmer/bin, ...).
Settings live in ~/.config/kitherm/settings.json (settings.py) and can
be edited in the UI.
"""
from __future__ import annotations

import json
import math
import os
import platform
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import project as P
from .model import via_k_eff, via_block_k, geometry_hash
from .settings import (CONFIG_DIR, FEATURES, SETTINGS, features,  # noqa: F401  (re-exported: older code
                       load_settings, save_settings)               # imports them from kitherm.elmer)

K0 = 273.15


def _candidates():
    home = Path.home()
    c = [home / "elmer" / "bin", Path("/usr/local/bin"), Path("/opt/elmer/bin"),
         Path("/usr/bin"), Path("/opt/homebrew/bin"),
         Path("/Applications/ElmerGUI.app/Contents/MacOS/bin")]
    for base in (Path("C:/Program Files"), Path("C:/Program Files (x86)")):
        if base.exists():
            c += sorted(base.glob("Elmer*/bin"))
    return c


def find_elmer() -> dict:
    """{'mode': 'cmd'|'bin', 'value': ..., 'version': ...} or {'mode': None}."""
    s = load_settings()
    cmd = os.environ.get("ELMER_CMD") or s.get("elmer_cmd")
    if cmd:
        return dict(mode="cmd", value=cmd, version="(via command prefix)")
    exe = "ElmerSolver.exe" if os.name == "nt" else "ElmerSolver"
    dirs = []
    if s.get("elmer_bin"):
        dirs.append(Path(s["elmer_bin"]).expanduser())
    w = shutil.which("ElmerSolver")
    if w:
        dirs.append(Path(w).parent)
    dirs += _candidates()
    for d in dirs:
        if (d / exe).exists():
            return dict(mode="bin", value=str(d), version=_version(d))
    return dict(mode=None, value=None, version=None)


def _env(bin_dir: Path | None):
    env = dict(os.environ)
    if platform.system() == "Darwin":
        env.setdefault("HWLOC_COMPONENTS", "-darwin")   # avoids an hwloc crash on macOS
    if bin_dir is not None:
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        env.setdefault("ELMER_HOME", str(bin_dir.parent))
    env.setdefault("OMP_NUM_THREADS", "1")
    return env


def _version(d: Path):
    try:
        r = subprocess.run([str(d / "ElmerSolver"), "-v"], capture_output=True, text=True,
                           timeout=20, env=_env(d))
        for line in (r.stdout + r.stderr).splitlines():
            if "Version" in line:
                return line.split(":", 1)[-1].strip()
        return "found"
    except Exception:     # noqa: BLE001
        return "found (version unknown)"


def _own_group(stall_s):
    """With the watchdog on, the run gets its own process group, so a stall
    kills a wrapper script's children too (they hold the output pipe open).
    Without it the run stays in the caller's group, which the UI's Stop kills."""
    return {"start_new_session": True} if (stall_s and os.name != "nt") else {}


def _kill_tree(proc):
    try:
        if os.name != "nt":
            import signal
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass


class Stalled(RuntimeError):
    """An Elmer run printed nothing for longer than its stall limit and was stopped."""


def run(dirpath: Path, args: list[str], log=print, logfile: Path | None = None, base: Path | None = None,
        stall_s: float | None = None) -> int:
    """Run an Elmer command in dirpath, streaming its output to log.
    stall_s: a watchdog. If the run prints nothing for that long it is
    stopped and Stalled is raised. Off by default: a large direct
    factorisation can be silent for minutes. The airflow solves (iterative,
    printing every few seconds) use it. Their Newton ILU(1) once ran 18 min
    without a line where every factorisation before took 3 s."""
    el = find_elmer()
    if el["mode"] is None:
        raise RuntimeError("Elmer not found. Install Elmer FEM and set its bin folder in the "
                           "UI (Run step > Elmer location) or put ElmerSolver on the PATH.")
    if el["mode"] == "cmd":
        # The prefix gets the folder relative to a base folder it can mount
        # (REPO, default: the git top level of the case folder) and the
        # command line, e.g. .claude/skills/cloud-cad-tools/run_in_root.sh,
        # which bind-mounts REPO at /work inside an unpacked Elmer image.
        dirpath = Path(dirpath).resolve()
        base = str(base) if base else os.environ.get("REPO")
        if not base:
            try:
                base = subprocess.run(["git", "-C", str(dirpath), "rev-parse", "--show-toplevel"],
                                      capture_output=True, text=True, timeout=20).stdout.strip()
            except Exception:      # noqa: BLE001
                base = ""
        base = Path(base or dirpath.parent).resolve()
        try:
            rel = dirpath.relative_to(base)
        except ValueError:
            base, rel = dirpath.parent, Path(dirpath.name)
        env = _env(None)
        env["REPO"] = str(base)
        full = shlex.split(el["value"]) + [str(rel), " ".join(shlex.quote(a) for a in args)]
        proc = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
                                **_own_group(stall_s))
    else:
        b = Path(el["value"])
        exe = b / (args[0] + (".exe" if os.name == "nt" else ""))
        proc = subprocess.Popen([str(exe)] + args[1:], cwd=dirpath, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, env=_env(b), **_own_group(stall_s))
    fh = open(logfile, "w") if logfile else None
    last = [time.time()]
    stalled = []
    stop = threading.Event()
    if stall_s:
        def watch():
            while not stop.wait(5.0):
                if time.time() - last[0] > stall_s:
                    stalled.append(time.time() - last[0])
                    _kill_tree(proc)
                    return
        threading.Thread(target=watch, daemon=True).start()
    try:
        for line in proc.stdout:
            last[0] = time.time()
            line = line.rstrip()
            if fh:
                fh.write(line + "\n")
            log(line)
        proc.wait()
    finally:
        stop.set()
        if fh:
            fh.close()
    if stalled:
        t_ = lambda x: f"{x / 60:.0f} min" if x >= 120 else f"{x:.0f} s"      # noqa: E731
        msg = (f"{args[0]} printed nothing for {t_(stalled[0])} (limit {t_(stall_s)}) and was "
               f"stopped: a stalled solve (see {logfile or dirpath})")
        log(msg)
        raise Stalled(msg)
    return proc.returncode


def convert_mesh(d: Path, msh: str, out_name: str, log=print, base=None):
    """model.msh -> Elmer mesh folder d/out_name. Our own converter
    (mesh_io) by default; the setting "mesh_converter": "elmergrid" (or the
    environment variable KT_MESH_CONVERTER=elmergrid) runs ElmerGrid instead,
    as before."""
    d = Path(d)
    how = os.environ.get("KT_MESH_CONVERTER") or load_settings().get("mesh_converter") or "own"
    if how == "elmergrid":
        log("converting mesh with ElmerGrid ...")
        rc = run(d, ["ElmerGrid", "14", "2", msh, "-autoclean", "-names", "-out", out_name],
                 log=log, logfile=d / "elmergrid.log", base=base)
        if rc != 0 or not (d / out_name / "mesh.names").exists():
            raise RuntimeError(f"ElmerGrid failed, see {d / 'elmergrid.log'}")
        return
    from . import mesh_io
    log("converting mesh ...")
    m = mesh_io.convert(d / msh, d / out_name)
    log(f"mesh converted: {len(m['X'])} nodes, {len(m['bulk'])} elements, {len(m['bnd'])} boundary elements")


# ---------------------------------------------------------------- case file
def read_names(mesh_dir: Path):
    bodies, bcs, sect = {}, {}, None
    for line in (mesh_dir / "mesh.names").read_text().splitlines():
        if "bodies" in line:
            sect = bodies
        elif "boundaries" in line:
            sect = bcs
        elif line.startswith("$") and sect is not None:
            k, v = line[1:].split("=")
            sect[k.strip()] = int(v)
    return bodies, bcs


def body_conductivity(name: str, info: dict, proj: dict, via_k: dict | None = None) -> float:
    """Conductivity of a model volume (W/mK), or (kx, ky, kz) for a via block
    and for a dielectric with its own in-plane value (project.dielectric_k).
    via_k: {volume name: k} from via_cell.resolve (2D-cell via types)."""
    if via_k and name in via_k:
        return via_k[name]
    mat = proj["materials"]
    kind = info["volumes"][name]["kind"]
    if kind == "dielectric":
        kxy, k = P.dielectric_k(mat, info["volumes"][name]["layer"])
        return k if kxy == k else (kxy, kxy, k)
    if kind == "copper":
        return float(mat["copper_k"])
    if kind == "via" and info["volumes"][name].get("block"):
        # via_mode "blocks": anisotropic (kx, ky, kz); materials.via_block_kz
        # {drill: kz} overrides k_z (e.g. calibrated on a 2D via cell)
        v = info["volumes"][name]
        d = v["drill"]
        phi = v["count"] * math.pi * d * d / 4 / v["area"]
        kd_xy, kd = P.dielectric_k(mat)
        kz = next((float(k) for key, k in (mat.get("via_block_kz") or {}).items() if abs(float(key) - d) < 1e-4), None)
        kv = next((float(k) for key, k in (mat.get("via_k") or {}).items() if abs(float(key) - d) < 1e-4), None)
        return via_block_k(d, mat["via_plating"], mat["copper_k"], kd, phi,
                           mat.get("via_fill_k", 0.0), k_via=kv, kz=kz, k_d_xy=kd_xy)
    if kind == "via":
        d = info["volumes"][name]["drill"]
        over = mat.get("via_k") or {}      # optional {drill mm: k}, e.g. from a 2D axisymmetric cell
        for key, k in over.items():
            if abs(float(key) - d) < 1e-4:
                return float(k)
        if info["volumes"][name].get("pth"):      # a component's plated hole: the lead's solder fills it
            return via_k_eff(d, mat["via_plating"], mat["copper_k"], float(mat.get("pth_fill_k", 0.0) or 0.0))
        return via_k_eff(d, mat["via_plating"], mat["copper_k"], mat.get("via_fill_k", 0.0))
    v = info["volumes"][name]
    src = {s["ref"]: s for s in proj["sources"]}
    ref = v.get("ref")
    if ref is None:                    # model.json from before MODEL_VERSION 7
        by_safe = {P.safe(s["ref"]): s["ref"] for s in proj["sources"]}
        ref = by_safe[name.split("_", 1)[1]]
    if kind == "source" and v.get("solid"):
        return float(_solid(src[ref], v["solid"]).get("k") or 0)
    if kind == "source":
        return float(src[ref]["body"]["k"])
    if kind == "attach":
        return float(src[ref]["attach"]["k"])
    raise KeyError(name)


def _solid(src: dict, sid: str) -> dict:
    for r in (src.get("body_model") or {}).get("solids", []):
        if r["id"] == sid:
            return r
    raise KeyError(f"{src['ref']}: solid {sid} is meshed but not in the project; rebuild the mesh")


def body_power(name: str, info: dict, proj: dict) -> float:
    """Watts generated in a body (0 for everything but heat sources)."""
    v = info["volumes"].get(name, {})
    if v.get("kind") != "source":
        return 0.0
    src = {s["ref"]: s for s in proj["sources"]}
    ref = v.get("ref")
    if ref is None:
        ref = {P.safe(s["ref"]): s["ref"] for s in proj["sources"]}[name.split("_", 1)[1]]
    if v.get("solid"):
        r = _solid(src[ref], v["solid"])
        return float(r.get("power") or 0) if r.get("role") == "source" else 0.0
    return float(src[ref]["power"] or 0)


# Linear solvers, tried in turn (solve()). Heat conduction (with convection
# and radiation boundaries) gives a symmetric positive definite system, so
# conjugate gradients is the natural method: with ILU2 it solved the 4-layer buck DC-DC board
# board (166 k nodes) in 271 iterations / 26 s, where BiCGStab needed 974 /
# 76 s, and it converged on graded meshes where BiCGStab stalled at 1e-5.
# With only convection/flux boundaries the system is close to singular and
# ILU stalls; Elmer's cluster multigrid preconditioner handles that. The
# direct solver (UMFPACK, part of standard Elmer builds) is the last resort
# on meshes small enough for its memory.
SOLVERS = {
    "cg": ["  Linear System Solver = Iterative", "  Linear System Iterative Method = CG",
           "  Linear System Preconditioning = ILU2"],
    "ilu": ["  Linear System Solver = Iterative", "  Linear System Iterative Method = BiCGStab",
            "  Linear System Preconditioning = ILU2"],
    "multigrid": ["  Linear System Solver = Iterative", "  Linear System Iterative Method = BiCGStab",
                  "  Linear System Preconditioning = Multigrid",
                  '  MG Method = String "Cluster"',
                  "  MG Levels = Integer 10",
                  '  MG Smoother = String "SGS"'],
    # direct: UMFPACK (in every Elmer build). The via cells and the study
    # scripts use this key; the solve chain's direct step is "mumps" when the
    # Elmer build has MUMPS (direct_method()), with UMFPACK as its fallback.
    "direct": ["  Linear System Solver = Direct", "  Linear System Direct Method = Umfpack"],
    # MUMPS (when linked in; ElmerSolver -v: "MUMPS library linked in."). TI
    # AN-1520 cold plate, 115 k nodes, Elmer 9.0: 24 s / 864 MB against
    # UMFPACK's 67 s / 1546 MB, temperatures within 1e-5 K.
    "mumps": ["  Linear System Solver = Direct", "  Linear System Direct Method = Mumps"],
}
DIRECT_MAX_NODES = 300_000           # UMFPACK: 1.4 GB on 166 k nodes, 2.7 GB on 210 k; failed on 410 k
                                     # ("umf4num: -1", out of memory in its 32-bit interface, RAM free)
# MUMPS, Elmer 9.0, TI AN-1520 cold plate (peak memory of ElmerSolver):
#   115 k nodes 864 MB 24 s · 210 k 1.64 GB 48 s · 410 k 3.37 GB 125 s · 771 k 6.52 GB 291 s
# i.e. 7.5 -> 8.5 kB per node, close to linear on boards (thin, nearly 2D).
MUMPS_BYTES_PER_NODE = 10_000        # 8.5 kB measured at 771 k, plus margin
MUMPS_RAM_SHARE = 0.6                # of the memory available when the solve starts
MUMPS_MAX_NODES = 1_000_000          # measured up to 771 k


def direct_max_nodes(direct: str = "direct", available: int | None = None) -> int:
    """Largest mesh (nodes) the direct step is tried on: UMFPACK a fixed
    300 k; MUMPS as many nodes as fit (10 kB each) in 60 % of the available
    memory, at most 1 M."""
    if direct != "mumps":
        return DIRECT_MAX_NODES
    if available is None:
        from . import sysmem
        available = sysmem.system().get("available") or 0
    if not available:
        return DIRECT_MAX_NODES
    return int(min(MUMPS_MAX_NODES, MUMPS_RAM_SHARE * available / MUMPS_BYTES_PER_NODE))


def has_mumps(log=None) -> bool:
    """Whether this Elmer build has MUMPS: `ElmerSolver -v` prints "MUMPS
    library linked in.". Cached per Elmer location in the settings file
    ("elmer_features"); delete the entry (or change Elmer) to check again."""
    el = find_elmer()
    if el["mode"] is None:
        return False
    key = f"{el['mode']}:{el['value']}"
    s = load_settings()
    cache = s.get("elmer_features") or {}
    if key in cache and "mumps" in cache[key]:
        return bool(cache[key]["mumps"])
    import tempfile
    lines = []
    try:
        with tempfile.TemporaryDirectory() as td:
            # a command prefix (container) bind-mounts a base folder: run in the
            # current folder's git top level as solve does; else a temp folder
            d = Path.cwd() if el["mode"] == "cmd" else Path(td)
            run(d, ["ElmerSolver", "-v"], log=lines.append)
    except Exception:      # noqa: BLE001
        return False       # unknown: not cached, UMFPACK is used
    found = any("MUMPS library linked in" in l for l in lines)
    if any("Version" in l for l in lines):        # only cache a real answer
        cache[key] = dict(cache.get(key) or {}, mumps=found)
        s["elmer_features"] = cache
        try:
            save_settings(s)
        except OSError:
            pass
    if log:
        log(f"Elmer {'has' if found else 'does not have'} MUMPS")
    return found


def direct_method(log=None) -> str:
    """The solve chain's direct step: "mumps" or "direct" (UMFPACK). Setting
    "direct_solver": "auto" (default: MUMPS when the Elmer build has it),
    "mumps" or "umfpack"."""
    want = (load_settings().get("direct_solver") or "auto").lower()
    if want == "umfpack":
        return "direct"
    if want == "mumps":
        return "mumps"
    return "mumps" if has_mumps(log) else "direct"


def linear_tolerance(proj: dict, n_elements: int | None = None) -> float:
    """Relative residual for the linear solver (project 'solver' setting).
    'auto' / unset: 1e-8, or 1e-7 for meshes above 1 million elements. On a
    4.3 M-element board 1e-7 changed temperatures by < 0.001 % of the rise
    (0.3 mK) and solved 14 % faster."""
    t = (proj.get("solver") or {}).get("linear_tolerance")
    try:
        t = float(t)
    except (TypeError, ValueError):
        return 1e-7 if (n_elements or 0) > 1_000_000 else 1e-8
    return min(max(t, 1e-12), 1e-4)


def default_precond(proj: dict) -> str:
    return "cg" if any(b["type"] == "fixed" for b in P.boundaries(proj)) else "multigrid"


def solver_chain(proj: dict, nodes: int | None, info: dict | None = None, direct: str = "direct",
                 available: int | None = None) -> list[str]:
    """Linear solvers to try, in order. direct: the direct step, "direct"
    (UMFPACK) or "mumps"; "mumps" is followed by UMFPACK (in case it fails)
    on meshes UMFPACK can take. available: memory in bytes (default: now)."""
    # BiCGStab has failed on every mesh where CG failed, so the direct solver
    # (when the mesh is small enough) comes right after CG
    chain = ["cg", "ilu", "multigrid"] if default_precond(proj) == "cg" else ["multigrid", "cg", "ilu"]
    if (nodes or 0) <= direct_max_nodes(direct, available):
        chain.insert(1 if chain[0] == "cg" else 2, "direct")
        # copper elements much flatter than ~10:1 (e.g. 0.5 mm on 1 oz / 35 um
        # copper: 14:1) stall CG at 1e-5 (the 4-layer buck DC-DC board at 1 oz); go direct first
        try:
            t_cu = min(l["z1"] - l["z0"] for l in (info or {}).get("levels", []) if l.get("type") == "copper")
            m_ = (info or {}).get("mesh", {})
            h_cu = float(m_.get("copper", 0))
            if ((info or {}).get("adapt") or {}).get("pass_"):
                # adaptive refinement passes let copper grow to 15 x its
                # thickness (adapt.run): CG stalled on those on the 4-layer buck DC-DC board
                # (2 min lost before UMFPACK solved in 28 s)
                h_cu = max(h_cu, min(float(m_.get("max", h_cu) or h_cu), 15 * t_cu))
            if h_cu / t_cu > 10 and chain[0] == "cg":
                chain.remove("direct")
                chain.insert(0, "direct")
        except (ValueError, TypeError, ZeroDivisionError):
            pass
        if direct == "mumps":
            i = chain.index("direct")
            chain[i:i + 1] = ["mumps", "direct"] if (nodes or 0) <= DIRECT_MAX_NODES else ["mumps"]
    return chain


def bc_parts(proj: dict, bcs: dict, mask_split: dict | None = None, mask_op: dict | None = None,
             log=print, info: dict | None = None, nat_h: dict | None = None) -> list[dict]:
    """The boundary conditions as Elmer gets them: one entry per part of a
    project boundary with its own settings (type, h, T, emissivity) and its
    surface groups. Interface layers are already an h (project.effective_bc).
    With the solder mask read from the board (mask.mode "board"), the board
    faces of a boundary split into masked and exposed parts:
      - convection: masked faces get the mask's t/k in series with 1/h and
        keep the boundary's emissivity; exposed copper gets the finish's
        emissivity (only where the boundary radiates at all)
      - fixed temperature (with or without interface layers): exposed faces
        touch it as set; masked faces through the mask as well, or not at
        all with bc["masked"] == "none" (insulated there)
      - heat flux: unchanged
    Part bodies and board edges are never masked.
    A convection boundary with h_mode "natural" is split further, one part per
    surface group, each with h from its own temperature (natural.py; nat_h
    {"<boundary index>:<group>": h}, else the first guess at 20 K); a masked
    part keeps the mask in series with that h. Every part records its
    "nat_key" so elmer.run can update it."""
    from . import mask as M
    refs = [s["ref"] for s in proj["sources"]]
    mask_on = M.mode(proj) == "board"
    split = mask_split or {}
    eps_fin = M.finish_emissivity(proj)
    parts = []
    for ib, (bc0, bc) in enumerate(zip(proj.get("boundaries", []), P.boundaries(proj))):
        n0 = len(parts)
        groups = P.expand_surfaces(bc["surfaces"], refs)
        missing = [g for g in groups if g not in bcs]
        if missing:
            log(f"note: boundary '{bc['name']}': surfaces not in this model (skipped): {', '.join(missing)}")
        groups = [g for g in groups if g in bcs]
        if not groups:
            log(f"warning: boundary '{bc['name']}' has no surfaces in the model; ignored")
            continue
        if bc.get("via_interface"):
            log(f"boundary '{bc['name']}': {bc['T']} °C behind interface layers, R'' = {bc['R_interface'] * 1e6:.1f} mm²K/W -> h = {bc['h']:.0f} W/m²K")
        plain, out = [], {}
        for g in (groups if mask_on and bc["type"] != "flux" else []):
            side = M.SPLIT.get(g)
            if side is None:                         # bodies, edges: no mask
                plain.append(g)
                continue
            og = split.get(g)
            if og and og in bcs:                     # the exposed part of this face
                if bc["type"] == "convection" and not bc.get("via_interface") and g.endswith("_cu"):
                    e = eps_fin if float(bc.get("emissivity") or 0) > 0 else 0.0
                    out.setdefault(("exposed copper", e), []).append(og)
                else:
                    plain.append(og)
            # the masked part: the mask's resistance in series
            rm = M.mask_resistance(proj, side, mask_op)
            if bc["type"] == "fixed" or bc.get("via_interface"):
                if bc.get("masked") == "none":
                    continue                         # no contact: insulated
                r = float(bc.get("R_interface") or 0.0) + rm
                out.setdefault(("masked", r), []).append(g)
            else:                                    # convection
                out.setdefault(("masked conv", rm), []).append(g)
        if not mask_on or bc["type"] == "flux":
            parts.append(dict(bc, groups=groups))
        elif plain:
            masked_any = any(M.SPLIT.get(g) for g in groups)
            parts.append(dict(bc, groups=plain, part="exposed" if (out or masked_any) else None))
        for (kind, v), gs in out.items():
            if kind == "exposed copper":
                parts.append(dict(bc, groups=gs, emissivity=v, part="exposed copper"))
            elif kind == "masked":
                parts.append(dict(bc, type="convection", h=1.0 / v, emissivity=0.0, groups=gs, part="masked",
                                  via_interface=True, R_interface=v))
            else:
                h = float(bc.get("h") or 0.0)
                parts.append(dict(bc, groups=gs, part="masked", h=(1.0 / (1.0 / h + v)) if h > 0 else 0.0,
                                  R_mask=v))
        for q in parts[n0:]:
            q["bc_type"] = bc0["type"]
        if bc["type"] == "convection" and not bc.get("via_interface") and bc0.get("h_mode") == "natural":
            from . import natural as N
            new = []
            for q in parts[n0:]:
                for g in q["groups"]:
                    key = f"{ib}:{g}"
                    h = (nat_h or {}).get(key)
                    if h is None:
                        h = N.mixed(N.initial(proj, info or {}, g, float(bc.get("T", proj.get("ambient_C", 25.0)))),
                                    bc0.get("h_forced"))
                    rm = float(q.get("R_mask") or 0.0)
                    new.append(dict(q, groups=[g], nat_key=key, h_natural=h,
                                    h=(1.0 / (1.0 / h + rm)) if rm > 0 else h))
            parts[n0:] = new
    return parts


_DEFAULT_ENGINE = None


def default_engine() -> str:
    """The solver when nothing names one: "own" (fem.py + SPARTA, or SciPy's
    direct solver without SPARTA) when SciPy is installed; else Elmer when it
    is found; else "own" (the Solve step then asks for SciPy)."""
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None:
        import importlib.util
        if importlib.util.find_spec("scipy") is not None:
            _DEFAULT_ENGINE = "own"
        else:
            _DEFAULT_ENGINE = "elmer" if find_elmer().get("mode") else "own"
    return _DEFAULT_ENGINE


def solver_engine(engine: str | None = None, proj: dict | None = None) -> str:
    """"own" (fem.py + SPARTA, the default) or "elmer": the argument, else the
    environment variable KT_SOLVER, else the project's solver.engine (Solve
    step), else the setting "solver_engine", else default_engine()."""
    e = (engine or os.environ.get("KT_SOLVER") or ((proj or {}).get("solver") or {}).get("engine")
         or load_settings().get("solver_engine") or default_engine()).lower()
    if e not in ("elmer", "own"):
        raise ValueError(f"unknown solver engine {e!r} (elmer or own)")
    return e


def own_status() -> dict:
    """What the own solver can use in this Python: SciPy (needed), SPARTA
    (optional, much faster; without it SciPy's direct solver is used)."""
    import importlib.util
    from . import sparta_loader
    st = dict(scipy=importlib.util.find_spec("scipy") is not None, sparta=None, sparta_backend=None,
              sparta_path=load_settings().get("sparta_path") or "")
    try:
        sparta = sparta_loader.import_sparta()
    except ImportError as e:
        sparta = None
        if load_settings().get("sparta_path") or os.environ.get("KT_SPARTA_PATH"):
            st["sparta_error"] = str(e)
    except Exception as e:      # noqa: BLE001
        sparta = None
        st["sparta_error"] = f"{type(e).__name__}: {e}"
    if sparta is not None:
        try:
            st["sparta"] = getattr(sparta, "__version__", "installed")
            st["sparta_where"] = sparta_loader.where()
            st["sparta_backend"] = sparta.blas_library() if hasattr(sparta, "blas_library") else None
            st["gpu_available"] = bool(sparta.gpu_available())
            st["gpu_status"] = str(sparta.gpu_status())
        except Exception as e:      # noqa: BLE001
            st["sparta_error"] = str(e)
    return st


def _check_own(log):
    st = own_status()
    if not st["scipy"]:
        raise RuntimeError("The SPARTA solver (our own finite-element code) needs SciPy, which is not installed for this Python. Install it with:  "
                           f"{sys.executable} -m pip install scipy sparta-solver   (or choose Elmer in the Run step)")
    log(f"SPARTA solver: SPARTA {st['sparta']} ({st['sparta_backend']}; GPU: {st.get('gpu_status')}); the equations from our own FE assembly (fem.py)" if st["sparta"]
        else "SPARTA solver: SPARTA is not installed, using SciPy's direct solver on our own FE assembly (slower; pip install sparta-solver)")


def own_backend(proj: dict | None) -> str | None:
    """SPARTA backend for the own solver: KT_SPARTA_BACKEND, else the
    project's solver.sparta_backend (Run step), else None (fem.sparta_backend:
    the setting, else auto)."""
    return os.environ.get("KT_SPARTA_BACKEND") or ((proj or {}).get("solver") or {}).get("sparta_backend") or None


def _run_case(case_dir: Path, engine: str, log, base, backend: str | None = None) -> tuple[bool, str, str]:
    """Solve the case folder as it stands (case.sif + mesh): (ok, problem,
    solver log text). Elmer: ElmerSolver; own: fem.solve_case, which writes
    the same VTU."""
    if engine == "own":
        from . import fem
        lines = []

        def _log(m):
            lines.append(m)
            log(m)
        try:
            fem.solve_case(case_dir, log=_log, backend=backend)
            ok, problem = True, ""
        except Exception as e:      # noqa: BLE001
            ok, problem = False, f"{type(e).__name__}: {e}"
            lines.append(problem)
        text = "\n".join(lines)
        (case_dir / "solver.log").write_text(text + "\n")
        return ok, problem, text
    run(case_dir, ["ElmerSolver", "case.sif"], log=log, logfile=case_dir / "solver.log", base=base)
    text = (case_dir / "solver.log").read_text()
    ok, problem = check_solver_log(text, case_dir)
    return ok, problem, text


def check_currents(proj: dict, engine: str):
    from .current import spec
    if engine != "own" and spec.enabled(proj):
        raise RuntimeError("the project has currents in its copper, and their heat works with the SPARTA solver only, not "
                           "with Elmer: choose SPARTA in the Solve step, or switch the currents off")


def copper_heat(proj: dict, case_dir: Path, info: dict, log=print):
    """The loss of the project's currents in a case folder's mesh
    (current/heat.py), not solved yet; None without currents."""
    from .current import heat
    return heat.make(proj, lambda: heat.in_mesh(case_dir, info), log)


def node_temperatures(case_dir: Path):
    """The solved temperature (C) of every node of a case folder's mesh."""
    from .results import read_vtu
    return read_vtu(Path(case_dir) / "mesh" / "case_t0001.vtu")[3] - K0


def _settle(case_dir, proj, info, out, case, precond, log, base, kw, engine="elmer", copper=None):
    """What depends on the temperatures it causes: solve again until it has settled.
    - Natural-convection boundaries: each surface's h from its solved mean
      temperature, until every h moves by less than 1 % (natural.TOL), at most
      natural.MAX_SOLVES solves in all. Frozen h (proj["_natural_h"],
      superposition variants) skips this.
    - copper (copper_heat): the loss of the currents from the solved copper
      temperatures, until less than 0.3 % of it still moves (heat.SETTLED)."""
    from . import natural as N
    meta = json.loads((case_dir / "case.json").read_text())
    nat = None if proj.get("_natural_h") else meta.get("natural_h")
    from .results import group_temperatures
    bcs = {b["nat_key"]: b for b in meta["bcs"] if b.get("nat_key")}
    it = 0
    while nat or copper is not None:
        it += 1
        settled = True
        if nat and it >= N.MAX_SOLVES:
            log(f"natural convection: stopped after {N.MAX_SOLVES} solves (h still moving by over {100 * N.TOL:.0f} %)")
            nat = None
        if nat:
            temps = group_temperatures(out, case)
            new, worst, lines = {}, 0.0, []
            for key, b in bcs.items():
                g = key.split(":", 1)[1]
                ta = float(b.get("T", meta["ambient_C"]))
                if g not in temps:
                    new[key] = nat[key]
                    continue
                kind, L = N.group_geometry(g, proj, info)
                h = N.mixed(N.h_value(kind, L, temps[g] - ta, ta), b.get("h_forced"))   # + a fan's forced h, if any
                new[key] = h
                worst = max(worst, abs(h / nat[key] - 1))
                lines.append(f"{g} {temps[g] - ta:+.1f} K -> {h:.2f}")
            log(f"natural convection, solve {it}: h W/m²K " + ", ".join(lines) + f" (largest change {100 * worst:.1f} %)")
            if worst >= N.TOL:
                nat, settled = new, False
        if copper is not None:
            settled = copper.step(node_temperatures(case_dir), moved=not settled) and settled
            copper.save(case_dir, pictures=settled)
        if settled:
            break
        if nat:
            write_sif(case_dir, proj, info, log=lambda m: None, precond=precond, nat_h=nat, **kw)
        log(f"running {'SPARTA (our FE assembly, fem.py)' if engine == 'own' else 'ElmerSolver'} for case '{case}' again ...")
        ok, problem, _ = _run_case(case_dir, engine, log, base, own_backend(proj))
        if not ok:
            return False, problem
    return True, None


def write_sif(case_dir: Path, proj: dict, info: dict, log=print, precond: str | None = None,
              via_k: dict | None = None, mask_split: dict | None = None, mask_op: dict | None = None,
              nat_h: dict | None = None, tile_bcs: dict | None = None) -> dict:
    """tile_bcs (forced air, airbox.run_board_loop): {"tiles": {tile group:
    (h, T_ext C, emissivity)}, "replaced": [original groups], "mask_r":
    {tile group: m2K/W}}. The convection parts on the replaced groups are
    dropped and every tile gets its own Robin part ("Airflow"); radiation, if
    any, goes to the ambient (T_rad). A tile on a masked board face (mask_r,
    airbox.tile_mask_r) gets the solder mask's t/k in series with its h, as
    bc_parts does for every other boundary (part R_mask)."""
    bodies, bcs = read_names(case_dir / "mesh")
    amb = float(proj.get("ambient_C", 25.0))
    quick = None
    if not tile_bcs and info and info.get("outline"):
        # forced air, quick method: one textbook h on every convection face
        from . import airbox as _airbox
        quick = _airbox.quick_for(proj, info)
        if quick:
            proj = _airbox.apply_quick(proj, quick["h"])
            log(f"forced air, quick method: the flat-plate h_F = {quick['h']:.1f} W/m²K (over {quick['L_mm']:.0f} mm "
                f"at {quick['U']:.2f} m/s) blended per surface with natural convection, (h_N³ + h_F³)^(1/3)")
    nat_h = nat_h if nat_h is not None else proj.get("_natural_h")   # frozen for superposition variants
    parts = bc_parts(proj, bcs, mask_split, mask_op, log=log, info=info, nat_h=nat_h)
    if tile_bcs:
        rep_ = set(tile_bcs["replaced"])
        parts = [b for b in parts if not (b["type"] == "convection" and set(b["groups"]) & rep_)]
        mr = tile_bcs.get("mask_r") or {}
        for t, (h, te, eps) in tile_bcs["tiles"].items():
            if t in bcs:
                rm = float(mr.get(t) or 0.0)
                he = 1.0 / (1.0 / float(h) + rm) if rm > 0 and float(h) > 0 else float(h)
                parts.append(dict(name="Airflow", type="convection", bc_type="convection",
                                  groups=[t], h=he, T=float(te), T_rad=amb, emissivity=float(eps or 0.0), part=t,
                                  **({"R_mask": rm, "h_air": float(h)} if rm > 0 else {})))
    has_fixed = any(b["type"] == "fixed" for b in parts)
    radiation = any(b["type"] == "convection" and float(b.get("emissivity") or 0) > 0 for b in parts)
    # superposition variants (analysis.coupling): radiation linearised at a solved case's temperatures
    rad_lin = bool(radiation and proj.get("_rad_lin"))
    (case_dir / "rad_lin.npy").unlink(missing_ok=True)
    if rad_lin:
        write_rad_lin(case_dir, proj["_rad_lin"])

    L = ["Check Keywords Warn", "",
         "Header", '  Mesh DB "." "mesh"', "End", "",
         "Simulation",
         "  Coordinate System = Cartesian",
         "  Coordinate Scaling = Real 0.001",
         "  Simulation Type = Steady State",
         "  Steady State Max Iterations = 1",
         "  Output Intervals = 1",
         "  Use Mesh Names = Logical True",
         *(['  Restart File = "rad_lin.result"', "  Restart Position = 0"] if rad_lin else []),
         "End", "",
         "Constants", "  Stefan Boltzmann = Real 5.670374e-08", "End", "",
         "Initial Condition 1", f"  Temperature = Real {amb + K0}", "End", "",
         "Equation 1", "  Active Solvers(1) = 1", "End", ""]
    kmap, bf = {}, {}
    for n, (name, bid) in enumerate(sorted(bodies.items(), key=lambda x: x[1]), 1):
        k = body_conductivity(name, info, proj, via_k)
        if isinstance(k, tuple):           # anisotropic: (kx, ky, kz), z = board normal
            kmap[name] = k[2]
            kline = f"  Heat Conductivity(3,3) = Real {k[0]:.6g} 0 0  0 {k[1]:.6g} 0  0 0 {k[2]:.6g}"
        else:
            kmap[name] = k
            kline = f"  Heat Conductivity = Real {k:.6g}"
        L += [f"Material {n}", f'  Name = "{name}"', kline, "  Density = Real 1.0", "End", ""]
        L += [f"Body {n}", f'  Name = "{name}"', f"  Target Bodies(1) = {bid}", "  Equation = 1",
              f"  Material = {n}", "  Initial Condition = 1"]
        if name.startswith("src_"):
            pw = body_power(name, info, proj)
            vol = info["volumes"][name]["volume_mm3"] * 1e-9
            if pw and vol > 0:
                bf[name] = (len(bf) + 1, pw / vol, pw)
                L += [f"  Body Force = {bf[name][0]}"]
        L += ["End", ""]
    for name, (i, q, _) in bf.items():
        L += [f"Body Force {i}", f'  Name = "heat_{name}"', f"  Heat Source = Real {q:.8e}", "End", ""]

    used_bcs = []
    nbc = 0
    for bc in parts:
        groups = bc["groups"]
        ids = [bcs[g] for g in groups]
        nbc += 1
        L += [f"Boundary Condition {nbc}", f'  Name = "{bc["name"]}"',
              f"  Target Boundaries({len(ids)}) = {' '.join(map(str, ids))}"]
        if bc["type"] == "fixed":
            L += [f"  Temperature = Real {float(bc['T']) + K0}", "  Save Scalars = Logical True"]
        elif bc["type"] == "convection":
            L += [f"  Heat Transfer Coefficient = Real {float(bc.get('h', 0))}",
                  f"  External Temperature = Real {float(bc.get('T', amb)) + K0}"]
            if float(bc.get("emissivity") or 0) > 0:
                L += ['  Radiation = String "Idealized"', f"  Emissivity = Real {float(bc['emissivity'])}",
                      f"  Radiation External Temperature = Real {float(bc.get('T_rad', bc.get('T', amb))) + K0}"]
        elif bc["type"] == "flux":
            L += [f"  Heat Flux = Real {float(bc.get('q', 0))}"]
        L += ["End", ""]
        used_bcs.append(dict(bc, groups=groups, ids=ids))

    L += ["Solver 1",
          '  Equation = "Heat Equation"',
          '  Procedure = "HeatSolve" "HeatSolver"',
          '  Variable = "Temperature"',
          "  Calculate Loads = Logical True",
          "  Stabilize = Logical True",
          *SOLVERS[precond or default_precond(proj)],
          f"  Linear System Max Iterations = {3000 if (precond or default_precond(proj)) == 'cg' else 5000}",
          f"  Linear System Convergence Tolerance = {linear_tolerance(proj, info.get('elements')):.1e}",
          "  Linear System Residual Output = 50",
          # rad_lin: one Picard step from the restart field = radiation h frozen at it (linear)
          f"  Nonlinear System Max Iterations = {30 if radiation and not rad_lin else 1}",
          "  Nonlinear System Convergence Tolerance = 1.0e-7",
          "  Nonlinear System Newton After Iterations = 3",
          "  Nonlinear System Newton After Tolerance = 1.0e-3",
          "  Steady State Convergence Tolerance = 1.0e-6",
          "End", "",
          "Solver 2",
          '  Exec Solver = "After Simulation"',
          '  Equation = "SaveScalars"',
          '  Procedure = "SaveData" "SaveScalars"',
          '  Filename = "scalars.dat"',
          *(['  Variable 1 = "Temperature Loads"', '  Operator 1 = "boundary sum"',
             '  Variable 2 = "Temperature"', '  Operator 2 = "max"'] if has_fixed else
            ['  Variable 1 = "Temperature"', '  Operator 1 = "max"']),
          "End", "",
          "Solver 3",
          '  Exec Solver = "After Simulation"',
          '  Equation = "ResultOutput"',
          '  Procedure = "ResultOutputSolve" "ResultOutputSolver"',
          '  Output File Name = "case"',
          "  Vtu Format = Logical True",
          "  Ascii Output = Logical True",
          "  Save Geometry Ids = Logical True",
          "  Coordinate Scaling Revert = Logical True",
          "End", ""]
    (case_dir / "case.sif").write_text("\n".join(L))
    (case_dir / "ELMERSOLVER_STARTINFO").write_text("case.sif\n1\n")
    meta = dict(case=case_dir.name, bodies=bodies, boundaries=bcs, conductivity=kmap,
                vias=(via_k or {}).get("_types"),
                heat_sources={n: dict(power=pw, q_W_m3=q) for n, (i, q, pw) in bf.items()},
                bcs=used_bcs, ambient_C=amb, radiation=radiation, rad_linearised=rad_lin, fixed_loads_saved=has_fixed,
                natural_h={b["nat_key"]: b["h_natural"] for b in used_bcs if b.get("nat_key")} or None,
                forced_quick=quick,
                project={k: v for k, v in proj.items() if not k.startswith("_")})
    (case_dir / "case.json").write_text(json.dumps(meta, indent=1))
    return meta


# ---------------------------------------------------------------- linearised radiation
def write_rad_lin(case_dir: Path, lin: dict):
    """The temperature field a superposition variant linearises radiation at
    (lin: {"T_C": nodal temperatures, "X": their coordinates (mm)}, from a
    solved case on the same mesh), as both solvers read it:
      <case>/rad_lin.npy          nodal K in the mesh's node order (fem.py,
                                  results.Case for the boundary heat)
      <case>/mesh/rad_lin.result  Elmer restart file holding Temperature
                                  (Elmer's text mesh only)
    With "Restart File" and Nonlinear System Max Iterations = 1, Elmer makes
    one Picard step from it: radiation h = eps sigma (T*^2 + Tr^2)(T* + Tr)
    at the restart field, then one linear solve; fem.py does the same."""
    import numpy as np
    T = np.asarray(lin["T_C"], float) + K0
    Xs = np.asarray(lin["X"], float)
    mesh = case_dir / "mesh"
    if (mesh / "mesh.npz").exists():
        from .mesh_io import load_npz
        Xm = load_npz(mesh / "mesh.npz")["X"]
    else:
        Xm = np.loadtxt(mesh / "mesh.nodes", usecols=(2, 3, 4), ndmin=2)
    if Xm.shape != Xs.shape:
        raise RuntimeError(f"radiation linearisation: the case has {len(Xs)} nodes, the mesh {len(Xm)}; "
                           "solve the case again first")
    # the result VTU keeps the mesh's node order (both solvers); results.Case reads rad_lin.npy in it too
    if not np.allclose(Xm, Xs, rtol=0, atol=1e-6 * max(1.0, float(np.abs(Xm).max()))):
        raise RuntimeError("radiation linearisation: the case's nodes do not match the mesh; solve the case again first")
    np.save(case_dir / "rad_lin.npy", T)
    if (mesh / "mesh.npz").exists():
        return                                   # the own solver: rad_lin.npy is all it reads
    n = len(T)
    # the layout ElmerSolver 9 writes with Binary Output = False (identity node -> value permutation)
    head = [" ASCII 3", "!File started at: kitherm (radiation linearisation)", " Degrees of freedom: ",
            f"temperature              : {n:8d} {n:8d}   1 : heat equation", " Total DOFs:            1",
            f" Number Of Nodes: {n:12d}", "Time:       1      1  1.00000000E+000", "temperature",
            f"Perm: {n:12d} {n:12d}"]
    perm = "\n".join(f"{i:11d} {i:10d}" for i in range(1, n + 1))
    vals = "\n".join(f"{v:.16E}" for v in T)
    (mesh / "rad_lin.result").write_text("\n".join(head) + "\n" + perm + "\n" + vals + "\n")


# ---------------------------------------------------------------- run a case
FATAL = ("Numerical Error", "System diverged", "Too many iterations",
         "Segmentation fault", "Program received signal")


def check_solver_log(text: str, case_dir: Path):
    """(ok, message). Elmer prints 'ERROR::' for some non-fatal conditions
    (e.g. a flat, zero-volume element), so success means: it finished, the
    VTU exists, and no fatal message appears."""
    import re
    fatal = [f for f in FATAL if f in text]
    finished = "ALL DONE" in text
    vtu = any(case_dir.rglob("case*.vtu"))
    if fatal or not finished or not vtu:
        why = ", ".join(fatal) or ("did not finish" if not finished else "no result file written")
        return False, why
    degenerate = set(re.findall(r"Degenerate 3D element:\s*(\d+)", text))
    if degenerate:
        return True, (f"Elmer found {len(degenerate)} degenerate (zero-volume) element(s) "
                      f"({', '.join(sorted(degenerate)[:5])}); they carry no heat, results are "
                      "usually unaffected. Check the energy balance; rebuilding with a slightly "
                      "different mesh size removes them.")
    other = [l for l in text.splitlines() if l.startswith("ERROR::")]
    if other:
        return True, "Elmer reported: " + "; ".join(dict.fromkeys(other))[:300]
    return True, ""

def solve(proj: dict, case: str | None = None, log=print, engine: str | None = None, runner=None) -> Path:
    """Solve one case. engine: "elmer" (default) or "own" (fem.py + SPARTA,
    prototype; see solver_engine). Both get the same case.sif and mesh.
    runner(case_dir, log) -> (ok, problem, text): with the own engine, run
    this instead of fem.solve_case once the case folder is written (the
    coupling study's superposition solve, fem.solve_case_units)."""
    engine = solver_engine(engine, proj)
    from .current import heat
    check_currents(proj, engine)
    if engine == "own":
        _check_own(log)
    out = P.output_dir(proj)
    case = P.safe(case or proj.get("case") or "baseline")
    info_file = out / "model.json"
    if not info_file.exists():
        raise RuntimeError("No mesh yet: build the mesh first.")
    info = json.loads(info_file.read_text())
    if not info.get("elements") or info.get("hash") != geometry_hash(proj, P.board_path(proj)):
        raise RuntimeError("The mesh is out of date (board, sources, region or mesh settings "
                           "changed since it was built). Build the mesh again.")
    msh = out / "model.msh"
    # one base folder per run for command-prefix mode (it is bind-mounted
    # once and reused): the git top level, else the project folder
    try:
        top = subprocess.run(["git", "-C", str(out), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:      # noqa: BLE001
        top = ""
    base = Path(top) if top else out.parent
    # hard links: every case shares the mesh files instead of copying them
    # (about 240 MB per case on a 4 M-element model); copy if linking fails
    def _link_or_copy(src, dst):
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    case_dir = out / case
    if engine == "own":
        # the own solver reads the mesh straight from model.msh, cached as one
        # binary file (mesh_io.cached): no Elmer text files
        from . import mesh_io
        npz = mesh_io.cached(out, "model.msh", log=log)
        if case_dir.exists():
            shutil.rmtree(case_dir)
        (case_dir / "mesh").mkdir(parents=True)
        _link_or_copy(npz, case_dir / "mesh" / "mesh.npz")
        mesh_io.write_names(mesh_io.load_npz(npz), case_dir / "mesh")
    else:
        mesh_dir = out / "elmer_mesh"
        if not (mesh_dir / "mesh.names").exists() or (mesh_dir / "mesh.names").stat().st_mtime < msh.stat().st_mtime:
            if mesh_dir.exists():
                shutil.rmtree(mesh_dir)
            convert_mesh(out, "model.msh", "elmer_mesh", log=log, base=base)
        if case_dir.exists():
            shutil.rmtree(case_dir)
        case_dir.mkdir(parents=True)
        shutil.copytree(mesh_dir, case_dir / "mesh", copy_function=_link_or_copy)
    label = {"cg": "CG + ILU2", "ilu": "BiCGStab + ILU2", "multigrid": "BiCGStab + multigrid",
             "direct": "direct (UMFPACK)", "mumps": "direct (MUMPS)", "own": "our own FE assembly, fem.py"}
    # via types that need a 2D cell (materials.via_model; cached in <out>/via_cells)
    from . import via_cell
    via_k = via_cell.resolve(proj, info, out, log=log, base=base, engine=engine)
    n2d = sum(1 for t in via_k["_types"] if t["model"] == "2D cell")
    if via_k["_types"]:
        log(f"vias: {len(via_k['_types'])} type(s), {n2d} with a 2D cell (via model: {proj['materials'].get('via_model') or 'auto'})")
    from . import mask as _mask
    mask_split = _mask.split_case_mesh(case_dir, proj, info, out, log=log)
    mask_op = _mask._cached_openings(proj, out) if _mask.mode(proj) == "board" else None
    copper = None
    if proj.get("_copper_loss"):                 # superposition variants: a solved case's loss, frozen
        heat.copy(proj["_copper_loss"], case_dir)
    else:
        copper = copper_heat(proj, case_dir, info, log)
        if copper is not None:
            copper.step(None)
            copper.save(case_dir)
    chain = ["own"] if engine == "own" else solver_chain(proj, info.get("nodes"), info, direct=direct_method(log))
    for precond in chain:
        sif_precond = None if precond == "own" else precond      # the own solver ignores the linear-system keys
        write_sif(case_dir, proj, info, log=log, precond=sif_precond, via_k=via_k, mask_split=mask_split, mask_op=mask_op)
        log(f"running {'SPARTA' if engine == 'own' else 'ElmerSolver'} for case '{case}' ({label[precond]}) ...")
        if runner is not None and engine == "own":
            ok, problem, text = runner(case_dir, log)
        else:
            ok, problem, text = _run_case(case_dir, engine, log, base, own_backend(proj))
        if ok:
            try:
                ok, problem = _settle(case_dir, proj, info, out, case, sif_precond, log, base,
                                      dict(via_k=via_k, mask_split=mask_split, mask_op=mask_op), engine, copper)
            except heat.Runaway:
                shutil.rmtree(case_dir)          # no steady state: nothing to show
                raise
            if not ok:
                raise RuntimeError(f"{'the SPARTA solver' if engine == 'own' else 'ElmerSolver'} failed while updating "
                                   f"the natural-convection h or the copper loss: {problem}")
        if ok:
            if problem:
                log("warning: " + problem)
            # record the real peak memory (largest child: ElmerSolver), also printed in the log
            from . import sysmem
            peak = sysmem.peak_self() if engine == "own" else sysmem.peak_children()
            try:
                meta = json.loads((case_dir / "case.json").read_text())
                meta.update(peak_mem=peak, precond=precond, engine=engine, mesh_nodes=info.get("nodes"),
                            mesh_elements=info.get("elements"))
                if engine == "own" and (case_dir / "fem_stats.json").exists():
                    fs = json.loads((case_dir / "fem_stats.json").read_text())
                    meta.update(own_backend=fs.get("backend"), own_fallbacks=fs.get("fallbacks"),
                                own_gpu=(fs.get("gpu_solves") or [None])[-1])
                (case_dir / "case.json").write_text(json.dumps(meta, indent=1))
                # the model summary this case was solved with: a later mesh
                # rebuild must not change how this case is read
                (case_dir / "model.json").write_text(json.dumps(info, indent=1))
                # surface id of every boundary triangle, in the VTU's order (the
                # case's Elmer mesh files may be cleaned up later)
                import numpy as _np
                if (case_dir / "mesh" / "mesh.npz").exists():
                    from .mesh_io import load_npz
                    ids = load_npz(case_dir / "mesh" / "mesh.npz")["bnd_id"]
                else:
                    ids = _np.loadtxt(case_dir / "mesh" / "mesh.boundary", usecols=1, dtype=_np.int64, ndmin=1)
                _np.savez_compressed(case_dir / "boundary.npz", surface=ids.astype(_np.int16))
            except (OSError, ValueError):
                pass
            if peak:
                log(f"{'SPARTA solver' if engine == 'own' else 'ElmerSolver'} peak memory {sysmem.fmt(peak)} "
                    f"({info.get('nodes')} nodes, {precond})")
            return case_dir
        log("ElmerSolver problem: " + problem)
        if precond == "mumps":
            # any MUMPS failure (not in this build after all, out of memory,
            # an MPI problem): UMFPACK comes next, as before MUMPS was used
            log("MUMPS failed; trying UMFPACK")
            continue
        unavailable = precond == "direct" and ("not installed" in text.lower() or "not available" in text.lower())
        if "Too many iterations" not in text and not unavailable:
            break
        log(f"the linear solver did not converge with {label[precond]}; trying the next one"
            if not unavailable else "UMFPACK is not part of this Elmer build; trying the next solver")
    raise RuntimeError(f"{'The SPARTA solver' if engine == 'own' else 'ElmerSolver'} failed, see {case_dir / 'solver.log'}")


if __name__ == "__main__":
    print(json.dumps(find_elmer(), indent=1))
    sys.exit(0)
