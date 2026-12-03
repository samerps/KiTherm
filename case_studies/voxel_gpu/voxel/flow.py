"""Incompressible air flow on the rectilinear grid (MAC staggering), in torch.

Unknowns: u on x faces [nz, ny, nx+1], v on y faces [nz, ny+1, nx], w on z
faces [nz+1, ny, nx]; pressure at cell centres. Solid cells (board, parts,
obstacles) are blocked: their faces carry no flow, and a fluid face's
tangential velocity sees a no-slip wall half a cell away.

Time stepping to a steady (or statistically steady) state, fractional step:
    u* = u^n + dt (-(u.grad)u + div(nu grad u) + f_buoyancy)      (AB2 / Euler)
    u* -= dt grad(p^n)             (incremental: the steady state is exact with implicit z)
    A phi = -div(u*)               (pressure Poisson, phi = dp dt: the conduction operator
                                    with G = A_f / delta_f on open faces,
                                    phi = 0 on outlet / open faces)
    u^{n+1} = u* - grad(phi),      p += phi / dt
At a steady state this is the exact discrete steady Navier-Stokes system.

Advection: conservative flux form, face values by QUICK (upwind-biased,
falls back to first-order upwind at walls and boundaries). Diffusion:
central, with wall shear at blocked faces. Boussinesq buoyancy
f = -beta (T - T_ref) g on the faces along gravity.

Boundary kinds per domain face ("-x", "+x", "-y", "+y", "-z", "+z"):
  inlet  (normal velocity U in, tangential 0)    outlet (p = 0, zero gradient)
  slip   (normal 0, tangential zero gradient)    wall   (no slip)
  open   (p = 0, zero gradient; inflow allowed)
"""
from dataclasses import dataclass, field

import numpy as np
import torch

from .fv import Operator
from .grid import Grid

AXES = {"x": 2, "y": 1, "z": 0}


@dataclass
class FlowBC:
    kinds: dict                       # {"-x": "inlet", ...}
    U: float = 0.0                    # inlet speed (m/s), into the domain
    T_in: float = 0.0                 # theta of inflowing air

    def kind(self, d):
        return self.kinds.get(d, "slip")


def _t(a, dev, dt):
    return torch.as_tensor(np.ascontiguousarray(a), dtype=dt, device=dev)


class MAC:
    def __init__(self, g: Grid, fluid: np.ndarray, bc: FlowBC, nu: float, device="cpu", dtype=torch.float64,
                 gravity=(0.0, 0.0, -9.81), beta=1 / 300.0, scheme="quick", implicit_z=True):
        self.g, self.bc, self.nu, self.dev, self.dt_ = g, bc, nu, device, dtype
        self.scheme = scheme
        self.implicit_z = implicit_z
        nz, ny, nx = g.shape
        self.shape = (nz, ny, nx)
        F = fluid.astype(bool)
        self.F = F
        T = lambda a: _t(a, device, dtype)
        # metrics
        self.dx, self.dy, self.dz = T(g.dx), T(g.dy), T(g.dz)
        xc, yc, zc = g.xc, g.yc, g.zc
        # distances between velocity points along their own axis (= cell widths) and between cell centres
        self.dxc = T(np.concatenate([[g.dx[0] / 2], np.diff(xc), [g.dx[-1] / 2]]))   # nx+1: u-CV widths
        self.dyc = T(np.concatenate([[g.dy[0] / 2], np.diff(yc), [g.dy[-1] / 2]]))
        self.dzc = T(np.concatenate([[g.dz[0] / 2], np.diff(zc), [g.dz[-1] / 2]]))
        # open faces (both neighbours fluid; domain-boundary faces by kind)
        def open_faces(axis, side_kinds):
            sh = list(F.shape); sh[axis] += 1
            o = np.zeros(sh, bool)
            sl_a = [slice(None)] * 3; sl_b = [slice(None)] * 3; sl_o = [slice(None)] * 3
            sl_a[axis] = slice(0, -1); sl_b[axis] = slice(1, None); sl_o[axis] = slice(1, -1)
            o[tuple(sl_o)] = F[tuple(sl_a)] & F[tuple(sl_b)]
            lo, hi = side_kinds
            s0 = [slice(None)] * 3; s0[axis] = 0
            s1 = [slice(None)] * 3; s1[axis] = -1
            c0 = [slice(None)] * 3; c0[axis] = 0
            c1 = [slice(None)] * 3; c1[axis] = -1
            o[tuple(s0)] = F[tuple(c0)] & (lo in ("inlet", "outlet", "open"))
            o[tuple(s1)] = F[tuple(c1)] & (hi in ("inlet", "outlet", "open"))
            return o
        k = bc.kind
        self.ou = open_faces(2, (k("-x"), k("+x")))
        self.ov = open_faces(1, (k("-y"), k("+y")))
        self.ow = open_faces(0, (k("-z"), k("+z")))
        self.mu_, self.mv, self.mw = T(self.ou), T(self.ov), T(self.ow)
        self.Fc = _t(F, device, dtype)
        # buoyancy: acceleration on the faces along gravity
        self.gvec = gravity
        self.beta = beta
        # state
        self.u = torch.zeros((nz, ny, nx + 1), dtype=dtype, device=device)
        self.v = torch.zeros((nz, ny + 1, nx), dtype=dtype, device=device)
        self.w = torch.zeros((nz + 1, ny, nx), dtype=dtype, device=device)
        self.p = torch.zeros(self.shape, dtype=dtype, device=device)
        self._prev = None
        self.nu_c = torch.full(self.shape, float(nu), dtype=dtype, device=device)    # nu + nu_t per cell
        self._nuq = {}
        self._apply_velocity_bc()
        self._build_poisson()
        if implicit_z:
            self._zcoef = {c: self._build_zdiff(c) for c in ("u", "v", "w")}

    # ----------------------------------------------------------- boundaries
    def _apply_velocity_bc(self):
        bc = self.bc
        u, v, w = self.u, self.v, self.w
        for d, arr, ax, sgn in (("-x", u, 2, +1), ("+x", u, 2, -1), ("-y", v, 1, +1), ("+y", v, 1, -1),
                                ("-z", w, 0, +1), ("+z", w, 0, -1)):
            kind = bc.kind(d)
            idx = 0 if d[0] == "-" else -1
            sl = [slice(None)] * 3; sl[ax] = idx
            if kind == "inlet":
                arr[tuple(sl)] = sgn * bc.U
            elif kind in ("slip", "wall"):
                arr[tuple(sl)] = 0.0
            # outlet/open: set by extrapolation + projection
        # faces next to solid cells carry nothing
        u.mul_(self._solidmask(2)); v.mul_(self._solidmask(1)); w.mul_(self._solidmask(0))
        if self.bc.kind("-x") == "inlet":
            u[:, :, 0] = self.bc.U * self.Fc[:, :, 0]
        if self.bc.kind("+x") == "inlet":
            u[:, :, -1] = -self.bc.U * self.Fc[:, :, -1]
        if self.bc.kind("-y") == "inlet":
            v[:, 0, :] = self.bc.U * self.Fc[:, 0, :]
        if self.bc.kind("+y") == "inlet":
            v[:, -1, :] = -self.bc.U * self.Fc[:, -1, :]

    def _solidmask(self, axis):
        """1 on faces whose two neighbours are fluid (domain-boundary faces: the inner cell fluid)."""
        F = self.F
        sh = list(F.shape); sh[axis] += 1
        o = np.zeros(sh, bool)
        sl_a = [slice(None)] * 3; sl_b = [slice(None)] * 3; sl_o = [slice(None)] * 3
        sl_a[axis] = slice(0, -1); sl_b[axis] = slice(1, None); sl_o[axis] = slice(1, -1)
        o[tuple(sl_o)] = F[tuple(sl_a)] & F[tuple(sl_b)]
        s0 = [slice(None)] * 3; s0[axis] = 0; c0 = [slice(None)] * 3; c0[axis] = 0
        s1 = [slice(None)] * 3; s1[axis] = -1; c1 = [slice(None)] * 3; c1[axis] = -1
        o[tuple(s0)] = F[tuple(c0)]; o[tuple(s1)] = F[tuple(c1)]
        key = ("sm", axis)
        if not hasattr(self, "_sm"):
            self._sm = {}
        if key not in self._sm:
            self._sm[key] = _t(o, self.dev, self.dt_)
        return self._sm[key]

    # ------------------------------------------------------------- Poisson
    def _build_poisson(self):
        g, F = self.g, self.F
        nz, ny, nx = self.shape
        dy, dz, dx = g.dy, g.dz, g.dx
        Ax = dz[:, None, None] * dy[None, :, None] * np.ones((1, 1, nx - 1))
        Ay = dz[:, None, None] * dx[None, None, :] * np.ones((1, ny - 1, 1))
        Az = (dy[:, None] * dx[None, :])[None] * np.ones((nz - 1, 1, 1))
        Gx = Ax / np.diff(g.xc)[None, None, :] * self.ou[:, :, 1:-1]
        Gy = Ay / np.diff(g.yc)[None, :, None] * self.ov[:, 1:-1, :]
        Gz = Az / np.diff(g.zc)[:, None, None] * self.ow[1:-1]
        Gb = np.zeros(self.shape)
        # Dirichlet phi = 0 on outlet / open faces (half-cell distance)
        k = self.bc.kind
        if k("-x") in ("outlet", "open"): Gb[:, :, 0] += (dz[:, None] * dy[None, :]) / (dx[0] / 2) * F[:, :, 0]
        if k("+x") in ("outlet", "open"): Gb[:, :, -1] += (dz[:, None] * dy[None, :]) / (dx[-1] / 2) * F[:, :, -1]
        if k("-y") in ("outlet", "open"): Gb[:, 0, :] += (dz[:, None] * dx[None, :]) / (dy[0] / 2) * F[:, 0, :]
        if k("+y") in ("outlet", "open"): Gb[:, -1, :] += (dz[:, None] * dx[None, :]) / (dy[-1] / 2) * F[:, -1, :]
        if k("-z") in ("outlet", "open"): Gb[0] += (dy[:, None] * dx[None, :]) / (dz[0] / 2) * F[0]
        if k("+z") in ("outlet", "open"): Gb[-1] += (dy[:, None] * dx[None, :]) / (dz[-1] / 2) * F[-1]
        self.pop = Operator(Gx, Gy, Gz, Gb, F)
        self.has_dirichlet = Gb.sum() > 0
        self._psolver = None

    def divergence(self, u, v, w):
        """Net outflow per cell (m3/s)."""
        g = self.g
        T = lambda a: _t(a, self.dev, self.dt_)
        Ax = T(g.dz[:, None, None] * g.dy[None, :, None])
        Ay = T(g.dz[:, None, None] * g.dx[None, None, :])
        Az = T((g.dy[:, None] * g.dx[None, :])[None])
        return (u[:, :, 1:] - u[:, :, :-1]) * Ax + (v[:, 1:, :] - v[:, :-1, :]) * Ay + (w[1:] - w[:-1]) * Az

    def subtract_grad(self, ph, scale=1.0):
        """(u, v, w) -= scale * grad(ph) on open faces; ph = 0 on Dirichlet (outlet / open) faces."""
        u, v, w = self.u, self.v, self.w
        g = self.g
        T = lambda a: _t(a, self.dev, self.dt_)
        if not hasattr(self, "_inv_dc"):
            self._inv_dc = (1 / T(np.diff(g.xc)), 1 / T(np.diff(g.yc)), 1 / T(np.diff(g.zc)))
        ix, iy, iz = self._inv_dc
        u[:, :, 1:-1] -= scale * (ph[:, :, 1:] - ph[:, :, :-1]) * ix[None, None, :] * self.mu_[:, :, 1:-1]
        v[:, 1:-1, :] -= scale * (ph[:, 1:, :] - ph[:, :-1, :]) * iy[None, :, None] * self.mv[:, 1:-1, :]
        w[1:-1] -= scale * (ph[1:] - ph[:-1]) * iz[:, None, None] * self.mw[1:-1]
        k = self.bc.kind
        if k("-x") in ("outlet", "open"): u[:, :, 0] -= scale * ph[:, :, 0] / (g.dx[0] / 2) * self.mu_[:, :, 0]
        if k("+x") in ("outlet", "open"): u[:, :, -1] += scale * ph[:, :, -1] / (g.dx[-1] / 2) * self.mu_[:, :, -1]
        if k("-y") in ("outlet", "open"): v[:, 0, :] -= scale * ph[:, 0, :] / (g.dy[0] / 2) * self.mv[:, 0, :]
        if k("+y") in ("outlet", "open"): v[:, -1, :] += scale * ph[:, -1, :] / (g.dy[-1] / 2) * self.mv[:, -1, :]
        if k("-z") in ("outlet", "open"): w[0] -= scale * ph[0] / (g.dz[0] / 2) * self.mw[0]
        if k("+z") in ("outlet", "open"): w[-1] += scale * ph[-1] / (g.dz[-1] / 2) * self.mw[-1]

    def project(self, dt, solve):
        """Make (u, v, w) divergence-free; incremental: p += phi / dt.
        solve(op, rhs, x0) -> phi (numpy, float64)."""
        div = self.divergence(self.u, self.v, self.w) * self.Fc
        if getattr(solve, "on_device", False):                     # GPU Poisson: stays on the device
            ph = solve(self.pop, -div, None)
        else:
            rhs = -div.detach().to("cpu", torch.float64).numpy()    # A phi = -div  ->  u -= grad phi  (phi = dp dt)
            phi = solve(self.pop, rhs, None)
            ph = _t(phi, self.dev, self.dt_)
        self.subtract_grad(ph)
        self.p = self.p + ph / dt
        return div

    # ------------------------------------------------------------ momentum
    @staticmethod
    def _face_values(phi, vel, axis, scheme):
        """Values of phi at the midpoints between consecutive entries along `axis`,
        upwind-biased by vel (given at those midpoints). QUICK in the interior,
        first-order upwind next to the ends."""
        n = phi.shape[axis]
        sl = lambda a, b: [slice(None)] * axis + [slice(a, b)]
        P = phi[tuple(sl(0, n - 1))]          # left entry of each midpoint
        E = phi[tuple(sl(1, n))]              # right entry
        up = torch.where(vel >= 0, P, E)
        if scheme == "upwind" or n < 3:
            return up
        # QUICK: left-upwind uses W (left of P), right-upwind uses EE (right of E)
        W = torch.cat([phi[tuple(sl(0, 1))], phi[tuple(sl(0, n - 2))]], dim=axis)
        EE = torch.cat([phi[tuple(sl(2, n))], phi[tuple(sl(n - 1, n))]], dim=axis)
        qp = 0.75 * P + 0.375 * E - 0.125 * W
        qm = 0.75 * E + 0.375 * P - 0.125 * EE
        q = torch.where(vel >= 0, qp, qm)
        # ends: upwind
        q.select(axis, 0).copy_(up.select(axis, 0))
        q.select(axis, n - 2).copy_(up.select(axis, n - 2))
        return q

    def rhs(self, T_theta=None, nu_t=None):
        """Explicit momentum tendencies (du, dv, dw), m/s2, with wall shear at blocked faces."""
        u, v, w = self.u, self.v, self.w
        nu = self.nu
        dx, dy, dz = self.dx, self.dy, self.dz
        dxc, dyc, dzc = self.dxc, self.dyc, self.dzc
        sch = self.scheme
        out = []
        for comp, ax in (("u", 2), ("v", 1), ("w", 0)):
            q = {"u": u, "v": v, "w": w}[comp]
            acc = torch.zeros_like(q)
            for d, dax in (("x", 2), ("y", 1), ("z", 0)):
                if dax == ax:
                    # along its own axis: midpoints are cell centres
                    vel = 0.5 * (q.narrow(ax, 0, q.shape[ax] - 1) + q.narrow(ax, 1, q.shape[ax] - 1))
                    qf = self._face_values(q, vel, ax, sch)
                    flux = vel * qf
                    width = {2: dx, 1: dy, 0: dz}[ax]
                    wv = width.view([-1 if i == ax else 1 for i in range(3)])
                    # diffusive flux at cell centres: nu (q_{i+1} - q_i) / width_i
                    dq = (q.narrow(ax, 1, q.shape[ax] - 1) - q.narrow(ax, 0, q.shape[ax] - 1)) / wv
                    F = -flux + (0.0 if (self.implicit_z and ax == 0) else 1.0) * self.nu_c * dq
                    cw = {2: dxc, 1: dyc, 0: dzc}[ax].view([-1 if i == ax else 1 for i in range(3)])
                    inner = (F.narrow(ax, 1, F.shape[ax] - 1) - F.narrow(ax, 0, F.shape[ax] - 1))
                    acc_in = inner / cw.narrow(ax, 1, cw.shape[ax] - 2)
                    acc.narrow(ax, 1, q.shape[ax] - 2).add_(acc_in)
                else:
                    # cross direction: midpoints are cell edges; transport velocity = the
                    # dax-component averaged onto the edge
                    tv = {2: u, 1: v, 0: w}[dax]
                    # tv lives on faces normal to dax: shape has +1 along dax; average along ax
                    tv_e = self._edge_velocity(tv, dax, ax, q.shape)
                    # interior edges along dax: between q entries j and j+1
                    n = q.shape[dax]
                    qf = self._face_values(q, tv_e.narrow(dax, 1, n - 1), dax, sch)
                    adv = tv_e.narrow(dax, 1, n - 1) * qf
                    cdist = {2: _t(np.diff(self.g.xc), self.dev, self.dt_), 1: _t(np.diff(self.g.yc), self.dev, self.dt_),
                             0: _t(np.diff(self.g.zc), self.dev, self.dt_)}[dax].view([-1 if i == dax else 1 for i in range(3)])
                    qa, qb = q.narrow(dax, 0, n - 1), q.narrow(dax, 1, n - 1)
                    sa, sb = self._qsolid(comp, dax, n)
                    # wall shear: a blocked neighbour is a wall half a cell away
                    width = {2: dx, 1: dy, 0: dz}[dax]
                    wa = width.narrow(0, 0, n - 1).view([-1 if i == dax else 1 for i in range(3)])
                    wb = width.narrow(0, 1, n - 1).view([-1 if i == dax else 1 for i in range(3)])
                    grad = torch.where(sb & ~sa, (0 - qa) / (wa / 2),
                                       torch.where(sa & ~sb, (qb - 0) / (wb / 2), (qb - qa) / cdist))
                    grad = torch.where(sa & sb, torch.zeros_like(grad), grad)
                    nq = self.nuq(comp)
                    na, nb = nq.narrow(dax, 0, n - 1), nq.narrow(dax, 1, n - 1)
                    nue = torch.where(sa, nb, torch.where(sb, na, 0.5 * (na + nb)))
                    on = 0.0 if (self.implicit_z and dax == 0) else 1.0
                    Fm = -adv * (~(sa | sb)) + on * nue * grad
                    # boundary edges (domain sides along dax): wall/slip/inlet tangential handling
                    lo, hi = self._boundary_edge_flux(q, comp, dax, on)
                    Fall = torch.cat([lo.unsqueeze(dax), Fm, hi.unsqueeze(dax)], dim=dax)
                    wd = width.view([-1 if i == dax else 1 for i in range(3)])
                    acc.add_((Fall.narrow(dax, 1, n) - Fall.narrow(dax, 0, n)) / wd)
            out.append(acc)
        du, dv, dw = out
        self._buoyancy(du, dv, dw, T_theta)
        return du, dv, dw

    def _buoyancy(self, du, dv, dw, T_theta):
        if T_theta is not None and any(self.gvec):
            # Boussinesq: -beta theta g, theta averaged to the faces along gravity
            gx, gy, gz = self.gvec
            if gz:
                tf = 0.5 * (T_theta[1:] + T_theta[:-1])
                dw[1:-1] += -self.beta * tf * gz
            if gy:
                tf = 0.5 * (T_theta[:, 1:] + T_theta[:, :-1])
                dv[:, 1:-1] += -self.beta * tf * gy
            if gx:
                tf = 0.5 * (T_theta[:, :, 1:] + T_theta[:, :, :-1])
                du[:, :, 1:-1] += -self.beta * tf * gx

    def _edge_velocity(self, tv, dax, ax, qshape):
        """Transport velocity (component along dax) at the edges between q entries along dax,
        including the two boundary edges: tv lives on faces normal to dax (dax size + 1);
        average it to q's position along ax (q has +1 along ax)."""
        # tv: size along dax = qshape[dax] + 1 ; size along ax = qshape[ax] - 1 (cells)
        n_ax = qshape[ax]
        a = tv.narrow(ax, 0, tv.shape[ax])
        # pad along ax by repeating the end values, then average neighbours -> n_ax entries
        first = a.narrow(ax, 0, 1); last = a.narrow(ax, a.shape[ax] - 1, 1)
        ap = torch.cat([first, a, last], dim=ax)
        e = 0.5 * (ap.narrow(ax, 0, n_ax) + ap.narrow(ax, 1, n_ax))
        return e

    def _qsolid(self, comp, dax, n):
        """(blocked_a, blocked_b) for the edges between q entries along dax."""
        key = (comp, dax)
        if not hasattr(self, "_qs"):
            self._qs = {}
        if key not in self._qs:
            ax = {"u": 2, "v": 1, "w": 0}[comp]
            m = self._solidmask(ax) > 0.5          # q location open (both neighbouring cells fluid)
            blocked = ~m
            a = blocked.narrow(dax, 0, n - 1); b = blocked.narrow(dax, 1, n - 1)
            self._qs[key] = (a, b)
        return self._qs[key]

    def _boundary_edge_flux(self, q, comp, dax, on):
        """Flux (per area) through the two domain-boundary edges along dax for a tangential component."""
        n = q.shape[dax]
        dname = {2: "x", 1: "y", 0: "z"}[dax]
        out = []
        for side, idx in (("-", 0), ("+", n - 1)):
            kind = self.bc.kind(side + dname)
            qb = q.select(dax, idx)
            nu = on * self.nuq(comp).select(dax, idx)
            width = {2: self.dx, 1: self.dy, 0: self.dz}[dax]
            h = width[0] if side == "-" else width[-1]
            if kind == "wall":
                grad = (qb - 0) / (h / 2) if side == "-" else (0 - qb) / (h / 2)
                out.append(nu * grad)
            elif kind == "inlet":
                # tangential velocity of the inflow is 0: advected in, plus shear
                tvel = self.bc.U if side == "-" else -self.bc.U
                grad = (qb - 0) / (h / 2) if side == "-" else (0 - qb) / (h / 2)
                out.append(nu * grad + 0.0 * tvel)
            else:   # slip / outlet / open: zero gradient, advective outflow of the tangential momentum
                tv = {2: self.u, 1: self.v, 0: self.w}[dax].select(dax, 0 if side == "-" else -1)
                ax = {"u": 2, "v": 1, "w": 0}[comp]
                axr = ax if ax < dax else ax - 1
                n_ax = qb.shape[axr]
                first = tv.narrow(axr, 0, 1); last = tv.narrow(axr, tv.shape[axr] - 1, 1)
                tp = torch.cat([first, tv, last], dim=axr)
                te = 0.5 * (tp.narrow(axr, 0, n_ax) + tp.narrow(axr, 1, n_ax))
                out.append(-te * qb if kind in ("outlet", "open") else torch.zeros_like(qb))
        return out[0], out[1]

    # ------------------------------------------------------ implicit z diffusion
    def _build_zdiff(self, comp):
        """Per entry along z: (cl, cu, cdiag_extra, fixed) with the z-diffusion
        couplings nu/dist divided by the control-volume height; fixed entries
        (boundary / blocked) keep their value."""
        g = self.g
        ax = {"u": 2, "v": 1, "w": 0}[comp]
        openq = (self._solidmask(ax) > 0.5).cpu().numpy()
        nq = self.nuq(comp).detach().cpu().numpy().astype(float)
        nuc = self.nu_c.detach().cpu().numpy().astype(float)
        n = openq.shape[0]
        cl = np.zeros(openq.shape); cu = np.zeros(openq.shape); cw = np.zeros(openq.shape)
        if comp == "w":
            H = np.concatenate([[g.dz[0] / 2], np.diff(g.zc), [g.dz[-1] / 2]])      # w-CV heights
            d = g.dz                                                              # w_k .. w_k+1: one cell
            both = openq[:-1] & openq[1:]
            c = np.where(both, nuc / d[:, None, None], 0.0)          # between w_k and w_k+1: cell k
            cu[:-1] = c / H[:-1, None, None]
            cl[1:] = c / H[1:, None, None]
            fixed = ~openq
            fixed[0] = True; fixed[-1] = True
        else:
            H = g.dz
            cd = np.diff(g.zc)
            a, b = openq[:-1], openq[1:]
            na_, nb_ = nq[:-1], nq[1:]
            c = np.where(a & b, 0.5 * (na_ + nb_) / cd[:, None, None], 0.0)
            cu[:-1] = c / H[:-1, None, None]
            cl[1:] = c / H[1:, None, None]
            # a blocked neighbour is a no-slip wall half a cell away (value 0)
            cw[:-1] += np.where(a & ~b, na_ / (H[:-1, None, None] / 2), 0.0) / H[:-1, None, None]
            cw[1:] += np.where(b & ~a, nb_ / (H[1:, None, None] / 2), 0.0) / H[1:, None, None]
            for side, i in (("-z", 0), ("+z", -1)):
                if self.bc.kind(side) == "wall":
                    cw[i] += nq[i] / (H[i] / 2) / H[i]
            fixed = ~openq
        T = lambda x: _t(x, self.dev, self.dt_)
        return T(cl), T(cu), T(cw), torch.as_tensor(fixed, device=self.dev)

    def _zsolve(self, q, comp, dt):
        cl, cu, cw, fixed = self._zcoef[comp]
        a = -dt * cl; c = -dt * cu
        b = 1.0 + dt * (cl + cu + cw)
        a = torch.where(fixed, torch.zeros_like(a), a)
        c = torch.where(fixed, torch.zeros_like(c), c)
        b = torch.where(fixed, torch.ones_like(b), b)
        n = q.shape[0]
        cp = torch.empty_like(q); dp = torch.empty_like(q)
        cp[0] = c[0] / b[0]; dp[0] = q[0] / b[0]
        for k in range(1, n):
            m = b[k] - a[k] * cp[k - 1]
            cp[k] = c[k] / m
            dp[k] = (q[k] - a[k] * dp[k - 1]) / m
        out = torch.empty_like(q)
        out[-1] = dp[-1]
        for k in range(n - 2, -1, -1):
            out[k] = dp[k] - cp[k] * out[k + 1]
        q.copy_(out)

    # --------------------------------------------------------- eddy viscosity
    def nuq(self, comp):
        """nu at the q positions: the mean of the two cells either side (the inner cell at the domain faces)."""
        if comp not in self._nuq:
            ax = {"u": 2, "v": 1, "w": 0}[comp]
            c = self.nu_c
            n = c.shape[ax]
            a = torch.cat([c.narrow(ax, 0, 1), c], dim=ax)
            b = torch.cat([c, c.narrow(ax, n - 1, 1)], dim=ax)
            self._nuq[comp] = 0.5 * (a + b)
        return self._nuq[comp]

    def set_nu(self, nu_cells):
        """Set nu + nu_t per cell (LVEL); rebuilds the implicit-z coefficients and kernel buffers."""
        self.nu_c = torch.as_tensor(nu_cells, dtype=self.dt_, device=self.dev).clone()
        self._nuq = {}
        if self.implicit_z:
            self._zcoef = {c: self._build_zdiff(c) for c in ("u", "v", "w")}
        K = getattr(self, "kernels", None)
        if K is not None:
            K.refresh_nu()

    # ---------------------------------------------------------------- step
    def max_dt(self, cfl=0.4, diff=0.2, nu_t=None):
        """Advective CFL per cell (|u|/dx + |v|/dy + |w|/dz, w left out with implicit z
        advection), and the explicit diffusion limit in x and y (and z unless implicit)."""
        if not hasattr(self, "_inv_w"):
            T = lambda a: _t(a, self.dev, self.dt_)
            self._inv_w = (1 / T(self.g.dx)[None, None, :], 1 / T(self.g.dy)[None, :, None], 1 / T(self.g.dz)[:, None, None])
        ix, iy, iz = self._inv_w
        uc = 0.5 * (self.u[:, :, 1:].abs() + self.u[:, :, :-1].abs())
        vc = 0.5 * (self.v[:, 1:, :].abs() + self.v[:, :-1, :].abs())
        wc = 0.5 * (self.w[1:].abs() + self.w[:-1].abs())
        rate = float((uc * ix + vc * iy + wc * iz).max())
        dt_c = cfl / rate if rate > 0 else 1e9
        nu = float(self.nu_c.max())
        h2 = 1.0 / (1 / float(self.dx.min()) ** 2 + 1 / float(self.dy.min()) ** 2
                    + (0.0 if self.implicit_z else 1 / float(self.dz.min()) ** 2))
        dt_d = diff * h2 / nu
        return min(dt_c, dt_d)

    def step(self, dt, solve, T_theta=None):
        K = getattr(self, "kernels", None)
        if K is not None:
            du, dv, dw = K.rhs(self.u, self.v, self.w)
            self._buoyancy(du, dv, dw, T_theta)
        else:
            du, dv, dw = self.rhs(T_theta)
        if self._prev is None or self._prev[3] != dt:
            fu, fv, fw = du, dv, dw                         # Euler for the first step (or after a dt change)
        else:
            pu, pv, pw, _ = self._prev
            fu, fv, fw = 1.5 * du - 0.5 * pu, 1.5 * dv - 0.5 * pv, 1.5 * dw - 0.5 * pw
        self._prev = (du, dv, dw, dt)
        self.u += dt * fu; self.v += dt * fv; self.w += dt * fw
        self.subtract_grad(self.p, dt)                  # incremental projection: the old pressure gradient
        if self.implicit_z:
            self._apply_velocity_bc()
            if K is not None:
                K.zsolve(self.u, "u", dt); K.zsolve(self.v, "v", dt); K.zsolve(self.w, "w", dt)
            else:
                self._zsolve(self.u, "u", dt); self._zsolve(self.v, "v", dt); self._zsolve(self.w, "w", dt)
        # outlet/open faces: zero normal gradient for the provisional velocity
        k = self.bc.kind
        for d, arr, ax in (("-x", self.u, 2), ("+x", self.u, 2), ("-y", self.v, 1), ("+y", self.v, 1),
                           ("-z", self.w, 0), ("+z", self.w, 0)):
            if k(d) in ("outlet", "open"):
                n = arr.shape[ax]
                i, j = (0, 1) if d[0] == "-" else (n - 1, n - 2)
                arr.select(ax, i).copy_(arr.select(ax, j))
        self._apply_velocity_bc()
        div = self.project(dt, solve)
        return float(div.abs().max())
