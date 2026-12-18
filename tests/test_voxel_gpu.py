"""The voxel method's conduction solver (kitherm.voxel) against references.

These checks came from the GPU feasibility study (case_studies/voxel_gpu) and now
run on the app's own code: kitherm.voxel's grid, finite volumes, rasteriser and
part filling, solved by its GPU multigrid through the C++ shim (the same MSL
source, compiled for the CPU).

- the analytic flux-channel series against KiTherm's analytic deck;
- the voxel conduction solve: the 1D case is exact, energy balances, a small
  source case is within the grid error of the series;
- the via k_eff column against the detailed-barrel reference;
- the multigrid solve with inactive cells against a direct solve;
- a STEP part's solids and solder on the grid.

The study's own PyTorch solvers are a frozen archive, checked by hand with
case_studies/voxel_gpu/test_study.py.

    python -m pytest tests/test_voxel_gpu.py -v
"""
import importlib.util
import shutil
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
ROOT = Path(__file__).resolve().parents[1]
needs_cxx = pytest.mark.skipif(shutil.which("g++") is None, reason="needs a C++ compiler for the kernel shim")


def _series():
    """The analytic flux-channel series (numpy only), from the study folder."""
    path = ROOT / "case_studies" / "voxel_gpu" / "voxel" / "analytic.py"
    spec = importlib.util.spec_from_file_location("_voxel_study_analytic", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


analytic = _series()


def _solve(m, bcs):
    """Assemble and solve on the GPU multigrid (shim); return theta, the boundary records and the energy error."""
    from kitherm.voxel.fv import assemble, energy_balance
    from kitherm.voxel.native import solve_refined_native
    op, b, recs = assemble(m, bcs)
    theta, info = solve_refined_native(op, b, backend="shim", tol=1e-11)
    assert info["rel_residual"] < 1e-10, info
    return theta, energy_balance(m, recs, theta)["error"]


# --- the analytic flux channel: a 50 x 50 mm board on an isothermal base, 1 W over the source

BOARD = 50e-3


def _flux_channel(stack, name, r, ratio=1.15):
    """Grid at refinement r (1, 2 ...): every cell size divided by r.
    r = 1: source cells min(c/4, 0.4 mm), far cells up to 2 mm, FR-4 cells 0.2 mm, copper 1 cell."""
    from kitherm.voxel import grid as G
    from kitherm.voxel.fv import Model, boundary_faces
    c, d, X, Y = analytic.CASES[name]
    c, X, Y = c * 1e-3, X * 1e-3, Y * 1e-3
    strip = d is None
    d = BOARD if strip else d * 1e-3
    hmax = 2e-3 / r
    xf = G.graded(0, BOARD, X - c / 2, X + c / 2, min(c / 4, 0.4e-3) / r, ratio, hmax)
    yf = np.array([0.0, BOARD]) if strip else G.graded(0, BOARD, Y - d / 2, Y + d / 2, min(d / 4, 0.4e-3) / r, ratio, hmax)
    layers = analytic.STACKS[stack]
    zl = [(t, (int(np.ceil(t / 0.2e-3 - 1e-9)) if k < 10 else 1) * r) for t, k in layers]
    g = G.Grid(xf, yf, G.layered(zl))
    kz_layer = np.concatenate([[k] * n for (t, k), (_, n) in zip(layers, zl)])
    K = np.broadcast_to(kz_layer[:, None, None], g.shape).copy()
    m = Model(g, K, K.copy(), K.copy(), np.zeros(g.shape))
    faces = boundary_faces(m)
    top = faces["+z"]
    fx = G.overlap_1d(g.xf, X - c / 2, X + c / 2) / g.dx
    fy = np.ones(g.ny) if strip else G.overlap_1d(g.yf, Y - d / 2, Y + d / 2) / g.dy
    w = fx[top.cell % g.nx] * fy[(top.cell // g.nx) % g.ny]
    sel = w > 0
    src = type(top)("+z", top.cell[sel], top.area[sel], top.rhalf[sel], top.x[sel], top.y[sel], top.z[sel])
    q = 1.0 / (c * d)
    bcs = [(faces["-z"], "fixed", {"theta": 0.0, "name": "base"}),
           (src, "flux", {"q": q, "weight": w[sel], "name": "source"})]
    theta, err = _solve(m, bcs)
    tf = theta.ravel()[src.cell] + q * w[sel] * src.rhalf          # top-face temperature
    mean = float(np.sum(tf * src.area * w[sel]) / np.sum(src.area * w[sel]))
    return mean, err


def test_series_matches_deck():
    out = analytic.self_check(verbose=False)
    assert out["worst_deck_err"] < 2e-3
    hs, ref = out["half_space"]
    assert abs(hs - ref) / ref < 1e-2
    assert abs(out["terms_1500_vs_3000"]) < 1e-4


@needs_cxx
def test_full_board_is_exact():
    mean, err = _flux_channel("A", "full", 1)
    exact = 1.6e-3 / 0.3 / (0.05 * 0.05)            # 1 W through 1.6 mm of k 0.3 over 50 x 50 mm
    assert abs(mean - exact) / exact < 1e-9
    assert abs(err) < 1e-8


@needs_cxx
@pytest.mark.parametrize("stack", ["A", "B"])
def test_small_source_within_grid_error(stack):
    a, _ = analytic.case(stack, "sq10")
    m1, err1 = _flux_channel(stack, "sq10", 1)
    m2, err2 = _flux_channel(stack, "sq10", 2)
    assert abs(err1) < 1e-8 and abs(err2) < 1e-8
    e1, e2 = abs(m1 - a) / a, abs(m2 - a) / a
    assert e2 < 0.01
    assert e2 < e1 or e2 < 1e-3          # refining does not move away


# --- a via cell: k_eff column against the detailed-barrel reference (case_studies/via_validation)

VIA_REF = ROOT / "case_studies" / "via_validation" / "cells_results.json"
K_CU, K_FR4 = 398.0, 0.3


@needs_cxx
def test_via_keff_column():
    """0.3 mm drill, 25 um plating, air-filled, 1 mm pitch, 1.6 mm board, 35 um copper both sides, 50 um lid."""
    if not VIA_REF.exists():
        pytest.skip("via_validation reference missing")
    import json
    from kitherm.model import via_k_eff
    from kitherm.voxel import grid as G
    from kitherm.voxel.fv import Model, boundary_faces
    from kitherm.voxel.raster import coverage
    ref = json.loads(VIA_REF.read_text())["baseline"]["z_ref_L1"]["R_cell"]
    p, h, s, r = 1e-3, 0.1e-3, 4, 0.15e-3
    xf = G.uniform(-p / 2, p / 2, h)
    lay = [(0.035e-3, 1, "cu"), (1.53e-3, 16, "fr4"), (0.035e-3, 1, "cu"), (0.05e-3, 1, "lid")]
    g = G.Grid(xf, xf.copy(), G.layered([(t, n) for t, n, _ in lay]))
    nz, ny, nx = g.shape
    kv = via_k_eff(0.3, 0.025, K_CU, 0.0)
    a = 2 * np.pi * np.arange(96) / 96
    Lx, _ = coverage([[np.column_stack([r * np.cos(a), r * np.sin(a)])]], xf, xf, s)
    phi = np.clip(Lx / g.dx[None, :], 0, 1).reshape(ny, s, nx).mean(axis=1)
    beta = (kv - K_FR4) / (kv + K_FR4)
    kx, ky, kz = (np.zeros(g.shape) for _ in range(3))
    k = 0
    for _, n, mat in lay:
        for _ in range(n):
            if mat == "fr4":
                kz[k] = phi * kv + (1 - phi) * K_FR4
                kx[k] = ky[k] = K_FR4 * (1 + phi * beta) / (1 - phi * beta)
            else:
                kx[k] = ky[k] = kz[k] = K_CU if mat == "cu" else 58.0
            k += 1
    m = Model(g, kx, ky, kz, np.zeros(g.shape))
    faces = boundary_faces(m)
    q = 1.0 / (p * p)
    theta, err = _solve(m, [(faces["-z"], "fixed", {"theta": 0.0, "name": "bottom"}),
                            (faces["+z"], "flux", {"q": q, "name": "pad"})])
    top = faces["+z"]
    R = float(((theta.ravel()[top.cell] + q * top.rhalf) * top.area).sum() / top.area.sum())
    assert abs(err) < 1e-8
    assert abs(R - ref) / ref < 0.03


@needs_cxx
def test_native_solver_with_holes_matches_direct():
    """The multigrid with inactive cells (a hole in the middle) and both faces anchored."""
    from kitherm.voxel.fv import Operator
    from kitherm.voxel.linalg import direct_solve
    from kitherm.voxel.native import solve_refined_native
    rng = np.random.default_rng(1)
    nz, ny, nx = 9, 37, 50
    act = np.ones((nz, ny, nx), bool)
    act[3:5, 10:20, 5:12] = False
    Gx = rng.uniform(0.5, 2, (nz, ny, nx - 1)) * (act[:, :, 1:] & act[:, :, :-1])
    Gy = rng.uniform(0.5, 2, (nz, ny - 1, nx)) * (act[:, 1:, :] & act[:, :-1, :])
    Gz = rng.uniform(5, 50, (nz - 1, ny, nx)) * (act[1:] & act[:-1])
    Gb = np.zeros((nz, ny, nx))
    Gb[-1], Gb[0] = 0.3, 0.1
    op = Operator(Gx, Gy, Gz, Gb, act)
    b = rng.uniform(0, 1, (nz, ny, nx)) * act
    xr, _ = direct_solve(op, b)
    x, info = solve_refined_native(op, b, backend="shim", tol=1e-10, min_xy=6, pre=2, post=2)
    assert info["rel_residual"] < 1e-10
    assert np.abs(x - xr)[act].max() < 1e-9 * np.abs(xr).max()


# --- a STEP part on the grid

def _box_tris(lo, hi, turn=0.0):
    """A closed box as 12 triangles, turned about z by `turn` degrees."""
    c = np.array([[x, y, z] for z in (lo[2], hi[2]) for y in (lo[1], hi[1]) for x in (lo[0], hi[0])], float)
    a = np.radians(turn)
    c[:, :2] = c[:, :2] @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    quads = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
    return c[[t for q in quads for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]]


@pytest.mark.parametrize("turn", [0.0, 30.0])
def test_step_part_on_the_grid(turn):
    """kitherm.voxel.partgrid: a moulding with a die-shaped hole, the die in it and the solder under a pad."""
    from types import SimpleNamespace
    from kitherm.voxel import partgrid as G
    from kitherm.voxel.raster import coverage
    h = 0.05e-3
    xf = np.arange(-60, 61) * h
    zc = (np.arange(12) + 0.5) * 0.1e-3 + 1e-3                                 # 0.1 mm layers on a board 1 mm thick
    d = np.full(120, h)
    g = SimpleNamespace(dx=d, dy=d, volumes=lambda: np.full((12, 120, 120), h * h * 0.1e-3))
    body, die = ((-2e-3, -1.5e-3, 1.1e-3), (2e-3, 1.5e-3, 2.0e-3)), ((-1e-3, -0.5e-3, 1.4e-3), (1e-3, 0.5e-3, 1.6e-3))
    tb, td = _box_tris(*body, turn), _box_tris(*die, turn)
    solids = [dict(id="s1", name="moulding", k=0.8, power=0.0, tri=np.concatenate([tb, td])),   # the die cut out
              dict(id="die", name="die", k=149.0, power=2.0, tri=td)]
    pad = np.array([[-1e-3, -1e-3], [1e-3, -1e-3], [1e-3, 1e-3], [-1e-3, 1e-3]])
    part = dict(ref="Q1", side="top", solids=solids, solder=[(pad, 0.1e-3)], ks=58.0, zb=1e-3, box=(tb.min((0, 1)), tb.max((0, 1))))
    kx, ky, kz, q, fill = (np.zeros((12, 120, 120)) for _ in range(5))
    own, att = G.fill_part(part, g, zc, xf, xf, 4, kx, ky, kz, q, fill, coverage)
    vol = lambda m: m.sum() * h * h * 0.1e-3
    v_die = 2e-3 * 1e-3 * 0.2e-3
    assert abs(vol(own["die"]) / v_die - 1) < 0.02
    assert abs(vol(own["s1"]) / (4e-3 * 3e-3 * 0.9e-3 - v_die) - 1) < 0.02
    assert abs(vol(att) / (2e-3 * 2e-3 * 0.1e-3) - 1) < 1e-9
    assert not (own["die"] & own["s1"]).any() and not (att & own["s1"]).any()
    # the die's heat goes to its share of each cell (also edge cells where the moulding is the main material)
    in_die = (zc > die[0][2]) & (zc < die[1][2])
    assert abs(q.sum() - 2.0) < 1e-12 and (q[~in_die] == 0).all() and q[own["die"]].sum() > 0.9 * 2.0
    assert (kz[att] == 58.0).all()
    if turn == 0:
        assert (kz[own["die"]] == 149.0).all() and (kz[own["s1"]] == 0.8).all()
    else:          # turned: edge cells mix the materials they hold (raster.mix), so their k lies between
        for m, k in ((own["die"], 149.0), (own["s1"], 0.8)):
            assert np.isclose(kz[m], k).mean() > 0.5 and ((kz[m] > 0.8 - 1e-9) & (kz[m] < 149.0 + 1e-9)).all()
    assert np.allclose(G.flat_levels(solids[0]["tri"]), [1.1e-3, 1.4e-3, 1.6e-3, 2.0e-3])
