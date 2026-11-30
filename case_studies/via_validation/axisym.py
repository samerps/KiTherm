"""Via conductivity from a 2D axisymmetric cell (Elmer, Axi Symmetric).

The via model of kitherm is a solid 8-sided prism of drill area with
k_eff = (k_Cu A_barrel + k_fill A_core) / A_drill. Here each via type is
solved instead as a 2D r-z cell, the axisymmetric version of the z cell of
cells.py:

  - the plated barrel (r_i..r_o) and the core (0..r_i: air, epoxy or copper)
  - FR4 out to the equal-area cell radius r_c = p / sqrt(pi) of the via pitch
  - the copper planes at each copper layer, cut at the drill and fused with
    the barrel, and the 50 um solder pad (k 58) on top, not drilled
  - 1 W into the top face, the bottom face at a fixed temperature, the outer
    radius adiabatic (symmetry of a via field)
  -> R_ref = (mean T top - T bottom) / 1 W

An axisymmetric model holds only round shapes, so the prism is represented
by a cylinder of the same area (solid 0..r_o, conductivity k), solved for k,
and k is adjusted until R_rod(k) = R_ref (secant): the calibrated k_cal. It
carries the barrel, the fill and the plane-to-via constriction that the area
formula leaves out.

    python case_studies/via_validation/axisym.py --work /path/to/scratch            # the cells.py cases
    python case_studies/via_validation/axisym.py --work ... --only baseline,gn005
    python case_studies/via_validation/axisym.py --work ... --project case_studies/gn005_gs66508p/gn005_L1.thermal.json

Writes axisym_results.json next to this file (cases) or adds the board's via
types under "boards". The run folders go in --work.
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
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import cells  # noqa: E402
from cells import BASE, SWEEP, SANITY, STUDY, VARIANTS, FILL_K, K_CU, layers  # noqa: E402
from kitherm import elmer  # noqa: E402
from kitherm.model import via_k_eff  # noqa: E402
from kitherm.results import read_vtu, K0  # noqa: E402
from kitherm.gmsh_loader import import_gmsh  # noqa: E402

OUT = HERE / "axisym_results.json"


def fill_k(c):
    return c.get("fill_k", FILL_K.get(c.get("fill", "air"), 0.0))


def k_area(c):
    """The pipeline's own via conductivity (open hole: fill 0, as in the tool)."""
    kf = fill_k(c)
    return via_k_eff(c["drill"], c["plating"], c.get("k_cu", K_CU), kf if c.get("fill", "air") != "air" else 0.0)


def conductivity(c, name, k_rod=None):
    if name == "via":
        return k_rod if k_rod is not None else k_area(c)
    if name == "core":
        return fill_k(c)
    if name.startswith("core_"):
        return cells.seg_k(c, int(name[5:]))
    if name == "barrel":
        return c.get("k_cu", K_CU)
    return cells.conductivity(c, name)


def r_cell(c):
    return c["pitch"] / math.sqrt(math.pi)


def _layers(c):
    return layers(c)


def build(c, model, msh: Path, level=1):
    """2D r-z model (x = r, y = z) -> msh 2.2 with physical groups.
    model: 'ref' (barrel + core) or 'rod' (solid drill-size cylinder: the prism's 2D stand-in)."""
    gmsh = import_gmsh()
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("axicell")
    occ = gmsh.model.occ
    H, rc = c["H"], r_cell(c)
    ro = c["drill"] / 2
    ri = ro - min(c["plating"], ro)
    lay = _layers(c)
    rects = []                       # (tag, material)
    via = []
    if c.get("segments"):
        # layers drawn full width and cut by the via's outline (blind spans, tapers, stubs)
        def poly(pts):
            pp = [occ.addPoint(x, y, 0) for x, y in pts]
            ll = [occ.addLine(pp[k], pp[(k + 1) % len(pp)]) for k in range(len(pp))]
            return occ.addPlaneSurface([occ.addCurveLoop(ll)])
        holes = []
        if model == "ref":
            for i, sg in enumerate(c["segments"]):
                z0, z1, r0, r1, t = sg["z0"], sg["z1"], sg["r0"], sg["r1"], sg.get("t", 0.0)
                holes.append(poly([(0, z0), (r0, z0), (r1, z1), (0, z1)]))
                if t >= min(r0, r1) - 1e-9:
                    via.append((poly([(0, z0), (r0, z0), (r1, z1), (0, z1)]), "barrel"))
                elif t <= 1e-9:
                    via.append((poly([(0, z0), (r0, z0), (r1, z1), (0, z1)]), f"core_{i}"))
                else:
                    via.append((poly([(r0 - t, z0), (r0, z0), (r1, z1), (r1 - t, z1)]), "barrel"))
                    via.append((poly([(0, z0), (r0 - t, z0), (r1 - t, z1), (0, z1)]), f"core_{i}"))
        else:
            zs0, zs1 = cells.prism_span(c)
            holes.append(occ.addRectangle(0, zs0, 0, ro, zs1 - zs0))
            via.append((occ.addRectangle(0, zs0, 0, ro, zs1 - zs0), "via"))
        full = [(occ.addRectangle(0, z0, 0, rc, z1 - z0), mat) for z0, z1, mat in lay]
        keep = [(t, m) for t, m in full if m == "lid"]
        cutl = [(t, m) for t, m in full if m != "lid"]
        occ.synchronize()
        res, rmap = occ.cut([(2, t) for t, _ in cutl], [(2, h) for h in holes], removeObject=True, removeTool=True)
        occ.synchronize()
        for (_, m), children in zip(cutl, rmap):
            rects += [(t, m) for d, t in children]
        rects += keep
    else:
        for z0, z1, mat in lay:
            if mat == "lid":
                rects.append((occ.addRectangle(0, z0, 0, rc, z1 - z0), "lid"))
            else:
                rects.append((occ.addRectangle(ro, z0, 0, rc - ro, z1 - z0), mat))
    if c.get("segments"):
        pass
    elif model == "ref":
        via.append((occ.addRectangle(ri, 0, 0, ro - ri, H), "barrel"))
        if ri > 1e-9:
            via.append((occ.addRectangle(0, 0, 0, ri, H), "core"))
    else:
        via.append((occ.addRectangle(0, 0, 0, ro, H), "via"))
    objs = rects + via
    out, omap = occ.fragment([(2, t) for t, _ in objs], [])
    occ.synchronize()
    groups: dict[str, list[int]] = {}
    for (_, g), children in zip(objs, omap):
        for d, t in children:
            groups.setdefault(g, []).append(t)
    for g, tags in groups.items():
        pg = gmsh.model.addPhysicalGroup(2, sorted(set(tags)))
        gmsh.model.setPhysicalName(2, pg, g)
    eps = 1e-7
    zt = max(z1 for _, z1, _ in lay)

    def lines(x0, y0, x1, y1):
        return [t for d, t in gmsh.model.getEntitiesInBoundingBox(x0 - eps, y0 - eps, -eps, x1 + eps, y1 + eps, eps, 1)]
    for g, tags in dict(top=lines(0, zt, rc, zt), bottom=lines(0, 0, rc, 0)).items():
        pg = gmsh.model.addPhysicalGroup(1, tags)
        gmsh.model.setPhysicalName(1, pg, g)
    # ---- sizes: graded to plating / 4 at the barrel, planes resolved through their thickness
    f = {1: 1.0, 2: 0.6, 3: 0.35}[level]
    tcu = min(z1 - z0 for z0, z1, m in lay if m == "cu")
    h_via = (c.get("h_via", c["plating"] / 2.0) / 2 if model == "ref" else c["drill"] / 16) * f
    h_cu = tcu / 4 * f
    h_far = min(rc / 25, 0.05) * f
    F = gmsh.model.mesh.field
    if c.get("segments"):
        vs = [t for g in groups if g in ("barrel", "via") or g.startswith("core_") for t in groups[g]]
        vl = sorted({t for v in vs for d, t in gmsh.model.getBoundary([(2, v)], oriented=False)})
    else:
        xs = [ro, ri] if model == "ref" else [ro]
        vl = [t for x in xs for t in lines(x, 0, x, H)]
    fd = F.add("Distance")
    F.setNumbers(fd, "CurvesList", vl)
    F.setNumber(fd, "Sampling", 200)
    ft = F.add("Threshold")
    F.setNumber(ft, "InField", fd)
    F.setNumber(ft, "SizeMin", h_via)
    F.setNumber(ft, "SizeMax", h_far)
    F.setNumber(ft, "DistMin", c["plating"] / 2)
    F.setNumber(ft, "DistMax", 2 * c["drill"])
    fc = F.add("Constant")
    F.setNumber(fc, "VIn", h_cu)
    F.setNumber(fc, "VOut", 1e9)
    F.setNumbers(fc, "SurfacesList", groups.get("cu", []) + groups.get("lid", []))
    fm = F.add("Min")
    F.setNumbers(fm, "FieldsList", [ft, fc])
    F.setAsBackgroundMesh(fm)
    for k in ("Mesh.MeshSizeExtendFromBoundary", "Mesh.MeshSizeFromPoints", "Mesh.MeshSizeFromCurvature"):
        gmsh.option.setNumber(k, 0)
    gmsh.option.setNumber("Mesh.Algorithm", 6)
    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
    gmsh.model.mesh.generate(2)
    ntri = sum(len(x) for x in gmsh.model.mesh.getElements(2)[1])
    gmsh.write(str(msh))
    gmsh.finalize()
    return ntri


def mesh(c, model, d: Path, level=1):
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    ntri = build(c, model, d / "cell.msh", level)
    elmer.convert_mesh(d, "cell.msh", "mesh", log=lambda m: None)
    return ntri


def solve(c, model, d: Path, k_rod=None):
    """Solve the meshed cell in d (material values only change between calls)."""
    bodies, bcs = elmer.read_names(d / "mesh")
    rc = r_cell(c)
    q = 1.0 / (math.pi * rc * rc * 1e-6)
    L = ["Header", '  Mesh DB "." "mesh"', "End", "",
         "Simulation", '  Coordinate System = "Axi Symmetric"', "  Coordinate Scaling = Real 0.001",
         "  Simulation Type = Steady State", "  Steady State Max Iterations = 1", "  Output Intervals = 1", "End", "",
         "Initial Condition 1", f"  Temperature = Real {K0 + 25}", "End", "",
         "Equation 1", "  Active Solvers(1) = 1", "End", ""]
    for n, (name, bid) in enumerate(sorted(bodies.items(), key=lambda x: x[1]), 1):
        L += [f"Material {n}", f"  Heat Conductivity = Real {conductivity(c, name, k_rod):.9g}", "  Density = Real 1.0", "End", "",
              f"Body {n}", f"  Target Bodies(1) = {bid}", "  Equation = 1", f"  Material = {n}",
              "  Initial Condition = 1", "End", ""]
    L += ["Boundary Condition 1", f"  Target Boundaries(1) = {bcs['top']}", f"  Heat Flux = Real {q:.9g}", "End", "",
          "Boundary Condition 2", f"  Target Boundaries(1) = {bcs['bottom']}", f"  Temperature = Real {K0 + 25}", "End", "",
          "Solver 1", '  Equation = "Heat Equation"', '  Procedure = "HeatSolve" "HeatSolver"', '  Variable = "Temperature"',
          "  Calculate Loads = Logical True", *elmer.SOLVERS["direct"],
          "  Nonlinear System Max Iterations = 1", "End", "",
          "Solver 2", '  Exec Solver = "After Simulation"', '  Equation = "ResultOutput"',
          '  Procedure = "ResultOutputSolve" "ResultOutputSolver"', '  Output File Name = "case"',
          "  Vtu Format = Logical True", "  Ascii Output = Logical True", "  Save Geometry Ids = Logical True",
          "  Coordinate Scaling Revert = Logical True", "End", ""]
    (d / "case.sif").write_text("\n".join(L))
    (d / "ELMERSOLVER_STARTINFO").write_text("case.sif\n1\n")
    for v in d.rglob("case*.vtu"):
        v.unlink()
    rc_ = elmer.run(d, ["ElmerSolver", "case.sif"], log=lambda m: None, logfile=d / "solver.log")
    vtu = sorted(d.rglob("case*.vtu"))
    if rc_ or not vtu:
        raise RuntimeError(f"ElmerSolver failed in {d} (see solver.log)")
    X, _, _, temp, loads, tri, tri_g = read_vtu(vtu[-1])
    temp = temp - K0
    zt = X[:, 1].max()
    top = np.nonzero(np.abs(X[:, 1] - zt) < 1e-6)[0]
    o = np.argsort(X[top, 0])
    r, T = X[top[o], 0], temp[top[o]]
    Tm = float(np.trapezoid(T * r, r) * 2 / (r[-1] ** 2))   # area-weighted mean over the disc
    bot = np.nonzero(np.abs(X[:, 1]) < 1e-6)[0]
    q_out = float(-loads[bot].sum()) if loads is not None else None
    return dict(R=Tm - 25.0, T_top_max=float(T.max()), Q_out=q_out, nodes=int(len(X)), vtu=str(vtu[-1]))


def calibrate(c, d: Path, R_ref, tol=2e-5, it=12):
    """k of the rod such that R_rod(k) = R_ref (secant on 1/k)."""
    k0 = k_area(c) or 1.0
    k1 = k0 * 1.05
    r0 = solve(c, "rod", d, k0)["R"]
    hist = [(k0, r0)]
    r1 = solve(c, "rod", d, k1)["R"]
    hist.append((k1, r1))
    for _ in range(it):
        if abs(r1 - R_ref) / R_ref < tol:
            break
        # R is close to linear in 1/k for the via-dominated cell
        x0, x1 = 1 / k0, 1 / k1
        x2 = x1 + (R_ref - r1) * (x1 - x0) / (r1 - r0)
        if x2 <= 0:
            x2 = x1 / 2
        k0, r0, k1 = k1, r1, 1 / x2
        r1 = solve(c, "rod", d, k1)["R"]
        hist.append((k1, r1))
    return k1, r1, hist


def run_case(name, c, work: Path, level=1, log=print):
    t0 = time.time()
    dref, drod = work / name / f"ref_L{level}", work / name / f"rod_L{level}"
    nref = mesh(c, "ref", dref, level)
    ref = solve(c, "ref", dref)
    nrod = mesh(c, "rod", drod, level)
    rod_area = solve(c, "rod", drod)
    kc, rc_, hist = calibrate(c, drod, ref["R"])
    ka = k_area(c)
    res = dict(params={k: v for k, v in c.items()}, level=level, tri_ref=nref, tri_rod=nrod,
               R_ref=ref["R"], Q_out_ref=ref["Q_out"], R_rod_area=rod_area["R"],
               err_rod_area_pct=100 * (rod_area["R"] / ref["R"] - 1),
               k_area=ka, k_cal=kc, k_ratio=kc / ka if ka else None, R_rod_cal=rc_, iterations=len(hist),
               seconds=round(time.time() - t0, 1))
    # the calibrated k back into a solve, for the field pictures
    solve(c, "rod", drod, kc)
    log(f"{name:28s} R_ref {ref['R']:8.3f}  R_rod(k_area) {rod_area['R']:8.3f} ({res['err_rod_area_pct']:+.2f} %)"
        f"  k_area {ka:7.2f}  k_cal {kc:7.2f} ({100 * (res['k_ratio'] - 1):+.2f} %)  {res['seconds']:.0f} s")
    return res


# ------------------------------------------------------------ via types on a board
def via_types(project_file: Path, cap=3.0):
    """Via types of a project's board, as cell parameters: one per drill (vias
    and plated holes, as model.py groups them), with the board's stack-up, the
    project's plating, fill and conductivities, and the median nearest-neighbour
    spacing of that drill's holes as the pitch (capped: an isolated via)."""
    from kitherm import kicad
    project_file = Path(project_file)
    proj = json.loads(project_file.read_text())
    b = kicad.load_board((project_file.parent / proj["board"]).resolve())
    kicad.apply_thickness(b, (proj.get("geometry") or {}).get("layer_thickness"))
    mat = proj["materials"]
    # stack-up bottom to top as (z0, z1, material), z from the bottom copper
    st = [l for l in b.stackup if l.type in ("copper", "dielectric")][::-1]
    lay, z, kd, td = [], 0.0, 0.0, 0.0
    for l in st:
        lay.append((z, z + l.thickness, "cu" if l.type == "copper" else "fr4"))
        if l.type == "dielectric":
            k = float((mat.get("dielectric_k") or {}).get(l.name, 0.3))
            kd += k * l.thickness
            td += l.thickness
        z += l.thickness
    H = z
    holes = [(v.x, v.y, round(v.drill, 4)) for v in b.vias if v.drill > 0]
    holes += [(p.x, p.y, round(p.drill, 4)) for fp in b.footprints for p in fp.pads
              if p.type == "thru_hole" and p.drill > 0]
    out = {}
    for d in sorted({h[2] for h in holes}):
        pts = np.array([(x, y) for x, y, dd in holes if dd == d])
        if len(pts) > 1:
            dist = np.sqrt(((pts[:, None, :] - pts[None, :, :]) ** 2).sum(-1))
            np.fill_diagonal(dist, np.inf)
            nn = dist.min(axis=1)
            pitch = float(min(np.median(nn), cap))
        else:
            pitch = cap
        pitch = max(pitch, d * 1.5)
        kf = float(mat.get("via_fill_k", 0.0))
        lid_z = H
        c = dict(drill=d, plating=float(mat["via_plating"]), pitch=round(pitch, 4), H=H,
                 tcu=min(z1 - z0 for z0, z1, m in lay if m == "cu"), inner=0,
                 k_plane=float(mat["copper_k"]), k_cu=float(mat["copper_k"]), k_fr4=kd / td if td else 0.3,
                 fill="air" if kf <= 0 else "custom", fill_k=kf if kf > 0 else FILL_K["air"],
                 lid=BASE["lid"], k_lid=BASE["k_lid"], count=int(len(pts)),
                 layers=lay + [(lid_z, lid_z + BASE["lid"], "lid")])
        out[f"{d:g}"] = c
    return out


def run_project(project_file: Path, work: Path, allres: dict, cases=None):
    """k_cal for each via type of a board (and for material variants: cases =
    {name: materials override}). Stored under allres['boards'][<file stem>]."""
    project_file = Path(project_file)
    stem = project_file.name.replace(".thermal.json", "")
    rec = allres.setdefault("boards", {}).setdefault(stem, {})
    for cname, over in (cases or {"nominal": {}}).items():
        if over:
            tmp = json.loads(project_file.read_text())
            tmp["materials"].update(over)
            tmp["board"] = str((project_file.parent / tmp["board"]).resolve())
            pf = work / f"{stem}_{cname}.thermal.json"
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(json.dumps(tmp))
        else:
            pf = project_file
        types = via_types(pf)
        rec[cname] = {}
        for d, c in types.items():
            r = run_case(f"{stem}_{cname}_d{d.replace('.', 'p')}", c, work)
            r["count"] = c["count"]
            rec[cname][d] = r
            OUT.write_text(json.dumps(allres, indent=1))
    return rec


def check3d(cases, allres, work: Path):
    """The 3D prism cells of cells.py with k_cal in place of k_area, against the
    3D detailed-barrel reference in cells_results.json."""
    ref3 = json.loads((HERE / "cells_results.json").read_text())
    for name, over in cases:
        rec = allres["cases"].get(name)
        if not rec or "k_cal" not in rec or name not in ref3:
            continue
        c = dict(BASE, **over, via_k=rec["k_cal"])
        out = rec.setdefault("cells3d", {})
        for kind in ("z", "x"):
            if name.startswith("sanity") and kind == "x":
                continue
            key_ref = f"{kind}_ref_L1"
            vref = ref3[name][key_ref].get("R_cell" if kind == "z" else "G")
            for model in ("ours_fine", "ours_prod"):
                r = cells.solve(c, kind, model, 1, work / name / "cells3d")
                v = r.get("R_cell" if kind == "z" else "G")
                v0 = ref3[name][f"{kind}_{model}_L1"].get("R_cell" if kind == "z" else "G")
                out[f"{kind}_{model}"] = dict(value=v, ref=vref, err_cal_pct=100 * (v / vref - 1),
                                              err_area_pct=100 * (v0 / vref - 1), tets=r["tets"])
                print(f"{name:26s} {kind} {model:9s} area {100 * (v0 / vref - 1):+6.2f} %  ->  k_cal {100 * (v / vref - 1):+6.2f} %",
                      flush=True)
        OUT.write_text(json.dumps(allres, indent=1))


def mesh_sweep(cases, allres, work: Path, sizes=(0.35, 0.2, 0.1, 0.05)):
    """The 3D prism cells (cells.py, z and x) at uniform element sizes, with
    k_area and k_cal: where does a finer mesh make k_cal the better value?"""
    ref3 = json.loads((HERE / "cells_results.json").read_text())
    for name, over in cases:
        rec = allres["cases"].get(name)
        if not rec or "k_cal" not in rec or name not in ref3:
            continue
        out = rec.setdefault("mesh_sweep", {})
        for kind in ("z", "x"):
            vref = ref3[name][f"{kind}_ref_L1"].get("R_cell" if kind == "z" else "G")
            for h in sizes:
                for lab, k in (("area", None), ("cal", rec["k_cal"])):
                    c = dict(BASE, **over, prod_size=h, via_k=k)
                    r = cells.solve(c, kind, "ours_prod", 1, work / name / "mesh_sweep")
                    v = r.get("R_cell" if kind == "z" else "G")
                    out[f"{kind}_{h:g}_{lab}"] = dict(value=v, err_pct=100 * (v / vref - 1), tets=r["tets"])
                    print(f"{name:18s} {kind} h {h:5.2f} {lab:4s} {100 * (v / vref - 1):+6.2f} %  {r['tets']} tets", flush=True)
                OUT.write_text(json.dumps(allres, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", help="comma-separated case names")
    ap.add_argument("--levels", default="1")
    ap.add_argument("--project", action="append", help="a .thermal.json: k_cal for each via type of its board")
    ap.add_argument("--mesh-sweep", action="store_true",
                    help="3D prism cells at element sizes 0.35 / 0.2 / 0.1 / 0.05 mm, k_area and k_cal")
    ap.add_argument("--check3d", action="store_true",
                    help="re-solve the 3D cells.py prism cells (z and x, fine and coarse mesh) with k_cal")
    a = ap.parse_args()
    work = Path(a.work)
    cases = SWEEP + SANITY + STUDY + VARIANTS
    if a.only:
        keep = set(a.only.split(","))
        cases = [x for x in cases if x[0] in keep]
    allres = json.loads(OUT.read_text()) if OUT.exists() else {}
    allres.setdefault("cases", {})
    if a.project:
        for pf in a.project:
            run_project(Path(pf), work, allres)
        return
    if a.mesh_sweep:
        mesh_sweep(cases, allres, work)
        return
    if a.check3d:
        check3d(cases, allres, work)
        return
    for name, over in cases:
        c = dict(BASE, **over)
        for lv in [int(x) for x in a.levels.split(",")]:
            key = name if lv == 1 else f"{name}@L{lv}"
            try:
                allres["cases"][key] = run_case(name, c, work, lv)
            except Exception as e:      # noqa: BLE001
                print(f"{name}: FAILED {e}", flush=True)
                allres["cases"][key] = dict(error=str(e))
            OUT.write_text(json.dumps(allres, indent=1))


if __name__ == "__main__":
    main()
