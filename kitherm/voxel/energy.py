"""The conjugate energy equation of the voxel method with air (board, parts and air in one grid), on the GPU.

Steady, theta = T - T_in:
    sum over faces [G_f (theta_c - theta_nb)] + upwind advection (rho c_p u theta) = q
conduction through the harmonic face conductances (the solder mask's t/k in
series on masked faces, airdomain.conductances), first-order upwind
advection, inflow at theta = 0, radiation from the solid's exposed faces to
ambient (grey, Newton-linearised about the last temperature).

A non-symmetric 7-point system, solved as the study's steady.steady_energy_dev
(case_studies/voxel_gpu/voxel/steady.py, op7.py): float64 defect correction on
the host around float32 FGMRES on the device, preconditioned by a multigrid
V-cycle (2 x 2 aggregation in x-y, z kept, zebra z-line Gauss-Seidel, the
coarsest level factorised on the host). Every device step is a kernel of
kitherm.voxel.msl_flow (apply_ns, resid_ns, zline_ns, prolong_add1, the
Gram-Schmidt dots) or msl (restrict2, dots).

The host assembles the couplings (numpy, once per energy solve) and keeps the
small Hessenberg least-squares problem; it never iterates on the field.
"""
from __future__ import annotations

import time

import numpy as np

from .msl_flow import MSL_FLOW

SIGMA = 5.670374419e-8
T_DOT = 4096


# ------------------------------------------------------------------ the couplings (host, once per solve)
def energy_coeffs(g, G, k3, fluid, flow, rhoc, kinds):
    """The conjugate energy's neighbour couplings: (cond[6], adv[6], excess diagonal), each [nz, ny, nx],
    in the order W, E, S, N, B, T. flow = (u, v, w) face velocities (numpy)."""
    u, v, w = flow
    Gx, Gy, Gz = G
    z = lambda: np.zeros(g.shape)
    cond, adv, ex = [z() for _ in range(6)], [z() for _ in range(6)], z()
    Ayz = g.dz[:, None] * g.dy[None, :]; Axz = g.dz[:, None] * g.dx[None, :]; Axy = g.dy[:, None] * g.dx[None, :]
    for ax, Gf, q, A, lo, nm, dw in ((2, Gx, u, Ayz[:, :, None], 0, "x", g.dx), (1, Gy, v, Axz[:, None, :], 2, "y", g.dy),
                                     (0, Gz, w, Axy[None], 4, "z", g.dz)):
        F = rhoc * q * A
        n = g.shape[ax]
        s = lambda a, b: tuple(slice(a, b) if i == ax else slice(None) for i in range(3))
        cond[lo][s(1, n)] = Gf; cond[lo + 1][s(0, n - 1)] = Gf
        Fi = F[s(1, n)]
        adv[lo][s(1, n)] = np.maximum(Fi, 0); adv[lo + 1][s(0, n - 1)] = np.maximum(-Fi, 0)
        ex += F[s(1, n + 1)] - F[s(0, n)]             # the cell's net outflow (round-off of div u = 0)
        for side, i, sg in (("-", 0, -1), ("+", n - 1, 1)):
            c = s(i, i + 1); f = s(0, 1) if side == "-" else s(n, n + 1)
            ex[c] += np.maximum(-sg * F[f], 0)        # inflow at theta = 0: out - net = in
            # half-cell conduction to an inflow face (as conjugate.energy_matrix)
            if kinds.get(side + nm) == "inlet" or (side + nm == "-x" and kinds.get("-x") == "open"):
                Af = np.broadcast_to(A, q.shape)[f]
                ex[c] += Af * k3["xyz".index(nm)][c] / (dw[i] / 2) * fluid[c]
    return cond, adv, ex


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


# ------------------------------------------------------------------ the device solver
class _Level:
    def __init__(self, B, D, a):
        self.shape = D.shape
        self.n = D.size

        def put(x):
            buf = B.buffer(x.shape)
            B.put(buf, x)
            return buf
        self.D = put(D)
        self.a = tuple(put(x) for x in a)
        self.x, self.b, self.r, self.cp, self.dp = (B.buffer(self.shape) for _ in range(5))


class DevMG7:
    """Multigrid V-cycle for the non-symmetric 7-point system on the device (op7.MG7's hierarchy).
    cond, adv: the 6 couplings of each kind (float64); ex: D - their sum. The x-y conduction of the
    coarse levels is scaled by 0.5; advection is summed as it is (every level an M-matrix)."""

    def __init__(self, cond, adv, ex, B, min_xy=10, pre=1, post=1, scale_xy=0.5):
        import scipy.sparse.linalg as spla
        t0 = time.perf_counter()
        B.load(MSL_FLOW)
        self.B, self.pre, self.post = B, pre, post
        self.levels = []
        self._dims = {}
        cond, adv = list(cond), list(adv)
        exc, exa = ex, np.zeros_like(ex)
        while True:
            a = [c + d for c, d in zip(cond, adv)]
            D = sum(a) + exc
            self.levels.append(_Level(B, D, a))
            if min(D.shape[1:]) <= min_xy:
                break
            cond, exc = _coarsen(cond, exc)
            adv, exa = _coarsen(adv, exa)
            for i in range(4):
                cond[i] = cond[i] * scale_xy
        self.coarse = spla.splu(to_csr(D, a).tocsc())
        self.setup_s = time.perf_counter() - t0

    def d(self, *v):
        key = tuple(int(a) for a in v)
        buf = self._dims.get(key)
        if buf is None:
            buf = self.B.buffer((len(key),), np.int32)
            self.B.put(buf, key)
            self._dims[key] = buf
        return buf

    def zline(self, L, x, b, colour):
        nz, ny, nx = L.shape
        self.B.dispatch("zline_ns", [x, L.cp, L.dp, b, L.D, *L.a, self.d(nx, ny, nz, colour)], nx * ny)

    def vcycle(self, b, out, lev=0):
        """out = V-cycle(b) on level lev (device buffers of that level's shape)."""
        B, L = self.B, self.levels[lev]
        nz, ny, nx = L.shape
        if lev == len(self.levels) - 1:
            B.sync()
            x = self.coarse.solve(B.to_host(b).astype(np.float64).ravel())
            B.put(out, x.reshape(L.shape))
            return
        B.dispatch("fill0", [out, self.d(L.n)], L.n)
        for _ in range(self.pre):
            self.zline(L, out, b, 0); self.zline(L, out, b, 1)
        B.dispatch("resid_ns", [L.r, b, out, L.D, *L.a, self.d(nx, ny, nz)], L.n)
        Lc = self.levels[lev + 1]
        _, NY, NX = Lc.shape
        B.dispatch("restrict2", [Lc.b, L.r, self.d(nx, ny, nz, NX, NY)], Lc.n)
        self.vcycle(Lc.b, Lc.x, lev + 1)
        B.dispatch("prolong_add1", [out, Lc.x, self.d(nx, ny, nz, NX, NY)], L.n)
        for _ in range(self.post):
            self.zline(L, out, b, 1); self.zline(L, out, b, 0)


class FGMRES:
    """Right-preconditioned flexible GMRES (restart m) in float32 on the device; the Hessenberg
    matrix and its least-squares problem on the host (op7.gmres)."""

    def __init__(self, M: DevMG7, restart=30):
        B = self.B = M.B
        self.M, self.m = M, restart
        L0 = M.levels[0]
        self.shape, self.n = L0.shape, L0.n
        n = self.n
        self.V = B.buffer((restart + 1, n))
        self.Z = B.buffer((restart, n))
        self.w, self.x, self.r, self.b, self.t, self.z = (B.buffer(self.shape) for _ in range(6))
        self.part = B.buffer((T_DOT * (restart + 1),))
        self.scal = B.buffer((restart + 8,))
        self.fp = B.buffer((1,))
        self.y = B.buffer((restart,))
        self.Dop = L0.D                               # the operator's diagonal (set_diag for a new one)

    def set_diag(self, D):
        self.B.sync()
        if self.Dop is self.M.levels[0].D:
            self.Dop = self.B.buffer(self.shape)
        self.B.put(self.Dop, D)

    def _norm(self, a, slot):
        B, n = self.B, self.n
        B.dispatch("dot_part", [self.part, a, a, self.M.d(n, T_DOT)], T_DOT)
        B.dispatch("dot_final", [self.scal, self.part, self.M.d(T_DOT, slot)], 1)
        B.sync()
        return float(np.sqrt(max(float(B.view(self.scal)[slot]), 0.0)))

    def _apply(self, y, x):
        nz, ny, nx = self.shape
        self.B.dispatch("apply_ns", [y, x, self.Dop, *self.M.levels[0].a, self.M.d(nx, ny, nz)], self.n)

    def solve(self, b_host, tol, maxit=120):
        """x (float32 host copy), iterations, relative residual, for A x = b_host."""
        B, M, n, m = self.B, self.M, self.n, self.m
        nz, ny, nx = self.shape
        dn = M.d(n)
        B.sync()
        B.put(self.b, b_host)
        B.dispatch("fill0", [self.x, dn], n)
        B.dispatch("copy1", [self.r, self.b, dn], n)
        bn = self._norm(self.b, m + 1) or 1.0
        its, rel = 0, 1.0
        while its < maxit and rel > tol:
            beta = self._norm(self.r, m + 1)
            if beta == 0.0:
                break
            B.put(self.fp, [1.0 / beta])
            B.dispatch("vrow_scale", [self.V, self.r, self.fp, M.d(n, 0)], n)
            H = np.zeros((m + 1, m))
            k = 0
            y = np.zeros(0)
            for j in range(m):
                B.dispatch("vrow_get", [self.t, self.V, M.d(n, j)], n)
                M.vcycle(self.t, self.z)
                B.dispatch("vrow_set", [self.Z, self.z, M.d(n, j)], n)
                self._apply(self.w, self.z)
                for _ in range(2):                    # classical Gram-Schmidt, twice (float32)
                    B.dispatch("mdot_part", [self.part, self.V, self.w, M.d(n, T_DOT, j + 1)], T_DOT * (j + 1))
                    B.dispatch("mdot_final", [self.scal, self.part, M.d(T_DOT, j + 1, 0)], j + 1)
                    B.dispatch("gs_sub", [self.w, self.V, self.scal, M.d(n, j + 1, 0)], n)
                    B.sync()
                    H[:j + 1, j] += B.to_host(self.scal)[:j + 1].astype(np.float64)
                H[j + 1, j] = self._norm(self.w, m + 2)
                B.put(self.fp, [1.0 / max(H[j + 1, j], 1e-30)])
                B.dispatch("vrow_scale", [self.V, self.w, self.fp, M.d(n, j + 1)], n)
                k = j + 1
                its += 1
                e = np.zeros(k + 1); e[0] = beta
                y, *_ = np.linalg.lstsq(H[:k + 1, :k], e, rcond=None)
                rel = float(np.linalg.norm(H[:k + 1, :k] @ y - e)) / bn
                if rel <= tol or its >= maxit:
                    break
            B.sync()
            B.put(self.y, np.pad(y, (0, len(B.view(self.y)) - k)))
            B.dispatch("lincomb", [self.x, self.Z, self.y, M.d(n, k)], n)
            B.dispatch("resid_ns", [self.r, self.b, self.x, self.Dop, *M.levels[0].a, M.d(nx, ny, nz)], n)
            new = self._norm(self.r, m + 1) / bn
            if new > 0.9 * beta / bn:                 # the float32 floor
                rel = new
                break
            rel = new
        B.sync()
        return B.to_host(self.x).astype(np.float64), its, rel


def solve7(cond, adv, ex, b, M: DevMG7, gm: FGMRES, x0=None, tol=1e-8, inner=1e-3, max_outer=12, exact=True):
    """float64 residuals on the host, float32 FGMRES + multigrid on the device (op7.solve7). -> x, info"""
    t0 = time.perf_counter()
    a = [c + d for c, d in zip(cond, adv)]
    D = sum(a) + ex
    if not exact:
        gm.set_diag(D)
    x = np.zeros_like(b) if x0 is None else np.array(x0, dtype=float)
    bn = float(np.linalg.norm(b)) or 1.0
    its, hist = 0, []
    for _ in range(max_outer):
        r = b - apply_np(D, a, x)
        hist.append(float(np.linalg.norm(r)) / bn)
        if hist[-1] <= tol or (len(hist) > 2 and hist[-1] > 0.5 * hist[-2]):
            break
        sc = float(np.abs(r).max())
        d, it, _ = gm.solve((r / sc).astype(np.float32), inner)
        its += it
        x = x + sc * d.reshape(b.shape)
    return x, dict(how=f"mg-fgmres {its} it", rel_residual=hist[-1], history=hist, its=its,
                   time_s=time.perf_counter() - t0)


def _rad(f, eps, theta, T_in, Ta):
    """A face's radiation, Newton-linearised about theta: (G, theta_ref)."""
    T0 = theta[f.cell] + T_in + 273.15
    hn = 4 * eps * SIGMA * T0 ** 3
    tref = (eps * SIGMA * (3 * T0 ** 4 + Ta ** 4)) / hn - 273.15 - T_in
    fin = np.isfinite(f.rhalf)
    G = np.where(fin, f.area / (np.where(fin, f.rhalf, 0) + 1.0 / hn), 0.0)
    return G, tref


def steady_energy(dom, flow, rhoc, B, newton=8, tol_K=1e-3, x0=None, tol=1e-8):
    """The conjugate energy on the device with the radiation Newton loop (steady.steady_energy_dev).
    -> theta [nz, ny, nx] (K above the inlet air), info"""
    t0 = time.perf_counter()
    g = dom["grid"]
    cond, adv, ex0 = energy_coeffs(g, dom["G"], dom["k"], dom["fluid"], flow, rhoc, dom["kinds"])
    if dom.get("blocked") is not None:                # obstacles: no heat in or out, keep the rows solvable
        ex0[dom["blocked"]] = 1.0
    q = np.asarray(dom["q"], float).reshape(g.shape)
    if dom.get("bc_diag") is not None:                # fixed temperatures and heat fluxes (airdomain.held_terms)
        ex0 = ex0 + dom["bc_diag"]
    q_bc = dom.get("bc_rhs")
    Ta = dom["ambient"] + 273.15
    theta = np.zeros(g.size) if x0 is None else np.asarray(x0, float).ravel().copy()
    hist, M, gm = [], None, None
    for it in range(newton):
        diag, rhs = np.zeros(g.size), q.ravel().copy()
        if q_bc is not None:
            rhs += q_bc.ravel()
        for f, eps, _ in dom["rad_faces"]:
            Gr, tref = _rad(f, eps, theta, dom["T_in"], Ta)
            np.add.at(diag, f.cell, Gr); np.add.at(rhs, f.cell, Gr * tref)
        ex = ex0 + diag.reshape(g.shape)
        exact = M is None
        if M is None:
            M = DevMG7(cond, adv, ex, B)
            gm = FGMRES(M)
        new, info = solve7(cond, adv, ex, rhs.reshape(g.shape), M, gm, x0=theta.reshape(g.shape), tol=tol,
                           exact=exact)
        new = new.ravel()
        dmax = float(np.abs(new - theta).max())
        theta = new
        hist.append(dict(it=it, dmax=dmax, **{k: info[k] for k in ("how", "rel_residual", "time_s")}))
        if dmax < tol_K:
            break
    q_rad = 0.0
    for f, eps, _ in dom["rad_faces"]:
        Gr, tref = _rad(f, eps, theta, dom["T_in"], Ta)
        q_rad += float((Gr * (theta[f.cell] - tref)).sum())
    th = theta.reshape(g.shape)
    q_adv, (u, v, w) = 0.0, flow                      # heat carried out through the domain's sides
    for q_, ax, A in ((u, 2, g.dz[:, None] * g.dy[None, :]), (v, 1, g.dz[:, None] * g.dx[None, :]),
                      (w, 0, g.dy[:, None] * g.dx[None, :])):
        for i, sg in ((0, -1), (-1, 1)):
            q_adv += float((rhoc * np.maximum(sg * q_.take(i, ax), 0) * A * th.take(i, ax)).sum())
    q_flux = q_fixed = 0.0                            # heat in through fluxes, out through fixed temperatures
    if dom.get("held"):
        from .airdomain import held_heat
        for d, qh, _ in held_heat(dom["held"], theta):
            if d["kind"] == "flux":
                q_flux -= float(qh.sum())
            else:
                q_fixed += float(qh.sum())
    return th, dict(newton=hist, q_in=float(q.sum()) + q_flux, q_sources=float(q.sum()), q_flux_in=q_flux,
                    q_fixed_out=q_fixed, q_adv_out=q_adv, q_rad=q_rad, time_s=time.perf_counter() - t0,
                    setup_s=M.setup_s if M else 0.0)
