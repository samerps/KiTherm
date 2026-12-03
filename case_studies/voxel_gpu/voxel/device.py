"""The conduction solver on a torch device (CPU, MPS = Apple Metal, CUDA).

float32 on the device, float64 defect correction on the host:

    x64 = 0
    repeat:  r64 = b - A x64              (numpy, float64, on the host)
             solve A d = r64 in float32   (CG + geometric multigrid, on the device)
             x64 += d
    until ||r64|| <= tol ||b||

the same idea as KiTherm's SPARTA GPU path (float32 factors refined in double).

Every multigrid step is one of five kernels, each with an eager torch "twin"
(tensor slicing) that is the reference and the fallback:
    apply      y = A x                     (7-point stencil)
    resid      r = b - A x
    zline      x += Thomas(r) on the columns of one colour (z-line Gauss-Seidel)
    restrict   rc = sum of the 2 x 2 fine cells
    prolong    x += omega * e(coarse) on active cells
The Metal versions (MSL, torch.mps.compile_shader) are in kernels.py and are
used when backend == "metal". PCG scalars stay on the device; convergence is
read back every `check_every` iterations only (each read is a GPU sync).
"""
import time

import numpy as np
import torch

from .mg import GMG


class DevLevel:
    def __init__(self, L, dev, dtype):
        t = lambda a: torch.as_tensor(np.ascontiguousarray(a), dtype=dtype, device=dev)
        op = L.op
        self.shape = op.diag.shape
        self.diag, self.Gx, self.Gy, self.Gz = t(op.diag), t(op.Gx), t(op.Gy), t(op.Gz)
        self.m, self.cp = t(L.zl.m), t(L.zl.cp)
        self.active = torch.as_tensor(L.active, device=dev)
        self.act_f = t(L.active.astype(float))
        col = torch.as_tensor(L.color, device=dev)
        self.color = (col, ~col)


class TorchGMG:
    def __init__(self, op, device="cpu", dtype=torch.float32, kernels=None, **mg_kw):
        t0 = time.perf_counter()
        self.host = GMG(op, **mg_kw)                 # hierarchy built in float64 on the host
        self.dev, self.dtype = device, dtype
        self.levels = [DevLevel(L, device, dtype) for L in self.host.levels]
        self.omega, self.pre, self.post = self.host.omega, self.host.pre, self.host.post
        self.K = kernels                             # optional fused kernels (Metal / CUDA)
        self.setup_s = time.perf_counter() - t0

    # ------------------------------------------------------------- eager twins
    @staticmethod
    def apply_eager(L, x):
        y = L.diag * x
        y[:, :, :-1] -= L.Gx * x[:, :, 1:]
        y[:, :, 1:] -= L.Gx * x[:, :, :-1]
        y[:, :-1, :] -= L.Gy * x[:, 1:, :]
        y[:, 1:, :] -= L.Gy * x[:, :-1, :]
        y[:-1] -= L.Gz * x[1:]
        y[1:] -= L.Gz * x[:-1]
        return y

    @staticmethod
    def zline_eager(L, r):
        nz = r.shape[0]
        y = torch.empty_like(r)
        y[0] = r[0] / L.m[0]
        for k in range(1, nz):
            y[k] = (r[k] + L.Gz[k - 1] * y[k - 1]) / L.m[k]
        for k in range(nz - 2, -1, -1):
            y[k] = y[k] - L.cp[k] * y[k + 1]
        return y

    @staticmethod
    def restrict_eager(r):
        if r.shape[2] % 2:
            r = torch.cat([r, torch.zeros_like(r[:, :, :1])], dim=2)
        r = r[:, :, 0::2] + r[:, :, 1::2]
        if r.shape[1] % 2:
            r = torch.cat([r, torch.zeros_like(r[:, :1, :])], dim=1)
        return r[:, 0::2, :] + r[:, 1::2, :]

    @staticmethod
    def prolong_eager(e, shape):
        return e.repeat_interleave(2, dim=1).repeat_interleave(2, dim=2)[:, :shape[1], :shape[2]]

    # ------------------------------------------------------------------ steps
    def apply(self, L, x):
        return self.K.apply(L, x) if self.K else self.apply_eager(L, x)

    def smooth(self, L, x, b, order):
        for c in order:
            if self.K:
                self.K.zline_color(L, x, b, c)
            else:
                r = b - self.apply_eager(L, x)
                d = self.zline_eager(L, r)
                x = torch.where(L.color[c], x + d, x)
        return x

    def vcycle(self, b, lev=0):
        L = self.levels[lev]
        if lev == len(self.levels) - 1:               # coarsest: direct, on the host
            bb = b.detach().to("cpu", torch.float64).numpy().ravel()
            x = np.zeros(bb.size)
            x[self.host.cidx] = self.host.coarse.solve(bb[self.host.cidx])
            return torch.as_tensor(x.reshape(b.shape), dtype=self.dtype, device=self.dev)
        x = torch.zeros_like(b)
        for _ in range(self.pre):
            x = self.smooth(L, x, b, (0, 1))
        r = (b - self.apply(L, x)) * L.act_f
        rc = self.K.restrict(L, r, self.levels[lev + 1]) if self.K else self.restrict_eager(r)
        ec = self.vcycle(rc, lev + 1)
        if self.K:
            self.K.prolong_add(L, x, ec, self.omega)
        else:
            x = x + self.omega * self.prolong_eager(ec, b.shape) * L.act_f
        for _ in range(self.post):
            x = self.smooth(L, x, b, (1, 0))
        return x

    # -------------------------------------------------------------------- CG
    def pcg(self, b, tol=1e-5, maxit=500, check_every=5, sync=None, atol=0.0):
        """CG with the V-cycle; stops at ||r|| <= max(tol ||b||, atol)."""
        L = self.levels[0]
        x = torch.zeros_like(b)
        bn = float(torch.linalg.vector_norm(b))
        if bn == 0.0 or bn <= atol:
            return x, 0, 0.0
        r = b.clone()
        z = self.vcycle(r)
        p = z.clone()
        rz = torch.sum(r * z)
        stop = max(tol * bn, atol)
        it, rel = 0, 1.0
        for it in range(1, maxit + 1):
            Ap = self.apply(L, p)
            pAp = torch.sum(p * Ap)
            alpha = torch.where(pAp != 0, rz / torch.where(pAp != 0, pAp, torch.ones_like(pAp)), torch.zeros_like(pAp))
            x += alpha * p
            r -= alpha * Ap
            if it % check_every == 0:
                rn = float(torch.linalg.vector_norm(r))              # the only GPU -> CPU sync
                rel = rn / bn
                if rn <= stop:
                    break
            z = self.vcycle(r)
            rz_new = torch.sum(r * z)
            beta = torch.where(rz != 0, rz_new / torch.where(rz != 0, rz, torch.ones_like(rz)), torch.zeros_like(rz))
            p = z + beta * p
            rz = rz_new
        return x, it, rel


def solve_refined(op, b, device="cpu", tol=1e-9, inner_tol=1e-4, max_outer=10, kernels=None, log=None, x0=None,
                  **mg_kw):
    """float32 device solves + float64 host defect correction. Returns x (float64 numpy), info."""
    t0 = time.perf_counter()
    M = TorchGMG(op, device=device, kernels=kernels, **mg_kw)
    t1 = time.perf_counter()
    x = np.zeros_like(b) if x0 is None else x0.astype(np.float64).copy()
    bn = float(np.linalg.norm(b)) or 1.0
    hist, iters = [], 0
    t_dev = 0.0
    for outer in range(max_outer):
        r = b - op.apply(x)
        r[~op.active] = 0.0
        rel = float(np.linalg.norm(r)) / bn
        hist.append(rel)
        if rel <= tol:
            break
        scale = float(np.abs(r).max()) or 1.0             # keep float32 well inside its range
        rd = torch.as_tensor(r / scale, dtype=torch.float32, device=device)
        ts = time.perf_counter()
        d, it, _ = M.pcg(rd, tol=inner_tol)
        if device == "mps":
            torch.mps.synchronize()
        elif str(device).startswith("cuda"):
            torch.cuda.synchronize()
        t_dev += time.perf_counter() - ts
        iters += it
        x += d.to("cpu", torch.float64).numpy() * scale
    return x, {"outer": len(hist) - 1, "inner_iters": iters, "rel_history": hist, "rel_residual": hist[-1],
               "setup_s": t1 - t0, "device_solve_s": t_dev, "total_s": time.perf_counter() - t0,
               "levels": len(M.levels), "device": device}


def poisson_device(op, device="mps", kernels=None, tol=1e-4, maxit=200, **mg_kw):
    """A fixed SPD operator (the pressure Poisson): GMG-CG on the device, rhs and result
    device tensors. Returns solve(op, rhs, x0) with .on_device and .stats."""
    M = TorchGMG(op, device=device, kernels=kernels, **mg_kw)
    st = {"iters": 0, "calls": 0, "setup_s": M.setup_s, "ref": 0.0}

    def solve(_op, rhs, x0=None):
        b = rhs.to(M.dtype)
        bn = float(torch.linalg.vector_norm(b))
        st["ref"] = max(st["ref"], bn)                    # the largest divergence seen (the start-up)
        x, it, rel = M.pcg(b, tol=tol, maxit=maxit, check_every=4, atol=1e-6 * st["ref"])
        st["iters"] += it; st["calls"] += 1
        return x.to(rhs.dtype)
    solve.on_device = True
    solve.stats = st
    return solve
