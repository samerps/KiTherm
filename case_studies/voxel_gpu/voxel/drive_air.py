"""A KiTherm project with airflow on the voxel grid: one conjugate domain.

Forced air: the flow is marched to a steady state (fractional step, implicit z),
then one steady energy solve (radiation by Newton). Buoyancy (still air): the
energy is marched with the flow (see march_buoyant).

    python -m voxel.drive_air project.thermal.json --h 0.8
"""
import argparse, json, time

import numpy as np
import torch

from .tdev import to_dev

from . import airdomain as AD
from .conjugate import steady_energy
from .flow import MAC, FlowBC


def poisson_solver(op, kind="amg"):
    import pyamg
    A = op.to_csr()
    idx = np.nonzero(op.active.ravel())[0]
    Aa = A[idx][:, idx].tocsr()
    ml = pyamg.smoothed_aggregation_solver(Aa, symmetry="symmetric", max_coarse=2000)
    st = {"iters": 0, "calls": 0}

    def solve(op_, rhs, x0):
        res = []
        x = ml.solve(rhs.ravel()[idx], tol=1e-8, accel="cg", maxiter=300, residuals=res)
        st["iters"] += len(res) - 1; st["calls"] += 1
        out = np.zeros(rhs.size); out[idx] = x
        return out.reshape(rhs.shape)
    return solve, st


def make_flow(dom, device="cpu", dtype=torch.float64, kernels=False, poisson="host", gravity=(0, 0, 0)):
    """MAC solver + Poisson solve for a domain. kernels: fused Metal kernels (MPS);
    poisson: "host" (pyamg on the CPU) or "device" (GMG-CG on the torch device)."""
    nu = AD.AIR["mu"] / AD.AIR["rho"]
    bc = FlowBC(dom["kinds"], U=dom["U"])
    m = MAC(dom["grid"], dom["fluid"], bc, nu, device=device, dtype=dtype, gravity=gravity, beta=AD.AIR["beta"])
    mk = None
    if kernels:
        from .flow_kernels import FlowKernels
        m.kernels = FlowKernels(m, device=device)
        if poisson == "device":
            from .kernels import MetalKernels
            mk = MetalKernels(device)
    if poisson == "device":
        from .device import poisson_device
        psolve = poisson_device(m.pop, device, kernels=mk, tol=1e-4, pre=2, post=2)
        pst = psolve.stats
    else:
        psolve, pst = poisson_solver(m.pop)
    return m, psolve, pst


def _sync(device):
    if str(device) == "mps":
        torch.mps.synchronize()
    elif str(device).startswith("cuda"):
        torch.cuda.synchronize()


class Turbulence:
    """LVEL / wake-only LVEL updates (KiTherm's airflow.turbulence), lagged and relaxed."""

    def __init__(self, dom, m, mode, every=50):
        import math
        self.mode = mode if mode in ("lvel", "lvel-wake") else "laminar"
        self.dom, self.m, self.every = dom, m, every
        self.nut = None
        if self.mode != "laminar":
            from .turb import wall_distance
            self.L = wall_distance(dom["grid"], dom["fluid"], dom["kinds"])
            Lb = max(dom["box"][1] - dom["box"][0], 1e-3)          # flow length: the board's (KiTherm: meta L)
            r = dom["raster"].frame["frame"]
            Lboard = r["W"] if "x" in str(dom["settings"].get("inlet")) else r["H"]
            nu = AD.AIR["mu"] / AD.AIR["rho"]
            from kitherm.airbox import WAKE_C
            self.delta = WAKE_C * 5.0 * math.sqrt(nu * Lboard / max(dom["U"], 0.05))

    def update(self, n):
        if self.mode == "laminar" or n % self.every:
            return
        from .turb import lvel
        nu = AD.AIR["mu"] / AD.AIR["rho"]
        self.nut = lvel(self.m, self.L, self.mode, self.delta, nu, prev=self.nut)
        self.m.set_nu(nu + self.nut * self.dom["fluid"])

    def energy_dom(self):
        """dom with the air's k + rho cp nu_t / Pr_t (KiTherm airbox.PR_T)."""
        if self.nut is None:
            return self.dom
        from kitherm.airbox import PR_T
        kt = AD.AIR["rho"] * AD.AIR["cp"] * self.nut / PR_T * self.dom["fluid"]
        k3 = tuple(a + kt for a in self.dom["k"])
        G, _ = AD.conductances(self.dom["grid"], k3, self.dom["masked"], self.dom["G_over"], self.dom["solid"])
        AD.close_blocked(G, self.dom.get("blocked"))
        return dict(self.dom, k=k3, G=G)


def report_sources(dom, theta):
    r = dom["raster"]
    out = {}
    for ref, s in r.sources.items():
        body = s["body"]
        if body.any():
            out[ref] = float(theta[body].max() + dom["T_in"])
    return out


def run_forced(proj, h=0.8e-3, flow_throughs=3.0, check_ft=0.25, tol_T=0.05, log=print, device="cpu",
               dtype=torch.float64, max_steps=200000, kernels=False, poisson="host", energy_checks=True,
               tol_u=2e-3, min_ft=2.0, max_ft=None):
    """energy_checks: solve the energy at every check and stop when Tmax settles;
    else stop when the velocity field changes by < tol_u (relative) between checks
    after min_ft flow-throughs, then solve the energy once. max_ft: stop there
    even if the flow has not settled (laminar flow past tall parts can shed
    vortices and never settle); the result's `settled` says which."""
    t0 = time.perf_counter()
    dom = AD.build(proj, h=h, log=lambda *a: None)
    g = dom["grid"]
    t1 = time.perf_counter()
    rhoc = AD.AIR["rho"] * AD.AIR["cp"]
    m, psolve, pst = make_flow(dom, device, dtype, kernels, poisson)
    turb = Turbulence(dom, m, (dom["settings"].get("turbulence") or "laminar"))
    t2 = time.perf_counter()
    L = (dom["box"][1] - dom["box"][0]) if "x" in [k[1] for k, v in dom["kinds"].items() if v == "inlet"] else \
        (dom["box"][3] - dom["box"][2])
    T_ft = L / dom["U"]
    log(f"forced air {dom['U']} m/s: {g.describe()}; fluid {int(dom['fluid'].sum()):,}; flow-through {T_ft*1e3:.0f} ms")
    t_sim, n, hist, last = 0.0, 0, [], None
    prev_u = None
    next_check = check_ft * T_ft
    t_flow = t_energy = 0.0
    theta = None
    settled = False
    while n < max_steps:
        dt = m.max_dt()
        ts = time.perf_counter(); m.step(dt, psolve); turb.update(n + 1); t_flow += time.perf_counter() - ts
        t_sim += dt; n += 1
        if t_sim >= next_check:
            _sync(device)
            next_check += check_ft * T_ft
            if not energy_checks:
                cur = torch.cat([m.u.reshape(-1), m.v.reshape(-1), m.w.reshape(-1)])
                ch = float(torch.linalg.vector_norm(cur - prev_u) / torch.linalg.vector_norm(cur)) if prev_u is not None else 1.0
                prev_u = cur.clone()
                hist.append(dict(t_ft=t_sim / T_ft, steps=n, change=ch))
                log(f"  t {t_sim/T_ft:.2f} flow-throughs, {n} steps, dt {dt:.2e}, velocity change {ch:.2e}, flow {t_flow:.0f} s")
                if ch < tol_u and t_sim >= min_ft * T_ft:
                    settled = True
                    break
                if max_ft is not None and t_sim >= max_ft * T_ft:
                    break
                continue
            if t_sim < 1.0 * T_ft:
                log(f"  t {t_sim/T_ft:.2f} flow-throughs, {n} steps, dt {dt:.2e}, flow {t_flow:.0f} s")
                continue
            te = time.perf_counter()
            flow = tuple(a.detach().cpu().numpy() for a in (m.u, m.v, m.w))
            theta, einfo = steady_energy(turb.energy_dom(), flow, rhoc, x0=theta)
            t_energy += time.perf_counter() - te
            srcs = report_sources(dom, theta)
            hist.append(dict(t_ft=t_sim / T_ft, steps=n, sources=srcs))
            log(f"  t {t_sim/T_ft:.2f} flow-throughs, {n} steps: " + ", ".join(f"{k} {v:.2f}" for k, v in srcs.items())
                + f"; energy in {einfo['q_in']:.3f} W, out {einfo['q_adv_out']+einfo['q_rad']:.3f} W "
                f"(radiation {einfo['q_rad']:.3f}); flow {t_flow:.0f} s, energy {t_energy:.0f} s")
            if last is not None and max(abs(srcs[k] - last[k]) for k in srcs) < tol_T and t_sim >= flow_throughs * T_ft:
                settled = True
                break
            if max_ft is not None and t_sim >= max_ft * T_ft:
                break
            last = srcs
    if not hist or hist[-1]["steps"] != n or "sources" not in hist[-1]:      # a final energy solve on the last flow
        te = time.perf_counter()
        flow = tuple(a.detach().cpu().numpy() for a in (m.u, m.v, m.w))
        theta, einfo = steady_energy(turb.energy_dom(), flow, rhoc, x0=theta)
        t_energy += time.perf_counter() - te
        last = report_sources(dom, theta)
        hist.append(dict(t_ft=t_sim / T_ft, steps=n, sources=last))
    return dict(h_mm=h * 1e3, U=dom["U"], cells=g.size, fluid=int(dom["fluid"].sum()), steps=n, turbulence=turb.mode, settled=settled,
                nut_max=float(turb.nut.max()) if turb.nut is not None else 0.0, sim_time_s=t_sim, flow_throughs=t_sim / T_ft, sources=last, energy=einfo, history=hist,
                poisson_iters=pst["iters"], build_s=t1 - t0, setup_s=t2 - t1, flow_s=t_flow, energy_s=t_energy,
                total_s=time.perf_counter() - t0)


def run_buoyant(proj, h=0.8e-3, window_s=0.1, relax=0.5, max_windows=40, tol_T=0.05, log=print, device="cpu",
                dtype=torch.float64, cfl=0.4, kernels=False, poisson="host"):
    """Still air / slow fans with buoyancy: march the flow for a window with the
    temperature frozen (Boussinesq force from it), then solve the steady energy
    with that flow and relax theta; repeat until every source's Tmax moves < tol_T.
    The energy's steady solve replaces marching the solids' long thermal time
    constant (minutes) with flow time steps (about 0.1 ms)."""
    t0 = time.perf_counter()
    dom = AD.build(proj, h=h, log=lambda *a: None)
    g = dom["grid"]
    rhoc = AD.AIR["rho"] * AD.AIR["cp"]
    m, psolve, pst = make_flow(dom, device, dtype, kernels, poisson, gravity=dom["gravity"])
    log(f"buoyant air (U {dom['U']} m/s): {g.describe()}; fluid {int(dom['fluid'].sum()):,}; kinds {dom['kinds']}")
    # start: the energy with the air at rest (conduction only) -> theta for the first window
    flow = tuple(a.detach().cpu().numpy() for a in (m.u, m.v, m.w))
    theta, einfo = steady_energy(dom, flow, rhoc)
    t_sim, n, hist, last = 0.0, 0, [], None
    t_flow = t_energy = 0.0
    for win in range(max_windows):
        th_t = to_dev(theta * dom["fluid"], dtype, device)    # buoyancy from the air only
        t_end = t_sim + window_s
        while t_sim < t_end:
            dt = min(m.max_dt(cfl=cfl), t_end - t_sim + 1e-12)
            ts = time.perf_counter(); m.step(dt, psolve, T_theta=th_t); t_flow += time.perf_counter() - ts
            t_sim += dt; n += 1
        _sync(device)
        te = time.perf_counter()
        flow = tuple(a.detach().cpu().numpy() for a in (m.u, m.v, m.w))
        new, einfo = steady_energy(dom, flow, rhoc, x0=theta)
        t_energy += time.perf_counter() - te
        theta = relax * new + (1 - relax) * theta
        srcs = report_sources(dom, new)
        vmax = float(max(m.u.abs().max(), m.v.abs().max(), m.w.abs().max()))
        hist.append(dict(window=win, t_s=t_sim, steps=n, sources=srcs, vmax=vmax))
        log(f"  window {win}: t {t_sim:.2f} s, {n} steps, max speed {vmax:.3f} m/s: "
            + ", ".join(f"{k} {v:.2f}" for k, v in srcs.items())
            + f"; out {einfo['q_adv_out'] + einfo['q_rad']:.3f} W (radiation {einfo['q_rad']:.3f}); "
            f"flow {t_flow:.0f} s, energy {t_energy:.0f} s")
        if last is not None and max(abs(srcs[k] - last[k]) for k in srcs) < tol_T:
            break
        last = srcs
    return dict(h_mm=h * 1e3, U=dom["U"], cells=g.size, fluid=int(dom["fluid"].sum()), steps=n, sim_time_s=t_sim,
                windows=len(hist), sources=srcs, energy=einfo, history=hist, poisson_iters=pst["iters"],
                flow_s=t_flow, energy_s=t_energy, total_s=time.perf_counter() - t0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--h", type=float, default=0.8)
    ap.add_argument("--ft", type=float, default=3.0)
    ap.add_argument("--buoyant", action="store_true")
    ap.add_argument("--window", type=float, default=0.1)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    from kitherm import project as P
    proj = P.load(a.project)
    torch.set_num_threads(4)
    r = run_buoyant(proj, a.h * 1e-3, a.window) if a.buoyant else run_forced(proj, a.h * 1e-3, a.ft)
    print(json.dumps({k: v for k, v in r.items() if k not in ("history",)}, indent=1, default=float))
    if a.out:
        json.dump(r, open(a.out, "w"), indent=1, default=float)


if __name__ == "__main__":
    main()
