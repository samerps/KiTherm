"""The voxel method (kitherm/voxel): kernels, the solve on a real board, the case files and views.

GitHub's runners have no GPU, so the GPU kernels run here through the C++
shim (kitherm.voxel.msl_host, KITHERM_VOXEL_BACKEND=shim): the same MSL
source, compiled for the CPU. The Metal run itself is checked on a Mac
(kitherm/voxel/README.md).
"""
import json
import platform
import shutil
import struct
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
ROOT = Path(__file__).resolve().parents[1]
needs_cxx = pytest.mark.skipif(shutil.which("g++") is None, reason="needs a C++ compiler for the kernel shim")


def _random_operator(shape=(9, 37, 50), seed=1):
    from kitherm.voxel.fv import Operator
    rng = np.random.default_rng(seed)
    nz, ny, nx = shape
    Gx = rng.uniform(0.1, 10, (nz, ny, nx - 1))
    Gy = rng.uniform(0.1, 10, (nz, ny - 1, nx))
    Gz = rng.uniform(1, 1000, (nz - 1, ny, nx))          # stiff in z, as thin board layers are
    Gb = np.zeros(shape)
    Gb[-1] = rng.uniform(0.01, 0.1, (ny, nx))            # anchored on the top face
    act = np.ones(shape, bool)
    return Operator(Gx, Gy, Gz, Gb, act), rng.standard_normal(shape)


@needs_cxx
def test_native_solve_matches_direct():
    from kitherm.voxel import native
    from kitherm.voxel.linalg import direct_solve
    op, b = _random_operator()
    ref, _ = direct_solve(op, b)
    x, info = native.solve_refined_native(op, b, backend="shim", tol=1e-10, pre=2, post=2)
    assert info["backend"] == "shim"
    err = np.abs(x - ref)[op.active].max() / np.abs(ref[op.active]).max()
    assert err < 1e-8, err


@pytest.mark.skipif(platform.system() == "Darwin", reason="a Mac may have Metal")
def test_no_gpu_says_what_to_do():
    from kitherm.voxel import VoxelUnavailable, native
    with pytest.raises(VoxelUnavailable, match="mesh method"):
        native.backend("metal")


def _project(tmp_path, **over):
    from kitherm import project as P
    src = ROOT / "examples" / "buck_dcdc"
    shutil.copytree(src, tmp_path / "buck", ignore=shutil.ignore_patterns("thermal_sim"))
    pp = tmp_path / "buck" / "buck_dcdc.thermal.json"
    d = json.loads(pp.read_text())
    d.update(method="voxel", voxel={"cell_mm": 1.0, "dz_part_mm": 0.5})
    d["geometry"]["copper_source"] = "builtin"
    # Keep these method checks independent of the example's grid-check setting.
    d.setdefault("solver", {}).setdefault("adapt", {})["enabled"] = False
    d.update(over)
    pp.write_text(json.dumps(d))
    return P.load(pp)


def test_unsupported_features_are_refused(tmp_path):
    from kitherm import project as P
    air = {"enabled": True, "method": "simulation", "speed_m_s": 1.0, "inlet": "-x"}
    proj = _project(tmp_path, airflow=air)
    assert P.validate(proj) == []                       # the air is in the voxel method (kitherm.voxel.air)
    proj["solver"]["adapt"]["enabled"] = True
    assert any("does not refine the air yet" in e for e in P.validate(proj))
    proj = _project(tmp_path / "a", airflow=air, boundaries=[      # fixed + air: phase 3 (tests/test_voxel_bc.py)
        {"name": "plate", "type": "fixed", "T": 40.0, "surfaces": ["bottom_cu", "bottom_bare"]},
        {"name": "air", "type": "convection", "h": 10, "surfaces": ["top_cu", "top_bare"]}])
    assert P.validate(proj) == []
    proj = _project(tmp_path / "r", geometry=dict(json.loads((ROOT / "examples/buck_dcdc/buck_dcdc.thermal.json")
                                                             .read_text())["geometry"], region=[130, 100, 150, 120]))
    assert P.validate(proj) == []                       # a cropped region is on the voxel grid too
    proj = _project(tmp_path / "b", method="cubes")
    assert any("unknown method" in e for e in P.validate(proj))


@pytest.mark.slow
@needs_cxx
def test_buck_board_on_the_voxel_grid(tmp_path, monkeypatch):
    """The 4-layer buck DC-DC board, natural convection + radiation, on a coarse
    1 mm grid: energy balance, plausible part temperatures, the case files and
    the views the Results step asks for."""
    from kitherm import project as P
    from kitherm.results import open_case
    from kitherm.voxel.case import VoxelCase
    from kitherm.voxel.solve import run
    monkeypatch.setenv("KITHERM_VOXEL_BACKEND", "shim")
    proj = _project(tmp_path)
    assert P.validate(proj) == []
    d, res = run(proj, "vx", log=lambda *a: None)
    assert abs(res["energy_error_pct"]) < 0.1
    t = {s["ref"]: s["T_max_C"] for s in res["sources"]}
    assert set(t) == {"Q1", "Q2", "L4", "U1"}
    assert max(t, key=t.get) == "Q2" and 80 < t["Q2"] < 100            # 89-90 C at 0.2-0.5 mm cells
    assert res["method"] == "voxel" and res["surfaces"] and res["boundaries"][0]["heat_out_W"] > 3.4
    for f in ("case.json", "results.json", "voxel.npz", "grid.vtr"):
        assert (d / f).exists()
    c = open_case(P.output_dir(proj), "vx")
    assert isinstance(c, VoxelCase) and c.analyse()["T_max_C"] == res["T_max_C"]
    blob = c.surface3d()
    n = struct.unpack("<I", blob[:4])[0]
    head = json.loads(blob[4:4 + n])
    assert head["triangles"] > 1000 and abs(head["T_max"] - res["T_max_C"]) < 1.0
    assert json.loads(c.surface3d(field="h")[4:4 + struct.unpack("<I", c.surface3d(field="h")[:4])[0]])["field"] == "h"
    top = c.surface_view("top")
    assert len(top["xy"]) == 2 * len(top["T"])
    sec = c.slice_view("x", None)
    assert sec["polys"] and len(sec["polys"]) == len(sec["T"])
    p = c.probe([[c.cx, c.cy, 0.8], [c.cx + 500, c.cy, 0.8]])
    assert np.isfinite(p[0]) and np.isnan(p[1])
    T, z = c.probe_surface("top", [[c.cx, c.cy]])
    assert np.isfinite(T[0]) and z[0] > 1.5


def test_grid_view_and_via_conductivities(tmp_path):
    """The Grid step's data (kitherm.voxel.gridview) and the via k on the grid,
    which follows the mesh method: materials.via_k by drill first, plated
    component holes with pth_fill_k, else the area formula (via_model auto)."""
    import base64
    from kitherm.model import via_k_eff
    from kitherm.voxel import gridview
    proj = _project(tmp_path, voxel={"cell_mm": 1.0})
    G = gridview.describe(proj)
    st = G["stats"]
    assert st["cells"] == st["nx"] * st["ny"] * st["nz"] and 0 < st["active"] < st["cells"]
    assert len(G["xf"]) == st["nx"] + 1 and len(G["zf"]) == st["nz"] + 1
    assert [l["name"] for l in G["levels"] if l["type"] == "copper"] == ["B.Cu", "In2.Cu", "In1.Cu", "F.Cu"]
    assert {p["ref"] for p in G["parts"]} == {"Q1", "Q2", "L4", "U1"}
    top = next(l for l in G["levels"] if l["name"] == "F.Cu")
    pl = gridview.plane(proj, "z", top["k0"])
    a = np.frombuffer(base64.b64decode(pl["data"]), np.uint8).reshape(pl["rows"], pl["cols"])
    assert a.shape == (st["ny"], st["nx"]) and (a == 2).mean() > 0.3          # mostly copper on F.Cu
    q2 = next(p for p in G["parts"] if p["ref"] == "Q2")
    sec = gridview.plane(proj, "y", (q2["j"][0] + q2["j"][1]) // 2)
    s = np.frombuffer(base64.b64decode(sec["data"]), np.uint8).reshape(sec["rows"], sec["cols"])
    assert s.shape == (st["nz"], st["nx"]) and {1, 2, 3, 4, 5} <= set(np.unique(s).tolist())
    vt = {(r["drill"], r["pth"]): r for r in G["via_types"]}
    mat = proj["materials"]
    assert vt[(0.3, False)]["model"] == "area formula"
    assert abs(vt[(0.3, False)]["k"] - via_k_eff(0.3, mat["via_plating"], mat["copper_k"], mat.get("via_fill_k", 0))) < 1e-3
    # explicit k for 0.3 mm holes, and solder in the components' plated holes
    proj2 = _project(tmp_path / "b", voxel={"cell_mm": 1.0})
    proj2["materials"].update(via_k={"0.3": 200.0}, pth_fill_k=58.0)
    vt2 = {(r["drill"], r["pth"]): r for r in gridview.describe(proj2)["via_types"]}
    assert vt2[(0.3, False)]["k"] == 200.0 and vt2[(0.3, False)]["model"] == "materials.via_k"
    assert abs(vt2[(1.2, True)]["k"] - via_k_eff(1.2, mat["via_plating"], mat["copper_k"], 58.0)) < 1e-3
