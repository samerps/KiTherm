"""Steady air flow on the voxel grid, on the GPU: SIMPLEC with a local pseudo-time step.

The feasibility study's solver (case_studies/voxel_gpu/voxel/steady.py, which
ran on PyTorch) on the voxel method's own GPU backend (kitherm.voxel.native):
every step is a kernel of kitherm.voxel.msl_flow, the pressure correction is
NativeGMG's multigrid-CG. Per iteration:

    R = momentum residual (QUICK advection, diffusion, wall shear, still room,
        buoyancy) - grad p                                         mom_resid
    (1/tau + A(u)) du = R, A first-order upwind + diffusion:
        a few zebra z-line sweeps                                  mom_coeffs, zline_ns
    open sides: the normal velocity from the half cell behind      open_side
    u* = u + du; outlets: zero gradient; inlet / walls              add_to, outlet_copy, vel_bc
    div(tau grad phi) = div(u*)                                     neg_div, NativeGMG CG
    u = u* - tau grad phi, p += phi                                 correct, add_to

At convergence R = 0 and div u = 0, whatever tau is. tau = cfl / (|u|/dx +
|v|/dy + |w|/dz), with a floor from the reference speed; refreshed as the
flow develops (set_tau, which rebuilds the pressure operator's multigrid on
the host, a few times per run).

Host work is set-up only (masks, the pressure operator's hierarchy); the
host never touches a velocity during the iterations except to read the
residual norm and, at the energy checks, the flow. Every host write into a
device buffer goes through _put(), which syncs first: dispatches are queued
and only run at a sync, so writing a buffer that a queued dispatch reads
would change what it sees.

Boundary kinds per side ("-x" ... "+z"): inlet (U in), outlet (p = 0, zero
gradient), slip, wall (no slip), open (still room outside: air drawn in has
total pressure 0 and no sideways momentum).
"""
from __future__ import annotations


import numpy as np

from .fv import Operator
from .msl_flow import MSL_FLOW
from .native import NativeGMG

COMP = (("u", 2), ("v", 1), ("w", 0))
SIDES = ("-x", "+x", "-y", "+y", "-z", "+z")
KIND = {"slip": 0, "wall": 1, "inlet": 2, "outlet": 3, "open": 4}
T_RED = 4096                       # threads in a reduction's first pass


def _solidmask(F, ax):
    """1 on faces whose two cells are fluid (domain sides: the inner cell fluid)."""
    sh = list(F.shape); sh[ax] += 1
    o = np.zeros(sh, bool)
    s = lambda a, b: tuple(slice(a, b) if i == ax else slice(None) for i in range(3))
    o[s(1, -1)] = F[s(0, -1)] & F[s(1, None)]
    o[s(0, 1)] = F[s(0, 1)]
    o[s(-1, None)] = F[s(-1, None)]
    return o


class PoissonGMG(NativeGMG):
    """The pressure correction's SPD solve, rhs and result on the device.
    Stops at ||r|| <= max(tol ||b||, atol), atol = 1e-6 x the largest ||b|| since
    the operator was built (the start-up divergence), as the study's poisson_device."""

    def __init__(self, op, backend, **kw):
        super().__init__(op, backend=backend, **kw)
        self.ref = 0.0
        self.iters = 0
        self.calls = 0

    def solve_dev(self, rhs, tol=1e-2, maxit=200, check_every=4):
        """x = A^-1 rhs (rhs: a device buffer of the level-0 shape) -> the solution's device buffer."""
        B, L, n = self.B, self.levels[0], self.n0
        nz, ny, nx = L.shape
        dn = self.d(n)
        B.dispatch("copy1", [self.bs, rhs, dn], n)
        B.dispatch("copy1", [self.rs, rhs, dn], n)
        B.dispatch("fill0", [self.xs, dn], n)
        self._dot(self.rs, self.rs, 6)
        B.sync()
        bn = float(np.sqrt(max(float(B.view(self.scal)[6]), 0.0)))
        self.ref = max(self.ref, bn)
        atol = 1e-6 * self.ref
        self.calls += 1
        if bn == 0.0 or bn <= atol:
            return self.xs
        stop = max(tol * bn, atol)
        self.vcycle(self.rs, self.z)
        B.dispatch("copy1", [self.p, self.z, dn], n)
        self._dot(self.rs, self.z, 0)
        it = 0
        for it in range(1, maxit + 1):
            B.dispatch("apply7", [self.ap, self.p, L.diag, L.Gx, L.Gy, L.Gz, self.d(nx, ny, nz)], n)
            self._dot(self.p, self.ap, 1)
            B.dispatch("cg_alpha", [self.scal], 1)
            B.dispatch("cg_update", [self.xs, self.rs, self.p, self.ap, self.scal, dn], n)
            if it % check_every == 0:
                self._dot(self.rs, self.rs, 5)
                B.sync()
                if float(np.sqrt(max(float(B.view(self.scal)[5]), 0.0))) <= stop:
                    break
            self.vcycle(self.rs, self.z)
            self._dot(self.rs, self.z, 3)
            B.dispatch("cg_beta", [self.scal], 1)
            B.dispatch("cg_p", [self.p, self.z, self.scal, dn], n)
        self.iters += it
        return self.xs


class SteadyFlow:
    """The flow of one air domain on the GPU backend B (kitherm.voxel.native.backend()).

    g: grid; fluid: bool cells; kinds: {side: kind}; U: inlet speed (m/s); nu: m2/s;
    gravity (gx, gy, gz) m/s2 with buoyancy on (theta from set_theta), else zeros."""

    def __init__(self, g, fluid, kinds, U, nu, backend, gravity=(0.0, 0.0, 0.0), beta=1 / 300.0, U_ref=None,
                 cfl=5.0, sweeps=2, scheme="quick", p_tol=1e-2, floor=0.1):
        B = self.B = backend
        B.load(MSL_FLOW)
        self.g, self.nu, self.U = g, float(nu), float(U)
        self.kinds = {d: kinds.get(d, "slip") for d in SIDES}
        self.U_ref = float(U_ref or U or 0.3)
        self.cfl, self.sweeps, self.p_tol, self.floor = cfl, sweeps, p_tol, floor
        self.scheme = scheme
        self.buoy = any(float(x) != 0.0 for x in gravity)
        self.it = 0
        nz, ny, nx = self.shape = g.shape
        self.n = nz * ny * nx
        F = self.F = np.asarray(fluid, bool)
        self._dims = {}
        put = self._new
        # metrics: cell widths, centre distances, control-volume widths of the velocity entries
        self.W = (put(g.dx), put(g.dy), put(g.dz))
        self.C = (put(np.diff(g.xc)), put(np.diff(g.yc)), put(np.diff(g.zc)))
        cvw = lambda w, c: np.concatenate([[w[0] / 2], np.diff(c), [w[-1] / 2]])
        self.CV = (put(cvw(g.dx, g.xc)), put(cvw(g.dy, g.yc)), put(cvw(g.dz, g.zc)))
        self.fpar = put(np.array([nu, beta, *gravity, U], float))
        # cells
        self.Fb = put(F.astype(np.float32))
        self.p = B.buffer(self.shape)
        self.rhs = B.buffer(self.shape)
        self.th = B.buffer(self.shape)              # theta of the air (buoyancy)
        self.nuc = put(np.full(self.shape, nu))
        self.nut = B.buffer(self.shape)
        self.rate = B.buffer(self.shape)
        self.tauc = B.buffer(self.shape)
        self.part = B.buffer((T_RED,))
        self.scal = B.buffer((16,))
        # velocity components
        self.q, self.R, self.dq, self.Dg, self.a, self.cp, self.dp = {}, {}, {}, {}, {}, {}, {}
        self.open, self.free, self.tau, self.nuq, self.qshape = {}, {}, {}, {}, {}
        self.free_h = {}
        for c, ax in COMP:
            o = _solidmask(F, ax)
            f = o.copy()
            f[tuple(0 if i == ax else slice(None) for i in range(3))] = False
            f[tuple(-1 if i == ax else slice(None) for i in range(3))] = False
            sh = self.qshape[c] = o.shape
            self.free_h[c] = f
            self.open[c], self.free[c] = put(o.astype(np.float32)), put(f.astype(np.float32))
            self.q[c] = B.buffer(sh)
            self.R[c], self.dq[c], self.Dg[c], self.cp[c], self.dp[c], self.tau[c], self.nuq[c] = \
                (B.buffer(sh) for _ in range(7))
            self.a[c] = tuple(B.buffer(sh) for _ in range(6))
        self.n_free = int(sum(f.sum() for f in self.free_h.values()))
        self._pressure_operator()
        self._refresh_nuq()
        if self.U > 0:                               # start: the inlet speed everywhere
            for d, k in self.kinds.items():
                if k == "inlet":
                    c = "uvw"["xyz".index(d[1])]
                    self._put(self.q[c], self.U if d[0] == "-" else -self.U)
        self._vel_bc()
        self.P = None
        self.set_tau()

    # ------------------------------------------------------------------ buffers
    def _new(self, a, dtype=np.float32):
        a = np.ascontiguousarray(np.asarray(a, dtype))
        buf = self.B.buffer(a.shape, dtype)
        self.B.put(buf, a)
        return buf

    def _put(self, buf, a):
        """Host write into a device buffer: sync first, so no queued dispatch sees the new value."""
        self.B.sync()
        self.B.put(buf, a)

    def get(self, buf):
        """A float64 host copy of a device buffer (syncs)."""
        self.B.sync()
        return self.B.to_host(buf).astype(np.float64)

    def d(self, *v):
        key = tuple(int(a) for a in v)
        buf = self._dims.get(key)
        if buf is None:
            buf = self.B.buffer((len(key),), np.int32)
            self.B.put(buf, key)
            self._dims[key] = buf
        return buf

    def cdims(self, c, side=0):
        nz, ny, nx = self.shape
        return self.d(nx, ny, nz, "uvw".index(c), self.scheme_id, 0, *(KIND[self.kinds[s]] for s in SIDES),
                      side, 1 if self.buoy else 0)

    @property
    def scheme_id(self):
        return 1 if self.scheme == "quick" else 0

    def _dot(self, a, b, n, slot):
        self.B.dispatch("dot_part", [self.part, a, b, self.d(n, T_RED)], T_RED)
        self.B.dispatch("dot_final", [self.scal, self.part, self.d(T_RED, slot)], 1)

    # ------------------------------------------------------------------ set-up
    def _pressure_operator(self):
        """The pressure correction's face conductances A_f / delta_f on open faces (flow.MAC._build_poisson)."""
        g, F = self.g, self.F
        nz, ny, nx = self.shape
        dy, dz, dx = g.dy, g.dz, g.dx
        Ax = dz[:, None, None] * dy[None, :, None] * np.ones((1, 1, nx - 1))
        Ay = dz[:, None, None] * dx[None, None, :] * np.ones((1, ny - 1, 1))
        Az = (dy[:, None] * dx[None, :])[None] * np.ones((nz - 1, 1, 1))
        self.pGx = Ax / np.diff(g.xc)[None, None, :] * (F[:, :, :-1] & F[:, :, 1:])
        self.pGy = Ay / np.diff(g.yc)[None, :, None] * (F[:, :-1, :] & F[:, 1:, :])
        self.pGz = Az / np.diff(g.zc)[:, None, None] * (F[:-1] & F[1:])

    def _refresh_nuq(self):
        for c, _ in COMP:
            self.B.dispatch("nuq_make", [self.nuq[c], self.nuc, self.cdims(c)], int(np.prod(self.qshape[c])))

    def _vel_bc(self):
        for c, _ in COMP:
            self.B.dispatch("vel_bc", [self.q[c], self.open[c], self.cdims(c), self.fpar], int(np.prod(self.qshape[c])))

    def set_tau(self):
        """tau = cfl / max(rate, floor U_ref / max(dx, dy)) per cell; per face the smaller of its cells';
        the pressure operator div(tau grad) and its multigrid, rebuilt."""
        B, g, (nz, ny, nx) = self.B, self.g, self.shape
        B.dispatch("cell_rate", [self.rate, self.q["u"], self.q["v"], self.q["w"], *self.W, self.d(nx, ny, nz)], self.n)
        rate = self.get(self.rate)
        hxy = np.maximum(g.dx[None, None, :], g.dy[None, :, None])
        denom = np.maximum(rate, self.floor * self.U_ref / hxy)
        if not np.isfinite(denom).all():
            raise RuntimeError("The airflow velocity became non-finite while updating the pressure step.")
        # tau is uploaded as float32 and multiplies each pressure-face conductance.
        # Keep a positive representable floor so very large transient velocities
        # cannot round a face weight to zero and make the pressure matrix singular.
        tau = np.maximum(self.cfl / denom, 1e-20).astype(np.float32).astype(np.float64)
        self._put(self.tauc, tau)
        G, Gb = [], np.zeros(self.shape)
        A = {2: g.dz[:, None] * g.dy[None, :], 1: g.dz[:, None] * g.dx[None, :], 0: g.dy[:, None] * g.dx[None, :]}
        for c, ax in COMP:
            first = tau.take([0], ax)
            last = tau.take([-1], ax)
            tf = np.minimum(np.concatenate([first, tau], axis=ax), np.concatenate([tau, last], axis=ax))
            self._put(self.tau[c], tf)
            G.append(tf[tuple(slice(1, -1) if i == ax else slice(None) for i in range(3))])
            w = (g.dx, g.dy, g.dz)["uvw".index(c)]
            name = "xyz"["uvw".index(c)]
            for side, i, dw in (("-", 0, w[0]), ("+", -1, w[-1])):
                if self.kinds[side + name] in ("outlet", "open"):
                    s = tuple(i if k == ax else slice(None) for k in range(3))
                    Gb[s] += A[ax] / (dw / 2) * self.F[s] * tf[s]
        Gx, Gy, Gz = self.pGx * G[0], self.pGy * G[1], self.pGz * G[2]
        # A voxel can be fluid while having no open pressure face (for example,
        # a one-cell air pocket fully surrounded by solids). Its pressure row
        # is identically zero, which makes the multigrid line pivots singular.
        # Such a cell has no velocity face and contributes no divergence, so
        # give it the same identity row as a solid cell in the pressure solve.
        degree = Gb.copy()
        degree[:, :, :-1] += Gx; degree[:, :, 1:] += Gx
        degree[:, :-1, :] += Gy; degree[:, 1:, :] += Gy
        degree[:-1] += Gz; degree[1:] += Gz
        pressure_active = self.F & (degree > 0)
        op = Operator(Gx, Gy, Gz, Gb, pressure_active)
        it_before = self.P.iters if self.P is not None else 0
        self.P = PoissonGMG(op, B, pre=1, post=1)
        self.P.iters = it_before
        return self.P

    def fast(self, limit=2.0):
        """The flow has outrun tau: the step is more than `limit` times cfl somewhere (syncs)."""
        nz, ny, nx = self.shape
        self.B.dispatch("rate_part", [self.part, self.q["u"], self.q["v"], self.q["w"], self.tauc, *self.W,
                                      self.d(nx, ny, nz, T_RED)], T_RED)
        self.B.dispatch("max_final", [self.scal, self.part, self.d(T_RED, 7)], 1)
        self.B.sync()
        return float(self.B.view(self.scal)[7]) > limit * self.cfl

    def set_theta(self, theta_air):
        """theta (K above the inlet) of the air cells, for the buoyancy force (0 on solid cells)."""
        self._put(self.th, np.asarray(theta_air, float) * self.F)

    # ------------------------------------------------------------------ one iteration
    def iterate(self):
        """One SIMPLEC iteration (queued; nothing is read back except inside the pressure solve)."""
        B = self.B
        u, v, w = self.q["u"], self.q["v"], self.q["w"]
        nz, ny, nx = self.shape
        for c, _ in COMP:
            N = int(np.prod(self.qshape[c]))
            B.dispatch("mom_resid", [self.R[c], self.q[c], u, v, w, self.open[c], self.free[c], self.p, self.th,
                                     *self.W, *self.C, *self.CV, self.nuc, self.nuq[c], self.cdims(c), self.fpar], N)
        for c, _ in COMP:
            sh = self.qshape[c]
            N = int(np.prod(sh))
            B.dispatch("mom_coeffs", [self.Dg[c], *self.a[c], self.q[c], u, v, w, self.open[c], self.free[c],
                                      self.tau[c], *self.W, *self.C, *self.CV, self.nuc, self.nuq[c], self.cdims(c)], N)
            B.dispatch("fill0", [self.dq[c], self.d(N)], N)
            for _ in range(self.sweeps):
                for colour in (0, 1):
                    B.dispatch("zline_ns", [self.dq[c], self.cp[c], self.dp[c], self.R[c], self.Dg[c], *self.a[c],
                                            self.d(sh[2], sh[1], sh[0], colour)], sh[1] * sh[2])
        for c, ax in COMP:                           # open sides: written into du's side entries (0 there so far)
            name = "xyz"["uvw".index(c)]
            sh = self.qshape[c]
            m = int(np.prod(sh)) // sh[ax]
            for hi, side in ((0, "-"), (1, "+")):
                if self.kinds[side + name] == "open":
                    B.dispatch("open_side", [self.dq[c], self.q[c], self.p, self.tau[c], self.open[c], self.th,
                                             *self.W, self.cdims(c, hi), self.fpar], m)
        for c, ax in COMP:
            N = int(np.prod(self.qshape[c]))
            B.dispatch("add_to", [self.q[c], self.dq[c], self.d(N)], N)
        for c, ax in COMP:
            name = "xyz"["uvw".index(c)]
            sh = self.qshape[c]
            m = int(np.prod(sh)) // sh[ax]
            for hi, side in ((0, "-"), (1, "+")):
                if self.kinds[side + name] == "outlet":
                    B.dispatch("outlet_copy", [self.q[c], self.cdims(c, hi)], m)
        self._vel_bc()
        B.dispatch("neg_div", [self.rhs, u, v, w, self.Fb, *self.W, self.d(nx, ny, nz)], self.n)
        ph = self.P.solve_dev(self.rhs, tol=self.p_tol)
        for c, _ in COMP:
            N = int(np.prod(self.qshape[c]))
            B.dispatch("correct", [self.q[c], ph, self.tau[c], self.open[c], *self.W, *self.C, self.cdims(c)], N)
        B.dispatch("add_to", [self.p, ph, self.d(self.n)], self.n)
        self.it += 1

    def res_norm(self):
        """The last iteration's momentum residual over U_ref^2 / L, L = 10 mm: rms over the free faces (syncs)."""
        for i, (c, _) in enumerate(COMP):
            self._dot(self.R[c], self.R[c], int(np.prod(self.qshape[c])), 8 + i)
        self.B.sync()
        s = float(np.sum(self.B.view(self.scal)[8:11].astype(np.float64)))
        return (s / max(self.n_free, 1)) ** 0.5 / (self.U_ref ** 2 / 0.01)

    def flow_np(self):
        """(u, v, w) face velocities, float64 host copies."""
        return tuple(self.get(self.q[c]) for c, _ in COMP)

    def pressure(self):
        return self.get(self.p)


# ------------------------------------------------------------------ LVEL on the device
class Turbulence:
    """LVEL / wake-only LVEL (KiTherm's airflow.turbulence), every `every` iterations, relaxed 0.5
    against the last (the study's drive_air.Turbulence, with the eddy viscosity on the GPU).
    The wall distance comes from the host once (turb.wall_distance)."""

    def __init__(self, dom, flow: SteadyFlow, mode, every=10):
        import math
        self.mode = mode if mode in ("lvel", "lvel-wake") else "laminar"
        self.flow, self.every, self.done = flow, every, 0
        self.dom = dom
        if self.mode == "laminar":
            return
        from .. import airbox
        from .airdomain import AIR
        from .turb import wall_distance
        L = wall_distance(dom["grid"], dom["fluid"], dom["kinds"])
        self.Lbuf = flow._new(np.where(np.isfinite(L), L, 1e31))
        fr = dom["raster"].frame["frame"]
        Lboard = fr["W"] if "x" in str(dom["settings"].get("inlet")) else fr["H"]
        nu = AIR["mu"] / AIR["rho"]
        self.delta = airbox.WAKE_C * 5.0 * math.sqrt(nu * Lboard / max(dom["U"], 0.05))
        self.fpar = flow._new(np.array([nu, self.delta, 0.5]))

    def update(self, n):
        if self.mode == "laminar" or n % self.every:
            return
        f = self.flow
        nz, ny, nx = f.shape
        f.B.dispatch("lvel_nut", [f.nut, f.nuc, f.q["u"], f.q["v"], f.q["w"], self.Lbuf, f.Fb,
                                  f.d(nx, ny, nz, 1 if self.mode == "lvel-wake" else 0, 1 if self.done == 0 else 0),
                                  self.fpar], f.n)
        f._refresh_nuq()
        self.done += 1

    def nut(self):
        return self.flow.get(self.flow.nut) if self.mode != "laminar" and self.done else None

    def energy_dom(self):
        """dom with the air's k + rho cp nu_t / Pr_t (KiTherm airbox.PR_T)."""
        nut = self.nut()
        if nut is None:
            return self.dom
        from .. import airbox
        from .airdomain import AIR, close_blocked, conductances
        d = self.dom
        kt = AIR["rho"] * AIR["cp"] * nut / airbox.PR_T * d["fluid"]
        k3 = tuple(a + kt for a in d["k"])
        G, _ = conductances(d["grid"], k3, d["masked"], d["G_over"], d["solid"], d.get("insulated"))
        close_blocked(G, d.get("blocked"))
        return dict(d, k=k3, G=G)
