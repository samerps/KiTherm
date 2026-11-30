"""Forced-air cooling: the board <-> air loop (phase 1 core).

The detailed board model stays as it is. A separate, simplified air model
(a box minus the board slab and part boxes) carries the fan's air. The two
are coupled through *tiles*: patches of the solid's exposed surface, the
same patches in both meshes (tagged by centroid, no imprinting).

One round of the loop:
  1. the solid solve with a Robin condition per tile,
     q = h_f (T - T_ext): returns each tile's mean surface temperature;
  2. the air heat solve with each tile held at that temperature (the
     velocity comes from one flow solve, done once: forced convection,
     constant air properties, no buoyancy): returns the heat each tile
     gives the air (Elmer's nodal reaction loads, summed per tile);
  3. new tile coefficients: h_f = q / (A (T - T_in)) where that is well
     defined, T_ext = T - q / (A h_f), relaxed.

At convergence the solid and the air agree on every tile's temperature
and heat, whatever h the loop started from. With h_f = q/(A(T-T_in)) the
Robin condition is the familiar h(T - T_in) (T_ext = T_in); on tiles where
that is ill defined (T close to T_in, or heat flowing back from warm air)
h_f keeps its last value and T_ext absorbs the difference, so the fixed
point stays exact there too.

See docs/AIRFLOW_PLAN.md and case_studies/airflow_verification.
"""
from __future__ import annotations

import json
import math
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from . import elmer, mesh_io
from .results import _data_array

K0 = 273.15

# Air at about 25-30 C, 1 atm (Incropera, table A.4, 300 K)
AIR = dict(rho=1.1614, mu=1.846e-5, k=0.0263, cp=1007.0, beta=1 / 300.0)
AIR["nu"] = AIR["mu"] / AIR["rho"]
AIR["Pr"] = AIR["mu"] * AIR["cp"] / AIR["k"]
G = 9.81


# ------------------------------------------------------------------ correlations
def flat_plate_h(x_m, U, uniform_flux=False):
    """Local laminar h (W/m2K) at x (m) from a plate's leading edge, air at U (m/s).
    Isothermal: Nu_x = 0.332 Re^1/2 Pr^1/3; uniform flux: 0.453 Re^1/2 Pr^1/3."""
    x = np.maximum(np.asarray(x_m, float), 1e-4)
    c = 0.453 if uniform_flux else 0.332
    return c * AIR["k"] * AIR["Pr"] ** (1 / 3) * np.sqrt(U / (AIR["nu"] * x))


def richardson(dT, L_m, U):
    """Ri = Gr / Re^2: buoyancy against the fan. << 1 forced, ~1 mixed, >> 1 natural."""
    Gr = G * AIR["beta"] * dT * L_m ** 3 / AIR["nu"] ** 2
    Re = U * L_m / AIR["nu"]
    return Gr / Re ** 2


# ------------------------------------------------------------------ mesh helpers
def submesh(m: dict, bodies: list[str]) -> dict:
    """The part of a converted mesh (mesh_io.to_elmer) in the named bodies.
    Boundary elements between kept and dropped bodies stay, as outer
    boundaries of the kept part; nodes are renumbered."""
    keep_ids = [m["bodies"][b] for b in bodies]
    ke = np.isin(m["body"], keep_ids)
    new_el = np.zeros(len(ke) + 1, np.int64)               # old element number (1-based) -> new
    new_el[1:][ke] = np.arange(1, ke.sum() + 1)
    par = new_el[m["parents"]] if len(m["parents"]) else m["parents"]
    kb = (par > 0).any(axis=1) if len(par) else np.zeros(0, bool)
    par = np.sort(par[kb], axis=1)[:, ::-1]                # the kept parent first, 0 second
    bulk, bnd = m["bulk"][ke], m["bnd"][kb]
    used = np.unique(np.r_[bulk.ravel(), bnd.ravel()])
    renum = -np.ones(len(m["X"]), np.int64)
    renum[used] = np.arange(len(used))
    bid = m["bnd_id"][kb]
    names = {k: v for k, v in m["boundaries"].items() if v in set(bid.tolist())}
    bnum = {m["bodies"][b]: i for i, b in enumerate(bodies, 1)}      # bodies renumbered 1..n
    body = np.array([bnum[b] for b in m["body"][ke]], np.int64)
    return dict(m, X=m["X"][used], ids=None, bulk=renum[bulk], body=body, bnd=renum[bnd],
                bnd_id=bid, parents=par, bodies={b: i for i, b in enumerate(bodies, 1)}, boundaries=names)


def tri_geometry(m: dict):
    """Centroids (mm), areas (mm2) of the boundary triangles."""
    P = m["X"][m["bnd"]]
    c = P.mean(axis=1)
    a = 0.5 * np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1)
    return c, a


def grid_tile(c, size, origin=(0.0, 0.0)):
    """Tile index (i, j) on a square grid in x, y."""
    return np.floor((c[:, 0] - origin[0]) / size).astype(int), np.floor((c[:, 1] - origin[1]) / size).astype(int)


def box_face(c, box, tol=1e-3):
    """Which face of an axis-aligned box (x0, y0, z0, x1, y1, z1) each point lies on."""
    out = np.array(["?"] * len(c), dtype=object)
    for k, (ax, side) in enumerate([(0, "-x"), (1, "-y"), (2, "bottom")]):
        out[np.abs(c[:, ax] - box[ax]) < tol] = side
    for ax, side in [(0, "+x"), (1, "+y"), (2, "top")]:
        out[np.abs(c[:, ax] - box[ax + 3]) < tol] = side
    return out


def retag(m: dict, tile_of: dict) -> dict:
    """Split boundary groups into tiles. tile_of: group name -> function
    (centroids, areas) -> tile name per triangle. Other groups keep their
    names. Returns a new mesh dict (and the tile areas in mm2)."""
    c, a = tri_geometry(m)
    inv = {v: k for k, v in m["boundaries"].items()}
    names = np.array([inv[i] for i in m["bnd_id"]], dtype=object)
    for g, fn in tile_of.items():
        s = names == g
        if s.any():
            names[s] = fn(c[s], a[s])
    uniq = sorted(set(names.tolist()))
    ids = {n: i for i, n in enumerate(uniq, 1)}
    area = {n: float(a[names == n].sum()) for n in uniq}
    return dict(m, bnd_id=np.array([ids[n] for n in names], np.int64), boundaries=ids, _area=area,
                _tri_name=names)


def write_mesh(m: dict, out: Path):
    mesh_io.write_elmer(m, Path(out))


# ------------------------------------------------------------------ VTU
def read_vtu(path: Path, bnd_id=None) -> dict:
    """Points (mm, with Coordinate Scaling Revert), tets, boundary triangles
    with their boundary ids, and every point field by lower-case name.
    bnd_id: the mesh's own boundary ids (mesh.boundary order, which is the
    VTU's): with "Use Mesh Names" Elmer's GeometryIds are its BC numbers
    instead (and 100 + ... for boundaries without a BC)."""
    root = ET.parse(path).getroot()
    ht = root.get("header_type", "UInt32")
    piece = root.find(".//Piece")

    def arr(parent, name):
        for da in piece.find(parent).findall("DataArray"):
            if da.get("Name") == name:
                return _data_array(da, ht), int(da.get("NumberOfComponents") or 1)
        raise KeyError(name)
    X = _data_array(piece.find("Points").find("DataArray"), ht).astype(float).reshape(-1, 3)
    conn = arr("Cells", "connectivity")[0].astype(np.int64)
    offs = arr("Cells", "offsets")[0].astype(np.int64)
    types = arr("Cells", "types")[0].astype(int)
    starts = np.r_[0, offs[:-1]]
    geom = None
    cd = piece.find("CellData")
    if cd is not None:
        for da in cd.findall("DataArray"):
            if da.get("Name", "").lower() == "geometryids":
                geom = _data_array(da, ht).astype(int)
    tet = types == 10
    tr = types == 5
    F = {}
    for da in piece.find("PointData").findall("DataArray"):
        v = _data_array(da, ht).astype(float)
        nc = int(da.get("NumberOfComponents") or 1)
        F[da.get("Name", "").lower()] = v.reshape(-1, nc) if nc > 1 else v
    tri_id = geom[tr] if geom is not None else None
    if bnd_id is not None:
        if len(bnd_id) != int(tr.sum()):
            raise ValueError(f"{path}: {int(tr.sum())} boundary triangles, the mesh has {len(bnd_id)}")
        tri_id = np.asarray(bnd_id)
    return dict(X=X, tet=conn[starts[tet][:, None] + np.arange(4)[None, :]],
                tri=conn[starts[tr][:, None] + np.arange(3)[None, :]], tri_id=tri_id, fields=F)


def _tri_areas(X, tri):
    P = X[tri]
    return 0.5 * np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1)


def tile_means(v: dict, ids: dict, field="temperature") -> dict:
    """Area-weighted mean of a nodal field over each named boundary (C for temperature)."""
    T = v["fields"][field]
    a = _tri_areas(v["X"], v["tri"])
    tm = T[v["tri"]].mean(axis=1)
    out = {}
    for n, i in ids.items():
        s = v["tri_id"] == i
        if s.any():
            out[n] = float((tm[s] * a[s]).sum() / a[s].sum()) - K0
    return out


def tile_loads(v: dict, ids: dict, fixed: list[str]) -> dict:
    """Heat (W) Elmer's nodal reaction loads give each fixed-temperature
    boundary in `fixed` (positive: into the domain). A node on several of
    them is split by its adjacent triangle area in each."""
    L = v["fields"]["temperature loads"]
    a = _tri_areas(v["X"], v["tri"])
    n = len(v["X"])
    tot = np.zeros(n)
    per = {}
    for name in fixed:
        s = v["tri_id"] == ids[name]
        w = np.zeros(n)
        np.add.at(w, v["tri"][s].ravel(), np.repeat(a[s] / 3, 3))
        per[name] = w
        tot += w
    tot[tot == 0] = 1
    return {k: float((L * w / tot).sum()) for k, w in per.items()}


def outlet_enthalpy(v: dict, outlet_id: int, normal, T_in_C) -> float:
    """rho cp integral (T - T_in) u.n dA over the outlet (W)."""
    s = v["tri_id"] == outlet_id
    tri = v["tri"][s]
    a = _tri_areas(v["X"], tri) * 1e-6
    u = v["fields"]["velocity"][tri] @ np.asarray(normal, float)
    T = v["fields"]["temperature"][tri] - K0 - T_in_C
    return float(AIR["rho"] * AIR["cp"] * ((u * T).mean(axis=1) * a).sum())


def volume_flow(v: dict, bid: int, normal) -> float:
    """integral u.n dA over a boundary (m3/s): inlet against outlet shows how
    well the discrete flow conserves mass."""
    s = v["tri_id"] == bid
    tri = v["tri"][s]
    a = _tri_areas(v["X"], tri) * 1e-6
    return float(((v["fields"]["velocity"][tri] @ np.asarray(normal, float)).mean(axis=1) * a).sum())


# ------------------------------------------------------------------ Elmer case files
def _head(post: str, restart: str | None = None, out: str | None = None, steady_iter=1, extra=(), gravity=(0, 0, -1)):
    L = ["Check Keywords Warn", "", "Header", '  Mesh DB "." "mesh"', "End", "",
         "Simulation", "  Coordinate System = Cartesian 3D", "  Coordinate Scaling = Real 0.001",
         "  Simulation Type = Steady State", f"  Steady State Max Iterations = {steady_iter}",
         "  Output Intervals = 1", "  Use Mesh Names = Logical True"]
    if restart:
        L += [f'  Restart File = "{restart}"', "  Restart Position = 0"]
    if out:
        L += [f'  Output File = "{out}"', "  Binary Output = Logical True"]
    L += [*extra, "End", "",
          "Constants", f"  Gravity(4) = {gravity[0]:g} {gravity[1]:g} {gravity[2]:g} {G}",
          "  Stefan Boltzmann = Real 5.670374e-08", "End", ""]
    return L


AIR_MATERIAL = ["  Density = Real {rho}", "  Viscosity = Real {mu}", "  Heat Conductivity = Real {k}",
                "  Heat Capacity = Real {cp}", "  Heat Expansion Coefficient = Real {beta}"]


def _air_material(n, T_ref_C):
    return [f"Material {n}", '  Name = "air"', *[s.format(**AIR) for s in AIR_MATERIAL],
            f"  Reference Temperature = Real {T_ref_C + K0}", "End", ""]


def _flow_solver(n, exec_never=False, relax=0.7, newton_after=6, max_nl=40, tol=1.0e-5):
    L = [f"Solver {n}", '  Equation = "Navier-Stokes"', '  Procedure = "FlowSolve" "FlowSolver"',
         '  Variable = "Flow Solution[Velocity:3 Pressure:1]"', '  Stabilization Method = String "Stabilized"']
    if exec_never:
        return L + ['  Exec Solver = "Never"', "End", ""]
    return L + ["  Linear System Solver = Iterative", "  Linear System Iterative Method = BiCGStabl",
                "  BiCGStabl Polynomial Degree = 4", "  Linear System Preconditioning = ILU1",
                "  Linear System Max Iterations = 1000", "  Linear System Convergence Tolerance = 1.0e-8",
                "  Linear System Residual Output = 100",
                f"  Nonlinear System Max Iterations = {max_nl}",
                f"  Nonlinear System Convergence Tolerance = {tol:.1e}",
                f"  Nonlinear System Newton After Iterations = {newton_after}",
                "  Nonlinear System Newton After Tolerance = 1.0e-3",
                f"  Nonlinear System Relaxation Factor = {relax}",
                "  Steady State Convergence Tolerance = 1.0e-5", "End", ""]


def _heat_solver(n, nonlinear=1):
    return [f"Solver {n}", '  Equation = "Heat Equation"', '  Procedure = "HeatSolve" "HeatSolver"',
            '  Variable = "Temperature"', "  Calculate Loads = Logical True", "  Stabilize = Logical True",
            "  Linear System Solver = Iterative", "  Linear System Iterative Method = BiCGStabl",
            "  BiCGStabl Polynomial Degree = 4", "  Linear System Preconditioning = ILU1",
            "  Linear System Max Iterations = 2000", "  Linear System Convergence Tolerance = 1.0e-10",
            "  Linear System Residual Output = 100",
            f"  Nonlinear System Max Iterations = {nonlinear}", "  Nonlinear System Convergence Tolerance = 1.0e-7",
            "  Steady State Convergence Tolerance = 1.0e-6", "End", ""]


def _output_solver(n, name):
    return [f"Solver {n}", '  Exec Solver = "After Simulation"', '  Equation = "ResultOutput"',
            '  Procedure = "ResultOutputSolve" "ResultOutputSolver"', f'  Output File Name = "{name}"',
            "  Vtu Format = Logical True", "  Ascii Output = Logical True", "  Save Geometry Ids = Logical True",
            "  Coordinate Scaling Revert = Logical True", "End", ""]


def _bc(n, name, ids, lines):
    return [f"Boundary Condition {n}", f'  Name = "{name}"',
            f"  Target Boundaries({len(ids)}) = {' '.join(map(str, ids))}", *lines, "End", ""]


def flow_bcs(flow: dict, U: float, axis: int = 0, sign: float = 1.0):
    """FlowSolve lines per boundary group. flow: name -> 'inlet' | 'outlet'
    | 'slip-x' / 'slip-y' / 'slip-z' (normal velocity 0 on an axis plane)
    | 'wall' (no-slip). The air moves along `axis`, in the direction of `sign`."""
    out = {}
    for g, kind in flow.items():
        if kind == "inlet":
            out[g] = [f"  Velocity {k + 1} = Real {sign * U if k == axis else 0.0}" for k in range(3)]
        elif kind == "wall":
            out[g] = [f"  Velocity {k + 1} = Real 0.0" for k in range(3)]
        elif kind.startswith("slip-"):
            out[g] = [f"  Velocity {'xyz'.index(kind[-1]) + 1} = Real 0.0"]
        else:
            out[g] = []
    return out


def write_flow_sif(d: Path, bcs: dict, flow: dict, U: float, T_in: float, axis=0, relax=0.7, sign=1.0,
                   newton_after=6, max_nl=40, tol=1.0e-5):
    """The flow alone (isothermal air, no buoyancy): saves flow.result for the heat rounds.
    newton_after: Picard iterations before Newton (a large number: Picard only;
    the ILU(1) of the Newton system stalled for > 18 min on the 4-layer buck DC-DC board with
    surface cells, where every Picard factorisation took 3 s)."""
    fl = flow_bcs(flow, U, axis, sign)
    L = _head("flow", out="flow.result")
    L += ["Body 1", '  Name = "air"', f"  Target Bodies(1) = 1", "  Equation = 1", "  Material = 1",
          "  Initial Condition = 1", "End", "",
          "Initial Condition 1", *[f"  Velocity {k + 1} = Real {sign * U if k == axis else 0.0}" for k in range(3)],
          f"  Temperature = Real {T_in + K0}", "End", "",
          "Equation 1", "  Active Solvers(1) = 1", "End", ""]
    L += _air_material(1, T_in)
    n = 0
    for g, lines in fl.items():
        if lines and g in bcs:
            n += 1
            L += _bc(n, g, [bcs[g]], lines)
    L += _flow_solver(1, relax=relax, newton_after=newton_after, max_nl=max_nl, tol=tol) + _output_solver(2, "flow")
    (d / "flow.sif").write_text("\n".join(L))


def write_air_heat_sif(d: Path, name: str, bcs: dict, T_in: float, tiles_T: dict, inlet: str,
                       flux: dict | None = None):
    """Air temperature with the saved velocity: tiles held at their temperatures
    (or a heat flux, W/m2, for checks), the inlet at T_in, everything else insulated."""
    L = _head(name, restart="flow.result")
    L += ["Body 1", '  Name = "air"', "  Target Bodies(1) = 1", "  Equation = 1", "  Material = 1",
          "  Initial Condition = 1", "End", "",
          "Initial Condition 1", f"  Temperature = Real {T_in + K0}", "End", "",
          "Equation 1", "  Active Solvers(2) = 1 2", "  Convection = Computed", "End", ""]
    L += _air_material(1, T_in)
    n = 1
    L += _bc(n, inlet, [bcs[inlet]], [f"  Temperature = Real {T_in + K0}"])
    for g, T in tiles_T.items():
        n += 1
        L += _bc(n, g, [bcs[g]], [f"  Temperature = Real {T + K0}"])
    for g, q in (flux or {}).items():
        n += 1
        L += _bc(n, g, [bcs[g]], [f"  Heat Flux = Real {q}"])
    L += _flow_solver(1, exec_never=True) + _heat_solver(2) + _output_solver(3, name)
    (d / f"{name}.sif").write_text("\n".join(L))


STILL_DT, STILL_STEPS_FIRST, STILL_STEPS_NEXT = 0.25, 24, 8   # still air: pseudo-time steps (s, count)


def still_air_options(round_no: int) -> dict:
    """write_buoyant_air_sif options for still air (0 m/s): pseudo-time steps
    (more in the first round, from rest; fewer from a restart) and the heat
    solved first. No initial upward speed: with the box open at the top and
    the bottom (and Boussinesq's pressure without the hydrostatic part) a
    uniform updraft costs nothing to keep, so 0.05 m/s at the start stayed as
    a draft through the box, 8x the plume's own flow, and cooled the study's
    block 5 K below the coupled run."""
    return dict(heat_first=True, w0=0.0, relax=1.0, flow_iters=3,
                transient=(STILL_DT, STILL_STEPS_FIRST if round_no <= 1 else STILL_STEPS_NEXT))


def _pseudo_time(L: list, dt: float, steps: int) -> list:
    """Steady state reached by implicit time steps (BDF1) instead of steady
    iterations: still air. From rest, the steady iterations' first flow solve
    has only viscosity against the buoyancy (no inlet velocity anywhere) and
    the iterative solver stalled or diverged; with the time term each step's
    flow solve converges in a few iterations (the study's block settled in
    about 15-20 steps of 0.25 s)."""
    i = L.index("  Simulation Type = Steady State")
    L = L[:i] + ["  Simulation Type = Transient", "  Timestepping Method = BDF", "  BDF Order = 1",
                 f"  Timestep Sizes = {dt}", f"  Timestep Intervals = {int(steps)}",
                 "  Steady State Max Iterations = 1"] + L[i + 2:]
    return [s if s != "  Output Intervals = 1" else f"  Output Intervals = {int(steps)}" for s in L]


def write_buoyant_air_sif(d: Path, name: str, bcs: dict, flow: dict, U: float, T_in: float, tiles_T: dict,
                          ambient: list[str], axis=0, sign=1.0, gravity=(0, 0, -1), restart: str | None = None,
                          relax=0.5, steady_iter=60, flow_iters=6, tol=1.0e-5, heat_first=False, w0=0.0,
                          direct=False, transient=None):
    """The air's flow and temperature together, with buoyancy (Boussinesq), for
    one round of the buoyant loop: the tiles held at the board's temperatures,
    the `ambient` faces at T_in (the inlet; in still air the open faces the
    air comes in through). flow: name -> kind as flow_bcs ('open' or
    'outlet': no velocity condition, traction-free). Writes <name>.result
    (binary) for the next round's restart, and <name>_t0001.vtu.
    Still air from rest: heat_first and w0 (an initial upward speed, m/s)
    keep the first pass from spreading the heat by conduction alone into a
    large warm cloud, whose buoyancy, met by viscosity only (the flow starts
    at rest), drove the next flow solve to m/s and divergence."""
    fl = flow_bcs(flow, U, axis, sign)
    L = _head(name, restart=restart, out=f"{name}.result", steady_iter=steady_iter, gravity=gravity)
    if transient:
        L = _pseudo_time(L, *transient)
    v0 = [sign * U if k == axis else 0.0 for k in range(3)]
    for k in range(3):
        v0[k] -= w0 * gravity[k]                  # up: against gravity
    L += ["Body 1", '  Name = "air"', "  Target Bodies(1) = 1", "  Equation = 1", "  Material = 1",
          "  Initial Condition = 1", "  Body Force = 1", "End", "",
          "Initial Condition 1", *[f"  Velocity {k + 1} = Real {v0[k]}" for k in range(3)],
          f"  Temperature = Real {T_in + K0}", "End", "",
          "Equation 1", "  Active Solvers(2) = 1 2", "  Convection = Computed", "End", "",
          "Body Force 1", '  Name = "buoyancy"', "  Boussinesq = Logical True", "End", ""]
    L += _air_material(1, T_in)
    n = 0
    amb = set(ambient)
    for g, lines in fl.items():
        if g not in bcs or g in tiles_T:
            continue
        extra = [f"  Temperature = Real {T_in + K0}"] if g in amb else []
        if lines or extra:
            n += 1
            L += _bc(n, g, [bcs[g]], lines + extra)
    for g in sorted(amb - set(fl)):
        if g in bcs:
            n += 1
            L += _bc(n, g, [bcs[g]], [f"  Temperature = Real {T_in + K0}"])
    for g, T in tiles_T.items():
        n += 1
        L += _bc(n, g, [bcs[g]], [f"  Velocity {k + 1} = Real 0.0" for k in range(3)] + [f"  Temperature = Real {T + K0}"])
    # the flow and the heat iterate (steady-state iterations): a few flow
    # iterations per pass; from a restart a round needs only a few passes
    fsol = _flow_solver(2 if heat_first else 1, relax=relax, newton_after=1000, max_nl=flow_iters, tol=tol)
    if direct:                                     # still air: the iterative solve stalled (no inlet velocity)
        fsol = [s for s in fsol if not s.startswith(("  Linear System Iterative", "  BiCGStabl", "  Linear System Preconditioning",
                                                     "  Linear System Solver"))]
        fsol.insert(-2, "  Linear System Solver = Direct")
        fsol.insert(-2, "  Linear System Direct Method = Umfpack")
    if heat_first:                                 # Elmer runs the solvers in their number order
        L += _heat_solver(1) + fsol
    else:
        L += fsol + _heat_solver(2)
    L += _output_solver(3, name)
    (d / f"{name}.sif").write_text("\n".join(L))


def steady_passes(log_path: Path) -> dict:
    """How the buoyant run's steady-state iterations went: passes, and the
    last change of the flow and the temperature."""
    try:
        txt = Path(log_path).read_text(errors="replace")
    except OSError:
        return {}
    its = [int(x) for x in re.findall(r"SS \(ITER=(\d+)\)", txt)]
    ch = re.findall(r"SS \(ITER=\d+\) \(NRM,RELC\): \(\s*[-\d.Ee+]+\s+([-\d.Ee+]+)\s*\) :: (\w[\w\- ]*)", txt)
    last = {}
    for v, eq in ch:
        last[eq.strip()] = float(v)
    return dict(passes=max(its) if its else 0, last_change=last)


def write_solid_sif(d: Path, name: str, bodies: dict, bcs: dict, solids: dict, robin: dict, T_in: float):
    """The solid with a Robin condition per tile: robin name -> (h_f, T_ext C).
    solids: body name -> dict(k=scalar or (kx, ky, kz), q=W/m3)."""
    L = _head(name)
    L += ["Initial Condition 1", f"  Temperature = Real {T_in + K0}", "End", "",
          "Equation 1", "  Active Solvers(1) = 1", "End", ""]
    nbf = 0
    for i, (b, bid) in enumerate(sorted(bodies.items(), key=lambda x: x[1]), 1):
        s = solids[b]
        k = s["k"]
        kl = (f"  Heat Conductivity(3,3) = Real {k[0]} 0 0  0 {k[1]} 0  0 0 {k[2]}" if isinstance(k, (tuple, list))
              else f"  Heat Conductivity = Real {k}")
        L += [f"Material {i}", f'  Name = "{b}"', kl, "  Density = Real 1.0", "End", "",
              f"Body {i}", f'  Name = "{b}"', f"  Target Bodies(1) = {bid}", "  Equation = 1",
              f"  Material = {i}", "  Initial Condition = 1"]
        if s.get("q"):
            nbf += 1
            L += [f"  Body Force = {nbf}", "End", "", f"Body Force {nbf}", f"  Heat Source = Real {s['q']:.8e}"]
        L += ["End", ""]
    n = 0
    for g, (h, Te) in robin.items():
        n += 1
        L += _bc(n, g, [bcs[g]], [f"  Heat Transfer Coefficient = Real {h:.8g}",
                                  f"  External Temperature = Real {Te + K0:.8g}"])
    L += _heat_solver(1) + _output_solver(2, name)
    (d / f"{name}.sif").write_text("\n".join(L))


def write_coupled_sif(d: Path, name: str, bodies: dict, bcs: dict, flow: dict, U: float, T_in: float,
                      inlet: str, solids: dict, interface: list[str], buoyancy=False, axis=0, relax=0.7,
                      steady_iter=None, ambient: list[str] | None = None, gravity=(0, 0, -1),
                      restart: str | None = None, out: str | None = None, power_scale: float = 1.0,
                      transient=None):
    """One run, air and solid in one mesh: FlowSolve in the air, HeatSolver in
    both. Without buoyancy the flow does not depend on temperature, so one
    pass (flow, then heat) is the solution; with it they iterate.
    ambient: the faces held at T_in (default the inlet; in still air the open
    faces the air comes in through). restart / out: chain runs (a power ramp
    for still air, where the first pass's air at rest would make the board
    far too hot and the next flow solve diverge); power_scale: the heat
    sources times this."""
    fl = flow_bcs(flow, U, axis)
    amb = set(ambient if ambient is not None else [inlet])
    L = _head(name, restart=restart, out=out, steady_iter=steady_iter or (60 if buoyancy else 1), gravity=gravity)
    if transient:
        L = _pseudo_time(L, *transient)
    L += ["Initial Condition 1", *[f"  Velocity {k + 1} = Real {U if k == axis else 0.0}" for k in range(3)],
          f"  Temperature = Real {T_in + K0}", "End", "",
          "Equation 1", "  Active Solvers(2) = 1 2", "  Convection = Computed", "End", "",
          "Equation 2", "  Active Solvers(1) = 2", "End", ""]
    L += _air_material(1, T_in)
    nbf = 0
    bf = []
    if buoyancy:
        nbf += 1
        bf += [f"Body Force {nbf}", '  Name = "buoyancy"', "  Boussinesq = Logical True", "End", ""]
    L += ["Body 1", '  Name = "air"', f"  Target Bodies(1) = {bodies['air']}", "  Equation = 1", "  Material = 1",
          "  Initial Condition = 1", *(["  Body Force = 1"] if buoyancy else []), "End", ""]
    for i, b in enumerate([b for b in sorted(bodies, key=bodies.get) if b != "air"], 2):
        s = solids[b]
        k = s["k"]
        kl = (f"  Heat Conductivity(3,3) = Real {k[0]} 0 0  0 {k[1]} 0  0 0 {k[2]}" if isinstance(k, (tuple, list))
              else f"  Heat Conductivity = Real {k}")
        L += [f"Material {i}", f'  Name = "{b}"', kl, "  Density = Real 1.0", "  Heat Capacity = Real 1.0", "End", "",
              f"Body {i}", f'  Name = "{b}"', f"  Target Bodies(1) = {bodies[b]}", "  Equation = 2",
              f"  Material = {i}", "  Initial Condition = 1"]
        if s.get("q"):
            nbf += 1
            L += [f"  Body Force = {nbf}"]
            bf += [f"Body Force {nbf}", f"  Heat Source = Real {s['q'] * power_scale:.8e}", "End", ""]
        L += ["End", ""]
    L += bf
    n = 0
    for g, lines in fl.items():
        if g not in bcs:
            continue
        extra = [f"  Temperature = Real {T_in + K0}"] if g in amb else []
        if lines or extra:
            n += 1
            L += _bc(n, g, [bcs[g]], lines + extra)
    for g in sorted(amb - set(fl)):
        if g in bcs:
            n += 1
            L += _bc(n, g, [bcs[g]], [f"  Temperature = Real {T_in + K0}"])
    for g in interface:
        n += 1
        L += _bc(n, g, [bcs[g]], [f"  Velocity {k + 1} = Real 0.0" for k in range(3)])
    # with buoyancy the flow and the heat iterate (steady-state iterations):
    # a few flow iterations per pass, not a full nonlinear solve each time
    L += _flow_solver(1, relax=relax, max_nl=6 if buoyancy else 40) + _heat_solver(2) + _output_solver(3, name)
    (d / f"{name}.sif").write_text("\n".join(L))


STALL_S = 600        # the watchdog: an air solve silent for 10 min has stalled (they print every few s)


def run_sif(d: Path, sif: str, log=print, quiet=True, stall_s: float | None = STALL_S) -> float:
    """Run ElmerSolver on d/<sif>; returns the wall time (s). Raises on failure,
    and elmer.Stalled when it prints nothing for stall_s seconds."""
    t0 = time.time()
    lines = []
    rc = elmer.run(d, ["ElmerSolver", sif], log=(lines.append if quiet else log),
                   logfile=d / (Path(sif).stem + ".log"), stall_s=stall_s)
    text = "\n".join(lines)
    bad = [f for f in elmer.FATAL if f in text]
    # a diverged nonlinear solve ends without Elmer's own error: the norm blows up or turns NaN
    norms = re.findall(r"\(NRM,RELC\): \(\s*(\S+)", text)
    try:
        if norms and (not all(math.isfinite(float(x)) for x in norms[-3:]) or max(float(x) for x in norms[-3:]) > 1e8):
            bad.append("diverged (solution norm " + norms[-1] + ")")
    except ValueError:
        bad.append("diverged (solution norm " + norms[-1] + ")")
    if "NaN" in text and "Breakdown" in text:
        bad.append("linear solver breakdown (NaN)")
    if rc != 0 or bad:
        raise RuntimeError(f"ElmerSolver failed on {d / sif} ({', '.join(bad) or 'exit ' + str(rc)}); "
                           f"see {d / (Path(sif).stem + '.log')}")
    return time.time() - t0


# ------------------------------------------------------------------ the loop
def run_loop(solid_solve, air_solve, area_mm2: dict, T_in: float, h0: dict, relax=1.0, tol_q=0.005,
             tol_T=0.005, max_rounds=12, log=print, h_min=0.5, h_max=2000.0, accept=None) -> dict:
    """Couple a solid solve and an air heat solve through tiles.

    solid_solve(robin) -> (tile mean T in C, metrics dict with "Tmax"):
        robin: tile -> (h_f W/m2K, T_ext C)
    air_solve(tile T) -> heat into the air per tile (W)
    Stops when the solid and the air agree on the heat of every tile,
    sum |q_air - q_solid| < tol_q of the total, and Tmax moved by < tol_T of
    its rise over T_in, or after max_rounds. (A relative change of h per
    tile is a poor test: tiles barely warmer than the air carry no heat but
    their h jumps.) relax < 1 under-relaxes h_f and T_ext. accept: a callable
    the loop also needs True from before it stops (the air solve's own say:
    e.g. that its last round was solved tightly); False means one more round."""
    robin = {t: (float(h0[t]), T_in) for t in area_mm2}
    hist, prev_tmax = [], None
    converged = False
    for r in range(1, max_rounds + 1):
        t0 = time.time()
        Ts, met = solid_solve(robin)
        q = air_solve(Ts)
        new, guarded = {}, 0
        dh, mis = 0.0, 0.0
        for t, A in area_mm2.items():
            A_m = A * 1e-6
            dT = Ts[t] - T_in
            h_old, Te_old = robin[t]
            mis += abs(q[t] - A_m * h_old * (Ts[t] - Te_old))
            if abs(dT) > 0.05 and q[t] > 0:
                h = min(max(q[t] / (A_m * dT), h_min), h_max)
            else:
                h = h_old
                guarded += 1
            Te = Ts[t] - q[t] / (A_m * h)
            dh = max(dh, abs(h - h_old) / max(h_old, 1e-9))
            new[t] = (h, Te)
        tmax = met["Tmax"]
        dTmax = abs(tmax - prev_tmax) / max(tmax - T_in, 1e-9) if prev_tmax is not None else float("inf")
        q_tot = sum(q.values())
        mis /= max(sum(abs(x) for x in q.values()), 1e-30)
        rec = dict(round=r, Tmax=tmax, mismatch=mis, dh_rel=dh, dTmax_rel=dTmax, guarded=guarded, q_air_W=q_tot,
                   seconds=round(time.time() - t0, 1), **{k: v for k, v in met.items() if k != "Tmax"})
        hist.append(rec)
        log(f"round {r}: Tmax {tmax:.3f} C, heat mismatch {100 * mis:.2f} %, max dh {100 * dh:.1f} %, "
            f"dTmax {100 * dTmax:.3f} % of rise, "
            f"q to air {q_tot:.4f} W, guarded tiles {guarded}")
        if mis < tol_q and dTmax < tol_T:
            if accept is None or accept():
                converged = True
                break
            log("agreed, but the air's last round was solved loosely: one more round, solved tightly")
        # relax toward the air's answer (both h_f and T_ext)
        robin = {t: (relax * new[t][0] + (1 - relax) * robin[t][0],
                     relax * new[t][1] + (1 - relax) * robin[t][1]) for t in area_mm2}
        prev_tmax = tmax
    h_disp = {t: (q[t] / (area_mm2[t] * 1e-6 * (Ts[t] - T_in)) if abs(Ts[t] - T_in) > 0.05 else None)
              for t in area_mm2}
    return dict(converged=converged, rounds=len(hist), history=hist, T_tiles=Ts, q_tiles=q, h_tiles=h_disp,
                robin=robin, metrics=met)


def flow_iterations(log_path: Path) -> dict:
    """How a flow solve ended: nonlinear iterations and the last relative changes."""
    t = Path(log_path).read_text() if Path(log_path).exists() else ""
    ch = [float(x) for x in re.findall(r"NS \(ITER=\d+\) \(NRM,RELC\): \(\s*\S+\s+(\S+)\s*\) :: navier-stokes", t)]
    return dict(iterations=len(ch), last_change=ch[-1] if ch else None, last_changes=ch[-5:])


def save_json(path: Path, obj):
    Path(path).write_text(json.dumps(obj, indent=1, default=lambda o: float(o) if isinstance(o, np.floating) else str(o)))
