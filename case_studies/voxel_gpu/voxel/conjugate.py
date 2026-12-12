"""Conjugate heat transfer: solid and air in one grid (no board <-> air loop).

Energy (steady, theta = T - T_in):
    sum over faces [ G_f (theta_c - theta_nb) ] + advection(rho c_p u theta) = q
- conduction: harmonic face conductances of the solid and air conductivities
  (fv.face_conductances), a solder mask's t/k added in series on masked
  board faces;
- advection: first-order upwind (an M-matrix), plus a bounded higher-order
  correction by deferred correction (van Leer limiter on theta);
- inflow faces bring theta = 0; outlet faces carry the cell's theta out;
- radiation from the solid's exposed faces to ambient (grey, Newton
  linearised as in drive.py), with KiTherm's per-group emissivities.
Solved on the host with sparse algebra here (reference); the GPU version
marches it in pseudo-time with the same face fluxes.
"""
import time

import numpy as np
import scipy.sparse as sp

from .fv import Model, Operator, face_conductances
from .grid import Grid


def energy_matrix(g: Grid, k3, fluid, flow, rhoc, bc_kinds, extra_G=None):
    """CSR matrix and rhs of the steady conjugate energy equation (upwind advection).
    k3 = (kx, ky, kz) per cell (air cells: k_air); flow = (u, v, w) numpy face velocities.
    extra_G: optional (Gx, Gy, Gz) overrides (mask in series). Returns A (csr), b, F (face mass fluxes)."""
    nz, ny, nx = g.shape
    n = g.size
    m = Model(g, *k3, np.zeros(g.shape))
    Gx, Gy, Gz = extra_G or face_conductances(m)
    Gb = np.zeros(g.shape)
    # inflow faces: conduction to theta = 0 at the face (half cell of air)
    u, v, w = flow
    dy, dz, dx = g.dy, g.dz, g.dx
    Ayz = dz[:, None] * dy[None, :]
    Axz = dz[:, None] * dx[None, :]
    Axy = dy[:, None] * dx[None, :]
    kx, ky, kz = k3
    if bc_kinds.get("-x") in ("inlet", "open"): Gb[:, :, 0] += Ayz * kx[:, :, 0] / (dx[0] / 2) * fluid[:, :, 0]
    if bc_kinds.get("+x") == "inlet": Gb[:, :, -1] += Ayz * kx[:, :, -1] / (dx[-1] / 2) * fluid[:, :, -1]
    if bc_kinds.get("-y") == "inlet": Gb[:, 0, :] += Axz * ky[:, 0, :] / (dy[0] / 2) * fluid[:, 0, :]
    if bc_kinds.get("+y") == "inlet": Gb[:, -1, :] += Axz * ky[:, -1, :] / (dy[-1] / 2) * fluid[:, -1, :]
    act = np.ones(g.shape, bool)
    A = Operator(Gx, Gy, Gz, Gb, act).to_csr().tolil() if False else Operator(Gx, Gy, Gz, Gb, act).to_csr()
    idx = np.arange(n).reshape(g.shape)
    rows, cols, vals = [], [], []
    Fx = rhoc * u * Ayz[:, :, None]          # W/K through each x face, + along +x
    Fy = rhoc * v * Axz[:, None, :]
    Fz = rhoc * w * Axy[None, :, :]
    def add_interior(F, a, b):
        F = F.ravel(); a = a.ravel(); b = b.ravel()
        pos = F > 0
        # flow a -> b: row a gets +F theta_a, row b gets -F theta_a
        rows.extend([a[pos], b[pos]]); cols.extend([a[pos], a[pos]]); vals.extend([F[pos], -F[pos]])
        neg = F < 0
        rows.extend([b[neg], a[neg]]); cols.extend([b[neg], b[neg]]); vals.extend([-F[neg], F[neg]])
    add_interior(Fx[:, :, 1:-1], idx[:, :, :-1], idx[:, :, 1:])
    add_interior(Fy[:, 1:-1, :], idx[:, :-1, :], idx[:, 1:, :])
    add_interior(Fz[1:-1], idx[:-1], idx[1:])
    # boundary faces: outflow carries theta_c out; inflow brings theta = 0 (rhs 0)
    for F, sl_f, sl_c, sgn in ((Fx, (slice(None), slice(None), 0), (slice(None), slice(None), 0), -1),
                               (Fx, (slice(None), slice(None), -1), (slice(None), slice(None), -1), +1),
                               (Fy, (slice(None), 0, slice(None)), (slice(None), 0, slice(None)), -1),
                               (Fy, (slice(None), -1, slice(None)), (slice(None), -1, slice(None)), +1),
                               (Fz, (0,), (0,), -1), (Fz, (-1,), (-1,), +1)):
        out = sgn * F[sl_f]                # outward flux
        c = idx[sl_c]
        keep = out > 0
        rows.append(c[keep]); cols.append(c[keep]); vals.append(out[keep])
    Aadv = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n))
    return (A + Aadv).tocsr(), (Fx, Fy, Fz)


def solve_energy(A, b, x0=None, tol=1e-10):
    """Non-symmetric advection-diffusion: pyamg's AIR (approximate ideal restriction,
    built for advection) as a GMRES preconditioner; a direct solve for small systems."""
    t0 = time.perf_counter()
    n = A.shape[0]
    if n <= 20_000:
        import scipy.sparse.linalg as spla
        x = spla.spsolve(A.tocsc(), b)
        how = "spsolve"
    else:
        import pyamg
        ml = pyamg.air_solver(A.tocsr())
        res = []
        x = ml.solve(b, x0=x0, tol=tol, accel="gmres", maxiter=300, residuals=res)
        how = f"air-gmres {len(res)-1} it"
    rel = float(np.linalg.norm(A @ x - b) / (np.linalg.norm(b) or 1))
    return x, {"how": how, "rel_residual": rel, "time_s": time.perf_counter() - t0}


SIGMA = 5.670374419e-8


def steady_energy(dom, flow, rhoc, newton=8, tol_K=1e-3, x0=None, log=None):
    """Steady conjugate energy with radiation from the solid's exposed faces (Newton).
    dom: voxel.airdomain.build(); flow: numpy (u, v, w). Returns theta (K above T_in), info."""
    g = dom["grid"]
    A0, F = energy_matrix(g, dom["k"], dom["fluid"], flow, rhoc, dom["kinds"], extra_G=dom["G"])
    q = dom["q"].ravel().astype(float)
    th_amb = dom["ambient"] - dom["T_in"]
    Ta = dom["ambient"] + 273.15
    n = g.size
    theta = np.zeros(n) if x0 is None else x0.ravel().copy()
    faces = dom["rad_faces"]
    t0 = __import__("time").perf_counter()
    hist = []
    for it in range(newton):
        diag = np.zeros(n); rhs = q.copy()
        for f, eps, gname in faces:
            if f.dir == "wall":
                rh = f.rhalf
            else:
                rh = f.rhalf
            tc = theta[f.cell]
            T0 = tc + dom["T_in"] + 273.15                     # face ~ cell temperature (first guess)
            hn = 4 * eps * SIGMA * T0 ** 3
            tref = (eps * SIGMA * (3 * T0 ** 4 + Ta ** 4)) / hn - 273.15 - dom["T_in"]
            fin = np.isfinite(rh)
            G = np.where(fin, f.area / (np.where(fin, rh, 0) + 1.0 / hn), 0.0)
            np.add.at(diag, f.cell, G)
            np.add.at(rhs, f.cell, G * tref)
        A = A0 + sp.diags(diag)
        new, info = solve_energy(A.tocsr(), rhs, x0=theta)
        dmax = float(np.abs(new - theta).max())
        theta = new
        hist.append(dict(it=it, dmax=dmax, **info))
        if log:
            log(f"    energy Newton {it}: max change {dmax:.3e} K ({info['how']}, {info['time_s']:.1f} s)")
        if dmax < tol_K:
            break
    # heat balance: advected out + radiated
    Fx, Fy, Fz = F
    th3 = theta.reshape(g.shape)
    out_adv = 0.0
    for Farr, sl, sgn in ((Fx, (slice(None), slice(None), 0), -1), (Fx, (slice(None), slice(None), -1), 1),
                          (Fy, (slice(None), 0, slice(None)), -1), (Fy, (slice(None), -1, slice(None)), 1),
                          (Fz, (0,), -1), (Fz, (-1,), 1)):
        o = sgn * Farr[sl]
        out_adv += float((np.where(o > 0, o, 0) * th3[sl]).sum())
    q_rad = 0.0
    for f, eps, gname in faces:
        tf = theta[f.cell] + dom["T_in"] + 273.15
        q_rad += float((eps * SIGMA * (tf ** 4 - Ta ** 4) * f.area).sum())
    return theta.reshape(g.shape), dict(newton=hist, q_adv_out=out_adv, q_rad=q_rad, q_in=float(q.sum()),
                                        time_s=__import__("time").perf_counter() - t0)
