"""On-demand analyses of a solved case (Results step > Analysis). Nothing here
runs on its own: each one is started by the user.

  coupling    one solve per heat source at 1 W (others off) on the same mesh:
              self / mutual thermal resistance matrix (K/W) and the fields
              for instant what-if power mixes (superposition). Natural h and
              radiation are linearised at the case's temperatures (frozen h,
              and a frozen radiation h per face), so the matrix reproduces
              the case at its own powers; at other powers it is approximate
  sweep       one setting (a power, a boundary's h / T / q, a conductivity,
              via plating) over a list of values, one solve each
  profile     temperature along lines on the top / bottom map or a section
  components  temperature on the board under every footprint; area by
              temperature (histogram)
  compare     two cases: per-source table and a temperature-difference map
  heatpaths   vertical heat through each dielectric layer (vias vs resin vs
              part bodies) and heat out of each boundary / surface
  report      PNG plots and a PDF (matplotlib, optional)

Powers, conductivities and boundaries are not part of the mesh fingerprint,
so every variant solves on the existing mesh. Variant cases are named
"_<tag>" (hidden from the case list); only the small extract each analysis
needs is kept and the variant's case folder is removed.

Results: thermal_sim/<case>/analysis/<kind>.json (+ .npz).
"""
from __future__ import annotations

import copy
import json
import shutil
import time
from pathlib import Path

import numpy as np

from . import project as P

KINDS = ("coupling", "sweep", "components", "compare", "heatpaths", "profile", "network")


# ---------------------------------------------------------------- storage
def adir(proj: dict, case: str) -> Path:
    d = P.output_dir(proj) / case / "analysis"
    d.mkdir(parents=True, exist_ok=True)
    return d


def solve_stamp(proj: dict, case: str) -> float | None:
    """When the case was solved (its result file's time)."""
    from .voxel.case import FILE
    vox = P.output_dir(proj) / case / FILE
    vtus = [vox] if vox.exists() else sorted((P.output_dir(proj) / case).rglob("case*.vtu"))
    return vtus[-1].stat().st_mtime if vtus else None


def save(proj: dict, case: str, kind: str, data: dict) -> dict:
    data = dict(data, kind=kind, case=case, created=time.time(), solve_stamp=solve_stamp(proj, case))
    (adir(proj, case) / f"{kind}.json").write_text(json.dumps(data, indent=1))
    return data


def load(proj: dict, case: str, kind: str | None = None) -> dict:
    """Stored results (one kind, or all), each marked stale when the case was
    solved again after it was made."""
    d = P.output_dir(proj) / case / "analysis"
    st = solve_stamp(proj, case)
    out = {}
    for k in ([kind] if kind else KINDS):
        f = d / f"{k}.json"
        if f.exists():
            try:
                r = json.loads(f.read_text())
            except ValueError:
                continue
            r["stale"] = bool(st and r.get("solve_stamp") and abs(st - r["solve_stamp"]) > 1)
            out[k] = r
    return out


def _case(proj: dict, case: str):
    """A solved case: results.Case (mesh) or voxel.case.VoxelCase (voxel grid)."""
    from . import results
    return results.open_case(P.output_dir(proj), case)


def _is_voxel(proj: dict, case: str) -> bool:
    """Was the case solved on the voxel grid? (its studies run there too: kitherm.voxel.studies)"""
    from .voxel.case import is_voxel
    return is_voxel(P.output_dir(proj) / case)


def _variant(proj: dict, tag: str, edit, log=print, nat_h: dict | None = None, rad_lin=None, voxel: bool = False):
    """Solve a copy of the project changed by edit(copy) as case "_<tag>" on
    the existing mesh; -> (results.Case, project copy). Call _drop after.
    nat_h: natural-convection h frozen at a case's values (superposition:
    the unit solves are linearised at that case's temperatures).
    rad_lin: a solved results.Case whose temperatures linearise radiation
    (elmer.write_sif: radiation h = eps sigma (T^2 + Tr^2)(T + Tr) frozen at
    them, on every face; the variant is then exactly linear).
    voxel: solve it on the voxel grid (nat_h and rad_lin are for the mesh
    method; the voxel studies linearise in kitherm.voxel.studies)."""
    from . import elmer
    q = copy.deepcopy(proj)
    edit(q)
    name = "_" + P.safe(tag)
    if voxel:                              # the voxel grid: a full voxel solve of the variant
        from .voxel.solve import run
        q["method"] = "voxel"
        run(q, name, log=log)
        return _case(q, name), q
    if nat_h:
        q["_natural_h"] = nat_h
    if rad_lin is not None:
        q["_rad_lin"] = dict(T_C=rad_lin.temp, X=rad_lin.X)
    elmer.solve(q, name, log=log)
    return _case(q, name), q


def _drop(proj: dict, tag: str):
    shutil.rmtree(P.output_dir(proj) / ("_" + P.safe(tag)), ignore_errors=True)


def _drop_left(proj: dict, prefix: str):
    """Working cases a stopped run left behind."""
    for d in P.output_dir(proj).glob("_" + P.safe(prefix) + "*"):
        shutil.rmtree(d, ignore_errors=True)


def _radiation(proj: dict) -> bool:
    return any(b["type"] == "convection" and float(b.get("emissivity") or 0) > 0 for b in P.boundaries(proj))


def _natural(proj: dict) -> bool:
    return any(b["type"] == "convection" and b.get("h_mode") == "natural" for b in proj.get("boundaries", []))


def _refs(proj: dict) -> list[str]:
    return [s["ref"] for s in proj["sources"]]


# ---------------------------------------------------------------- coupling
def _uniform_boundaries(proj: dict, t_ref: float) -> bool:
    """With no power, is the whole board at t_ref? (every fixed boundary and
    every convection ambient at t_ref, no flux boundary)"""
    amb = float(proj.get("ambient_C", 25.0))
    for b in P.boundaries(proj):
        if b["type"] == "fixed" and abs(float(b["T"]) - t_ref) > 1e-9:
            return False
        if b["type"] == "convection" and abs(float(b.get("T", amb)) - t_ref) > 1e-9:
            return False
        if b["type"] == "flux" and abs(float(b.get("q") or 0)) > 0:
            return False
    return True


def _powers(q: dict, ref: str | None = None, copper_loss: str | None = None):
    """Set a unit solve's heat (in place): 1 W in source ref, nothing in the
    others, and no currents or (copper_loss: a solved case's folder) the loss
    they had in that case."""
    for s in q["sources"]:
        P.set_source_power(s, 1.0 if s["ref"] == ref else 0.0)
    q["currents"], q["_copper_loss"] = [], copper_loss


def _coupling_batch(proj: dict, case: str, refs: list, nat_h, rad_lin, log=print):
    """The coupling's unit solves on one factorisation (own engine,
    fem.solve_case_units): one case folder "_cpl_<case>_batch" with every
    source at 1 W is written as a unit solve would be, then solved once with
    no power (T0), once with only the loss of the case's currents and once per source. -> (results.Case of the folder, the
    solve's dict, {body name: ref})."""
    import os
    from . import elmer, fem
    q = copy.deepcopy(proj)
    for s in q["sources"]:
        P.set_source_power(s, 1.0 if s["ref"] in refs else 0.0)
    if nat_h:
        q["_natural_h"] = nat_h
    if rad_lin is not None:
        q["_rad_lin"] = dict(T_C=rad_lin.temp, X=rad_lin.X)
    q["_copper_loss"] = str(P.output_dir(proj) / case)
    name = "_" + P.safe(f"cpl_{case}_batch")
    held = {}

    def runner(case_dir, lg):
        meta = json.loads((case_dir / "case.json").read_text())
        info = json.loads((P.output_dir(q) / "model.json").read_text())
        safe_ref = {P.safe(r): r for r in refs}
        owner, groups = {}, {r: [] for r in refs}
        for bname in meta.get("heat_sources") or {}:
            ref = info["volumes"].get(bname, {}).get("ref") or safe_ref.get(bname.split("_", 1)[1])
            if ref in groups:
                groups[ref].append(int(meta["bodies"][bname]))
                owner[bname] = ref
        lines = []

        def _l(m):
            lines.append(m)
            lg(m)
        try:
            held["r"] = fem.solve_case_units(case_dir, groups, log=_l, backend=elmer.own_backend(q))
            ok, problem = True, ""
        except Exception as e:      # noqa: BLE001
            ok, problem = False, f"{type(e).__name__}: {e}"
            lines.append(problem)
        held["owner"] = owner
        (case_dir / "copper_loss.json").unlink(missing_ok=True)      # the fields read from this folder are without it
        text = "\n".join(lines)
        (case_dir / "solver.log").write_text(text + "\n")
        return ok, problem, text
    if os.environ.get("KT_CPL_BATCH_FAIL"):      # tests: the fallback to one solve per source
        raise RuntimeError("KT_CPL_BATCH_FAIL is set")
    elmer.solve(q, name, log=log, engine="own", runner=runner)
    return _case(q, name), held["r"], held["owner"]


def _unit_view(c, T_K, loads, ref: str, owner: dict):
    """results.Case c (the batch folder) seen as the solve with only `ref` on:
    its temperatures and nodal boundary heat swapped in, and the powers in its
    meta set as that solve's case.json would have them."""
    from .results import K0
    v = copy.copy(c)
    v.temp = np.asarray(T_K, float) - K0
    v.node_loads = np.asarray(loads, float)
    meta = copy.deepcopy(c.meta)
    for s in meta["project"]["sources"]:
        P.set_source_power(s, 1.0 if s["ref"] == ref else 0.0)
    # a unit solve's case.json lists only the bodies that carry power
    meta["heat_sources"] = {k: d for k, d in (meta.get("heat_sources") or {}).items() if owner.get(k) == ref}
    v.meta = meta
    return v


def coupling(proj: dict, case: str, log=print, on_unit=None, linearise_radiation: bool = True) -> dict:
    """Thermal coupling matrix: one solve per source at 1 W (the others off).
    theta[i][j] = rise of source i's Tmax per W in source j (K/W).
    on_unit(ref, case) is called with each unit solve (the thermal network
    uses them). Natural h and radiation are frozen at the case's
    temperatures, so the unit solves are linear and superpose exactly to the
    case at its own powers. The loss of the case's currents is frozen too. linearise_radiation=False leaves radiation
    non-linear in the unit solves (the old behaviour; for comparison only).
    A voxel case: kitherm.voxel.studies.coupling (one operator, one solve per source)."""
    if _is_voxel(proj, case):
        from .voxel import studies
        return studies.coupling(proj, case, log=log)
    t0 = time.time()
    _drop_left(proj, f"cpl_{case}_")
    base = _case(proj, case)
    res = base.analyse()
    from .results import check
    check(res)                 # not from a non-physical solve
    t_ref = float(res["T_ref_C"])
    refs = _refs(proj)
    nodes = {r: base.source_nodes(r) for r in refs}
    refs = [r for r in refs if len(nodes[r])]
    rad = _radiation(proj)
    rad_lin = base if (rad and linearise_radiation) else None
    if rad_lin is not None:
        log("coupling: radiation linearised at the case's temperatures (a frozen radiation h on every face)")
    copper = res.get("copper") is not None      # the case's currents: their loss is kept as solved, in T0
    arrays = {}
    T0 = {r: np.full(len(nodes[r]), t_ref) for r in refs}
    T_cu = None                                 # the field with no power but that loss
    zero_solved = False
    theta = {i: {} for i in refs}
    heat = {}
    # own engine and a linear problem: every unit solve has the same matrix,
    # so factor it once and solve each source as a right-hand side
    import os
    from . import elmer
    batch = None
    if (refs and os.environ.get("KT_CPL_BATCH", "1") != "0" and elmer.solver_engine(None, proj) == "own"
            and (not rad or rad_lin is not None)):
        try:
            batch = _coupling_batch(proj, case, refs, base.meta.get("natural_h"), rad_lin, log)
        except Exception as e:      # noqa: BLE001
            log(f"note: the one-factor solve failed ({e}); solving each source in turn")
            _drop(proj, f"cpl_{case}_batch")
    if batch is not None:
        from .results import K0
        cb, r, owner = batch
        if len(cb.temp) != len(base.temp):
            raise RuntimeError("the variant solved on a different mesh; solve the case again first")
        if not _uniform_boundaries(proj, t_ref):
            log("=== coupling: boundaries not all at the reference temperature: the case with no power, "
                "on the same factor ===")
            T0 = {i: r["T0"][nodes[i]] - K0 for i in refs}
            zero_solved = True
        if copper:
            T_cu = {i: r["T_copper"][nodes[i]] - K0 for i in refs}
        for n, j in enumerate(refs, 1):
            log(f"=== coupling: {j} at 1 W, the others off ({n} of {len(refs)}) ===")
            c = _unit_view(cb, r["T"][j], r["loads"][j], j, owner)
            for i in refs:
                f = c.temp[nodes[i]] - T0[i]
                arrays[f"{j}|{i}"] = f
                theta[i][j] = float(f.max())
            heat[j] = {b["name"]: b["heat_out_W"] for b in c.analyse()["boundaries"]}
            if on_unit:
                on_unit(j, c)
        _drop(proj, f"cpl_{case}_batch")
    if batch is None and not _uniform_boundaries(proj, t_ref):
        log("=== coupling: boundaries not all at the reference temperature: solving with no power ===")
        c, _ = _variant(proj, f"cpl_{case}_zero", _powers, log,
                        nat_h=base.meta.get("natural_h"), rad_lin=rad_lin)
        T0 = {r: c.temp[nodes[r]].copy() for r in refs}
        _drop(proj, f"cpl_{case}_zero")
        zero_solved = True
    if batch is None and copper:
        log("=== coupling: the loss of the case's currents, every source off ===")
        c, _ = _variant(proj, f"cpl_{case}_copper", lambda q: _powers(q, copper_loss=str(base.dir)), log,
                        nat_h=base.meta.get("natural_h"), rad_lin=rad_lin)
        T_cu = {r: c.temp[nodes[r]].copy() for r in refs}
        _drop(proj, f"cpl_{case}_copper")
    for r in refs:
        arrays["T0|" + r] = (T_cu or T0)[r]
    for n, j in enumerate(refs if batch is None else [], 1):
        log(f"=== coupling: {j} at 1 W, the others off ({n} of {len(refs)}) ===")
        tag = f"cpl_{case}_{j}"
        c, _ = _variant(proj, tag, lambda q, j=j: _powers(q, j), log, nat_h=base.meta.get("natural_h"), rad_lin=rad_lin)
        if len(c.temp) != len(base.temp):
            raise RuntimeError("the variant solved on a different mesh; solve the case again first")
        for i in refs:
            f = c.temp[nodes[i]] - T0[i]
            arrays[f"{j}|{i}"] = f
            theta[i][j] = float(f.max())
        heat[j] = {b["name"]: b["heat_out_W"] for b in c.analyse()["boundaries"]}
        if on_unit:
            on_unit(j, c)
        _drop(proj, tag)
    np.savez_compressed(adir(proj, case) / "coupling.npz", **arrays)
    powers = {s["ref"]: P.source_power(s) for s in proj["sources"] if s["ref"] in refs}
    solved = {s["ref"]: s["T_max_C"] for s in res["sources"]}
    data = dict(refs=refs, theta=theta, T_ref_C=t_ref, radiation=rad, rad_linearised=rad_lin is not None,
                zero_solved=zero_solved, natural=_natural(proj),
                powers=powers, solved_T_max_C=solved, heat_out_per_W=heat, seconds=round(time.time() - t0, 1))
    data["check"] = whatif(proj, case, powers, data=data)
    log(f"coupling matrix done in {data['seconds']} s; check against the case: "
        f"max difference {data['check']['max_diff_K']:.4f} K")
    return save(proj, case, "coupling", data)


# ---------------------------------------------------------------- thermal network
def _faces(c) -> dict:
    """Every internal face between two different bodies (tet a -> tet b,
    normal from a to b) and its area; computed once per field."""
    T = c.T
    faces = np.concatenate([T[:, [1, 2, 3]], T[:, [0, 2, 3]], T[:, [0, 1, 3]], T[:, [0, 1, 2]]])
    owner = np.tile(np.arange(len(T), dtype=np.int64), 4)
    fs = np.sort(faces, axis=1)
    order = np.lexsort((fs[:, 2], fs[:, 1], fs[:, 0]))
    srt = fs[order]
    same = np.nonzero(np.all(srt[1:] == srt[:-1], axis=1))[0]
    a, b = owner[order[same]], owner[order[same + 1]]
    keep = c.body[a] != c.body[b]
    a, b, f = a[keep], b[keep], srt[same][keep]
    Pf = c.X[f]
    n = np.cross(Pf[:, 1] - Pf[:, 0], Pf[:, 2] - Pf[:, 0])
    area = 0.5 * np.linalg.norm(n, axis=1)
    n /= np.maximum(2 * area, 1e-30)[:, None]
    ca, cb = c.X[T[a]].mean(axis=1), c.X[T[b]].mean(axis=1)
    n[np.einsum("ij,ij->i", n, cb - ca) < 0] *= -1
    return dict(a=a, b=b, tri=f, n=n, area=area)


def _boundary_q(c) -> np.ndarray:
    """Heat out (W) of every boundary triangle: the boundary law for
    convection / flux, the gradient of the tet behind for fixed temperature."""
    cond = c.meta["conductivity"]
    k_tet = np.array([float(cond.get(b, 0.0) or 0.0) for b in c.body])
    g = c.gradients(c.tri_tet)
    q = -k_tet[c.tri_tet] * np.einsum("ij,ij->i", g, c.tri_n) * c.tri_area * 1e-3
    amb = float(c.meta["ambient_C"])
    Tm = c.temp[c.tri].mean(axis=1)
    A = c.tri_area * 1e-6
    for b in c.meta["bcs"]:
        m = np.isin(c.tri_group, b["groups"])
        if b["type"] == "convection":
            Ta = float(b.get("T", amb))
            qq = float(b.get("h", 0.0)) * (Tm[m] - Ta)
            eps = float(b.get("emissivity") or 0.0)
            if eps:
                from .results import rad_flux
                lin = c.rad_lin_face()                  # a linearised unit solve: the frozen radiation h
                qq = qq + rad_flux(eps, Tm[m], float(b.get("T_rad", Ta)), lin[m] if lin is not None else None)
            q[m] = qq * A[m]
        elif b["type"] == "flux":
            q[m] = -float(b.get("q", 0.0)) * A[m]
    bc_groups = {g for b in c.meta["bcs"] for g in b["groups"]}
    q[~np.isin(c.tri_group, list(bc_groups))] = 0.0          # insulated
    return q


def network_of(c, ref: str, t_ref: float, fc: dict | None = None, qb=None, power: float = 1.0) -> dict:
    """Junction / case / board-top / board-exit temperatures and the heat
    through the part's bottom and out of its own surfaces, for one source in
    one solved field. Temperatures on an interface are flux-weighted means."""
    fc = fc if fc is not None else _faces(c)
    qb = qb if qb is not None else _boundary_q(c)
    vols = c.model.get("volumes", {})
    kind = {n: v.get("kind") for n, v in vols.items()}
    part = {n for n, v in vols.items() if v.get("kind") == "source" and v.get("ref") == ref} or {"src_" + P.safe(ref)}
    heat = {n for n in part if vols.get(n, {}).get("role", "source") == "source"} or part
    att = {n for n, v in vols.items() if v.get("kind") == "attach" and v.get("ref") == ref}
    board_k = ("copper", "via", "dielectric")
    bname = c.body
    is_part = np.isin(bname, list(part))
    is_att = np.isin(bname, list(att)) if att else np.zeros(len(bname), bool)
    is_board = np.array([kind.get(x) in board_k for x in bname])
    cond = c.meta["conductivity"]
    k = np.array([float(cond.get(x, 0.0) or 0.0) for x in bname])
    a, b = fc["a"], fc["b"]
    Tf = c.temp[fc["tri"]].mean(axis=1)

    def flux(sel_from, sel_to):
        """Faces from set A to set B: heat A -> B (W) and face temperatures."""
        m1 = sel_from[a] & sel_to[b]
        m2 = sel_from[b] & sel_to[a]
        idx = np.nonzero(m1 | m2)[0]
        if not len(idx):
            return np.zeros(0), np.zeros(0)
        sgn = np.where(m1[idx], 1.0, -1.0)
        ga, gb = c.gradients(a[idx]), c.gradients(b[idx])
        qn = 0.5 * (-k[a[idx]] * np.einsum("ij,ij->i", ga, fc["n"][idx]) - k[b[idx]] * np.einsum("ij,ij->i", gb, fc["n"][idx]))
        return sgn * qn * fc["area"][idx] * 1e-3, Tf[idx]

    def wmean(q, T):
        w = np.maximum(q, 0)
        return float((w * T).sum() / w.sum()) if w.sum() > 0 else (float(T.mean()) if len(T) else None)

    hn = np.unique(c.T[np.isin(bname, list(heat))])
    Tj = float(c.temp[hn].max())
    Tj_mean = float(c.temp[hn].mean())
    # case bottom: the part into its attach layer, and straight into the board where it touches it
    q_pa, T_pa = flux(is_part, is_att)
    q_pb, T_pb = flux(is_part, is_board)
    q_case = np.concatenate([q_pa, q_pb]); T_case = np.concatenate([T_pa, T_pb])
    Tc = wmean(q_case, T_case)
    # board top: the attach layer into the board, plus the direct contact
    if att:
        q_ab, T_ab = flux(is_att, is_board)
        q_top_b = np.concatenate([q_ab, q_pb]); T_top_b = np.concatenate([T_ab, T_pb])
        Tb = wmean(q_top_b, T_top_b)
    else:
        Tb = Tc
    # heat out of the part's own surfaces (convection on its top / sides)
    on_part = is_part[c.tri_tet] | is_att[c.tri_tet]
    Q_top = float(qb[on_part].sum())
    # heat into the board = the part's power less what leaves its own surfaces
    # (exact: the face gradients summed to 81-95 % on the 4-layer buck DC-DC board, linear elements
    # are not conservative face by face; they only weight the temperatures)
    Q_down = power - Q_top
    T_ps = wmean(qb[on_part], c.temp[c.tri[on_part]].mean(axis=1)) if on_part.any() else None
    # where the board loses its heat (its own boundary faces)
    on_board = is_board[c.tri_tet]
    Tx = wmean(qb[on_board], c.temp[c.tri[on_board]].mean(axis=1)) if on_board.any() else None
    Q_board_out = float(qb[on_board].sum())
    return dict(ref=ref, Tj=Tj, Tj_mean=Tj_mean, Tc=Tc, Tb=Tb, Tx=Tx, Ta=t_ref, T_part_surface=T_ps,
                Q_down=Q_down, Q_top=Q_top, Q_board_out=Q_board_out, attach=bool(att),
                Q_case_faces=float(q_case.sum()), n_case_faces=int(len(q_case)))


def _elements(n: dict, P_w: float) -> dict:
    """Resistances (K/W) from one source's nodes at power P_w; the series path
    carries Q_down, so the four series terms add up to (Tj - Ta) / Q_down."""
    Qd = n["Q_down"] if n["Q_down"] > 1e-12 else None
    el = []
    if Qd:
        el.append(dict(key="jc", label="junction → case", R=(n["Tj"] - n["Tc"]) / Qd))
        if n["attach"]:
            el.append(dict(key="solder", label="solder / attach", R=(n["Tc"] - n["Tb"]) / Qd))
        el.append(dict(key="pcb", label="PCB (to where the heat leaves the board)", R=(n["Tb"] - (n["Tx"] if n["Tx"] is not None else n["Ta"])) / Qd))
        el.append(dict(key="exit", label="board surface → ambient / cold plate", R=((n["Tx"] if n["Tx"] is not None else n["Ta"]) - n["Ta"]) / Qd))
    top = None
    if n["Q_top"] > 0.005 * P_w and n["T_part_surface"] is not None:
        top = dict(key="top", label="junction → part surface → ambient (parallel)", R=(n["Tj"] - n["Ta"]) / n["Q_top"],
                   R_surface=(n["T_part_surface"] - n["Ta"]) / n["Q_top"], Q=n["Q_top"])
    return dict(series=el, parallel=top, R_ja=(n["Tj"] - n["Ta"]) / P_w,
                R_series=(n["Tj"] - n["Ta"]) / Qd if Qd else None,
                Q_down_share=(n["Q_down"] / P_w if P_w else None), Q_top_share=(n["Q_top"] / P_w if P_w else None))


def network(proj: dict, case: str, log=print) -> dict:
    """Thermal network of every heat source from its own 1 W solve (the
    others off); the same solves give the coupling matrix. With one source
    and no other heat input, the case itself scaled to 1 W. A voxel case:
    kitherm.voxel.studies.network (exact face heat between the cell sets)."""
    if _is_voxel(proj, case):
        from .voxel import studies
        return studies.network(proj, case, log=log)
    t0 = time.time()
    base = _case(proj, case)
    res = base.analyse()
    from .results import check
    check(res)                 # not from a non-physical solve
    t_ref = float(res["T_ref_C"])
    powers = {s["ref"]: P.source_power(s) for s in proj["sources"]}
    refs = [r for r in _refs(proj) if len(base.source_nodes(r))]
    log("=== thermal network: interfaces of the solved case ===")
    fc = _faces(base)
    qb0 = _boundary_q(base)
    insitu = {r: network_of(base, r, t_ref, fc, qb0, powers[r]) for r in refs}
    unit = {}
    if len(refs) == 1 and _uniform_boundaries(proj, t_ref) and powers[refs[0]] > 0 and not res.get("copper"):
        r, pw = refs[0], powers[refs[0]]
        n = dict(insitu[r])
        for key in ("Tj", "Tj_mean", "Tc", "Tb", "Tx", "T_part_surface"):
            if n[key] is not None:
                n[key] = t_ref + (n[key] - t_ref) / pw
        for key in ("Q_down", "Q_top", "Q_board_out", "Q_case_faces"):
            n[key] = n[key] / pw
        unit[r] = n
        log("one heat source: the network is the solved case scaled to 1 W (no extra solve)")
        cp = None
    else:
        def collect(j, c):
            unit[j] = network_of(c, j, t_ref, fc, _boundary_q(c), 1.0)
        cp = coupling(proj, case, log=log, on_unit=collect)
    out = {}
    for r in refs:
        u = unit[r]
        el = _elements(u, 1.0)
        others = {}
        if cp:
            for i in refs:
                if i != r:
                    others[i] = cp["theta"][r][i] * powers.get(i, 0)
        out[r] = dict(unit=u, elements=el, insitu=insitu[r], power_W=powers.get(r, 0), from_others_K=others)
    data = dict(refs=refs, sources=out, T_ref_C=t_ref, radiation=_radiation(proj), natural=_natural(proj),
                boundaries=[dict(name=b["name"], type=b["type"]) for b in proj["boundaries"]],
                seconds=round(time.time() - t0, 1))
    for r in refs:
        e = out[r]["elements"]
        log(f"{r}: Rth ja {e['R_ja']:.2f} K/W = " + " + ".join(f"{x['key']} {x['R']:.2f}" for x in e["series"])
            + (f" (series path, {100 * e['Q_down_share']:.0f} % of the heat)" if e["Q_down_share"] is not None else "")
            + (f"; parallel via the part surface {e['parallel']['R']:.1f} K/W" if e["parallel"] else ""))
    return save(proj, case, "network", data)


def whatif(proj: dict, case: str, powers: dict, data: dict | None = None) -> dict:
    """Every source's Tmax for a power mix, by superposing the unit fields."""
    data = data or load(proj, case, "coupling").get("coupling")
    if not data:
        raise FileNotFoundError("run the coupling matrix first")
    z = np.load(adir(proj, case) / "coupling.npz")
    refs, t_ref = data["refs"], data["T_ref_C"]
    out = []
    for i in refs:
        T = z["T0|" + i].astype(float).copy()
        for j in refs:
            T += float(powers.get(j, 0) or 0) * z[f"{j}|{i}"]
        tmax = float(T.max())
        own = float(powers.get(i, 0) or 0) * float(z[f"{i}|{i}"].max())
        rise = tmax - t_ref
        out.append(dict(ref=i, T_max_C=tmax, rise_K=rise, power_W=float(powers.get(i, 0) or 0),
                        from_others_pct=(100 * max(rise - own, 0) / rise if rise > 1e-9 else 0.0)))
    diffs = [abs(o["T_max_C"] - data["solved_T_max_C"][o["ref"]]) for o in out
             if o["ref"] in data.get("solved_T_max_C", {})]
    same = all(abs(float(powers.get(r, 0) or 0) - float(data["powers"].get(r, 0))) < 1e-12 for r in refs)
    lin = bool(data.get("radiation") or data.get("natural"))
    return dict(sources=out, approximate=lin and not same, linearised=lin,
                max_diff_K=(max(diffs) if diffs and same else None))


# ---------------------------------------------------------------- sweep
def sweep_params(proj: dict) -> list[dict]:
    """Settings a sweep can vary without re-meshing."""
    out = []
    for s in proj["sources"]:
        out.append(dict(id=f"power:{s['ref']}", label=f"{s['ref']} power", unit="W", value=P.source_power(s)))
    if any(b["type"] == "convection" for b in proj["boundaries"]):
        out.append(dict(id="ambient", label="Ambient (air) temperature", unit="°C", value=float(proj.get("ambient_C", 25))))
    for i, b in enumerate(proj["boundaries"]):
        if b["type"] == "convection":
            if b.get("h_mode") != "natural":
                out.append(dict(id=f"bc:{i}:h", label=f"{b['name']}: h", unit="W/m²K", value=float(b.get("h", 0))))
        elif b["type"] == "fixed":
            out.append(dict(id=f"bc:{i}:T", label=f"{b['name']}: temperature", unit="°C", value=float(b["T"])))
        elif b["type"] == "flux":
            out.append(dict(id=f"bc:{i}:q", label=f"{b['name']}: heat flux", unit="W/m²", value=float(b.get("q", 0))))
    m = proj["materials"]
    out.append(dict(id="k:copper", label="copper conductivity", unit="W/mK", value=float(m["copper_k"])))
    dk = m.get("dielectric_k") or {}
    if dk:
        out.append(dict(id="k:diel:*", label="all dielectric layers' conductivity", unit="W/mK",
                        value=float(np.mean(list(dk.values())))))
        for name, v in dk.items():
            out.append(dict(id=f"k:diel:{name}", label=f"{name} conductivity", unit="W/mK", value=float(v)))
    out.append(dict(id="via_plating", label="via plating thickness", unit="mm", value=float(m.get("via_plating", 0.025))))
    out.append(dict(id="via_fill_k", label="via fill conductivity", unit="W/mK", value=float(m.get("via_fill_k", 0) or 0)))
    # per via type options (materials.via_types): sweep the ones that are set
    lab = dict(taper_bottom=("bottom diameter", "mm"), solder_fill=("solder fill fraction", ""),
               plating_mid=("mid-barrel plating", "mm"), backdrill=("back-drill depth", "mm"))
    for key, o in (m.get("via_types") or {}).items():
        for k, (name, unit) in lab.items():
            if (o or {}).get(k):
                out.append(dict(id=f"via_type:{key}:{k}", label=f"via {key}: {name}", unit=unit, value=float(o[k])))
    for s in proj["sources"]:
        bm = P.step_model(s)
        if bm:
            heat = [r for r in bm["solids"] if r.get("role") == "source"]
            if heat:
                out.append(dict(id=f"k:body:{s['ref']}", label=f"{s['ref']} die / body conductivity", unit="W/mK",
                                value=float(heat[0].get("k") or 0)))
        else:
            out.append(dict(id=f"k:body:{s['ref']}", label=f"{s['ref']} body conductivity", unit="W/mK",
                            value=float(s["body"]["k"])))
        if not bm and s.get("attach"):
            out.append(dict(id=f"k:attach:{s['ref']}", label=f"{s['ref']} attach layer conductivity", unit="W/mK",
                            value=float(s["attach"]["k"])))
    return out


def _set_param(q: dict, pid: str, v: float):
    kind, _, rest = pid.partition(":")
    if pid == "ambient":
        q["ambient_C"] = v
    elif kind == "power":
        P.set_source_power(next(s for s in q["sources"] if s["ref"] == rest), v)
    elif kind == "bc":
        i, key = rest.split(":")
        q["boundaries"][int(i)][key] = v
    elif pid == "k:copper":
        q["materials"]["copper_k"] = v
    elif pid == "k:diel:*":
        for name in q["materials"]["dielectric_k"]:
            q["materials"]["dielectric_k"][name] = v
    elif pid.startswith("k:diel:"):
        q["materials"]["dielectric_k"][pid[7:]] = v
    elif pid == "via_plating":
        q["materials"]["via_plating"] = v
    elif pid.startswith("via_type:"):
        _, key, k = pid.split(":", 2)
        q["materials"].setdefault("via_types", {}).setdefault(key, {})[k] = v
    elif pid == "via_fill_k":
        q["materials"]["via_fill_k"] = v
    elif pid.startswith("k:body:"):
        s = next(s for s in q["sources"] if s["ref"] == pid[7:])
        bm = P.step_model(s)
        if bm:
            for r in bm["solids"]:
                if r.get("role") == "source":
                    r["k"] = v
        else:
            s["body"]["k"] = v
    elif pid.startswith("k:attach:"):
        next(s for s in q["sources"] if s["ref"] == pid[9:])["attach"]["k"] = v
    else:
        raise ValueError(f"unknown sweep parameter {pid}")


def sweep(proj: dict, case: str, pid: str, values: list[float], log=print) -> dict:
    t0 = time.time()
    par = next((p for p in sweep_params(proj) if p["id"] == pid), None)
    if not par:
        raise ValueError(f"unknown sweep parameter {pid}")
    values = [float(v) for v in values]
    vox = _is_voxel(proj, case)
    if vox and (proj.get("airflow") or {}).get("enabled"):
        raise RuntimeError("sweep: on the voxel grid with the airflow simulation, run the general study per value")
    if vox:                                # the case's own grid (a grid check refines it)
        from .voxel.studies import case_grid
        proj = case_grid(proj, _case(proj, case))
    _drop_left(proj, f"swp_{case}_")
    if not values or len(values) > 40:
        raise ValueError("give 1 to 40 values")
    rows = []
    for n, v in enumerate(values, 1):
        log(f"=== sweep: {par['label']} = {v:g} {par['unit']} ({n} of {len(values)}) ===")
        tag = f"swp_{case}_{n}"
        c, _ = _variant(proj, tag, lambda q, v=v: _set_param(q, pid, v), log, voxel=vox)
        r = c.analyse()
        rows.append(dict(value=v, T_max_C={s["ref"]: s["T_max_C"] for s in r["sources"]},
                         rise_K={s["ref"]: s["rise_K"] for s in r["sources"]},
                         heat_out_W={b["name"]: b["heat_out_W"] for b in r["boundaries"]},
                         T_ref_C=r["T_ref_C"], energy_error_pct=r["energy_error_pct"]))
        _drop(proj, tag)
        log(f"  {par['label']} {v:g}: " + ", ".join(f"{k} {t:.2f} C" for k, t in rows[-1]["T_max_C"].items()))
    data = dict(param=par, rows=rows, seconds=round(time.time() - t0, 1), method="voxel" if vox else "mesh")
    log(f"sweep done in {data['seconds']} s")
    return save(proj, case, "sweep", data)


# ---------------------------------------------------------------- profiles
def profile(proj: dict, case: str, lines: list[dict], n: int = 200) -> dict:
    """lines: [{kind: 'top'|'bottom', a: [x, y], b: [x, y]}] in board mm, or
    {kind: 'section', axis: 'x'|'y', pos, a: [h, z], b: [h, z]} on a section
    (h = board x for axis 'x', board y for axis 'y')."""
    c = _case(proj, case)
    out = []
    for ln in lines[:12]:
        a, b = np.asarray(ln["a"], float), np.asarray(ln["b"], float)
        t = np.linspace(0, 1, n)
        pts = a[None] + t[:, None] * (b - a)[None]
        dist = t * float(np.linalg.norm(b - a))
        if ln["kind"] in ("top", "bottom"):
            T, z = c.probe_surface(ln["kind"], pts)
        else:
            pos = float(ln["pos"])
            if ln["axis"] == "x":            # plane at board y = pos, section in (x, z)
                p3 = np.stack([pts[:, 0], np.full(n, pos), pts[:, 1]], axis=1)
            else:
                p3 = np.stack([np.full(n, pos), pts[:, 0], pts[:, 1]], axis=1)
            T = c.probe(p3)
        T = [None if not np.isfinite(x) else round(float(x), 4) for x in T]
        out.append(dict(ln, dist=np.round(dist, 4).tolist(), T=T))
    return save(proj, case, "profile", dict(lines=out))


# ---------------------------------------------------------------- components
def components(proj: dict, case: str, bins: int = 40) -> dict:
    """Board temperature under every footprint (its fab outline, else
    courtyard, else pads; on its own side) and, for heat sources, their
    modelled body; plus the board-surface area by temperature."""
    c = _case(proj, case)
    board = P.load_board(proj)
    res = c.analyse()
    src = {s["ref"]: s for s in res["sources"]}
    rows = []
    cache = {}
    vox = _is_voxel(proj, case)
    for side in ("top", "bottom"):
        if vox:                           # the grid's faces: one temperature per face
            from .voxel.studies import surface_cells
            cache[side] = surface_cells(c, side)
            continue
        ti = c.surface_tris(side)
        P3 = c.X[c.tri[ti]]
        zc = P3[:, :, 2].mean(axis=1)
        # the board's own face on that side (not part bodies above it)
        zb = c.model["thickness"] if side == "top" else 0.0
        on_board = np.abs(zc - zb) < 0.02
        cx_, cy_ = c.to_board(P3[:, :, 0].mean(axis=1), P3[:, :, 1].mean(axis=1))
        cache[side] = dict(ti=ti, x=cx_, y=cy_, on=on_board, Tm=c.temp[c.tri[ti]].mean(axis=1),
                           Tx=c.temp[c.tri[ti]].max(axis=1), A=c.tri_area[ti])
    for fp in board.footprints:
        side = fp.side
        box = fp.body_box()
        poly = np.array(fp.box_board(box))
        d = cache[side]
        inside = d["on"] & _in_poly(d["x"], d["y"], poly)
        row = dict(ref=fp.ref, value=fp.value, footprint=fp.lib_id.split(":")[-1], side=side,
                   x=round(fp.x, 3), y=round(fp.y, 3), outline=np.round(poly, 3).tolist())
        if fp.ref in src:
            row.update(T_max_C=src[fp.ref]["T_max_C"], T_mean_C=src[fp.ref]["T_mean_C"], source=True,
                       power_W=src[fp.ref]["power_W"])
        if inside.any():
            A = d["A"][inside]
            row.update(board_T_max_C=float(d["Tx"][inside].max()),
                       board_T_mean_C=float((d["Tm"][inside] * A).sum() / A.sum()))
            if fp.ref not in src:
                row.update(T_max_C=row["board_T_max_C"], T_mean_C=row["board_T_mean_C"], source=False)
        rows.append(row)
    hist = {}
    for side in ("top", "bottom"):
        d = cache[side]
        A, T = d["A"][d["on"]], d["Tm"][d["on"]]
        if not len(A):
            continue
        edges = np.linspace(float(T.min()), float(T.max()) + 1e-9, bins + 1)
        h, _ = np.histogram(T, bins=edges, weights=A)
        hist[side] = dict(edges=np.round(edges, 4).tolist(), area_mm2=np.round(h, 4).tolist(),
                          total_mm2=float(A.sum()),
                          # area above T: for the "area above X" read-out
                          T_sorted=np.round(np.sort(T)[::-1][:: max(1, len(T) // 400)], 4).tolist(),
                          A_cum=np.round(np.cumsum(A[np.argsort(T)[::-1]])[:: max(1, len(T) // 400)], 4).tolist())
    return save(proj, case, "components", dict(parts=rows, hist=hist, T_ref_C=res["T_ref_C"]))


def _in_poly(x, y, poly):
    """Points (arrays x, y) inside a polygon (n, 2): even-odd rule."""
    inside = np.zeros(len(x), bool)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        cross = (y1 > y) != (y2 > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        inside ^= cross & (x < xi)
    return inside


# ---------------------------------------------------------------- compare
def compare(proj: dict, case: str, other: str) -> dict:
    """Case `other` against `case`: per-source table, and the difference
    (other - case) on the top / bottom surface triangles of `case`."""
    a, b = _case(proj, case), _case(proj, other)
    ra, rb = a.analyse(), b.analyse()
    sa = {s["ref"]: s for s in ra["sources"]}
    sb = {s["ref"]: s for s in rb["sources"]}
    rows = []
    for ref in list(sa) + [r for r in sb if r not in sa]:
        x, y = sa.get(ref), sb.get(ref)
        rows.append(dict(ref=ref, A_T_max_C=x and x["T_max_C"], B_T_max_C=y and y["T_max_C"],
                         A_power_W=x and x["power_W"], B_power_W=y and y["power_W"],
                         diff_K=(y["T_max_C"] - x["T_max_C"]) if x and y else None))
    if _is_voxel(proj, case):              # a voxel case against any case (voxel or mesh)
        from .voxel.studies import compare_faces, face_map
        maps, fin, same = {}, [], False
        for side in ("top", "bottom"):
            d, same = compare_faces(a, b, side)
            maps[side] = face_map(a, side, d)
            fin.append(d[np.isfinite(d)])
        fin = np.concatenate(fin)
        r = dict(other=other, sources=rows, same_mesh=bool(same), methods=[_method_of(a), _method_of(b)],
                 d_min=float(fin.min()) if len(fin) else 0.0, d_max=float(fin.max()) if len(fin) else 0.0)
        save(proj, case, "compare", r)
        return dict(r, case=case, maps=maps)
    bX = getattr(b, "X", None)             # a voxel case has no nodes: probed below
    same_mesh = bX is not None and len(a.X) == len(bX) and np.allclose(a.X, bX, atol=1e-6)
    if same_mesh:
        dT = b.temp - a.temp
    else:
        bx, by = a.to_board(a.X[:, 0], a.X[:, 1])
        dT = b.probe(np.stack([bx, by, a.X[:, 2]], axis=1)) - a.temp
    maps = {}
    for side in ("top", "bottom"):
        ti = a.surface_tris(side)
        tri = a.tri[ti]
        zc = a.X[tri][:, :, 2].mean(axis=1)
        tri = tri[np.argsort(zc if side == "top" else -zc)]
        Pp = a.X[tri]
        bx, by = a.to_board(Pp[:, :, 0], Pp[:, :, 1])
        d = dT[tri].reshape(-1)
        maps[side] = dict(side=side, xy=np.round(np.stack([bx, by], axis=2).reshape(-1), 4).tolist(),
                          T=[None if not np.isfinite(v) else round(float(v), 4) for v in d])
    fin = dT[np.isfinite(dT)]
    r = dict(other=other, sources=rows, same_mesh=bool(same_mesh), methods=[_method_of(a), _method_of(b)],
             d_min=float(fin.min()) if len(fin) else 0.0, d_max=float(fin.max()) if len(fin) else 0.0)
    save(proj, case, "compare", r)             # the table (for the report), not the maps
    return dict(r, case=case, maps=maps)


def _method_of(c) -> str:
    return "voxel" if hasattr(c, "Tc") else "mesh"


# ---------------------------------------------------------------- heat paths
def plane_flux(c, z: float, pre: dict | None = None):
    """Heat crossing the horizontal plane z downwards, per tetrahedron cut by
    it: (tet indices, W). Exact for the linear-element field: the flux is
    constant in each tetrahedron, times the area of its cut."""
    pre = pre if pre is not None else _flux_pre(c)
    Pt = pre["Pt"]
    d = Pt[:, :, 2] - z
    cut = np.nonzero((d.min(axis=1) < 0) & (d.max(axis=1) > 0))[0]
    Pc, dc = Pt[cut], d[cut]
    pts = np.full((len(cut), 6, 2), np.nan)
    for e, (i, j) in enumerate(((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))):
        di, dj = dc[:, i], dc[:, j]
        m = (di < 0) != (dj < 0)
        t = np.where(m, di / np.where(m, di - dj, 1), 0)
        q = Pc[:, i, :2] + t[:, None] * (Pc[:, j, :2] - Pc[:, i, :2])
        pts[m, e] = q[m]
    ok = ~np.isnan(pts[:, :, 0])
    ctr = np.nanmean(pts, axis=1)
    ang = np.arctan2(pts[:, :, 1] - ctr[:, None, 1], pts[:, :, 0] - ctr[:, None, 0])
    ang[~ok] = np.inf
    o = np.argsort(ang, axis=1)
    sp = np.take_along_axis(pts, o[:, :, None], axis=1)
    nv = ok.sum(axis=1)
    last = sp[np.arange(len(sp)), nv - 1]
    sp = np.where(np.isnan(sp), last[:, None, :], sp)        # pad with the last point: no area
    nxt = np.roll(sp, -1, axis=1)
    area = 0.5 * np.abs((sp[:, :, 0] * nxt[:, :, 1] - nxt[:, :, 0] * sp[:, :, 1]).sum(axis=1))   # mm2
    w = pre["kgz"][cut] * area * 1e-3                         # W/mK * K/mm * mm2 = mW -> W
    return (pre["idx"][cut] if "idx" in pre else cut), w


def _flux_pre(c) -> dict:
    """Per tetrahedron: corner coordinates and k * dT/dz (computed once)."""
    cond = c.meta["conductivity"]
    k = np.array([float(cond.get(b, 0.0) or 0.0) for b in c.body])
    return dict(Pt=c.X[c.T], kgz=k * c.gradients(np.arange(len(c.T)))[:, 2])


def heatpaths(proj: dict, case: str) -> dict:
    """Net downward heat through each dielectric layer, split
    by what carries it (vias, resin, ...), and the heat out of every
    boundary / surface. A voxel case: kitherm.voxel.studies.heatpaths."""
    if _is_voxel(proj, case):
        from .voxel import studies
        return studies.heatpaths(proj, case)
    c = _case(proj, case)
    res = c.analyse()
    vols = c.model.get("volumes", {})
    kind_of = {n: v.get("kind", "?") for n, v in vols.items()}
    label = {"via": "vias / plated holes", "dielectric": "resin (dielectric)", "copper": "copper",
             "source": "part bodies", "attach": "solder / attach"}
    layers = []
    pre = _flux_pre(c)
    for lv in c.model["levels"]:
        if lv.get("type") != "dielectric":
            continue
        z0, z1 = float(lv["z0"]), float(lv["z1"])
        # the average over 10 planes through the layer: one plane alone is
        # off by up to 5 % (the flux of linear elements is not conservative
        # plane by plane); the average was within 0.05 % of the heat crossing
        # on the 4-layer buck DC-DC board
        by: dict[str, float] = {}
        planes = np.linspace(0.05, 0.95, 10)
        zz = pre["Pt"][:, :, 2]
        idx = np.nonzero((zz.min(axis=1) < z1) & (zz.max(axis=1) > z0))[0]
        sub = dict(Pt=pre["Pt"][idx], kgz=pre["kgz"][idx], idx=idx)
        for f in planes:
            cut, down = plane_flux(c, z0 + f * (z1 - z0) + 1e-7, sub)
            kinds = np.array([kind_of.get(b, "?") for b in c.body[cut]])
            for kd in np.unique(kinds):
                key = label.get(kd, kd)
                by[key] = by.get(key, 0.0) + float(down[kinds == kd].sum()) / len(planes)
        layers.append(dict(name=lv["name"], z0=z0, z1=z1, down_W=sum(by.values()), by=by))
    out_bc = [dict(name=b["name"], type=b["type"], heat_out_W=b["heat_out_W"]) for b in res["boundaries"]]
    out_surf = {g: d["heat_out_W"] for g, d in res["surfaces"].items() if abs(d.get("heat_out_W", 0)) > 1e-6}
    return save(proj, case, "heatpaths", dict(layers=layers, boundaries=out_bc, surfaces=out_surf,
                                              power_in_W=res["power_in_W"]))
