"""The voxel method with the airflow simulation: board, parts and air solved together on the GPU.

One conjugate grid holds the board, the parts and a box of air around them
(airdomain.py, KiTherm's air-box rules: airbox.settings). The steady flow
(flowsolve.SteadyFlow: SIMPLEC, LVEL, buoyancy, obstacles) and the energy
(energy.steady_energy) run on the GPU; there is no board <-> air tile loop and
no air mesh: the heat crosses from the solid into the air cell next to it.

    run loop     flow iterations; every `check_every` of them the energy is
                 solved on the current flow (with buoyancy, its air
                 temperature drives the flow, relaxed 0.5), the parts'
                 temperatures recorded;
    stops        "settled"  the last 4 checks agree within 0.1 K and the
                            momentum residual is below 3e-3;
                 "swaying"  the residual has stalled and the mean over the last
                            8 checks no longer moves (an unsteady wake, as
                            laminar 2 m/s past tall parts): the temperatures
                            are means, with the half range seen;
                 otherwise, after max_iterations, the run stops with no
                 results (airbox.FlowNotSettled), as the mesh method does.

From the feasibility study (case_studies/voxel_gpu, voxel/steady.py:
run_steady), which ran on PyTorch; tests/test_voxel_air.py checks the GPU
kernels against it. The caveats that study left open are listed in
kitherm/voxel/README.md (Air flow).
"""
from __future__ import annotations

import time

import numpy as np

from . import airdomain as AD
from .energy import _rad, steady_energy
from .flowsolve import SteadyFlow, Turbulence

# grid and run defaults (mm, iterations): the study's air runs (buck at 0.8 mm: laminar 66 s, LVEL 31 s,
# still air 75 s on an M4; REPORT 5.4)
DEFAULTS = {"air_cell_mm": 0.8, "air_dz_part_mm": 0.5, "air_dz_wall_mm": 0.0, "max_iterations": 1000,
            "check_every": 20}
DIRS = ("-x", "+x", "-y", "+y", "-z", "+z")


def settings(proj: dict) -> dict:
    """The voxel air run's settings ("voxel": {...} of the project) over the defaults."""
    s = dict(DEFAULTS)
    for k, v in ((proj.get("voxel") or {}).items()):
        if k in DEFAULTS and v not in (None, ""):
            s[k] = int(v) if isinstance(DEFAULTS[k], int) else float(v)
    return s


def grid_args(s: dict) -> dict:
    """airdomain.build's / air_raster's grid arguments (metres) from settings(): the air run's grid,
    which the Voxel grid step shows with the air simulated (kitherm.voxel.gridview)."""
    return dict(h=s["air_cell_mm"] * 1e-3, dz_wall=(s["air_dz_wall_mm"] or 0) * 1e-3 or None,
                dz_body=s["air_dz_part_mm"] * 1e-3)


def turbulence(st: dict) -> str:
    """The flow model: "laminar", "lvel-wake" or "lvel" ("auto" runs laminar, as the mesh method)."""
    t = st.get("turbulence") or "auto"
    return t if t in ("lvel", "lvel-wake") else "laminar"


def box_info(proj: dict) -> dict:
    """The air box for the Airflow card of a voxel project (no grid built): its size, the inlet speed and
    flow, and the parts in the air's way, as server.api_airbox gives them for the mesh method."""
    from .. import airbox, project as P_
    st = airbox.settings(proj)
    errs = airbox.validate(st)
    board = P_.load_board(proj)
    bx0, by0, bx1, by1 = board.bbox
    t_mm = board.thickness
    obst = AD.obstacle_boxes(proj, board, st) if st.get("enabled") else []
    tops = [s["body"]["t"] + s["attach"].get("t", 0) for s in proj.get("sources", [])
            if board.footprint(s["ref"]) and board.footprint(s["ref"]).side == "top"]
    tops += [o[2][5] - t_mm for o in obst if o[2][2] > 0]
    bots = [s["body"]["t"] + s["attach"].get("t", 0) for s in proj.get("sources", [])
            if board.footprint(s["ref"]) and board.footprint(s["ref"]).side != "top"]
    bots += [-o[2][2] for o in obst if o[2][2] < 0]
    box, ax, sg = AD.air_box(proj, (bx1 - bx0, by1 - by0), st, t_mm + max(tops or [0]), -max(bots or [0]), t_mm)
    box = [v * 1e3 for v in box]                                   # x0 x1 y0 y1 z0 z1, mm
    box6 = [box[0], box[2], box[4], box[1], box[3], box[5]]        # airbox's order: x0 y0 z0 x1 y1 z1
    o = 1 - ax
    area = (box6[o + 3] - box6[o]) * (box6[5] - box6[2]) * 1e-6
    U = None
    try:
        if st.get("cfm") or float(st.get("speed_m_s") or 0) > 0:
            U = airbox.inlet_speed(st, box6)
    except (TypeError, ValueError):
        U = None
    try:
        listed = airbox.obstacle_list(proj, st) if st.get("enabled") else []
    except Exception:      # noqa: BLE001 - no 3D models etc.: no list
        listed = []
    s = settings(proj)
    h = s["air_cell_mm"]
    return dict(method="voxel", box=box6, L=float((bx1 - bx0, by1 - by0)[ax]), W=float((by1 - by0, bx1 - bx0)[ax]),
                axis=ax, sign=sg, inlet=st["inlet"], speed_m_s=U, inlet_area_m2=area,
                volume_flow_m3_s=(U * area if U else None), walls=st["walls"], T_in_C=st["T_in"],
                obstacles=listed, errors=errs, buoyancy=bool(st.get("buoyancy")), air_cell_mm=h,
                turbulence=turbulence(st), thickness=float(t_mm))


class Settle:
    """When to stop, from the parts' temperatures at the checks (steady.Settle).

    settled: the last `n` checks agree within tol_T, their trend would move them less than tol_T over
    the next 10 checks (a slow creep, as still air's, keeps going), and the momentum residual is below
    tol_r.
    swaying: the residual has stalled, the mean over the last 2n checks no longer moves, and they go up
    and down rather than one way (a creep is no sway). The temperatures are then means, with the half
    range seen. Usually an unsteady flow, but it is no
    proof of one: too large a step (cfl) can keep a steady flow wobbling, so try a smaller cfl.
    """

    def __init__(self, tol_T=0.1, tol_r=3e-3, n=4, tol_mean=0.25):
        self.tol_T, self.tol_r, self.n, self.tol_mean = tol_T, tol_r, n, tol_mean
        self.T, self.r = [], []

    def add(self, srcs, res):
        self.T.append([srcs[k] for k in srcs]); self.r.append(res)
        T, n = np.array(self.T), self.n
        if len(T) >= n and np.ptp(T[-n:], axis=0).max() < self.tol_T and res < self.tol_r:
            trend = np.abs(T[-1] - T[-n]).max() / (n - 1)          # K per check
            if 10 * trend < self.tol_T:
                return "settled"
        if len(T) >= 4 * n:
            a, b = T[-4 * n:-2 * n], T[-2 * n:]
            stalled = np.mean(self.r[-2 * n:]) > 0.7 * np.mean(self.r[-4 * n:-2 * n])
            one_way = np.all(np.abs(b[-1] - b[0]) >= 0.8 * np.ptp(b, axis=0))
            if stalled and not one_way and np.abs(a.mean(0) - b.mean(0)).max() < self.tol_mean:
                return "swaying"
        return None

    def mean(self, keys, status):
        T = np.array(self.T)[-(1 if status == "settled" else 2 * self.n):]
        return dict(zip(keys, T.mean(0))), dict(zip(keys, np.ptp(T, axis=0) / 2))


def report_sources(dom, theta):
    out = {}
    for ref, s in dom["raster"].sources.items():
        if s["body"].any():
            out[ref] = float(theta[s["body"]].max() + dom["T_in"])
    return out


def solve_air(proj, B, log=print, settle=None, grid=None, cfl=None, relax=None, sweeps=2, scheme="quick",
              tau_its=(5, 10, 20, 40, 80, 160, 320)):
    """The board in forced or still air on the GPU backend B. -> dict(res, dom, theta, flow, nut)."""
    from .. import airbox
    from ..current import heat
    s = dict(settings(proj), **(grid or {}))
    t0 = time.perf_counter()
    dom = AD.build(proj, log=lambda *a: None, obstacles=True, **grid_args(s))
    g, buoy = dom["grid"], dom["buoyancy"]
    # the loss of the project's currents, followed from check to check
    copper, q_parts = heat.make(proj, lambda: heat.in_grid(dom["raster"]), log), dom["q"]

    def copper_loss(th):
        if copper is not None:
            copper.step(None if th is None else th.ravel() + dom["T_in"], moved=True)
            dom["q"] = q_parts + copper.load.reshape(q_parts.shape)
    copper_loss(None)
    t_build = time.perf_counter() - t0
    cfl = cfl or (2.0 if buoy else 5.0)              # still air drives itself: smaller steps, relaxed feedback
    relax = relax or (0.5 if buoy else 1.0)
    nu = AD.AIR["mu"] / AD.AIR["rho"]
    flow = SteadyFlow(g, dom["fluid"], dom["kinds"], dom["U"], nu, B, gravity=dom["gravity"] if buoy else (0, 0, 0),
                      beta=AD.AIR["beta"], cfl=cfl, sweeps=sweeps, scheme=scheme, **({"floor": 0.5} if buoy else {}))
    mode = turbulence(dom["settings"])
    turb = Turbulence(dom, flow, mode, every=10)
    rhoc = AD.AIR["rho"] * AD.AIR["cp"]
    n_fluid = int(dom["fluid"].sum())
    speed = "still air" if dom["U"] <= 0 else f"{dom['U']:.2f} m/s"
    log(f"voxel air ({speed}{', buoyancy' if buoy else ''}, "
        f"{mode}): {g.describe()}; {n_fluid:,} air cells; set-up {time.perf_counter() - t0:.1f} s")
    if dom["obstacles"]:
        log("  parts in the air's way (height, on the grid): " + ", ".join(
            f"{o['ref']} {o['height_mm']:.1f} ({o['grid_height_mm']:.1f}) mm" for o in dom["obstacles"]))
    theta = None
    t_energy = 0.0
    einfo = {}
    if buoy:
        te = time.perf_counter()
        theta, einfo = steady_energy(dom, flow.flow_np(), rhoc, B, tol=1e-6, tol_K=0.05)
        flow.set_theta(theta)
        t_energy += time.perf_counter() - te
    st, hist, status = settle or Settle(), [], None
    max_it, check = int(s["max_iterations"]), int(s["check_every"])
    srcs = {}
    new = None
    for i in range(1, max_it + 1):
        flow.iterate()
        turb.update(i)
        if i in tau_its or (buoy and flow.fast()):
            flow.set_tau()
        if i % check:
            continue
        res = flow.res_norm()
        te = time.perf_counter()
        if theta is not None:
            copper_loss(theta)
        new, einfo = steady_energy(turb.energy_dom(), flow.flow_np(), rhoc, B, x0=theta, tol=1e-6, tol_K=0.02)
        theta = new if theta is None else relax * new + (1 - relax) * theta
        if buoy:
            flow.set_theta(theta)
        dt_e = time.perf_counter() - te
        t_energy += dt_e
        srcs = report_sources(dom, new)
        hist.append(dict(it=i, res=res, sources=srcs, t=time.perf_counter() - t0))
        log(f"  it {i}: residual {res:.2e}, " + ", ".join(f"{k} {v:.2f}" for k, v in srcs.items())
            + f"; heat in {einfo['q_in']:.3f} W, out {einfo['q_adv_out'] + einfo['q_rad'] + einfo.get('q_fixed_out', 0.0):.3f} W; "
            f"{time.perf_counter() - t0:.0f} s (energy {t_energy:.0f} s)")
        if not np.isfinite(res) or not all(np.isfinite(v) for v in srcs.values()):
            status = "diverged"
            break
        status = st.add(srcs, res)
        if status:
            break
    status = status or "not settled"
    if status in ("diverged", "not settled"):
        what = ("the flow diverged" if status == "diverged" else
                f"the flow did not settle in {flow.it} iterations (residual {hist[-1]['res']:.1e})" if hist else
                "the flow did not settle")
        raise airbox.FlowNotSettled(f"Voxel method: {what}. No results were written. Try a smaller step "
                                    "(fewer parts in the air's way, or LVEL turbulence), or the mesh method.")
    mean, band = st.mean(list(srcs), status)
    # the final energy: the last solve on the final flow (with buoyancy, the relaxed field the flow last saw)
    th_final = new if not buoy else theta
    edom = turb.energy_dom()
    nut = turb.nut()
    timing = dict(build=t_build, energy=t_energy, total=time.perf_counter() - t0)
    timing["flow"] = timing["total"] - t_build - t_energy
    log(f"  {status}: " + ", ".join(f"{k} {v:.2f} ± {band.get(k, 0):.2f}" for k, v in mean.items())
        + f"; {flow.it} iterations, {timing['total']:.0f} s")
    res = dict(status=status, settled=status == "settled", iterations=flow.it, cfl=cfl, relax=relax, scheme=scheme,
               turbulence=mode, mean=mean, band=band, history=hist, energy=einfo, timing=timing,
               poisson_iters=flow.P.iters, cells=int(g.size), fluid=n_fluid, grid=g.describe(), settings=s,
               nut_over_nu_max=float(nut.max() / nu) if nut is not None else 0.0, backend=B.name, copper=copper)
    return dict(res=res, dom=dom, edom=edom, theta=th_final, flow=flow.flow_np(), nut=nut)


# ------------------------------------------------------------------ heat into the air, per face
def _neighbour(f, shape):
    """The cell across each face (the air side) and the face's index into Gx / Gy / Gz: (nb, arr, idx)."""
    nz, ny, nx = shape
    k, j, i = f.cell // (nx * ny), (f.cell // nx) % ny, f.cell % nx
    nb = np.full(len(f.cell), -1, np.int64)
    out = []
    for code, (dk, dj, di) in enumerate(((0, 0, -1), (0, 0, 1), (0, -1, 0), (0, 1, 0), (-1, 0, 0), (1, 0, 0))):
        m = f.dirs == code
        if not m.any():
            continue
        kk, jj, ii = k[m] + dk, j[m] + dj, i[m] + di
        ok = (kk >= 0) & (kk < nz) & (jj >= 0) & (jj < ny) & (ii >= 0) & (ii < nx)
        sel = np.nonzero(m)[0][ok]
        nb[sel] = (kk[ok] * ny + jj[ok]) * nx + ii[ok]
        ax = 2 - code // 2
        lo = (k[sel], j[sel], i[sel] - (code == 0)) if ax == 2 else \
             (k[sel], j[sel] - (code == 2), i[sel]) if ax == 1 else (k[sel] - (code == 4), j[sel], i[sel])
        out.append((sel, ax, lo))
    return nb, out


def face_heat(dom, edom, theta):
    """Per surface group: (faces, heat into the air per face W, radiation per face W, wet: the faces with
    air next to them). Heat into the air: the face conductance (solid half cell, mask, air half cell) times
    the temperature step."""
    g = dom["grid"]
    th = theta.ravel()
    G = edom["G"]
    rad = {gn: (f, eps) for f, eps, gn in dom["rad_faces"]}
    Ta = dom["ambient"] + 273.15
    out = {}
    fluid = dom["fluid"].ravel()
    for gname, f in dom["groups"].items():
        nb, parts = _neighbour(f, g.shape)
        q = np.zeros(len(f.cell))
        wet = np.zeros(len(f.cell), bool)
        for sel, ax, lo in parts:
            Gf = G[2 - ax][lo]
            ok = nb[sel] >= 0
            ok[ok] = fluid[nb[sel[ok]]]               # into air only (a surface face over a part-filled solid cell is not)
            q[sel[ok]] = Gf[ok] * (th[f.cell[sel[ok]]] - th[nb[sel[ok]]])
            wet[sel[ok]] = True
        qr = np.zeros(len(f.cell))
        if gname in rad:
            fr, eps = rad[gname]
            Gr, tref = _rad(fr, eps, th, dom["T_in"], Ta)
            if len(fr.cell) == len(f.cell):
                qr = Gr * (th[fr.cell] - tref)
            else:                                     # obstacles took some faces out of the radiation
                qr_sub = Gr * (th[fr.cell] - tref)
                key = {(int(c), int(d)): n for n, (c, d) in enumerate(zip(f.cell, f.dirs))}
                for c, d, v in zip(fr.cell, fr.dirs, qr_sub):
                    qr[key[(int(c), int(d))]] += v
        out[gname] = (f, q, qr, wet)
    return out


def results(proj, case, out_air):
    """results.json in the mesh method's shape, with "airflow" for the Results step's air cards."""
    from .. import project as P_
    res, dom, edom, theta = out_air["res"], out_air["dom"], out_air["edom"], out_air["theta"]
    r = dom["raster"]
    m = r.model
    g = m.grid
    T_in = float(dom["T_in"])
    ta = float(proj.get("ambient_C", 25.0))
    T = theta + T_in
    act = m.active
    vol = g.volumes()
    fh = face_heat(dom, edom, theta)
    surfaces, faces_h = {}, {}
    q_conv = q_rad = 0.0
    for gname, (f, q, qr, wet) in fh.items():
        tc = theta.ravel()[f.cell]
        A = f.area
        drawn = f.dirs >= 0
        a_mm2 = float(A[drawn].sum() * 1e6)
        tmean = float((tc * A).sum() / A.sum()) + T_in if A.sum() > 0 else None
        conv, radw = float(q.sum()), float(qr.sum())
        q_conv += conv
        q_rad += radw
        Aw = float(A[wet].sum())                      # h over the faces the air touches (not under obstacles)
        tw = float((tc[wet] * A[wet]).sum() / Aw) if Aw > 0 else None
        h_grp = conv / (Aw * tw) if tw is not None and tw > 1e-6 else None
        surfaces[gname] = dict(heat_out_W=conv + radw, conv_W=conv, rad_W=radw, area_mm2=a_mm2, T_mean_C=tmean,
                               T_max_C=float(tc.max() + T_in) if len(tc) else None, h_W_m2K=h_grp,
                               emissivity=next((e for ff, e, gn in dom["rad_faces"] if gn == gname), 0.0))
        with np.errstate(divide="ignore", invalid="ignore"):
            hf = np.where(wet & (tc > 1e-3) & (A > 0), q / (A * tc), np.nan)
        faces_h[gname] = hf
    # fixed temperatures and heat fluxes keep their faces (airdomain.held_faces): their own heat
    held_bcs = {}
    for d, qh, tf in AD.held_heat(dom.get("held") or [], theta):
        f = d["faces"]
        A = f.area
        drawn = f.dirs >= 0
        qs = float(qh.sum())
        surfaces[d["group"]] = dict(heat_out_W=qs, area_mm2=float(A[drawn].sum() * 1e6),
                                    T_mean_C=float((tf * A).sum() / A.sum()) + T_in if A.sum() > 0 else None,
                                    T_max_C=float(tf.max()) + T_in if len(tf) else None)
        faces_h[d["group"]] = np.full(len(f.cell), np.nan)
        b = held_bcs.setdefault(d["name"], dict(name=d["name"], type="flux" if d["kind"] == "flux" else "fixed",
                                                groups=[], heat_out_W=0.0, parts={}, conv_W=None, rad_W=None,
                                                h_mode="fixed"))
        b["groups"].append(d["group"])
        b["heat_out_W"] += qs
        key = d.get("part") or "all"
        b["parts"][key] = b["parts"].get(key, 0.0) + qs
    held_groups = {d["group"] for d in dom.get("held") or []}
    p_in = float(np.asarray(dom["q"]).sum())
    einfo = res["energy"]
    p_in += float(einfo.get("q_flux_in", 0.0))
    q_out = float(einfo.get("q_adv_out", 0.0) + einfo.get("q_rad", 0.0) + einfo.get("q_fixed_out", 0.0))
    err_pct = 100 * (q_out - p_in) / p_in if p_in else None
    st = dom["settings"]
    U = float(dom["U"])
    box = [v * 1e3 for v in dom["box"]]                       # x0 x1 y0 y1 z0 z1, mm, voxel frame
    ax = "xy".index(st["inlet"][1])
    o = 1 - ax
    inlet_area = (box[2 * o + 1] - box[2 * o]) * (box[5] - box[4]) * 1e-6
    Q = U * inlet_area if U > 0 else None
    rise = einfo.get("q_adv_out", 0.0) / (AD.AIR["rho"] * AD.AIR["cp"] * Q) if Q else None
    sources = []
    for s in proj.get("sources", []):
        rs = r.sources.get(s["ref"])
        if rs is None or not rs["body"].any():
            continue
        body = rs["body"]
        tmax = last = float(T[body].max())
        if res["status"] == "swaying" and s["ref"] in res["mean"]:   # the mean over the swaying checks (± band_K)
            tmax = float(res["mean"][s["ref"]])
        pw = P_.source_power(s)
        sources.append(dict(ref=s["ref"], power_W=pw, T_max_C=tmax, T_max_last_C=last,
                            T_mean_C=float((T[body] * vol[body]).sum() / vol[body].sum()),
                            rise_K=tmax - T_in, rth_K_per_W=(tmax - T_in) / pw if pw else None,
                            band_K=float(res["band"].get(s["ref"], 0.0)), solids=[]))
    bodies, srcmask = {}, np.zeros(g.shape, bool)
    for ref, rs in r.sources.items():
        if rs["body"].any():
            bodies["src_" + P_.safe(ref)] = dict(T_max_C=float(T[rs["body"]].max()), T_min_C=float(T[rs["body"]].min()))
            srcmask |= rs["body"]
    brd = act & ~srcmask
    if brd.any():
        bodies["board"] = dict(T_max_C=float(T[brd].max()), T_min_C=float(T[brd].min()))
    problems = []
    if p_in and abs(err_pct) > 2:
        problems.append(f"heat out ({q_out:.3g} W) differs from heat in ({p_in:.3g} W) by {err_pct:+.1f} %")
    if not np.all(np.isfinite(T[act])):
        problems.append("the solution has NaN/inf temperatures")
    from . import notes as _notes
    swaying = res["status"] == "swaying"
    notes = _notes(proj) + [
        f"Board and air solved together on the voxel grid ({res['grid']}; {res['fluid']:,} air cells), "
        f"{res['iterations']} flow iterations, {res['timing']['total']:.0f} s"]
    if swaying:
        notes.append("The flow did not settle to a steady state (an unsteady wake behind tall parts): the part "
                     "temperatures are means over the last checks, ± the half range seen (band_K); the maps and "
                     "sections show the last check")
    faces = [dict(name=k, conv_W=v["conv_W"], rad_W=v["rad_W"], h_W_m2K=v["h_W_m2K"], T_mean_C=v["T_mean_C"])
             for k, v in sorted(((k, v) for k, v in surfaces.items() if k not in held_groups), key=lambda kv: -kv[1]["conv_W"])]
    flowinfo = dict(engine="voxel", method="voxel " + res["turbulence"], status=res["status"],
                    settled=res["settled"], iterations=res["iterations"], cfl=res["cfl"], scheme=res["scheme"],
                    turbulence=res["turbulence"], nut_over_nu_max=res["nut_over_nu_max"], U=U,
                    buoyancy=bool(dom["buoyancy"]), gravity=[v / 9.81 for v in dom["gravity"]],
                    cells=res["cells"], air_cells=res["fluid"], poisson_iters=res["poisson_iters"],
                    seconds=res["timing"]["flow"])
    airflow = dict(method="voxel", settings=dict(inlet=st["inlet"], speed_m_s=U, cfm=st.get("cfm"), T_in_C=T_in,
                                                  walls=st["walls"], buoyancy=bool(st.get("buoyancy")),
                                                  turbulence=st.get("turbulence") or "auto",
                                                  gravity=list(st.get("_gravity") or (0, 0, -1))),
                   box_mm=box, volume_flow_m3_s=Q, outlet_rise_K=rise, converged=res["settled"], status=res["status"],
                   rounds=None, history=[dict(it=h_["it"], res=h_["res"], **{"T_" + k: v for k, v in h_["sources"].items()})
                                         for h_ in res["history"]],
                   band=res["band"], flow=flowinfo, faces=faces, times=res["timing"],
                   air_heat_out_W=einfo.get("q_adv_out"), rad_W=q_rad, conv_W=q_conv, power_in_W=p_in,
                   obstacles=dom["obstacles"], T_in_C=T_in, L_mm=float(r.frame["frame"]["W" if ax == 0 else "H"] * 1e3))
    zs = r.frame["z_shift"]
    parts = []                                                 # the heat sources' boxes (model mm), for the air sections
    for ref, rs in r.sources.items():
        b = rs["body"]
        if b.any():
            kk, jj, ii = np.nonzero(b)
            parts.append(dict(ref=ref, box=[float(g.xf[ii.min()] * 1e3), float(g.yf[jj.min()] * 1e3),
                                            float((g.zf[kk.min()] - zs) * 1e3), float(g.xf[ii.max() + 1] * 1e3),
                                            float(g.yf[jj.max() + 1] * 1e3), float((g.zf[kk.max() + 1] - zs) * 1e3)]))
    fr = r.frame["frame"]
    airflow["parts"] = parts
    airflow["frame"] = dict(cx=fr["cx_mm"], cy=fr["cy_mm"])
    airflow["axis"] = ax
    bcs = [dict(name="air", type="airflow", groups=sorted(set(surfaces) - held_groups), heat_out_W=q_conv + q_rad,
                parts={"all": q_conv + q_rad}, conv_W=q_conv, rad_W=q_rad, h_mode="airflow")] + list(held_bcs.values())
    t_hot = float(T[act].max())
    if res["status"] == "swaying" and sources:      # the parts' means (the field is the last check's)
        t_hot = t_hot - max(s_["T_max_last_C"] for s_ in sources) + max(s_["T_max_C"] for s_ in sources)
    out = dict(case=case, method="voxel", engine="voxel", T_ref_C=T_in, T_max_C=t_hot,
               T_min_C=float(T[act].min()), problems=problems, power_in_W=p_in, heat_out_W=q_out, fixed_loads_W=None,
               energy_error_pct=err_pct, energy_from="air outflow + radiation", notes=notes, adapt=None, left_out=[],
               sources=sources, boundaries=bcs, surfaces=surfaces, bodies=bodies, cells=res["cells"],
               active_cells=int(act.sum()), grid=res["grid"], voxel=res["settings"], timing=res["timing"],
               linear_solves=None, gpu=res["backend"], airflow=airflow, ambient_C=ta)
    if res["copper"] is not None:
        from ..current import heat
        out["copper"] = res["copper"].data
        notes.append(heat.note(out["copper"]))
    out["vtu"] = str(P_.output_dir(proj) / case / "grid.vtr")
    return out, faces_h


def cell_velocity(flow):
    u, v, w = flow
    return 0.5 * (u[:, :, 1:] + u[:, :, :-1]), 0.5 * (v[:, 1:] + v[:, :-1]), 0.5 * (w[1:] + w[:-1])


def write(case_dir, proj, out_air, results_, faces_h, log=print):
    """The case folder: the solid as a conduction case would have it (voxel.npz, with each surface face's
    h into the air), the air (air.npz: its temperature and cell-centre velocity), grid.vtr with both."""
    from . import case as C
    res, dom, theta = out_air["res"], out_air["dom"], out_air["theta"]
    r = dom["raster"]
    ta = float(proj.get("ambient_C", 25.0))
    T_in = float(dom["T_in"])
    th_amb = theta + (T_in - ta)                              # case.write adds the ambient
    recs = [(f, "flux", {"name": gname}, None) for gname, f in dom["groups"].items()]
    zs_mm = r.frame["z_shift"] * 1e3
    ux, uy, uz = cell_velocity(out_air["flow"])
    fluid = dom["fluid"]
    Tair = np.where(fluid, theta + T_in, np.nan).astype(np.float32)
    meta_res = dict(nat_h=None, grid=res["grid"], settings=res["settings"], timing=res["timing"], copper=res["copper"])
    d = C.write(case_dir, proj, meta_res, r, th_amb, recs, [dict(name="air", type="airflow", groups=sorted(dom["groups"]))],
                results_, log=log, face_h=faces_h, z_shift_mm=zs_mm,
                vtr_cells={"AirTemperature": Tair, "AirSpeed": np.sqrt(ux ** 2 + uy ** 2 + uz ** 2).astype(np.float32)},
                vtr_vectors={"AirVelocity": np.stack([ux, uy, uz], axis=-1).astype(np.float32)})
    np.savez_compressed(d / "air.npz", T=Tair, ux=ux.astype(np.float32), uy=uy.astype(np.float32),
                        uz=uz.astype(np.float32), blocked=dom["blocked"], T_in_C=T_in,
                        axis="xy".index(dom["settings"]["inlet"][1]),
                        box=np.array(dom["box"]) * 1e3, z_shift=zs_mm, thickness=float(r.levels[-1]["z1"]),
                        nut=(out_air["nut"].astype(np.float32) if out_air["nut"] is not None else np.zeros(0, np.float32)))
    return d


def run(proj: dict, case: str, B, log=print):
    """Solve the project's case (airflow on) with the voxel method and write <output>/<case>/."""
    from .. import project as P
    out_air = solve_air(proj, B, log=log)
    out, faces_h = results(proj, case, out_air)
    d = write(P.output_dir(proj) / case, proj, out_air, out, faces_h, log=log)
    log(f"voxel case '{case}' (air): T max {out['T_max_C']:.2f} C, energy error {out['energy_error_pct'] or 0:+.3f} %, "
        f"{out_air['res']['timing']['total']:.1f} s")
    return d, out
