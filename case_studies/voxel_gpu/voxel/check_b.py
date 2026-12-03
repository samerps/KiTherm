"""KiTherm airflow check B on the voxel grid: a 1 W, 10 x 10 x 3 mm block (k 20)
on a 50 x 50 x 1.6 mm board (k 10/10/0.4) in a slip-walled duct, air at U.
Half model (symmetry plane y = 0), as case_studies/airflow_verification/cases.py.
KiTherm coupled run (one conforming tet mesh): block Tmax 46.16 / 54.54 / 69.30 C
at 2 / 0.5 / 0.1 m/s (25 C inlet). At 2 m/s its finer meshes read 46.67 (uniform) and 46.78 C
(0.12 mm cells on the block's faces); its 47.8 C fit is not a firm reference (check H).

    python -m voxel.check_b --h 1.0 --U 2
"""
import argparse, json, time

import numpy as np
import torch

from . import grid as G
from .conjugate import energy_matrix, solve_energy
from .flow import MAC, FlowBC

AIR = dict(rho=1.1614, mu=1.846e-5, k=0.0263, cp=1007.0)
BOARD = dict(L=50e-3, W=50e-3, t=1.6e-3)
BLOCK = dict(x0=20e-3, x1=30e-3, w=10e-3, h=3e-3)
DUCT = dict(up=50e-3, down=100e-3, side=25e-3, above=20e-3, below=10e-3)
REF = {2.0: 46.16, 0.5: 54.54, 0.1: 69.30}


def build(h, far=4e-3, ratio=1.15, nz_board=4, dz_wall=None):
    """dz_wall None: the original grids (block-layer z cells min(h, 1 mm), so the board-top air cell is
    that size; the extension above the block and below the board starts at about 0.5 mm).
    dz_wall given: the block layer is graded from dz_wall at the board top and at the block top,
    and both extensions start at dz_wall, so every z face of board and block has a first air
    cell of about dz_wall. The x-y cells at the block's sides stay h."""
    explicit = dz_wall is not None
    dz_wall = dz_wall or min(h, 0.4e-3)
    L, Wh, t = BOARD["L"], BOARD["W"] / 2, BOARD["t"]
    xf = G.merge_lines(G.uniform(0, BLOCK["x0"], h), G.uniform(BLOCK["x0"], BLOCK["x1"], h), G.uniform(BLOCK["x1"], L, h))
    from .raster import _extend_axis
    xf = _extend_axis(xf, -DUCT["up"], L + DUCT["down"], ratio, far)
    yf = G.merge_lines(G.uniform(0, BLOCK["w"] / 2, h), G.uniform(BLOCK["w"] / 2, Wh, h))
    yf = _extend_axis(yf, 0.0, Wh + DUCT["side"], ratio, far)
    zt_blk = t + BLOCK["h"]
    zb = G.layered([(t, nz_board)])
    if explicit:
        half = G._grow(BLOCK["h"] / 2, dz_wall / ratio, ratio, min(h, 1e-3))
        cells = np.concatenate([half, half[::-1]])
        zblk = t + np.cumsum(cells)
        zblk[-1] = zt_blk
    else:
        zblk = t + G.uniform(0, BLOCK["h"], min(h, 1e-3))[1:]
    zf = np.concatenate([zb, zblk])
    zf = _extend_axis(zf, -DUCT["below"], t + DUCT["above"], ratio, far, h0=dz_wall / ratio if explicit else dz_wall)
    g = G.Grid(xf, yf, zf)
    nz, ny, nx = g.shape
    X, Y, Z = np.meshgrid(g.zc, g.yc, g.xc, indexing="ij")[::-1]       # X[k,j,i] = xc[i] ...
    X, Y, Z = np.broadcast_arrays(g.xc[None, None, :], g.yc[None, :, None], g.zc[:, None, None])
    board = (X > 0) & (X < L) & (Y < Wh) & (Z > 0) & (Z < t)
    block = (X > BLOCK["x0"]) & (X < BLOCK["x1"]) & (Y < BLOCK["w"] / 2) & (Z > t) & (Z < zt_blk)
    fluid = ~(board | block)
    kx = np.where(board, 10.0, np.where(block, 20.0, AIR["k"]))
    ky = kx.copy()
    kz = np.where(board, 0.4, np.where(block, 20.0, AIR["k"]))
    vol = g.volumes()
    q = np.where(block, 0.5 * vol / vol[block].sum(), 0.0)
    return g, (kx, ky, kz), fluid, block, q


def run(h, U, steps_max=20000, check_every=500, tol_T=0.02, log=print, device="cpu", dtype=torch.float64,
        kernels=False, poisson="host", dz_wall=None):
    from .drive_air import make_flow
    t0 = time.perf_counter()
    g, k3, fluid, block, q = build(h, dz_wall=dz_wall)
    kinds = {"-x": "inlet", "+x": "outlet", "-y": "slip", "+y": "slip", "-z": "slip", "+z": "slip"}
    dom = dict(grid=g, fluid=fluid, kinds=kinds, U=U)
    m, psolve, pst = make_flow(dom, device, dtype, kernels, poisson)
    stats = {"steps": 0}
    log(f"check B h {h*1e3:g} mm U {U}: {g.describe()}; fluid {int(fluid.sum()):,}")
    t1 = time.perf_counter()
    rhoc = AIR["rho"] * AIR["cp"]
    Tprev, hist = None, []
    t_flow = t_energy = 0.0
    for it in range(1, steps_max + 1):
        dt = m.max_dt()
        ts = time.perf_counter()
        m.step(dt, psolve)
        t_flow += time.perf_counter() - ts
        stats["steps"] = it
        if it % check_every == 0:
            if device == "mps":
                torch.mps.synchronize()
            elif str(device).startswith("cuda"):
                torch.cuda.synchronize()
            te = time.perf_counter()
            flow = tuple(a.detach().cpu().numpy() for a in (m.u, m.v, m.w))
            Am, _ = energy_matrix(g, k3, fluid, flow, rhoc, kinds)
            th, einfo = solve_energy(Am, q.ravel())
            t_energy += time.perf_counter() - te
            Tmax = 25.0 + th.reshape(g.shape)[block].max()
            hist.append(dict(step=it, t_s=float(it * dt), Tmax=float(Tmax), dt=dt))
            log(f"  step {it}: t {it*dt*1e3:.1f} ms, dt {dt:.2e}, block Tmax {Tmax:.3f} C ({einfo['how']}), "
                f"flow {t_flow:.0f} s, energy {t_energy:.0f} s")
            if Tprev is not None and abs(Tmax - Tprev) < tol_T:
                break
            Tprev = Tmax
    th3 = th.reshape(g.shape)
    # energy balance: heat leaving through the outlet (advection) vs 1 W x 0.5
    Fx = rhoc * flow[0][:, :, -1] * (g.dz[:, None] * g.dy[None, :])
    q_out = float((Fx * th3[:, :, -1]).sum())
    kb = int(np.searchsorted(g.zf, 0.0)) - 1                          # air cell under the board
    kt = int(np.searchsorted(g.zf, BOARD["t"] + 1e-12)) - 1            # air cell on the board top
    kk = int(np.searchsorted(g.zf, BOARD["t"] + BLOCK["h"] + 1e-12)) - 1  # air cell on the block top
    wall = {"under_board": g.dz[kb], "board_top": g.dz[kt], "block_top": g.dz[kk]}
    return dict(h_mm=h * 1e3, U=U, dz_wall_mm=dz_wall * 1e3 if dz_wall else None,
                wall_cells_mm={k: round(float(v) * 1e3, 4) for k, v in wall.items()}, cells=g.size, fluid=int(fluid.sum()), steps=stats["steps"],
                poisson_iters=pst["iters"], Tmax=float(Tmax), ref=REF.get(U),
                err_pct_rise=(float(Tmax) - REF.get(U, np.nan)) / (REF.get(U, np.nan) - 25.0) * 100,
                q_outlet_W=q_out, q_in_W=0.5, flow_s=t_flow, energy_s=t_energy,
                setup_s=t1 - t0, total_s=time.perf_counter() - t0, history=hist)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--h", type=float, default=1.0)
    ap.add_argument("--U", type=float, default=2.0)
    ap.add_argument("--steps", type=int, default=20000)
    ap.add_argument("--check", type=int, default=500)
    ap.add_argument("--dz-wall", type=float, default=None,
                    help="z cell at the board and block faces, mm (default min(h, 0.4))")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    torch.set_num_threads(2)
    r = run(a.h * 1e-3, a.U, a.steps, a.check, dz_wall=a.dz_wall * 1e-3 if a.dz_wall else None)
    print(json.dumps({k: v for k, v in r.items() if k != "history"}, indent=1))
    if a.out:
        json.dump(r, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
