"""Can SPARTA solve the airflow? A feasibility test (not a solver).

    python case_studies/airflow_verification/flow_feasibility.py --work <scratch> [--meshes coarse,nominal,fine]

On the study's block air mesh (the cached Elmer flow of check B / F at 2 m/s):
assemble one Picard (Oseen) step of steady incompressible Navier-Stokes,
linear tets, P1/P1 with SUPG + PSPG (as Elmer's "Stabilized"), the advection
velocity = Elmer's converged velocity, the boundary conditions of
airflow.flow_bcs. Then factor it with SPARTA's unsymmetric LU (CPU):
analysis, factorisation, refactorisation (same pattern, new values: the cost
per nonlinear iteration), solve, memory, residual. One step from Elmer's
solution should give back about Elmer's velocity (a check of the assembly).

Each mesh runs in its own process, so its peak memory is its own. Results go
to results.json under "G".
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

MESHES = {"coarse": (1.0, 0.8), "nominal": (0.5, 0.4), "fine": (0.35, 0.28)}
ELMER = {"coarse": (33.4, 11), "nominal": (285.9, 10), "fine": (862.2, 15)}   # flow solve (s), nonlinear iterations
U = 2.0


def rss_mb(field="VmRSS"):
    for line in open("/proc/self/status"):
        if line.startswith(field + ":"):
            return int(line.split()[1]) / 1024
    return None


def assemble_oseen(X, tet, a, rho, mu):
    """Oseen matrix, 4 unknowns per node interleaved (u, v, w, p).
    X in m, a: nodal advection velocity (m/s). Galerkin:
      rho (a.grad) u - mu lap u + grad p = 0,  div u = 0
    plus SUPG on the momentum test (tau_M (a.grad v)) and PSPG on the
    continuity test ((tau_M / rho) grad q), with
      tau_M = [ (2|a|/h)^2 + (4 nu / h^2)^2 ]^-1/2
    (element mean a, h the streamline element length). Linear elements: the
    viscous term drops out of the stabilisation."""
    from scipy import sparse
    from kitherm.fem import tet_geometry
    n = len(X)
    N = 4 * n
    nu = mu / rho
    K = sparse.csr_matrix((N, N))
    for c0 in range(0, len(tet), 40_000):
        t = tet[c0:c0 + 40_000]
        V, g, ok = tet_geometry(X, t)                      # g: (e, 4, 3) grad N
        ae = a[t]                                          # (e, 4, 3)
        e = len(t)
        # Galerkin convection: int N_i (a.grad N_j) = V/20 (a_i + sum a) . grad N_j
        w = (ae + ae.sum(axis=1, keepdims=True)) * (V[:, None, None] / 20.0)
        Cg = rho * np.einsum("eia,eja->eij", w, g)
        Dg = mu * np.einsum("eia,eja->eij", g, g) * V[:, None, None]
        am = ae.mean(axis=1)
        an = np.linalg.norm(am, axis=1)
        ag = np.einsum("ea,eja->ej", am, g)                # a . grad N_j (element mean a)
        s = np.abs(ag).sum(axis=1)
        h = np.where(s > 0, 2 * an / np.maximum(s, 1e-300), np.cbrt(6 * V))
        tau = 1.0 / np.sqrt((2 * an / h) ** 2 + (4 * nu / h ** 2) ** 2)
        Ke = np.zeros((e, 16, 16))
        vv = Cg + Dg + (rho * rho * tau * V)[:, None, None] * ag[:, :, None] * ag[:, None, :]
        for k in range(3):
            Ke[:, k::4, k::4] = vv
            # momentum k, pressure: -int p d(N_i)/dx_k = -V/4 dN_i/dx_k ; SUPG: tau rho V (a.grad N_i) dN_j/dx_k
            Ke[:, k::4, 3::4] = -(V / 4)[:, None, None] * g[:, :, k][:, :, None] * np.ones((1, 1, 4)) \
                + (rho * tau * V)[:, None, None] * ag[:, :, None] * g[:, :, k][:, None, :]
            # continuity, velocity k: int N_i dN_j/dx_k = V/4 dN_j/dx_k ; PSPG: tau V dN_i/dx_k (a.grad N_j)
            Ke[:, 3::4, k::4] = (V / 4)[:, None, None] * np.ones((1, 4, 1)) * g[:, :, k][:, None, :] \
                + (tau * V)[:, None, None] * g[:, :, k][:, :, None] * ag[:, None, :]
        # PSPG pressure-pressure: (tau / rho) V grad N_i . grad N_j
        Ke[:, 3::4, 3::4] = (tau / rho * V)[:, None, None] * np.einsum("eia,eja->eij", g, g)
        Ke[~ok] = 0
        dof = (4 * t[:, :, None] + np.arange(4)[None, None, :]).reshape(e, 16)
        K = K + sparse.csr_matrix((Ke.ravel(), (np.repeat(dof, 16, axis=1).ravel(), np.tile(dof, (1, 16)).ravel())),
                                  shape=(N, N))
    return K.tocsr()


def dirichlet(air, flow, U):
    """Fixed dofs and values from airflow.flow_bcs-style kinds."""
    n = len(air["X"])
    fixed = np.zeros(4 * n, bool)
    val = np.zeros(4 * n)
    inv = {v: k for k, v in air["boundaries"].items()}
    names = np.array([inv[i] for i in air["bnd_id"]], dtype=object)
    order = ["slip-x", "slip-y", "slip-z", "inlet", "wall"]          # no-slip / inlet win at shared nodes
    for kind in order:
        groups = [g for g, k in flow.items() if k == kind]
        nodes = np.unique(air["bnd"][np.isin(names, groups)].ravel())
        if kind == "inlet":
            for k, v in enumerate((U, 0.0, 0.0)):
                fixed[4 * nodes + k] = True
                val[4 * nodes + k] = v
        elif kind == "wall":
            for k in range(3):
                fixed[4 * nodes + k] = True
                val[4 * nodes + k] = 0.0
        else:
            k = "xyz".index(kind[-1])
            fixed[4 * nodes + k] = True
            val[4 * nodes + k] = 0.0
    return fixed, val


def one_mesh(work: Path, name: str, scipy_check: bool):
    import cases as C
    import run as R
    from scipy import sparse
    from kitherm import airflow as A
    from kitherm.sparta_loader import import_sparta
    sparta = import_sparta()
    near, nb = MESHES[name]
    out = dict(mesh=name, near_mm=near, near_block_mm=nb)
    m, tag = R.block_mesh(work, near=near, near_block=nb)
    air = A.retag(A.submesh(m, ["air"]), R.tiling(3.0))
    fc = work / "flow_cache" / f"{tag}_U{U}".replace(".", "p")
    v = A.read_vtu(fc / "flow_t0001.vtu", air["bnd_id"])
    vel, pres = v["fields"]["velocity"], v["fields"]["pressure"]
    X = air["X"] * 1e-3
    n = len(X)
    out.update(nodes=n, tets=len(air["bulk"]), unknowns=4 * n)
    rss0 = rss_mb()
    t0 = time.perf_counter()
    K = assemble_oseen(X, air["bulk"], vel, A.AIR["rho"], A.AIR["mu"])
    out["assemble_s"] = time.perf_counter() - t0
    tiles = [t for t in air["boundaries"] if R.is_tile(t)]
    flow = dict(C.BLOCK_FLOW, **{t: "wall" for t in tiles})
    fixed, val = dirichlet(air, flow, U)
    free = ~fixed
    t0 = time.perf_counter()
    Kff = K[free][:, free].tocsc()
    rhs = -(K[free][:, fixed] @ val[fixed])
    out["eliminate_s"] = time.perf_counter() - t0
    out["free_unknowns"] = int(free.sum())
    out["nnz"] = int(Kff.nnz)
    out["rss_before_factor_mb"] = rss_mb()
    # SPARTA LU (CPU, double precision)
    t0 = time.perf_counter()
    F = sparta.analyze(Kff, triangle="full", mtype=sparta.MatrixType.REAL_UNSYMMETRIC, force_cpu=True,
                       refinement_steps=0)
    out["analyze_s"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    F.factorize()
    out["factor_s"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    x = np.real(F.solve(rhs))
    out["solve_s"] = time.perf_counter() - t0
    out["residual_rel"] = float(np.linalg.norm(Kff @ x - rhs) / np.linalg.norm(rhs))
    try:
        info = dict(F.info)
        out["factor_bytes"] = int(info.get("factor_bytes", 0))
        out["cpu_bytes"] = int(info.get("cpu_bytes", 0))
        out["max_front"] = int(info.get("max_front", 0))
    except Exception:      # noqa: BLE001
        pass
    # refactor: same pattern, new values (what every nonlinear iteration costs)
    K2 = Kff.copy()
    K2.data = K2.data * (1 + 1e-3 * np.random.default_rng(0).standard_normal(K2.nnz))
    t0 = time.perf_counter()
    F.factorize(matrix=K2)
    out["refactor_s"] = time.perf_counter() - t0
    out["peak_rss_mb"] = rss_mb("VmHWM")
    out["rss_mb_start"] = rss0
    # the Picard step from Elmer's solution against Elmer's solution
    sol = val.copy()
    sol[free] = x
    u = sol.reshape(n, 4)[:, :3]
    p = sol.reshape(n, 4)[:, 3]
    du = np.linalg.norm(u - vel, axis=1)
    out["vel_diff_max"] = float(du.max())
    out["vel_diff_rms"] = float(np.sqrt((du ** 2).mean()))
    out["vel_diff_rms_rel_U"] = out["vel_diff_rms"] / U
    out["p_diff_rms_Pa"] = float(np.sqrt(((p - p.mean()) - (pres - pres.mean())) ** 2).mean())
    out["p_range_elmer_Pa"] = float(pres.max() - pres.min())
    vv = dict(v, fields=dict(v["fields"], velocity=u))
    b = air["boundaries"]
    out["mass_out_in"] = A.volume_flow(vv, b["outlet"], (1, 0, 0)) / A.volume_flow(vv, b["inlet"], (1, 0, 0))
    if scipy_check:
        from scipy.sparse import linalg as sla
        t0 = time.perf_counter()
        xs = sla.spsolve(Kff, rhs)
        out["scipy_s"] = time.perf_counter() - t0
        out["scipy_vs_sparta_rel"] = float(np.linalg.norm(xs - x) / np.linalg.norm(xs))
    el_s, el_it = ELMER[name]
    per_it = out["assemble_s"] + out["eliminate_s"] + out["refactor_s"] + out["solve_s"]
    out.update(elmer_flow_s=el_s, elmer_iterations=el_it, own_per_iteration_s=per_it,
               own_flow_estimate_s=out["analyze_s"] + out["factor_s"] - out["refactor_s"] + el_it * per_it)
    F.destroy()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--meshes", default="coarse,nominal")
    ap.add_argument("--one")
    ap.add_argument("--scipy", action="store_true")
    a = ap.parse_args()
    work = Path(a.work)
    if a.one:
        print(json.dumps(one_mesh(work, a.one, a.scipy)))
        return
    import run as R
    out = R.load().get("G", [])
    for name in a.meshes.split(","):
        for rep in (1, 2):
            cmd = [sys.executable, __file__, "--work", str(work), "--one", name] + (["--scipy"] if name == "coarse" and rep == 1 else [])
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(r.stdout[-2000:], r.stderr[-4000:])
                rec = dict(mesh=name, rep=rep, error=(r.stderr or r.stdout)[-1500:])
            else:
                rec = dict(json.loads(r.stdout.strip().splitlines()[-1]), rep=rep)
                print(f"{name} #{rep}: {rec['free_unknowns']:,} unknowns, nnz {rec['nnz']:,}; assemble {rec['assemble_s']:.1f} s, "
                      f"analyze {rec['analyze_s']:.1f} s, factor {rec['factor_s']:.1f} s, refactor {rec['refactor_s']:.1f} s, "
                      f"solve {rec['solve_s']:.2f} s; residual {rec['residual_rel']:.1e}; peak {rec['peak_rss_mb'] / 1024:.2f} GB; "
                      f"|u - u_elmer| rms {rec['vel_diff_rms']:.3f} m/s (max {rec['vel_diff_max']:.2f}); mass out/in "
                      f"{rec['mass_out_in']:.4f}; own flow ~ {rec['own_flow_estimate_s']:.0f} s vs Elmer {rec['elmer_flow_s']:.0f} s"
                      + (f"; scipy {rec['scipy_s']:.1f} s, diff {rec['scipy_vs_sparta_rel']:.1e}" if 'scipy_s' in rec else ""),
                      flush=True)
            out = [x for x in out if not (x.get("mesh") == name and x.get("rep") == rep)] + [rec]
            R.save("G", out)


if __name__ == "__main__":
    main()
