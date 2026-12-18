"""The voxel GPU study's solvers on the CPU (case_studies/voxel_gpu).

- the analytic flux-channel series against KiTherm's analytic deck;
- the voxel conduction solver: the 1D case is exact, energy balances, a
  small source case is within the grid error of the series;
- the via k_eff column against the detailed-barrel reference;
- every Metal (MSL) kernel, compiled as C++ by voxel/msl_host.py, against
  its eager torch twin (skipped without a C++ compiler or torch).

    python -m pytest tests/test_voxel_gpu.py -v
"""
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "case_studies" / "voxel_gpu"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(STUDY))

pytest.importorskip("pyamg")
from voxel import analytic, check_analytic, check_vias  # noqa: E402


def test_series_matches_deck():
    out = analytic.self_check(verbose=False)
    assert out["worst_deck_err"] < 2e-3
    hs, ref = out["half_space"]
    assert abs(hs - ref) / ref < 1e-2
    assert abs(out["terms_1500_vs_3000"]) < 1e-4


def test_full_board_is_exact():
    r = check_analytic.run_case("A", "full", 1)
    exact = 1.6e-3 / 0.3 / (0.05 * 0.05)            # 1 W through 1.6 mm of k 0.3 over 50 x 50 mm
    assert abs(r["mean"] - exact) / exact < 1e-9
    assert abs(r["energy_err"]) < 1e-8


@pytest.mark.parametrize("stack", ["A", "B"])
def test_small_source_within_grid_error(stack):
    a, _ = analytic.case(stack, "sq10")
    r1 = check_analytic.run_case(stack, "sq10", 1)
    r2 = check_analytic.run_case(stack, "sq10", 2)
    assert abs(r1["energy_err"]) < 1e-8 and abs(r2["energy_err"]) < 1e-8
    e1, e2 = abs(r1["mean"] - a) / a, abs(r2["mean"] - a) / a
    assert e2 < 0.01
    assert e2 < e1 or e2 < 1e-3          # refining does not move away


def test_via_keff_column():
    if not check_vias.REF.exists():
        pytest.skip("via_validation reference missing")
    import json
    ref = json.loads(check_vias.REF.read_text())["baseline"]["z_ref_L1"]["R_cell"]
    r = check_vias.run("baseline", {}, "keff", 0.1)
    assert abs(r["energy_err"]) < 1e-8
    assert abs(r["R"] - ref) / ref < 0.03


class _TorchHost:
    """msl_host.HostLib called with CPU torch tensors (shared memory, so outputs land in place)."""

    def __init__(self, lib):
        self.lib = lib

    def __getattr__(self, name):
        fn = getattr(self.lib, name)

        def call(*args, threads):
            conv = [a.numpy() if hasattr(a, "numpy") and not isinstance(a, np.ndarray) else a for a in args]
            fn(*conv, threads=threads)
        return call


@pytest.fixture(scope="module")
def host_libs():
    torch = pytest.importorskip("torch")
    if not shutil.which("g++"):
        pytest.skip("no C++ compiler")
    from voxel import flow_kernels, kernels, msl_host
    return torch, _TorchHost(msl_host.build(kernels.MSL)), _TorchHost(msl_host.build(flow_kernels.MSL))


def test_msl_kernels_match_eager_twins(host_libs):
    torch, mg_lib, flow_lib = host_libs
    from voxel import grid as G
    from voxel.device import TorchGMG
    from voxel.flow import MAC, FlowBC
    from voxel.flow_kernels import FlowKernels
    from voxel.kernels import MetalKernels
    g = G.Grid(G.graded(0, 12e-3, 4e-3, 8e-3, 0.5e-3, 1.2, 2e-3), G.uniform(0, 6e-3, 0.6e-3),
               G.graded(0, 5e-3, 1e-3, 2e-3, 0.1e-3, 1.3, 1e-3))
    F = np.ones(g.shape, bool)
    nz, ny, nx = g.shape
    F[2:5, 3:6, nx // 2 - 2:nx // 2 + 2] = False
    kinds = {"-x": "inlet", "+x": "outlet", "-y": "slip", "+y": "wall", "-z": "slip", "+z": "open"}
    m = MAC(g, F, FlowBC(kinds, U=1.3), 1.6e-5, device="cpu", dtype=torch.float32, implicit_z=True)
    gen = torch.Generator().manual_seed(0)
    for a in (m.u, m.v, m.w):
        a.copy_(torch.randn(a.shape, generator=gen))
    m._apply_velocity_bc()
    du, dv, dw = m.rhs(None)
    K = FlowKernels(m, lib=flow_lib, device="cpu")
    ku, kv, kw = K.rhs(m.u, m.v, m.w)
    out = {}
    for name, a, b, ax in (("mom_u", ku, du, 2), ("mom_v", kv, dv, 1), ("mom_w", kw, dw, 0)):
        b = b * (m._solidmask(ax) > 0.5).to(b.dtype)
        out[name] = float((a - b).abs().max() / (b.abs().max() + 1e-30))
    for comp, arr in (("u", m.u), ("v", m.v), ("w", m.w)):
        q = arr.clone()
        m._zsolve(arr, comp, 1e-3)
        K.zsolve(q, comp, 1e-3)
        out[f"zsolve_{comp}"] = float((q - arr).abs().max() / (arr.abs().max() + 1e-30))
    mk = MetalKernels.__new__(MetalKernels)
    mk.dev, mk.lib, mk._dims, mk._tmp = "cpu", mg_lib, {}, {}
    M = TorchGMG(m.pop, "cpu", min_xy=4)
    out.update(mk.self_test(M))
    assert len(M.levels) >= 3
    M.levels = M.levels[1:]                          # odd-sized levels: the padding paths of restrict / prolong
    assert any(n % 2 for n in M.levels[0].shape[1:])
    out.update({k + "_odd": v for k, v in mk.self_test(M).items()})
    bad = {k: v for k, v in out.items() if not v < 1e-4}
    assert not bad, bad


def test_steady_one_way_solver_matches_direct():
    """voxel.op7: GMRES + multigrid on a conduction + upwind system, against a direct solve."""
    pytest.importorskip("torch")
    import scipy.sparse.linalg as spla
    from voxel.op7 import Ops, solve7, to_csr
    rng = np.random.default_rng(0)
    sh = (6, 23, 30)
    cond, adv = [np.zeros(sh) for _ in range(6)], [np.zeros(sh) for _ in range(6)]
    for lo, ax in ((0, 2), (2, 1), (4, 0)):
        G = 10 ** rng.uniform(-2, 1, [n - (i == ax) for i, n in enumerate(sh)])
        cond[lo][tuple(slice(1, None) if i == ax else slice(None) for i in range(3))] = G
        cond[lo + 1][tuple(slice(0, -1) if i == ax else slice(None) for i in range(3))] = G
    adv[0][:, :, 1:] = 3.0
    ex = np.zeros(sh); ex[:, :, 0] = 3.0
    b = rng.random(sh)
    a = [c + d for c, d in zip(cond, adv)]
    ref = spla.spsolve(to_csr(sum(a) + ex, a).tocsc(), b.ravel()).reshape(sh)
    x, info = solve7(cond, adv, ex, b, Ops("cpu"))
    assert np.abs(x - ref).max() < 1e-6 * np.abs(ref).max(), info


def test_steady_flow_channel():
    """voxel.steady: developed flow between two plates is the parabola."""
    torch = pytest.importorskip("torch")
    from voxel import grid as G
    from voxel.steady import SteadyFlow
    H, U = 2e-3, 0.1
    g = G.Grid(G.uniform(0, 20e-3, 0.5e-3), G.uniform(0, 4e-3, 1e-3), G.uniform(0, H, 0.1e-3))
    kinds = {"-x": "inlet", "+x": "outlet", "-y": "slip", "+y": "slip", "-z": "wall", "+z": "wall"}
    s = SteadyFlow(g, np.ones(g.shape, bool), kinds, U, 1.589e-5, device="cpu", dtype=torch.float64, kernels=False)
    for i in range(1, 121):
        s.iterate()
        if i in (5, 10, 20, 40):
            s.set_tau()
    exact = 6 * U * (g.zc / H) * (1 - g.zc / H)
    u = s.flow_np()[0][:, 2, -2]
    assert np.abs(u - exact).max() < 0.01 * exact.max()


def test_native_solver_matches_direct():
    """The study's GPU solver (voxel/native.py), run on its CPU test build.
    The study's native.py imports its torch kernels (voxel/kernels.py), so this
    needs torch; kitherm.voxel.native has no torch (tests/test_voxel_method.py)."""
    if not shutil.which("g++"):
        pytest.skip("no C++ compiler")
    pytest.importorskip("torch")
    from voxel.fv import Operator
    from voxel.native import solve_refined_native
    from voxel.solve import direct_solve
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


def _box_tris(lo, hi, turn=0.0):
    """A closed box as 12 triangles, turned about z by `turn` degrees."""
    c = np.array([[x, y, z] for z in (lo[2], hi[2]) for y in (lo[1], hi[1]) for x in (lo[0], hi[0])], float)
    a = np.radians(turn)
    c[:, :2] = c[:, :2] @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    quads = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
    return c[[t for q in quads for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]]


@pytest.mark.parametrize("turn", [0.0, 30.0])
def test_step_part_on_the_grid(turn):
    """voxel/partgrid.py: a moulding with a die-shaped hole, the die in it and the solder under a pad."""
    from types import SimpleNamespace
    from voxel import partgrid as G
    from voxel.raster import coverage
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
    assert abs(q.sum() - 2.0) < 1e-12 and (q[~own["die"]] == 0).all()
    assert (kz[own["die"]] == 149.0).all() and (kz[own["s1"]] == 0.8).all() and (kz[att] == 58.0).all()
    assert np.allclose(G.flat_levels(solids[0]["tri"]), [1.1e-3, 1.4e-3, 1.6e-3, 2.0e-3])
