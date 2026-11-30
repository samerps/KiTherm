"""Via model validation: unit cells solved with a detailed via (real plated
barrel, open or filled core) and with kitherm's via model (a solid
8-sided prism of drill area, conductivity k_eff = (k_cu A_barrel + k_fill
A_core) / A_drill, fused with the copper planes).

Two cells:
  z  one via of an infinite via field under a pad: a p x p column through the
     board, 1 W into the top face, the bottom face at a fixed temperature,
     adiabatic sides (symmetry) -> R_cell = (mean T_top - T_bottom) / Q
  x  a row of 3 vias across a 3p x p strip, sides x = 0 / x = 3p at T + 1 K /
     T, top / bottom adiabatic -> in-plane conductance G = Q / dT

Three models per case:
  ref        detailed barrel + core, fine graded mesh (the reference)
  ours_fine  kitherm's prism, on a similarly fine mesh (the modelling error alone)
  ours_prod  kitherm's prism at coarse element sizes (0.35 mm, as on the 4-layer buck DC-DC board:
             the modelling plus the discretisation error the tool really has)

    python case_studies/via_validation/cells.py --work /path/to/scratch            # the sweep
    python case_studies/via_validation/cells.py --work ... --only baseline --levels 1,2,3   # reference convergence

Writes cells_results.json next to this file; the run folders go in --work.
Needs Gmsh (pip gmsh) and Elmer (found as kitherm finds it).
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from kitherm import elmer  # noqa: E402
from kitherm.model import via_k_eff  # noqa: E402
from kitherm.results import read_vtu, read_msh22, _match_nodes, K0  # noqa: E402
from kitherm.gmsh_loader import import_gmsh  # noqa: E402

K_CU, K_FR4 = 398.0, 0.3
FILL_K = {"air": 0.026, "epoxy": 0.25, "epoxy_hi": 3.0, "copper": K_CU}
# the z cell is capped by the soldered component pad (50 um SAC, k 58), as on a
# real board: heat goes into the pad, not into the open hole
BASE = dict(drill=0.3, plating=0.025, pitch=1.0, H=1.6, tcu=0.035, fill="air", inner=0, k_plane=K_CU, k_fr4=K_FR4,
            lid=0.05, k_lid=58.0)

# one parameter at a time from the baseline
SWEEP = [("baseline", {})]
SWEEP += [(f"drill_{d}", dict(drill=d)) for d in (0.2, 0.45, 0.6)]
SWEEP += [(f"plating_{int(t * 1000)}um", dict(plating=t)) for t in (0.015, 0.035)]
SWEEP += [(f"pitch_{p}", dict(pitch=p)) for p in (0.8, 1.5, 2.5)]
SWEEP += [("board_0.8", dict(H=0.8)), ("copper_70um", dict(tcu=0.070))]
SWEEP += [(f"fill_{f}", dict(fill=f)) for f in ("epoxy", "epoxy_hi", "copper")]
SWEEP += [("inner_planes_2", dict(inner=2)), ("inner_planes_4", dict(inner=4))]
# set-up check: planes ~ perfect conductors, so the via (and the FR4 beside it)
# sit between isothermal planes: R must be L / (k A_barrel) || the FR4 slab
SANITY = [("sanity_isothermal_planes", dict(k_plane=1e6))]
# the via geometry of the board-level studies (gn005_gs66508p, infineon_thinpak8x8, nexperia_an50019,
# ti_an1520_htssop under case_studies/; epc2619_halfbridge under docs/)
STUDY = [("gn005", dict(pitch=0.64, tcu=0.070)),
         ("gn005_plating_12.5um", dict(pitch=0.64, tcu=0.070, plating=0.0125)),
         ("thinpak_1.5", dict(pitch=1.5, inner=2)),
         ("thinpak_0.75", dict(pitch=0.75, inner=2)),
         # case_studies/nexperia_an50019: 0.3 mm drill (assumed), 25 um, 1.2 mm array, 2 oz, 1.6 mm FR4
         ("an50019_2l", dict(pitch=1.2, tcu=0.070)),
         ("an50019_4l", dict(pitch=1.2, tcu=0.070, inner=2)),
         # docs/epc2619_halfbridge: in-pad vias 0.198 mm, 20 um, 0.456 mm pitch, six 2 oz layers on
         # 1.55 mm, IPC-4761 type VII (epoxy fill)
         ("epc2619_6l", dict(drill=0.198, plating=0.020, pitch=0.456, H=1.55, tcu=0.070, inner=4, fill="epoxy")),
         ("epc2619_4l", dict(drill=0.198, plating=0.020, pitch=0.456, H=1.55, tcu=0.070, inner=2, fill="epoxy")),
         # case_studies/ti_an1520_htssop: DAP vias 0.2 mm, 25 um, on a 0.9 x 1.0 mm grid, 1.6 mm 4-layer
         # (2 oz outer / 1 oz inner; the cell has one copper thickness: 2 oz)
         ("an1520_dap", dict(drill=0.2, plating=0.025, pitch=0.95, H=1.6, tcu=0.070, inner=2))]


# ---- where a cell-calibrated via k could matter (axisym.py follow-up tests)
# thin boards (short vias: heat entry is a larger share)
THIN = [(f"board_{h}_d{d}", dict(H=h, drill=d)) for h in (0.4, 0.6) for d in (0.2, 0.3)] + [("board_0.8_d0.2", dict(H=0.8, drill=0.2))]


def _microvia(diel=0.060, filled=False, stacked=False, cu=0.018, plating=0.015, d_top=0.100, d_bot=0.075, pitch=0.4):
    """Laser microvia(s) L1-L2 (stacked: L1-L2-L3, copper filled), tapered.
    Bottom of the lowest plane at fixed T. The tool's prism: KiCad drill (the
    top diameter), over the drilled layers."""
    n = 2 if stacked else 1
    lay, z = [], 0.0
    for i in range(n):
        lay += [(z, z + cu, "cu"), (z + cu, z + cu + diel, "fr4")]
        z += cu + diel
    lay.append((z, z + cu, "cu"))
    H = z + cu
    segs = []
    r0, r1 = d_bot / 2, d_top / 2
    for i in range(n):
        za, zb = i * (cu + diel) + cu, (i + 1) * (cu + diel) + cu        # dielectric + the upper plane
        if filled or stacked:
            segs.append(dict(z0=za, z1=zb, r0=r0, r1=r1, t=1.0))
        else:                                                             # conformal: plated floor + wall, open dimple
            rf = r0 + (r1 - r0) * plating / (zb - za)
            segs += [dict(z0=za, z1=za + plating, r0=r0, r1=rf, t=1.0),
                     dict(z0=za + plating, z1=zb, r0=rf, r1=r1, t=plating, core="air")]
    return dict(H=H, layers=lay, drill=d_top, plating=plating, pitch=pitch, tcu=cu, inner=0, segments=segs,
                prism_span=(cu, H), fill="copper" if (filled or stacked) else "air", fill_k=K_CU if (filled or stacked) else 0.0,
                h_via=plating / 2 if not (filled or stacked) else 0.006)


MICRO = [("microvia_60um", _microvia(0.060)), ("microvia_100um", _microvia(0.100)),
         ("microvia_60um_filled", _microvia(0.060, filled=True)), ("microvia_stacked_filled", _microvia(0.060, stacked=True))]


# non-uniform through vias (0.3 mm drill, 1.6 mm board): what k_area can't express.
# "plating" / "fill" are what a user would enter, so k_area is their best guess.
def _two(z_split, lower, upper, r=0.15, t=0.025):
    return [dict(z0=0.0, z1=z_split, r0=r, r1=r, t=t, core=lower), dict(z0=z_split, z1=1.6, r0=r, r1=r, t=t, core=upper)]


NONUNI = [(f"solder_wick_{f}", dict(segments=_two(1.6 * (1 - f / 100), "air", "solder"))) for f in (30, 60)]
NONUNI += [("solder_wick_100", dict(segments=_two(0.8, "solder", "solder")))]
NONUNI += [("vippo_epoxy", dict(fill="epoxy", cap=0.020)), ("vippo_epoxy_hi", dict(fill="epoxy_hi", cap=0.020))]
NONUNI += [("knee_thin_15um", dict(segments=[dict(z0=0, z1=0.4, r0=0.15, r1=0.15, t=0.025, core="air"),
                                             dict(z0=0.4, z1=1.2, r0=0.15, r1=0.15, t=0.015, core="air"),
                                             dict(z0=1.2, z1=1.6, r0=0.15, r1=0.15, t=0.025, core="air")]))]
NONUNI += [("backdrill_0.4mm", dict(segments=[dict(z0=0, z1=0.4, r0=0.2, r1=0.2, t=0.0, core="air"),
                                              dict(z0=0.4, z1=1.6, r0=0.15, r1=0.15, t=0.025, core="air")]))]
VARIANTS = THIN + MICRO + NONUNI

def layers(c, kind="z"):
    """(z0, z1, material) bottom to top: copper planes and FR4 between them,
    and on the z cell the solder pad on top. c["layers"] gives an explicit
    stack-up instead (any "lid" entry in it is ignored); c["cap"] adds a plated
    cap (copper, not drilled) over the top, under the pad."""
    if c.get("layers"):
        out = [tuple(l) for l in c["layers"] if l[2] != "lid"]
    else:
        H, t, n = c["H"], c["tcu"], c["inner"]
        zs = [0.0] + [H * (i + 1) / (n + 1) - t / 2 for i in range(n)] + [H - t]
        out = []
        for i, z in enumerate(zs):
            out.append((z, z + t, "cu"))
            if i + 1 < len(zs):
                out.append((z + t, zs[i + 1], "fr4"))
    top = max(z1 for _, z1, _ in out)
    if c.get("cap"):
        out.append((top, top + c["cap"], "cu"))
        top += c["cap"]
    if kind == "z" and c.get("lid"):
        out.append((top, top + c["lid"], "lid"))
    return out


def seg_k(c, i):
    """Conductivity of the core of via segment i."""
    v = c["segments"][i].get("core", "air")
    return float(v) if not isinstance(v, str) else dict(FILL_K, solder=58.0)[v]


def prism_span(c):
    return tuple(c.get("prism_span") or (0.0, c["H"]))


def build(c, kind, model, level, msh: Path):
    """Gmsh model of one cell -> msh (format 2.2) with physical groups."""
    gmsh = import_gmsh()
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("cell")
    occ = gmsh.model.occ
    p, H = c["pitch"], c["H"]
    Lx, Ly = (p, p) if kind == "z" else (3 * p, p)
    centres = [(p / 2, p / 2)] if kind == "z" else [(p / 2 + i * p, p / 2) for i in range(3)]
    ro = c["drill"] / 2
    ri = ro - min(c["plating"], ro)
    lay = [(occ.addBox(0, 0, z0, Lx, Ly, z1 - z0), mat) for z0, z1, mat in layers(c, kind)]
    lid = [t for t, m in lay if m == "lid"]
    lay = [(t, m) for t, m in lay if m != "lid"]
    via_parts = []         # (tag, group)
    holes = []
    for x, y in centres:
        if model == "ref" and c.get("segments"):
            # axial segments: barrel (cone or cylinder, wall t; t >= r: solid copper) + core
            for i, sg in enumerate(c["segments"]):
                z0, z1, r0, r1, t = sg["z0"], sg["z1"], sg["r0"], sg["r1"], sg.get("t", 0.0)

                def solid(a, b):
                    return (occ.addCylinder(x, y, z0, 0, 0, z1 - z0, a) if abs(a - b) < 1e-9
                            else occ.addCone(x, y, z0, 0, 0, z1 - z0, a, b))
                holes.append(solid(r0, r1))
                if t >= min(r0, r1) - 1e-9:
                    via_parts.append((solid(r0, r1), "barrel"))
                elif t <= 1e-9:
                    via_parts.append((solid(r0, r1), f"core_{i}"))
                else:
                    outer, inner = solid(r0, r1), solid(r0 - t, r1 - t)
                    core = solid(r0 - t, r1 - t)
                    barrel = occ.cut([(3, outer)], [(3, inner)])[0][0][1]
                    via_parts += [(barrel, "barrel"), (core, f"core_{i}")]
            continue
        if model == "ref":
            outer = occ.addCylinder(x, y, 0, 0, 0, H, ro)
            holes.append(occ.addCylinder(x, y, 0, 0, 0, H, ro))
            if ri > 1e-9:
                inner = occ.addCylinder(x, y, 0, 0, 0, H, ri)
                core = occ.addCylinder(x, y, 0, 0, 0, H, ri)
                barrel = occ.cut([(3, outer)], [(3, inner)])[0][0][1]
                via_parts += [(barrel, "barrel"), (core, "core")]
            else:
                via_parts.append((outer, "barrel"))
        else:
            # kitherm's via: an 8-sided prism with the drill's area
            R8 = ro * math.sqrt(math.pi / (2 * math.sqrt(2)))
            pts = [occ.addPoint(x + R8 * math.cos(math.radians(22.5 + 45 * k)),
                                y + R8 * math.sin(math.radians(22.5 + 45 * k)), prism_span(c)[0]) for k in range(8)]
            lines = [occ.addLine(pts[k], pts[(k + 1) % 8]) for k in range(8)]
            zs0, zs1 = prism_span(c)
            s = occ.addPlaneSurface([occ.addCurveLoop(lines)])
            vol = [e for e in occ.extrude([(2, s)], 0, 0, zs1 - zs0) if e[0] == 3][0][1]
            via_parts.append((vol, "via"))
            occ.synchronize()
            holes.append(occ.copy([(3, vol)])[0][1])
    occ.synchronize()
    # the planes and FR4 with the via (or barrel + core) cut out, then fragment
    cut, _ = occ.cut([(3, t) for t, _ in lay], [(3, h) for h in holes], removeObject=True, removeTool=True)
    occ.synchronize()
    zc = {}
    for d, t in cut:
        zc[t] = occ.getCenterOfMass(d, t)[2]
    mat_of = {}
    for t, z in zc.items():
        for z0, z1, mat in layers(c, kind):
            if z0 - 1e-9 <= z <= z1 + 1e-9:
                mat_of[t] = mat
    for t in lid:                                  # the pad is not drilled
        mat_of[t] = "lid"
    objs = [(3, t) for t in mat_of] + [(3, t) for t, _ in via_parts]
    out, omap = occ.fragment(objs, [])
    occ.synchronize()
    groups: dict[str, list[int]] = {}
    srcs = [mat_of[t] for t in mat_of] + [g for _, g in via_parts]
    for g, children in zip(srcs, omap):
        for d, t in children:
            groups.setdefault(g, []).append(t)
    for g in groups:
        groups[g] = sorted(set(groups[g]))
    for g, tags in groups.items():
        pg = gmsh.model.addPhysicalGroup(3, tags)
        gmsh.model.setPhysicalName(3, pg, g)
    eps = 1e-6

    def faces(x0, y0, z0, x1, y1, z1):
        return [t for d, t in gmsh.model.getEntitiesInBoundingBox(x0 - eps, y0 - eps, z0 - eps, x1 + eps, y1 + eps, z1 + eps, 2)]
    if kind == "z":
        zt = max(z1 for _, z1, _ in layers(c, kind))
        bnd = dict(top=faces(0, 0, zt, Lx, Ly, zt), bottom=faces(0, 0, 0, Lx, Ly, 0))
    else:
        bnd = dict(left=faces(0, 0, 0, 0, Ly, H), right=faces(Lx, 0, 0, Lx, Ly, H))
    for g, tags in bnd.items():
        pg = gmsh.model.addPhysicalGroup(2, tags)
        gmsh.model.setPhysicalName(2, pg, g)
    # ---- element sizes
    f = {1: 1.0, 2: 0.7, 3: 0.5}[level]
    if model == "ours_prod":
        gmsh.option.setNumber("Mesh.MeshSizeMax", c.get("prod_size", 0.35))   # the 4-layer buck DC-DC board: 0.35 mm near heat sources
        gmsh.option.setNumber("Mesh.MeshSizeMin", 0.0)
    else:
        h_cu = min(2.0 * c["tcu"], 0.08) * f                    # the planes: lateral spreading
        h_far = min(p / 8, 0.15) * f
        via_vols = [t for g in groups if g in ("barrel", "core", "via") or g.startswith("core_") for t in groups[g]]
        via_surfs = sorted({t for v in via_vols for d, t in gmsh.model.getBoundary([(3, v)], oriented=False)})
        h_via = (c.get("h_via", c["plating"] / 2.0) if model == "ref" else c["drill"] / 8) * f
        F = gmsh.model.mesh.field
        fd = F.add("Distance")
        F.setNumbers(fd, "SurfacesList", via_surfs)
        ft = F.add("Threshold")
        F.setNumber(ft, "InField", fd)
        F.setNumber(ft, "SizeMin", h_via)
        F.setNumber(ft, "SizeMax", h_far)
        F.setNumber(ft, "DistMin", c["plating"] if model == "ref" else c["drill"] / 8)
        F.setNumber(ft, "DistMax", 3 * c["drill"])
        fc = F.add("Constant")
        F.setNumber(fc, "VIn", h_cu)
        F.setNumber(fc, "VOut", 1e9)
        F.setNumbers(fc, "VolumesList", groups.get("cu", []) + groups.get("lid", []))
        fm = F.add("Min")
        F.setNumbers(fm, "FieldsList", [ft, fc])
        F.setAsBackgroundMesh(fm)
        for k in ("Mesh.MeshSizeExtendFromBoundary", "Mesh.MeshSizeFromPoints", "Mesh.MeshSizeFromCurvature"):
            gmsh.option.setNumber(k, 0)
    gmsh.option.setNumber("Mesh.Algorithm3D", 1)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.model.mesh.generate(3)
    ntet = sum(len(x) for x in gmsh.model.mesh.getElements(3)[1])
    gmsh.write(str(msh))
    gmsh.finalize()
    return ntet


def conductivity(c, name):
    if name == "cu":
        return c["k_plane"]
    if name == "fr4":
        return c["k_fr4"]
    if name == "lid":
        return c["k_lid"]
    if name == "barrel":
        return K_CU
    if name == "core":
        return FILL_K[c["fill"]]
    if name.startswith("core_"):
        return seg_k(c, int(name[5:]))
    if name == "via":            # the pipeline's own formula, or an override (axisym.py: k_cal)
        if c.get("via_k"):
            return c["via_k"]
        return via_k_eff(c["drill"], c["plating"], K_CU, c.get("fill_k", FILL_K.get(c["fill"], 0.0)) if c["fill"] != "air" else 0.0)
    raise KeyError(name)


def solve(c, kind, model, level, work: Path, log=lambda m: None) -> dict:
    d = work / f"{kind}_{model}_L{level}"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    t0 = time.time()
    ntet = build(c, kind, model, level, d / "cell.msh")
    t1 = time.time()
    elmer.convert_mesh(d, "cell.msh", "mesh", log=lambda m: None)
    bodies, bcs = elmer.read_names(d / "mesh")
    p, H = c["pitch"], c["H"]
    A = (p * p if kind == "z" else 3 * p * p) * 1e-6
    L = ["Header", '  Mesh DB "." "mesh"', "End", "",
         "Simulation", "  Coordinate System = Cartesian", "  Coordinate Scaling = Real 0.001",
         "  Simulation Type = Steady State", "  Steady State Max Iterations = 1", "  Output Intervals = 1", "End", "",
         "Initial Condition 1", f"  Temperature = Real {K0 + 25}", "End", "",
         "Equation 1", "  Active Solvers(1) = 1", "End", ""]
    for n, (name, bid) in enumerate(sorted(bodies.items(), key=lambda x: x[1]), 1):
        L += [f"Material {n}", f"  Heat Conductivity = Real {conductivity(c, name):.9g}", "  Density = Real 1.0", "End", "",
              f"Body {n}", f"  Target Bodies(1) = {bid}", "  Equation = 1", f"  Material = {n}",
              "  Initial Condition = 1", "End", ""]
    if kind == "z":
        L += ["Boundary Condition 1", f"  Target Boundaries(1) = {bcs['top']}", f"  Heat Flux = Real {1.0 / (p * p * 1e-6):.9g}", "End", "",
              "Boundary Condition 2", f"  Target Boundaries(1) = {bcs['bottom']}", f"  Temperature = Real {K0 + 25}", "End", ""]
    else:
        L += ["Boundary Condition 1", f"  Target Boundaries(1) = {bcs['left']}", f"  Temperature = Real {K0 + 26}", "End", "",
              "Boundary Condition 2", f"  Target Boundaries(1) = {bcs['right']}", f"  Temperature = Real {K0 + 25}", "End", ""]
    nodes_est = ntet / 5
    prec = "direct" if nodes_est < 40_000 else "cg"
    L += ["Solver 1", '  Equation = "Heat Equation"', '  Procedure = "HeatSolve" "HeatSolver"', '  Variable = "Temperature"',
          "  Calculate Loads = Logical True", "  Stabilize = Logical True", *elmer.SOLVERS[prec],
          "  Linear System Max Iterations = 20000", "  Linear System Convergence Tolerance = 1.0e-10",
          "  Linear System Residual Output = 200", "  Nonlinear System Max Iterations = 1", "End", "",
          "Solver 2", '  Exec Solver = "After Simulation"', '  Equation = "ResultOutput"',
          '  Procedure = "ResultOutputSolve" "ResultOutputSolver"', '  Output File Name = "case"',
          "  Vtu Format = Logical True", "  Ascii Output = Logical True", "  Save Geometry Ids = Logical True",
          "  Coordinate Scaling Revert = Logical True", "End", ""]
    (d / "case.sif").write_text("\n".join(L))
    (d / "ELMERSOLVER_STARTINFO").write_text("case.sif\n1\n")
    rc = elmer.run(d, ["ElmerSolver", "case.sif"], log=log, logfile=d / "solver.log")
    vtu = sorted(d.rglob("case*.vtu"))
    if rc or not vtu:
        raise RuntimeError(f"ElmerSolver failed in {d} (see solver.log)")
    t2 = time.time()
    X, T, G, temp, loads, vtri, vtg = read_vtu(vtu[-1])
    temp = temp - K0
    names, (ids, mxyz), tris, tags = read_msh22(d / "cell.msh")
    m2v = _match_nodes(mxyz, X)
    pos = {int(i): j for j, i in enumerate(ids)}
    tri = m2v[np.vectorize(pos.get)(tris)]
    gname = np.array([names.get(t, (2, "?"))[1] for t in tags])
    P = X[tri]
    area = 0.5 * np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1)
    res = dict(kind=kind, model=model, level=level, tets=int(ntet), nodes=int(len(X)),
               mesh_s=round(t1 - t0, 1), solve_s=round(t2 - t1, 1), precond=prec)
    if kind == "z":
        m = gname == "top"
        Tm = float((temp[tri[m]].mean(axis=1) * area[m]).sum() / area[m].sum())
        bot = np.unique(tri[gname == "bottom"])
        q_out = float(-loads[bot].sum()) if loads is not None else None
        res.update(R_cell=(Tm - 25.0) / 1.0, T_top_mean=Tm, T_top_max=float(temp[np.unique(tri[m])].max()),
                   Q_in=1.0, Q_out=q_out)
        res["via_share"] = via_share(c, X, T, G, temp, bodies)
    else:
        left = np.unique(tri[gname == "left"])
        right = np.unique(tri[gname == "right"])
        qa = float(loads[left].sum()) if loads is not None else None
        qb = float(-loads[right].sum()) if loads is not None else None
        res.update(G=qa / 1.0 if qa is not None else None, Q_left=qa, Q_right=qb)
    return res


def via_share(c, X, T, G, temp, bodies):
    """Share of the heat crossing the middle FR4 layer that the via carries
    (average of 10 planes, flux constant in each tet times its cut area)."""
    id2 = {v: k for k, v in bodies.items()}
    name = np.array([id2.get(int(g), "?") for g in G])
    k = np.array([conductivity(c, n) for n in name])
    P4 = X[T]
    D = np.stack([P4[:, 1] - P4[:, 0], P4[:, 2] - P4[:, 0], P4[:, 3] - P4[:, 0]], axis=1)
    tt = temp[T]
    dT = np.stack([tt[:, 1] - tt[:, 0], tt[:, 2] - tt[:, 0], tt[:, 3] - tt[:, 0]], axis=1)
    gz = np.linalg.solve(D, dT[..., None])[..., 0][:, 2]
    fr4 = [l for l in layers(c) if l[2] == "fr4"]
    z0, z1, _ = fr4[len(fr4) // 2]
    tot = via = 0.0
    for fz in np.linspace(0.05, 0.95, 10):
        z = z0 + fz * (z1 - z0) + 1e-7
        dz = P4[:, :, 2] - z
        cut = np.nonzero((dz.min(axis=1) < 0) & (dz.max(axis=1) > 0))[0]
        for i in cut:
            pts = []
            for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)):
                da, db = dz[i, a], dz[i, b]
                if (da < 0) != (db < 0):
                    t = da / (da - db)
                    pts.append(P4[i, a, :2] + t * (P4[i, b, :2] - P4[i, a, :2]))
            if len(pts) < 3:
                continue
            pts = np.array(pts)
            o = np.argsort(np.arctan2(*(pts - pts.mean(axis=0)).T[::-1]))
            q = pts[o]
            ar = 0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(np.roll(q[:, 0], -1), q[:, 1]))
            w = k[i] * gz[i] * ar * 1e-3             # heat down (W): k dT/dz x area
            tot += w
            if name[i] in ("barrel", "core", "via") or name[i].startswith("core_"):
                via += w
    return via / tot if tot else None


def analytic(c) -> dict:
    """Closed-form values for the same cell."""
    ro = c["drill"] / 2
    ri = ro - min(c["plating"], ro)
    Ab = math.pi * (ro ** 2 - ri ** 2) * 1e-6
    Ac = math.pi * ri ** 2 * 1e-6
    Ad = math.pi * ro ** 2 * 1e-6
    p, H, tc = c["pitch"], c["H"], c["tcu"]
    kf = FILL_K[c["fill"]]
    L_fr4 = sum(z1 - z0 for z0, z1, m in layers(c) if m == "fr4") * 1e-3
    L_cu = sum(z1 - z0 for z0, z1, m in layers(c) if m == "cu") * 1e-3
    R_barrel = H * 1e-3 / (K_CU * Ab)                    # the app-note formula, whole board
    G_core = kf * Ac / (H * 1e-3)
    R_via = 1 / (1 / R_barrel + G_core)
    A = p * p * 1e-6
    R_fr4_slab = L_fr4 / (c["k_fr4"] * (A - Ad))
    # isothermal planes: they short the barrel where it crosses them, so the
    # via conducts only across the FR4 between them, beside the FR4 slab
    R_via_gap = 1 / (K_CU * Ab / L_fr4 + kf * Ac / L_fr4)
    R_iso = 1 / (1 / R_via_gap + 1 / R_fr4_slab)
    # parallel (Voigt) effective conductivity of the via field, planes in series
    keff = via_k_eff(c["drill"], c["plating"], K_CU, kf if c["fill"] != "air" else 0.0)
    phi = Ad / A
    kz = phi * keff + (1 - phi) * c["k_fr4"]
    R_lid = (c.get("lid") or 0) * 1e-3 / (c["k_lid"] * A)
    R_iso += R_lid
    R_parallel = L_fr4 / (kz * A) + L_cu / (c["k_plane"] * A) + R_lid
    return dict(R_barrel=R_barrel, R_via=R_via, R_isothermal_planes=R_iso, R_parallel_bound=R_parallel,
                R_lid=R_lid, k_eff=keff, phi=phi)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", help="comma-separated case names")
    ap.add_argument("--levels", default="1", help="reference refinement levels (1 = baseline sizes, 2 = 0.7x, 3 = 0.5x)")
    ap.add_argument("--kinds", default="z,x")
    ap.add_argument("--out", default=str(HERE / "cells_results.json"))
    a = ap.parse_args()
    work = Path(a.work)
    cases = SWEEP + SANITY + STUDY + VARIANTS
    if a.only:
        keep = set(a.only.split(","))
        cases = [x for x in cases if x[0] in keep]
    outf = Path(a.out)
    allres = json.loads(outf.read_text()) if outf.exists() else {}
    for name, over in cases:
        c = dict(BASE, **over)
        rec = allres.get(name, {})
        rec.update(params=c, analytic=analytic(c))
        for kind in a.kinds.split(","):
            if name.startswith("sanity") and kind == "x":
                continue
            for model in ("ref", "ours_fine", "ours_prod"):
                for lv in ([int(x) for x in a.levels.split(",")] if model == "ref" else [1]):
                    key = f"{kind}_{model}_L{lv}"
                    t = time.time()
                    try:
                        r = solve(c, kind, model, lv, work / name)
                    except Exception as e:      # noqa: BLE001
                        r = dict(error=str(e))
                    rec[key] = r
                    val = r.get("R_cell", r.get("G"))
                    print(f"{name:26s} {key:18s} {val if val is None else round(val, 4)}"
                          f"  tets {r.get('tets')}  {time.time() - t:.0f} s  {r.get('error', '')}", flush=True)
                    allres[name] = rec
                    outf.write_text(json.dumps(allres, indent=1))


if __name__ == "__main__":
    main()
