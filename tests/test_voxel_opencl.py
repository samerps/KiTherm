"""OpenCL translation and optional hardware checks.

Run the device checks with KITHERM_TEST_OPENCL=1 on a machine with the
voxel-opencl extra and a CPU OpenCL runtime or GPU OpenCL driver. Missing drivers then fail
the checks rather than silently skipping them.
"""
import os
import sys

import numpy as np
import pytest

from kitherm.voxel.opencl import translate
from kitherm.voxel.msl import MSL_ALL
from kitherm.voxel.msl_flow import MSL_FLOW


@pytest.mark.parametrize("source", [MSL_ALL, MSL_FLOW])
def test_translation_removes_metal_syntax(source):
    result = translate(source)
    assert "thread_position_in_grid" not in result
    assert "metal_stdlib" not in result
    assert "int&" not in result
    assert "__kernel void" in result and "get_global_id(0)" in result
    assert "__global" in result


def test_opencl_budget_uses_selected_device(monkeypatch):
    from kitherm import voxel
    from kitherm.voxel import autosize as a
    monkeypatch.setattr(voxel, "gpu_info", lambda: {
        "working_set_bytes": 8 * 2**30, "opencl_working_set_bytes": 2 * 2**30})
    default, _ = a.gpu_cells()
    selected, _ = a.gpu_cells({"voxel": {"backend": "opencl"}})
    assert selected == default / 4


def test_cpu_is_not_a_production_backend():
    from kitherm.voxel import unsupported
    assert any("backend 'cpu'" in e for e in unsupported({"voxel": {"backend": "cpu"}}))


def test_missing_opencl_dependency_explains_installation(monkeypatch):
    from kitherm.voxel.opencl import OpenCL
    monkeypatch.setitem(sys.modules, "pyopencl", None)
    with pytest.raises(RuntimeError, match="voxel-opencl extra and a CPU OpenCL runtime or GPU OpenCL driver"):
        OpenCL()


hardware = pytest.mark.skipif(os.environ.get("KITHERM_TEST_OPENCL") != "1",
                              reason="set KITHERM_TEST_OPENCL=1 to test an OpenCL device")


@hardware
def test_conduction_with_inactive_cells_matches_direct():
    from kitherm.voxel.fv import Operator
    from kitherm.voxel.linalg import direct_solve
    from kitherm.voxel.native import solve_refined_native
    rng = np.random.default_rng(42)
    shape = (9, 21, 25)
    active = np.ones(shape, bool)
    active[3:5, 6:10, 8:12] = False
    gx = rng.uniform(0.5, 2, (9, 21, 24)) * (active[:, :, 1:] & active[:, :, :-1])
    gy = rng.uniform(0.5, 2, (9, 20, 25)) * (active[:, 1:] & active[:, :-1])
    gz = rng.uniform(10, 100, (8, 21, 25)) * (active[1:] & active[:-1])
    boundary = np.zeros(shape)
    boundary[0] = boundary[-1] = 1
    op = Operator(gx, gy, gz, boundary, active)
    b = rng.standard_normal(shape) * active
    ref, _ = direct_solve(op, b)
    x, info = solve_refined_native(op, b, backend="opencl", tol=1e-10)
    assert info["backend"] == "opencl" and info["rel_residual"] < 1e-10
    assert np.max(np.abs(x - ref)) / np.max(np.abs(ref)) < 1e-8


@hardware
def test_channel_flow_matches_parabolic_profile():
    from kitherm.voxel.grid import Grid
    from kitherm.voxel.flowsolve import SteadyFlow
    from kitherm.voxel.native import backend
    height, speed = 2e-3, 0.02
    g = Grid(np.linspace(0, 16e-3, 41), np.linspace(0, 0.6e-3, 4), np.linspace(0, height, 17))
    flow = SteadyFlow(g, np.ones(g.shape, bool),
                      {"-x": "inlet", "+x": "outlet", "-z": "wall", "+z": "wall"},
                      speed, 1.6e-5, backend("opencl"))
    for i in range(1, 301):
        flow.iterate()
        if i in (5, 10, 20, 40, 80, 160):
            flow.set_tau()
    u, _, _ = flow.flow_np()
    ref = 1.5 * speed * (1 - (2 * g.zc / height - 1)**2)
    assert np.max(np.abs(u[:, 1, 30] - ref)) / ref.max() < 0.01
    for i in (5, 20, 35):
        assert abs(np.sum(u[:, 1, i] * g.dz) / (speed * height) - 1) < 1e-3


def _cl_device(kind, vendor, **kw):
    from types import SimpleNamespace
    return SimpleNamespace(type=kind, vendor=vendor, available=True, compiler_available=True, **kw)


def test_discover_cpu_and_gpu_despite_broken_platform():
    from types import SimpleNamespace
    from kitherm.voxel.opencl import devices
    cpu, gpu = _cl_device(2, "CPU"), _cl_device(4, "AMD")
    def broken():
        raise RuntimeError("no devices")
    cl = SimpleNamespace(device_type=SimpleNamespace(CPU=2, GPU=4), Error=RuntimeError,
                         get_platforms=lambda: [SimpleNamespace(get_devices=broken),
                            SimpleNamespace(get_devices=lambda: [cpu, gpu])])
    assert devices(cl) == [cpu, gpu]


def test_opencl_default_prioritizes_any_gpu(monkeypatch):
    from types import SimpleNamespace
    from kitherm.voxel.opencl import select_device
    monkeypatch.delenv("KITHERM_OPENCL_DEVICE", raising=False)
    cl = SimpleNamespace(device_type=SimpleNamespace(CPU=2, GPU=4))
    nv, cpu = _cl_device(4, "NVIDIA"), _cl_device(2, "CPU")
    assert select_device([nv, cpu], cl) == 0
    assert select_device([cpu, nv], cl) == 1
    for vendor in ("Intel", "AMD"):
        gpu = _cl_device(4, vendor)
        assert select_device([nv, cpu, gpu], cl) == 0
        assert select_device([cpu, gpu, nv], cl) == 1
        assert select_device([nv, cpu, gpu], cl, 1) == 1
    assert select_device([cpu], cl) == 0
    assert select_device([nv], cl) == 0
    with pytest.raises(ValueError):
        select_device([cpu], cl, 1)
    with pytest.raises(RuntimeError, match="no OpenCL CPU or GPU"):
        select_device([], cl)


def test_changing_opencl_device_creates_distinct_backend(monkeypatch):
    from kitherm.voxel import native
    monkeypatch.setattr(native, "_BACKENDS", {})
    monkeypatch.setattr(native, "OpenCLBackend", lambda device: object())
    cpu = native.backend("opencl", 1)
    gpu = native.backend("opencl", 0)
    assert cpu is not gpu
    assert native.backend("opencl", 1) is cpu
    monkeypatch.setenv("KITHERM_OPENCL_DEVICE", "1")
    assert native.backend("opencl") is cpu


def test_memory_budget_follows_explicit_opencl_device(monkeypatch):
    from kitherm import voxel
    from kitherm.voxel import autosize as a
    monkeypatch.setattr(voxel, "gpu_info", lambda: {
        "opencl_working_set_bytes": 8 * 2**30,
        "opencl_devices": [{"index": 0, "working_set_bytes": 8 * 2**30},
                           {"index": 1, "working_set_bytes": 32 * 2**30}]})
    automatic, _ = a.gpu_cells({"voxel": {"backend": "opencl"}})
    cpu, _ = a.gpu_cells({"voxel": {"backend": "opencl", "opencl_device": 1}})
    assert cpu == automatic * 4


@pytest.mark.parametrize("device", [True, -1, "bogus", 1.5])
def test_project_rejects_invalid_opencl_device(device):
    from kitherm.voxel import unsupported
    assert any("opencl_device" in e for e in unsupported({
        "voxel": {"backend": "opencl", "opencl_device": device}}))
