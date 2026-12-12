"""Non-symmetric 7-point systems on the device: z-line smoothing, multigrid, GMRES.

    D x_P - aW x_W - aE x_E - aS x_S - aN x_N - aB x_B - aT x_T = b

Every array has the full cell shape [nz, ny, nx] (a coupling that does not
exist is 0). Used twice by the steady flow solver (steady.py):
- the implicit momentum update: a few zebra z-line sweeps, no multigrid;
- the conjugate energy equation (conduction + upwind advection): GMRES with
  a multigrid V-cycle. Coarsening is mg.py's: 2 x 2 aggregates in x-y, z
  kept, Galerkin with piecewise-constant aggregation, the x-y conduction of
  the coarse levels scaled by 0.5; advection is summed as it is, so every
  level stays an M-matrix when the fine one is.
The Metal kernels have eager torch twins (self_test compares them).
"""
import time

import numpy as np
import torch

from .tdev import to_dev

MSL = r"""
#include <metal_stdlib>
using namespace metal;

inline float nbsum(int c, int i, int j, int k, int nx, int ny, int nz, device const float* x,
                   device const float* aW, device const float* aE, device const float* aS, device const float* aN) {
    float s = 0.0f;
    if (i > 0)      s += aW[c] * x[c - 1];
    if (i + 1 < nx) s += aE[c] * x[c + 1];
    if (j > 0)      s += aS[c] * x[c - nx];
    if (j + 1 < ny) s += aN[c] * x[c + nx];
    return s;
}

kernel void apply_ns(device float* y, device const float* x, device const float* D,
                     device const float* aW, device const float* aE, device const float* aS, device const float* aN,
                     device const float* aB, device const float* aT, device const int* dims,
                     uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], sxy = nx * ny, c = gid;
    if (c >= sxy * nz) return;
    int i = c % nx, j = (c / nx) % ny, k = c / sxy;
    float v = D[c] * x[c] - nbsum(c, i, j, k, nx, ny, nz, x, aW, aE, aS, aN);
    if (k > 0)      v -= aB[c] * x[c - sxy];
    if (k + 1 < nz) v -= aT[c] * x[c + sxy];
    y[c] = v;
}

// solve the z columns of one colour exactly, their x-y neighbours as they are
kernel void zline_ns(device float* x, device float* cp, device float* dp, device const float* b, device const float* D,
                     device const float* aW, device const float* aE, device const float* aS, device const float* aN,
                     device const float* aB, device const float* aT, device const int* dims,
                     uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], colour = dims[3], sxy = nx * ny;
    if ((int)gid >= sxy) return;
    int i = gid % nx, j = gid / nx;
    if (((i + j) & 1) != colour) return;
    float cq = 0.0f, dq = 0.0f;
    for (int k = 0; k < nz; k++) {
        int c = gid + k * sxy;
        float lo = k > 0 ? aB[c] : 0.0f, up = k + 1 < nz ? aT[c] : 0.0f;
        float m = D[c] - lo * cq;
        dq = (b[c] + nbsum(c, i, j, k, nx, ny, nz, x, aW, aE, aS, aN) + lo * dq) / m;
        cq = up / m;
        cp[c] = cq; dp[c] = dq;
    }
    float xn = 0.0f;
    for (int k = nz - 1; k >= 0; k--) {
        int c = gid + k * sxy;
        xn = dp[c] + (k + 1 < nz ? cp[c] * xn : 0.0f);
        x[c] = xn;
    }
}
"""


class Sys7:
    """One system's coefficient tensors. a = (aW, aE, aS, aN, aB, aT)."""

    def __init__(self, D, a):
        self.D, self.a, self.shape = D, a, tuple(D.shape)


class Ops:
    """apply / z-line sweep, by the Metal kernels (mps) or eager torch (anything)."""

    def __init__(self, device="cpu", kernels=True):
        self.dev = device
        self.lib = torch.mps.compile_shader(MSL) if kernels and str(device) == "mps" else None
        self._dims, self._tmp, self._col = {}, {}, {}

    def _d(self, *v):
        if v not in self._dims:
            self._dims[v] = torch.tensor(v, dtype=torch.int32, device=self.dev)
        return self._dims[v]

    def _work(self, S):
        if S.shape not in self._tmp:
            self._tmp[S.shape] = (torch.empty_like(S.D), torch.empty_like(S.D))
        return self._tmp[S.shape]

    # eager twins
    @staticmethod
    def nb_xy(S, x):
        aW, aE, aS, aN = S.a[:4]
        s = torch.zeros_like(x)
        s[:, :, 1:] += aW[:, :, 1:] * x[:, :, :-1]
        s[:, :, :-1] += aE[:, :, :-1] * x[:, :, 1:]
        s[:, 1:] += aS[:, 1:] * x[:, :-1]
        s[:, :-1] += aN[:, :-1] * x[:, 1:]
        return s

    def apply_eager(self, S, x):
        y = S.D * x - self.nb_xy(S, x)
        y[1:] -= S.a[4][1:] * x[:-1]
        y[:-1] -= S.a[5][:-1] * x[1:]
        return y

    def zline_eager(self, S, x, b, colour):
        nz, ny, nx = S.shape
        key = (ny, nx)
        if key not in self._col:
            ij = np.add.outer(np.arange(ny), np.arange(nx)) % 2
            self._col[key] = [to_dev(ij == c, None, self.dev) for c in (0, 1)]
        r = b + self.nb_xy(S, x)
        aB, aT = S.a[4], S.a[5]
        cp, dp = [], []
        for k in range(nz):
            m = S.D[k] - (aB[k] * cp[-1] if k else 0.0)
            dp.append((r[k] + (aB[k] * dp[-1] if k else 0.0)) / m)
            cp.append(aT[k] / m if k < nz - 1 else torch.zeros_like(m))
        xs = [dp[-1]]
        for k in range(nz - 2, -1, -1):
            xs.append(dp[k] + cp[k] * xs[-1])
        x.copy_(torch.where(self._col[key][colour], torch.stack(xs[::-1]), x))
        return x

    def apply(self, S, x):
        if self.lib is None:
            return self.apply_eager(S, x)
        nz, ny, nx = S.shape
        y = torch.empty_like(x)
        self.lib.apply_ns(y, x, S.D, *S.a, self._d(nx, ny, nz, 0), threads=nx * ny * nz)
        return y

    def zline(self, S, x, b, colour):
        if self.lib is None:
            return self.zline_eager(S, x, b, colour)
        nz, ny, nx = S.shape
        cp, dp = self._work(S)
        self.lib.zline_ns(x, cp, dp, b, S.D, *S.a, self._d(nx, ny, nz, colour), threads=nx * ny)
        return x

    def self_test(self, shape=(9, 14, 17)):
        """Largest relative difference kernel / eager twin, on a random dominant system."""
        g = torch.Generator().manual_seed(1)
        r = lambda: torch.rand(shape, generator=g).to(self.dev)
        a = tuple(r() for _ in range(6))
        S = Sys7(sum(a) + 0.1 + r(), a)
        x, b = r(), r()
        rel = lambda p, q: float((p - q).abs().max() / q.abs().max())
        out = {"apply_ns": rel(self.apply(S, x), self.apply_eager(S, x))}
        for c in (0, 1):
            out[f"zline_ns{c}"] = rel(self.zline(S, x.clone(), b, c), self.zline_eager(S, x.clone(), b, c))
        return out


# ------------------------------------------------------------------ multigrid
def _agg(a, ax):
    if a.shape[ax] % 2:
        sh = list(a.shape); sh[ax] = 1
        a = np.concatenate([a, np.zeros(sh)], axis=ax)
    s0 = [slice(None)] * 3; s1 = [slice(None)] * 3
    s0[ax] = slice(0, None, 2); s1[ax] = slice(1, None, 2)
    return a[tuple(s0)] + a[tuple(s1)]


def _pick(a, ax, odd):
    """The entries on an aggregate's low (odd=0) or high (odd=1) side along ax."""
    if a.shape[ax] % 2:
        sh = list(a.shape); sh[ax] = 1
        a = np.concatenate([a, np.zeros(sh)], axis=ax)
    s = [slice(None)] * 3; s[ax] = slice(odd, None, 2)
    return a[tuple(s)]


def _coarsen(a, ex):
    W, E, S, N, B, T = a
    c = [_agg(_pick(W, 2, 0), 1), None, _agg(_pick(S, 1, 0), 2), None, _agg(_agg(B, 2), 1), _agg(_agg(T, 2), 1)]
    e = _pick(E, 2, 1)
    if W.shape[2] % 2:                          # an unpaired last cell: its own east coupling (0 at the edge)
        e[:, :, -1] = E[:, :, -1]
    c[1] = _agg(e, 1)
    n = _pick(N, 1, 1)
    if W.shape[1] % 2:
        n[:, -1] = N[:, -1]
    c[3] = _agg(n, 2)
    return c, _agg(_agg(ex, 2), 1)


class MG7:
    """V-cycle preconditioner. cond, adv: the 6 neighbour couplings of each kind (float64 numpy);
    ex: D - sum of the couplings (boundary conductances, outflow)."""

    def __init__(self, cond, adv, ex, ops, dtype=torch.float32, min_xy=10, pre=1, post=1, scale_xy=0.5):
        import scipy.sparse.linalg as spla
        t0 = time.perf_counter()
        self.ops, self.dtype, self.pre, self.post = ops, dtype, pre, post
        self.S = []
        cond, adv = list(cond), list(adv)
        exc, exa = ex, np.zeros_like(ex)
        while True:
            a = [c + d for c, d in zip(cond, adv)]
            D = sum(a) + exc
            self.S.append(Sys7(to_dev(D, dtype, ops.dev), tuple(to_dev(v, dtype, ops.dev) for v in a)))
            if min(D.shape[1:]) <= min_xy:
                break
            cond, exc = _coarsen(cond, exc)
            adv, exa = _coarsen(adv, exa)
            for i in range(4):
                cond[i] = cond[i] * scale_xy
        self.coarse = spla.splu(to_csr(D, a).tocsc())
        self.setup_s = time.perf_counter() - t0

    def __call__(self, b, lev=0):
        S, ops = self.S[lev], self.ops
        if lev == len(self.S) - 1:
            x = self.coarse.solve(b.to("cpu").to(torch.float64).numpy().ravel())
            return to_dev(x.reshape(S.shape), self.dtype, ops.dev)
        x = torch.zeros_like(b)
        for _ in range(self.pre):
            ops.zline(S, x, b, 0); ops.zline(S, x, b, 1)
        r = b - ops.apply(S, x)
        if r.shape[2] % 2:
            r = torch.cat([r, torch.zeros_like(r[:, :, :1])], dim=2)
        r = r[:, :, 0::2] + r[:, :, 1::2]
        if r.shape[1] % 2:
            r = torch.cat([r, torch.zeros_like(r[:, :1])], dim=1)
        e = self(r[:, 0::2] + r[:, 1::2], lev + 1)
        x = x + e.repeat_interleave(2, dim=1).repeat_interleave(2, dim=2)[:, :S.shape[1], :S.shape[2]]
        for _ in range(self.post):
            ops.zline(S, x, b, 1); ops.zline(S, x, b, 0)
        return x


def to_csr(D, a):
    import scipy.sparse as sp
    nz, ny, nx = D.shape
    n = D.size
    W, E, S, N, B, T = (np.asarray(v).ravel() for v in a)
    s = nx * ny
    return sp.diags([np.asarray(D).ravel(), -W[1:], -E[:-1], -S[nx:], -N[:-nx], -B[s:], -T[:-s]],
                    [0, -1, 1, -nx, nx, -s, s], shape=(n, n), format="csr")


def apply_np(D, a, x):
    W, E, S, N, B, T = a
    y = D * x
    y[:, :, 1:] -= W[:, :, 1:] * x[:, :, :-1]; y[:, :, :-1] -= E[:, :, :-1] * x[:, :, 1:]
    y[:, 1:] -= S[:, 1:] * x[:, :-1]; y[:, :-1] -= N[:, :-1] * x[:, 1:]
    y[1:] -= B[1:] * x[:-1]; y[:-1] -= T[:-1] * x[1:]
    return y


def gmres(ops, S, M, b, tol, restart=30, maxit=120):
    """Right-preconditioned flexible GMRES in the device's precision. -> x, iterations, rel. residual"""
    x = torch.zeros_like(b)
    bn = float(torch.linalg.vector_norm(b)) or 1.0
    r, its, rel = b, 0, 1.0
    while its < maxit and rel > tol:
        beta = float(torch.linalg.vector_norm(r))
        V, Z = [r / beta], []
        H = np.zeros((restart + 1, restart)); m = 0
        for j in range(restart):
            z = M(V[j]); Z.append(z)
            w = ops.apply(S, z)
            Vm = torch.stack([v.reshape(-1) for v in V])
            for _ in range(2):                              # Gram-Schmidt, twice (float32)
                h = Vm @ w.reshape(-1)
                w = w - (h @ Vm).reshape(w.shape)
                H[:j + 1, j] += h.to("cpu").double().numpy()
            H[j + 1, j] = float(torch.linalg.vector_norm(w))
            V.append(w / max(H[j + 1, j], 1e-30)); m = j + 1; its += 1
            e = np.zeros(m + 1); e[0] = beta
            y, *_ = np.linalg.lstsq(H[:m + 1, :m], e, rcond=None)
            rel = float(np.linalg.norm(H[:m + 1, :m] @ y - e)) / bn
            if rel <= tol or its >= maxit:
                break
        for yi, z in zip(y, Z):
            x = x + float(yi) * z
        r = b - ops.apply(S, x)
        new = float(torch.linalg.vector_norm(r)) / bn
        if new > 0.9 * beta / bn:                           # float32 floor
            rel = new
            break
        rel = new
    return x, its, rel


def solve7(cond, adv, ex, b, ops, x0=None, tol=1e-8, inner=1e-3, max_outer=12, M=None):
    """float64 residuals on the host, float32 GMRES + multigrid on the device. -> x, info"""
    t0 = time.perf_counter()
    a = [c + d for c, d in zip(cond, adv)]
    D = sum(a) + ex
    S = M.S[0] if M is not None and M.exact else None
    if M is None:
        M = MG7(cond, adv, ex, ops)
        S = M.S[0]
    elif S is None:
        S = Sys7(to_dev(D, torch.float32, ops.dev), M.S[0].a)
    x = np.zeros_like(b) if x0 is None else np.array(x0, dtype=float)
    bn = float(np.linalg.norm(b)) or 1.0
    its, hist = 0, []
    for outer in range(max_outer):
        r = b - apply_np(D, a, x)
        hist.append(float(np.linalg.norm(r)) / bn)
        if hist[-1] <= tol or (len(hist) > 2 and hist[-1] > 0.5 * hist[-2]):
            break
        sc = float(np.abs(r).max())
        d, it, _ = gmres(ops, S, M, to_dev(r / sc, torch.float32, ops.dev), inner)
        its += it
        x = x + sc * d.to("cpu").to(torch.float64).numpy()
    return x, dict(how=f"mg-gmres {its} it", rel_residual=hist[-1], history=hist, its=its, time_s=time.perf_counter() - t0)


MG7.exact = True            # the hierarchy's fine level is the system itself (False when reused for a changed diagonal)
