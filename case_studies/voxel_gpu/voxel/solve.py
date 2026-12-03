"""Linear solvers for the FV operator (numpy reference implementations).

- pcg(op, b, precond): preconditioned conjugate gradients, matrix-free;
- ZLine: exact solve of each z column's tridiagonal part (batched Thomas),
  the preconditioner that removes the stiffness of thin layers in z;
- amg_solve: pyamg smoothed aggregation on the assembled CSR (reference);
- direct_solve: scipy / SPARTA direct factorisation (reference).
"""
import time

import numpy as np


class Jacobi:
    def __init__(self, op):
        self.inv = 1.0 / op.diag

    def __call__(self, r):
        return self.inv * r


class ZLine:
    """Solve (diag - Gz couplings) z = r per (i, j) column with the Thomas algorithm."""

    def __init__(self, op):
        d, Gz = op.diag, op.Gz
        nz = d.shape[0]
        self.cp = np.empty_like(d)
        self.m = np.empty_like(d)              # pivots
        self.Gz = Gz
        self.m[0] = d[0]
        self.cp[0] = -Gz[0] / self.m[0] if nz > 1 else 0.0
        for k in range(1, nz):
            self.m[k] = d[k] + Gz[k - 1] * self.cp[k - 1]
            if k < nz - 1:
                self.cp[k] = -Gz[k] / self.m[k]

    def __call__(self, r):
        nz = r.shape[0]
        y = np.empty_like(r)
        y[0] = r[0] / self.m[0]
        for k in range(1, nz):
            y[k] = (r[k] + self.Gz[k - 1] * y[k - 1]) / self.m[k]
        for k in range(nz - 2, -1, -1):
            y[k] -= self.cp[k] * y[k + 1]
        return y


def pcg(op, b, precond=None, x0=None, tol=1e-10, maxit=20000, check_every=1, log=None):
    """Preconditioned CG. Stops when ||r|| <= tol * ||b||. Returns x, info."""
    t0 = time.perf_counter()
    M = precond or (lambda r: r)
    x = np.zeros_like(b) if x0 is None else x0.copy()
    r = b - op.apply(x)
    z = M(r)
    p = z.copy()
    rz = float(np.vdot(r, z))
    bn = float(np.linalg.norm(b)) or 1.0
    hist = []
    it = 0
    for it in range(1, maxit + 1):
        Ap = op.apply(p)
        alpha = rz / float(np.vdot(p, Ap))
        x += alpha * p
        r -= alpha * Ap
        if it % check_every == 0:
            rn = float(np.linalg.norm(r)) / bn
            hist.append(rn)
            if rn <= tol:
                break
        z = M(r)
        rz_new = float(np.vdot(r, z))
        p *= rz_new / rz
        p += z
        rz = rz_new
    rel = float(np.linalg.norm(b - op.apply(x))) / bn
    return x, {"iters": it, "rel_residual": rel, "time_s": time.perf_counter() - t0, "history": hist}


class AMGCache:
    """pyamg smoothed aggregation on the active cells only, reused while it
    still preconditions well (the BC loops change only boundary diagonals)."""

    def __init__(self):
        self.ml = None
        self.act = None

    def solve(self, op, b, x0=None, tol=1e-10, maxit=400, rebuild_after=60):
        import pyamg
        import scipy.sparse.linalg as spla
        t0 = time.perf_counter()
        act = op.active.ravel()
        A = op.to_csr()
        idx = np.nonzero(act)[0]
        A = A[idx][:, idx].tocsr()
        bb = b.ravel()[idx]
        t1 = time.perf_counter()
        built = False
        if self.ml is None or self.act is None or not np.array_equal(self.act, act):
            self.ml = pyamg.smoothed_aggregation_solver(A, symmetry="symmetric", max_coarse=2000)
            self.act = act.copy(); built = True
        else:
            self.ml.levels[0].A = A              # fine level: today's matrix; coarse levels: the cached hierarchy
        t2 = time.perf_counter()
        x0a = None if x0 is None else x0.ravel()[idx]
        res = []
        x = self.ml.solve(bb, x0=x0a, tol=tol, accel="cg", maxiter=maxit, residuals=res)
        if len(res) - 1 >= rebuild_after and not built:      # stale hierarchy: rebuild once
            self.ml = pyamg.smoothed_aggregation_solver(A, symmetry="symmetric", max_coarse=2000)
            built = True
            res = []
            x = self.ml.solve(bb, x0=x, tol=tol, accel="cg", maxiter=maxit, residuals=res)
        t3 = time.perf_counter()
        out = np.zeros(b.size)
        out[idx] = x
        rel = float(np.linalg.norm(bb - A @ x) / (np.linalg.norm(bb) or 1))
        return out.reshape(b.shape), {"iters": len(res) - 1, "rel_residual": rel, "csr_s": t1 - t0,
                                      "setup_s": t2 - t1 if built else 0.0, "solve_s": t3 - t2, "rebuilt": built,
                                      "unknowns": int(len(idx))}


def amg_solve(op, b, tol=1e-10, maxit=500):
    import pyamg
    t0 = time.perf_counter()
    A = op.to_csr()
    t1 = time.perf_counter()
    ml = pyamg.smoothed_aggregation_solver(A, symmetry="symmetric", max_coarse=2000)
    t2 = time.perf_counter()
    res = []
    x = ml.solve(b.ravel(), tol=tol, accel="cg", maxiter=maxit, residuals=res)
    t3 = time.perf_counter()
    rel = float(np.linalg.norm(b.ravel() - A @ x) / (np.linalg.norm(b) or 1))
    return x.reshape(b.shape), {"iters": len(res) - 1, "rel_residual": rel, "csr_s": t1 - t0,
                                "setup_s": t2 - t1, "solve_s": t3 - t2, "levels": len(ml.levels)}


def direct_solve(op, b, engine="scipy"):
    t0 = time.perf_counter()
    A = op.to_csr()
    if engine == "sparta":
        import sys
        from kitherm import fem
        lin = fem.Linear("sparta", backend="cpu", log=lambda *a: None)
        x = lin.solve(A.tocsr(), b.ravel())
    else:
        import scipy.sparse.linalg as spla
        x = spla.spsolve(A.tocsc(), b.ravel())
    rel = float(np.linalg.norm(b.ravel() - A @ x) / (np.linalg.norm(b) or 1))
    return x.reshape(b.shape), {"rel_residual": rel, "time_s": time.perf_counter() - t0}
