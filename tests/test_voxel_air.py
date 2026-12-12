"""The voxel method with the air (kitherm/voxel/air.py): flow and energy kernels, a full board run.

The GPU kernels run here through the C++ shim (the same MSL source, compiled for
the CPU), as in test_voxel_method.py. The Metal runs are checked on a Mac
(kitherm/voxel/README.md, "Air flow"). Where PyTorch and the feasibility study's
code are present, the kernels are also checked against the study's solver
(case_studies/voxel_gpu/voxel/steady.py), which the app no longer uses.
"""
import json
import shutil
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
ROOT = Path(__file__).resolve().parents[1]
needs_cxx = pytest.mark.skipif(shutil.which("g++") is None, reason="needs a C++ compiler for the kernel shim")
NU = 1.6e-5


def _channel(U=0.02, H=2e-3, L=16e-3, nz=16):
    from kitherm.voxel.grid import Grid
    return Grid(np.linspace(0, L, 41), np.linspace(0, 0.6e-3, 4), np.linspace(0, H, nz + 1)), U, H


@needs_cxx
def test_channel_flow_is_a_parabola():
    """Air between two plates (inlet -x, outlet +x, walls -z/+z): the developed profile is
    u = 1.5 U (1 - (2z/H - 1)^2), and the flow through every section is the inlet's."""
    from kitherm.voxel.flowsolve import SteadyFlow
    from kitherm.voxel.native import backend
    g, U, H = _channel()
    f = SteadyFlow(g, np.ones(g.shape, bool), {"-x": "inlet", "+x": "outlet", "-z": "wall", "+z": "wall"},
                   U, NU, backend("shim"))
    for i in range(1, 301):
        f.iterate()
        if i in (5, 10, 20, 40, 80, 160):
            f.set_tau()
    u, _, _ = f.flow_np()
    prof = u[:, 1, 30]
    ref = 1.5 * U * (1 - (2 * g.zc / H - 1) ** 2)
    assert np.abs(prof - ref).max() / ref.max() < 0.01
    for i in (5, 20, 35):
        assert abs((u[:, 1, i] * g.dz).sum() / (U * H) - 1) < 1e-3


@needs_cxx
def test_lvel_kernel_matches_the_flow_module():
    """The GPU's LVEL eddy viscosity (Spalding's wall law, solved per cell) against
    kitherm.flow.lvel_nut, the mesh method's; and the wake-only scaling."""
    from kitherm.flow import lvel_nut
    from kitherm.voxel.msl_flow import MSL_FLOW
    from kitherm.voxel.native import backend
    B = backend("shim")
    B.load(MSL_FLOW)
    rng = np.random.default_rng(3)
    nz, ny, nx = 5, 7, 9
    u = rng.uniform(-3, 3, (nz, ny, nx + 1)); v = rng.uniform(-1, 1, (nz, ny + 1, nx))
    w = rng.uniform(-1, 1, (nz + 1, ny, nx))
    L = 10 ** rng.uniform(-5, -1.5, (nz, ny, nx)); L[0, 0, :3] = 0; L[1, 1, 1] = 1e31
    fl = (rng.random((nz, ny, nx)) > 0.2).astype(np.float32)
    f32 = lambda a: np.ascontiguousarray(a, np.float32)
    nut = np.zeros((nz, ny, nx), np.float32); nuc = np.zeros_like(nut)
    sp = np.sqrt((0.5 * (u[:, :, 1:] + u[:, :, :-1])) ** 2 + (0.5 * (v[:, 1:] + v[:, :-1])) ** 2
                 + (0.5 * (w[1:] + w[:-1])) ** 2)
    ok = (L > 0) & (L < 1e30)
    for wake in (0, 1):
        B.dispatch("lvel_nut", [nut, nuc, f32(u), f32(v), f32(w), f32(L), fl, np.array([nx, ny, nz, wake, 1], np.int32),
                                f32([NU, 2e-3, 0.5])], nz * ny * nx)
        ref = np.zeros(L.shape); ref[ok] = lvel_nut(sp[ok], L[ok], NU)
        if wake:
            ref *= np.clip(L / 2e-3 - 1, 0, 1)
        assert np.abs(nut - ref).max() / ref.max() < 1e-5
        assert np.abs(nuc - (NU + ref * fl)).max() / NU < 1e-4


@needs_cxx
def test_energy_matches_a_direct_solve_and_balances():
    """Conduction + upwind advection in the channel, heated from a solid strip on the bottom wall: the
    device solve (float32 FGMRES + multigrid, float64 correction) against scipy's direct solve, and the
    heat out (carried through the outlet, conducted back to the inlet) equals the heat put in."""
    from scipy.sparse.linalg import spsolve
    from kitherm.voxel.energy import energy_coeffs, steady_energy, to_csr
    from kitherm.voxel.flowsolve import SteadyFlow
    from kitherm.voxel.fv import Model, face_conductances
    from kitherm.voxel.native import backend
    g, U, H = _channel()
    solid = np.zeros(g.shape, bool)
    solid[:2, :, 10:20] = True                            # a strip on the bottom wall, in the flow
    fluid = ~solid
    kinds = {"-x": "inlet", "+x": "outlet", "-z": "wall", "+z": "wall"}
    B = backend("shim")
    f = SteadyFlow(g, fluid, kinds, U, NU, B)
    for i in range(1, 201):
        f.iterate()
        if i in (5, 10, 20, 40, 80, 160):
            f.set_tau()
    flow = f.flow_np()
    k = np.where(solid, 1.0, 0.0263)
    G = face_conductances(Model(g, k, k, k, np.zeros(g.shape)))
    q = np.zeros(g.shape); q[:2, :, 10:20] = 0.05 / (2 * 3 * 10)
    rhoc = 1.1614 * 1007.0
    dom = dict(grid=g, G=G, k=(k, k, k), fluid=fluid, kinds=kinds, q=q, ambient=25.0, T_in=25.0, rad_faces=[],
               blocked=None)
    th, info = steady_energy(dom, flow, rhoc, B, tol=1e-10)
    cond, adv, ex = energy_coeffs(g, G, (k, k, k), fluid, flow, rhoc, kinds)
    a = [c + d for c, d in zip(cond, adv)]
    ref = spsolve(to_csr(sum(a) + ex, a), q.ravel()).reshape(g.shape)
    assert np.abs(th - ref).max() / ref.max() < 1e-6
    # out: carried through the outlet, plus conducted back to the inlet (theta = 0 there; slow air)
    q_back = float((g.dz[:, None] * g.dy[None, :] * k[:, :, 0] / (g.dx[0] / 2) * th[:, :, 0]).sum())
    assert 0 < q_back < 0.1 * info["q_in"]
    assert abs((info["q_adv_out"] + q_back) / info["q_in"] - 1) < 1e-6


@needs_cxx
@pytest.mark.skipif(not (ROOT / "case_studies" / "voxel_gpu" / "voxel" / "steady.py").exists(),
                    reason="the feasibility study's code")
def test_flow_kernels_match_the_study():
    """The buck board in 2 m/s air with its obstacles, 2 mm air cells: ten iterations of the GPU
    kernels against the study's PyTorch solver (float32 on the CPU)."""
    torch = pytest.importorskip("torch")
    sys.path.insert(0, str(ROOT / "case_studies" / "voxel_gpu"))
    try:
        from voxel.steady import SteadyFlow as RefFlow
    finally:
        sys.path.pop(0)
    from kitherm import project as P
    from kitherm.voxel import airdomain as AD
    from kitherm.voxel.flowsolve import SteadyFlow
    from kitherm.voxel.native import backend
    base = P.load(ROOT / "examples" / "buck_dcdc" / "buck_dcdc.thermal.json")
    proj = dict(base, airflow={"enabled": True, "speed_m_s": 2.0, "inlet": "-x", "method": "simulation",
                               "obstacles": {"enabled": True}})
    dom = AD.build(proj, h=2e-3, log=lambda *a: None, obstacles=True)
    nu = AD.AIR["mu"] / AD.AIR["rho"]
    ref = RefFlow(dom["grid"], dom["fluid"], dom["kinds"], dom["U"], nu, device="cpu", dtype=torch.float32,
                  kernels=False, beta=AD.AIR["beta"], cfl=5.0)
    new = SteadyFlow(dom["grid"], dom["fluid"], dom["kinds"], dom["U"], nu, backend("shim"), beta=AD.AIR["beta"],
                     cfl=5.0)
    for i in range(1, 11):
        R = ref.iterate(None); new.iterate()
        if i in (5, 10):
            ref.set_tau(); new.set_tau()
    assert abs(new.res_norm() / ref.res_norm(R) - 1) < 1e-3
    for x, y in zip(ref.flow_np(), new.flow_np()):
        assert np.abs(x - y).max() / np.abs(x).max() < 1e-3


def _project(tmp_path, air, **voxel):
    from kitherm import project as P
    shutil.copytree(ROOT / "examples" / "buck_dcdc", tmp_path / "buck", ignore=shutil.ignore_patterns("thermal_sim"))
    pp = tmp_path / "buck" / "buck_dcdc.thermal.json"
    d = json.loads(pp.read_text())
    d.update(method="voxel", voxel=dict({"air_cell_mm": 3.0, "air_dz_part_mm": 0.5}, **voxel), airflow=air)
    d["geometry"]["copper_source"] = "builtin"
    pp.write_text(json.dumps(d))
    return P.load(pp)


@needs_cxx
def test_buck_board_in_forced_air(tmp_path, monkeypatch):
    """The 4-layer buck DC-DC board at 2 m/s with LVEL and its obstacles, 3 mm air cells: the flow settles,
    the heat balances (into the air per face = carried out), the case files and the Results views."""
    from kitherm import project as P
    from kitherm.results import open_case
    from kitherm.voxel import air as VA
    from kitherm.voxel.case import VoxelCase
    from kitherm.voxel.solve import run
    monkeypatch.setenv("KITHERM_VOXEL_BACKEND", "shim")
    proj = _project(tmp_path, {"enabled": True, "method": "simulation", "speed_m_s": 2.0, "inlet": "-x",
                               "turbulence": "lvel", "obstacles": {"enabled": True}})
    assert P.validate(proj) == []
    info = VA.box_info(proj)                              # the Airflow card, before any run
    assert info["speed_m_s"] == 2.0 and info["turbulence"] == "lvel"
    assert {o["ref"] for o in info["obstacles"]} >= {"C1", "L2", "L3"}
    d, res = run(proj, "air", log=lambda *a: None)
    a = res["airflow"]
    assert a["status"] == "settled" and a["method"] == "voxel"
    assert abs(res["energy_error_pct"]) < 0.1
    assert abs(a["conv_W"] - a["air_heat_out_W"]) < 1e-3 * res["power_in_W"]     # per face = carried out
    t = {s["ref"]: s["T_max_C"] for s in res["sources"]}
    assert max(t, key=t.get) == "Q2" and 65 < t["Q2"] < 85                     # 72.5 at 0.8 mm (study, M4)
    assert 0.2 < a["outlet_rise_K"] < 0.6
    assert {o["ref"] for o in a["obstacles"]} >= {"C1", "L2", "L3"}
    for f in ("case.json", "results.json", "voxel.npz", "grid.vtr", "air.npz"):
        assert (d / f).exists()
    c = open_case(P.output_dir(proj), "air")
    assert isinstance(c, VoxelCase) and c.has_air()
    blob = c.surface3d(field="h")
    head = json.loads(blob[4:4 + struct.unpack("<I", blob[:4])[0]])
    assert head["voxel_air"] and head["forced"] and head["T_max"] > 10
    for plane in ("along", "across", "level"):
        for field in ("T", "speed"):
            blob = c.air_payload(plane, None, field)
            assert isinstance(blob, bytes) and len(blob) > 1000
