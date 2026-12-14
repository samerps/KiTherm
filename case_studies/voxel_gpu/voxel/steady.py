"""Steady air flow on the MAC grid, solved directly instead of marched in time.

SIMPLEC with a local pseudo-time step tau on every velocity face:
    (1/tau + A(u)) du = R(u, p)          implicit momentum, A = first-order upwind
                                         + diffusion; R = the full residual of
                                         flow.MAC (QUICK, wall shear, buoyancy)
                                         - grad p: QUICK by deferred correction
    u* = u + du
    div(tau grad phi) = div(u*)          pressure correction, multigrid-CG
    u = u* - tau grad phi,  p += phi
At convergence R = 0 and div u = 0: the same discrete equations as the
steady state of flow.MAC, whatever tau is. tau = cfl / (|u|/dx + |v|/dy + |w|/dz),
refreshed as the flow develops. The thin z cells do not limit it: the momentum sweeps
solve whole z columns.

Open sides (still air) differ from flow.MAC: the room outside is still, so air drawn in
has total pressure 0 and no sideways momentum (_open_sides, _still_room).

A flow past tall parts can be truly unsteady; then the residual and the parts'
temperatures keep moving. `settled` in the result is True only when both criteria
of Settle are met, never because the iterations ran out.
"""
import time

import numpy as np
import torch

from . import airdomain as AD
from .conjugate import SIGMA
from .device import poisson_device
from .flow import MAC, FlowBC
from .fv import Operator
from .op7 import MG7, Ops, Sys7, gmres, solve7
from .tdev import to_dev

COMP = (("u", 2), ("v", 1), ("w", 0))


def _nar(a, ax, i, n):
    return a.narrow(ax, i, n)


def _shape1(v, ax):
    return v.view([-1 if i == ax else 1 for i in range(3)])


class SteadyFlow:
    def __init__(self, g, fluid, kinds, U, nu, device="cpu", dtype=torch.float32, kernels=True, gravity=(0, 0, 0),
                 beta=1 / 300.0, U_ref=None, cfl=5.0, sweeps=2, scheme="quick", p_tol=1e-2, floor=0.1):
        self.m = MAC(g, fluid, FlowBC(kinds, U=U), nu, device=device, dtype=dtype, gravity=gravity, beta=beta,
                     scheme=scheme, implicit_z=False)
        self.kernels = bool(kernels) and str(device) == "mps"
        self.ops = Ops(device, self.kernels)
        self.pk = None
        if self.kernels:
            from .flow_kernels import FlowKernels
            from .kernels import MetalKernels
            self.m.kernels = FlowKernels(self.m, device=device)
            self.pk = MetalKernels(device)
        self.dev, self.dtype, self.g = device, dtype, g
        self.U_ref = float(U_ref or U or 0.3)
        self.cfl, self.sweeps, self.p_tol, self.floor = cfl, sweeps, p_tol, floor
        self.it, self.hist, self.p_its = 0, [], 0
        m = self.m
        # faces whose velocity the momentum equation sets: open ones, not on the domain's sides
        self.free = {}
        for c, ax in COMP:
            f = (m._solidmask(ax) > 0.5).clone()
            f.select(ax, 0).fill_(False); f.select(ax, -1).fill_(False)
            self.free[c] = f
        T = lambda a: to_dev(a, dtype, device)
        self.cdist = {2: T(np.diff(g.xc)), 1: T(np.diff(g.yc)), 0: T(np.diff(g.zc))}
        self.vol = T(g.volumes())
        if U > 0:                                     # start: the inlet speed everywhere
            for d, k in kinds.items():
                if k == "inlet":
                    q = {"x": m.u, "y": m.v, "z": m.w}[d[1]]
                    q.fill_(U if d[0] == "-" else -U)
            m._apply_velocity_bc()
        self.set_tau()

    # ------------------------------------------------------ pseudo-time step, pressure operator
    def _rate(self):
        """|u|/dx + |v|/dy + |w|/dz per cell (1/s)."""
        m, cells = self.m, []
        for (c, ax), w in zip(COMP, (m.dx, m.dy, m.dz)):
            q = getattr(m, c).abs()
            n = q.shape[ax] - 1
            cells.append(torch.maximum(_nar(q, ax, 0, n), _nar(q, ax, 1, n)) / _shape1(w, ax))
        return cells[0] + cells[1] + cells[2]

    def fast(self, limit=2.0):
        """The flow has outrun tau: the step is more than `limit` times cfl somewhere."""
        return float((self._rate() * self._tau_c).max()) > limit * self.cfl

    def set_tau(self):
        m, g = self.m, self.g
        rate = self._rate()
        # slow air: a floor from the reference speed over the cell's larger in-plane side
        hxy = torch.maximum(_shape1(m.dx, 2), _shape1(m.dy, 1))
        tau = self.cfl / torch.maximum(rate, self.floor * self.U_ref / hxy)
        self._tau_c = tau
        tau = tau.to("cpu").to(torch.float64).numpy()
        self.tau = {}
        G = []
        for c, ax in COMP:
            a = np.concatenate([tau.take([0], ax), tau], axis=ax)
            b = np.concatenate([tau, tau.take([-1], ax)], axis=ax)
            self.tau[c] = np.minimum(a, b)
            s = [slice(None)] * 3; s[ax] = slice(1, -1)
            G.append(self.tau[c][tuple(s)])
        op = m.pop
        Gb = np.zeros(g.shape)
        A = {2: g.dz[:, None] * g.dy[None, :], 1: g.dz[:, None] * g.dx[None, :], 0: g.dy[:, None] * g.dx[None, :]}
        for c, ax in COMP:
            for side, i, dw in (("-", 0, (g.dx, g.dy, g.dz)["uvw".index(c)][0]), ("+", -1, (g.dx, g.dy, g.dz)["uvw".index(c)][-1])):
                if m.bc.kind(side + "xyz"["uvw".index(c)]) in ("outlet", "open"):
                    s = [slice(None)] * 3; s[ax] = i
                    Gb[tuple(s)] += A[ax] / (dw / 2) * m.F[tuple(s)] * self.tau[c][tuple(s)]
        self.psolve = poisson_device(Operator(op.Gx * G[0], op.Gy * G[1], op.Gz * G[2], Gb, m.F), self.dev,
                                     kernels=self.pk, tol=self.p_tol, pre=1, post=1)
        self.tau = {c: to_dev(t, self.dtype, self.dev) for c, t in self.tau.items()}

    def grad(self, ph):
        """grad(ph) on every velocity face (0 on closed faces, ph = 0 on outlet / open sides)."""
        m, out = self.m, []
        for (c, ax), w, o in zip(COMP, (m.dx, m.dy, m.dz), (m.mu_, m.mv, m.mw)):
            n = ph.shape[ax]
            gr = torch.zeros_like(getattr(m, c))
            _nar(gr, ax, 1, n - 1).copy_((_nar(ph, ax, 1, n - 1) - _nar(ph, ax, 0, n - 1)) / _shape1(self.cdist[ax], ax))
            name = "xyz"["uvw".index(c)]
            if m.bc.kind("-" + name) in ("outlet", "open"):
                gr.select(ax, 0).copy_(ph.select(ax, 0) / (w[0] / 2))
            if m.bc.kind("+" + name) in ("outlet", "open"):
                gr.select(ax, -1).copy_(-ph.select(ax, -1) / (w[-1] / 2))
            out.append(gr * o)
        return out

    # ------------------------------------------------------ implicit momentum
    def coeffs(self, c, ax):
        """First-order upwind + diffusion couplings of one component (1/s), in the order of op7.Sys7,
        and the extra diagonal (walls)."""
        m = self.m
        q = getattr(m, c)
        free = self.free[c]
        nuq = m.nuq(c)
        a, ex, net = {}, torch.zeros_like(q), torch.zeros_like(q)   # net: outflow - inflow over the face's own cell
        for dax, width in ((2, m.dx), (1, m.dy), (0, m.dz)):
            lo, hi = torch.zeros_like(q), torch.zeros_like(q)
            n = q.shape[dax]
            if dax == ax:
                vel = 0.5 * (_nar(q, ax, 0, n - 1) + _nar(q, ax, 1, n - 1))
                dif = m.nu_c / _shape1(width, ax)
                cv = _shape1({2: m.dxc, 1: m.dyc, 0: m.dzc}[ax], ax)
                _nar(lo, ax, 1, n - 1).copy_((vel.clamp(min=0) + dif) / _nar(cv, ax, 1, n - 1))
                _nar(hi, ax, 0, n - 1).copy_(((-vel).clamp(min=0) + dif) / _nar(cv, ax, 0, n - 1))
                _nar(net, ax, 0, n - 1).add_(vel / _nar(cv, ax, 0, n - 1))
                _nar(net, ax, 1, n - 1).sub_(vel / _nar(cv, ax, 1, n - 1))
            else:
                tva = m._edge_velocity({2: m.u, 1: m.v, 0: m.w}[dax], dax, ax, q.shape)
                tv = _nar(tva, dax, 1, n - 1)
                sa, sb = m._qsolid(c, dax, n)
                na, nb = _nar(nuq, dax, 0, n - 1), _nar(nuq, dax, 1, n - 1)
                dif = 0.5 * (na + nb) / _shape1(self.cdist[dax], dax)
                ok = ~(sa | sb)
                W = _shape1(width, dax)
                Wa, Wb = _nar(W, dax, 0, n - 1), _nar(W, dax, 1, n - 1)
                _nar(lo, dax, 1, n - 1).copy_((tv.clamp(min=0) + dif) * ok / Wb)
                _nar(hi, dax, 0, n - 1).copy_(((-tv).clamp(min=0) + dif) * ok / Wa)
                _nar(net, dax, 0, n - 1).add_(tv * ok / Wa)
                _nar(net, dax, 1, n - 1).sub_(tv * ok / Wb)
                _nar(ex, dax, 0, n - 1).add_((sb & ~sa) * 2 * na / Wa ** 2)
                _nar(ex, dax, 1, n - 1).add_((sa & ~sb) * 2 * nb / Wb ** 2)
                name = {2: "x", 1: "y", 0: "z"}[dax]
                for side, i in (("-", 0), ("+", -1)):
                    if m.bc.kind(side + name) in ("wall", "inlet"):
                        ex.select(dax, i).add_(2 * nuq.select(dax, i) / width[i] ** 2)
                    elif m.bc.kind(side + name) in ("outlet", "open"):
                        o = (1 if side == "+" else -1) * tva.select(dax, i)
                        net.select(dax, i).add_((o.clamp(min=0) if m.bc.kind(side + name) == "open" else o) / width[i])
            a[dax] = (lo * free, hi * free)
        # what leaves without an inflow to match it (the first row behind an inlet brings 0 sideways momentum)
        return a[2] + a[1] + a[0], ex + net.clamp(min=0)

    def _still_room(self, R):
        """Air drawn in through an open side comes from a still room: it brings no sideways momentum.
        flow.MAC gives it the speed of the air inside, which lets jets along the box's open edges
        feed themselves; take that inflow of momentum out again."""
        m = self.m
        for (c, ax), r in zip(COMP, R):
            q = getattr(m, c)
            for dax, name, w, t in ((2, "x", m.dx, m.u), (1, "y", m.dy, m.v), (0, "z", m.dz, m.w)):
                if dax == ax:
                    continue
                for side, i, sg in (("-", 0, 1), ("+", -1, -1)):
                    if m.bc.kind(side + name) == "open":
                        into = (sg * m._edge_velocity(t, dax, ax, q.shape).select(dax, i)).clamp(min=0)
                        r.select(dax, i).sub_(into * q.select(dax, i) / w[i])

    def _open_sides(self, theta):
        """The normal velocity's change on the open sides, from the momentum of the half cell behind the face.
        Outside the room is still: air drawn in has total pressure 0 (static -u^2/2 at the face), air
        leaving has static pressure 0. Without it nothing sets the pressure on an all-open box."""
        m, out = self.m, []
        for (c, ax), w, o, gv in zip(COMP, (m.dx, m.dy, m.dz), (m.mu_, m.mv, m.mw), m.gvec):
            q = getattr(m, c)
            for side, i, j, sg in (("-", 0, 1, 1), ("+", -1, -2, -1)):
                if m.bc.kind(side + "xyz"["uvw".index(c)]) != "open":
                    continue
                un = sg * q.select(ax, i)                       # into the box
                inn, ext = un.clamp(min=0), (-un).clamp(min=0)
                r = -(m.p.select(ax, i) + 0.5 * inn * inn) / (w[i] / 2) + ext * (sg * q.select(ax, j) - un) / w[i]
                if theta is not None and gv:
                    r = r - sg * m.beta * gv * theta.select(ax, i) * (ext > 0)
                d = r / (1 / self.tau[c].select(ax, i) + (2 * inn + ext) / w[i])
                out.append((q, ax, i, sg * d * o.select(ax, i)))
        return out

    def residual(self, theta=None):
        m = self.m
        R = m.kernels.rhs(m.u, m.v, m.w) if self.kernels else m.rhs(None)
        self._still_room(R)
        m._buoyancy(*R, theta)
        return [(r - gp) * self.free[c] for r, gp, (c, _) in zip(R, self.grad(m.p), COMP)]

    def iterate(self, theta=None):
        """One SIMPLEC iteration. Returns the momentum residual norm (m/s2, volume-weighted rms)."""
        m = self.m
        R = self.residual(theta)
        new = []
        for (c, ax), r in zip(COMP, R):
            a, ex = self.coeffs(c, ax)
            it = 1.0 / self.tau[c]
            S = Sys7(torch.where(self.free[c], a[0] + a[1] + a[2] + a[3] + a[4] + a[5] + ex + it, torch.ones_like(it)), a)
            d = torch.zeros_like(r)
            for _ in range(self.sweeps):
                self.ops.zline(S, d, r, 0); self.ops.zline(S, d, r, 1)
            new.append(d)
        sides = self._open_sides(theta)
        for (c, _), d in zip(COMP, new):
            getattr(m, c).add_(d)
        for q, ax, i, d in sides:
            q.select(ax, i).add_(d)
        for c, ax in COMP:                            # outlet: zero normal gradient
            q, name = getattr(m, c), "xyz"["uvw".index(c)]
            for side, i, j in (("-", 0, 1), ("+", -1, -2)):
                if m.bc.kind(side + name) == "outlet":
                    q.select(ax, i).copy_(q.select(ax, j))
        m._apply_velocity_bc()
        div = m.divergence(m.u, m.v, m.w) * m.Fc
        ph = self.psolve(None, -div, None)
        for (c, _), gp in zip(COMP, self.grad(ph)):
            getattr(m, c).sub_(self.tau[c] * gp)
        m.p = m.p + ph
        self.it += 1
        return R

    def res_norm(self, R):
        """Momentum residual over U_ref^2 / L, L = 10 mm: rms over the open faces."""
        s = n = 0.0
        for r, (c, _) in zip(R, COMP):
            s += float((r * r).sum()); n += float(self.free[c].sum())
        return (s / n) ** 0.5 / (self.U_ref ** 2 / 0.01)

    def flow_np(self):
        return tuple(a.detach().to("cpu").to(torch.float64).numpy() for a in (self.m.u, self.m.v, self.m.w))


# ------------------------------------------------------------------ energy
def energy_coeffs(g, G, k3, fluid, flow, rhoc, kinds):
    """conjugate.energy_matrix as neighbour couplings: (cond[6], adv[6], excess diagonal)."""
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
            # the same half-cell conduction to an inflow face as conjugate.energy_matrix
            if kinds.get(side + nm) == "inlet" or (side + nm == "-x" and kinds.get("-x") == "open"):
                Af = np.broadcast_to(A, q.shape)[f]
                ex[c] += Af * k3["xyz".index(nm)][c] / (dw[i] / 2) * fluid[c]
    return cond, adv, ex


def steady_energy_dev(dom, flow, rhoc, ops, newton=8, tol_K=1e-3, x0=None, tol=1e-8):
    """conjugate.steady_energy on the device: the same equations and radiation Newton."""
    t0 = time.perf_counter()
    g = dom["grid"]
    cond, adv, ex0 = energy_coeffs(g, dom["G"], dom["k"], dom["fluid"], flow, rhoc, dom["kinds"])
    if dom.get("blocked") is not None:                # obstacles: no heat in or out, keep the rows solvable
        ex0[dom["blocked"]] = 1.0
    q = np.asarray(dom["q"], float).reshape(g.shape)
    Ta = dom["ambient"] + 273.15
    theta = np.zeros(g.size) if x0 is None else np.asarray(x0, float).ravel().copy()
    hist, M = [], None
    for it in range(newton):
        diag, rhs = np.zeros(g.size), q.ravel().copy()
        for f, eps, _ in dom["rad_faces"]:
            T0 = theta[f.cell] + dom["T_in"] + 273.15
            hn = 4 * eps * SIGMA * T0 ** 3
            tref = (eps * SIGMA * (3 * T0 ** 4 + Ta ** 4)) / hn - 273.15 - dom["T_in"]
            fin = np.isfinite(f.rhalf)
            Gr = np.where(fin, f.area / (np.where(fin, f.rhalf, 0) + 1.0 / hn), 0.0)
            np.add.at(diag, f.cell, Gr); np.add.at(rhs, f.cell, Gr * tref)
        ex = ex0 + diag.reshape(g.shape)
        if M is None:
            M = MG7(cond, adv, ex, ops)
        else:
            M.exact = False                           # the radiation term moved a little: keep the hierarchy
        new, info = solve7(cond, adv, ex, rhs.reshape(g.shape), ops, x0=theta.reshape(g.shape), tol=tol, M=M)
        new = new.ravel()
        dmax = float(np.abs(new - theta).max())
        theta = new
        hist.append(dict(it=it, dmax=dmax, **{k: info[k] for k in ("how", "rel_residual", "time_s")}))
        if dmax < tol_K:
            break
    q_rad = 0.0
    for f, eps, _ in dom["rad_faces"]:
        Tc = theta[f.cell] + dom["T_in"] + 273.15
        hn = 4 * eps * SIGMA * Tc ** 3
        tref = (eps * SIGMA * (3 * Tc ** 4 + Ta ** 4)) / hn - 273.15 - dom["T_in"]
        fin = np.isfinite(f.rhalf)
        Gr = np.where(fin, f.area / (np.where(fin, f.rhalf, 0) + 1.0 / hn), 0.0)
        q_rad += float((Gr * (theta[f.cell] - tref)).sum())
    th = theta.reshape(g.shape)
    q_adv, (u, v, w) = 0.0, flow                      # heat carried out through the domain's sides
    for q_, ax, A in ((u, 2, g.dz[:, None] * g.dy[None, :]), (v, 1, g.dz[:, None] * g.dx[None, :]),
                      (w, 0, g.dy[:, None] * g.dx[None, :])):
        for i, sg in ((0, -1), (-1, 1)):
            q_adv += float((rhoc * np.maximum(sg * q_.take(i, ax), 0) * A * th.take(i, ax)).sum())
    return th, dict(newton=hist, q_in=float(q.sum()), q_adv_out=q_adv, q_rad=q_rad, time_s=time.perf_counter() - t0)


# ------------------------------------------------------------------ driver
class Settle:
    """When to stop, from the parts' temperatures at the checks.

    settled: the last `n` checks agree within tol_T and the momentum residual is below tol_r.
    swaying: the residual has stalled and the mean over the last 2n checks no longer moves. The
    temperatures are then means, with the half range seen. Usually an unsteady flow, but it is no
    proof of one: too large a step (cfl) can keep a steady flow wobbling, so try a smaller cfl.
    """

    def __init__(self, tol_T=0.1, tol_r=3e-3, n=4, tol_mean=0.25):
        self.tol_T, self.tol_r, self.n, self.tol_mean = tol_T, tol_r, n, tol_mean
        self.T, self.r = [], []

    def add(self, srcs, res):
        self.T.append([srcs[k] for k in srcs]); self.r.append(res)
        T, n = np.array(self.T), self.n
        if len(T) >= n and np.ptp(T[-n:], axis=0).max() < self.tol_T and res < self.tol_r:
            return "settled"
        if len(T) >= 4 * n:
            a, b = T[-4 * n:-2 * n], T[-2 * n:]
            stalled = np.mean(self.r[-2 * n:]) > 0.7 * np.mean(self.r[-4 * n:-2 * n])
            if stalled and np.abs(a.mean(0) - b.mean(0)).max() < self.tol_mean:
                return "swaying"
        return None

    def mean(self, keys, status):
        T = np.array(self.T)[-(1 if status == "settled" else 2 * self.n):]
        return dict(zip(keys, T.mean(0))), dict(zip(keys, np.ptp(T, axis=0) / 2))


def run_steady(proj, h=0.8e-3, device="mps", dtype=torch.float32, kernels=True, cfl=None, sweeps=2, scheme="quick",
               check=20, max_it=1000, relax=None, tau_its=(5, 10, 20, 40, 80, 160, 320), log=print, settle=None, dz_wall=None, dz_body=None, **kw):
    """The board in forced or still air: the steady flow, with the energy solved at every check
    (and, with buoyancy, fed back to the flow). Returns the sources' temperatures, `status`
    ("settled", "swaying" or "not settled") and `settled`."""
    from .drive_air import Turbulence, report_sources
    t0 = time.perf_counter()
    dom = AD.build(proj, h=h, log=lambda *a: None, obstacles=True, dz_wall=dz_wall,
                   **(dict(dz_body=dz_body) if dz_body else {}))
    g, buoy = dom["grid"], dom["buoyancy"]
    t_build = time.perf_counter() - t0
    # still air is driven by its own temperature: smaller steps and a relaxed feedback, or it only wobbles
    cfl = cfl or (2.0 if buoy else 5.0)
    relax = relax or (0.5 if buoy else 1.0)
    s = SteadyFlow(g, dom["fluid"], dom["kinds"], dom["U"], AD.AIR["mu"] / AD.AIR["rho"], device=device, dtype=dtype,
                   kernels=kernels, gravity=dom["gravity"] if buoy else (0, 0, 0), beta=AD.AIR["beta"],
                   cfl=cfl, sweeps=sweeps, scheme=scheme, **dict(dict(floor=0.5) if buoy else {}, **kw))
    turb = Turbulence(dom, s.m, dom["settings"].get("turbulence") or "laminar", every=10)
    rhoc = AD.AIR["rho"] * AD.AIR["cp"]
    log(f"steady air (U {dom['U']} m/s, {turb.mode}, {scheme}): {g.describe()}; fluid {int(dom['fluid'].sum()):,}; "
        f"build {t_build:.0f} s")
    if dom["obstacles"]:
        log("  obstacles (height, on the grid): " + ", ".join(
            f"{o['ref']} {o['height_mm']:.1f} ({o['grid_height_mm']:.1f}) mm" for o in dom["obstacles"]))
    theta = th_t = None
    t_energy = 0.0
    if buoy:
        te = time.perf_counter()
        theta, _ = steady_energy_dev(dom, s.flow_np(), rhoc, s.ops, tol=1e-6, tol_K=0.05)
        th_t = to_dev(theta * dom["fluid"], dtype, device)
        t_energy += time.perf_counter() - te
    st, hist, status = settle or Settle(), [], None
    t1 = time.perf_counter()
    e_flow = 0.0
    for i in range(1, max_it + 1):
        R = s.iterate(th_t)
        turb.update(i)
        if i in tau_its or buoy and s.fast():
            s.set_tau()
        if i % check:
            continue
        res = s.res_norm(R)
        te = time.perf_counter()
        new, einfo = steady_energy_dev(turb.energy_dom(), s.flow_np(), rhoc, s.ops, x0=theta, tol=1e-6, tol_K=0.02)
        theta = new if theta is None else relax * new + (1 - relax) * theta
        if buoy:
            th_t = to_dev(theta * dom["fluid"], dtype, device)
        dt_e = time.perf_counter() - te
        t_energy += dt_e
        srcs = report_sources(dom, new)
        hist.append(dict(it=i, res=res, sources=srcs, t=time.perf_counter() - t0))
        log(f"  it {i}: residual {res:.2e}, " + ", ".join(f"{k} {v:.2f}" for k, v in srcs.items())
            + f"; in {einfo['q_in']:.3f} W, out {einfo['q_adv_out'] + einfo['q_rad']:.3f} W; "
            f"total {time.perf_counter() - t0:.0f} s, energy {t_energy:.0f} s (last {dt_e:.1f})")
        if not np.isfinite(res) or not all(np.isfinite(v) for v in srcs.values()):
            status = "diverged"
            break
        status = st.add(srcs, res)
        if status:
            break
    status = status or "not settled"
    srcs, band = st.mean(list(srcs), status) if status != "diverged" else (srcs, {})
    log(f"  {status}: " + ", ".join(f"{k} {v:.2f} ± {band.get(k, 0):.2f}" for k, v in srcs.items())
        + f"; {s.it} iterations, {time.perf_counter() - t0:.0f} s")
    return dict(h_mm=h * 1e3, U=dom["U"], cells=g.size, fluid=int(dom["fluid"].sum()), turbulence=turb.mode, scheme=scheme,
                cfl=cfl, iterations=s.it, status=status, settled=status == "settled", sources=srcs, band=band,
                energy=einfo, obstacles=dom["obstacles"], history=hist, build_s=t_build, energy_s=t_energy,
                poisson_iters=s.psolve.stats["iters"], total_s=time.perf_counter() - t0)
