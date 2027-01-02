"""Boundary conditions, solder mask and interface layers on the voxel grid
(phase 3 of the voxel plan): the same boundary parts as the mesh method
(elmer.bc_parts), an analytic series check, and the buck board with a cold
plate, interface layers, a heat flux and a cropped region.

The board cases run the GPU kernels through the C++ shim on a coarse 1 mm
grid; case_studies/voxel_bc compares them with the mesh method at the
default grid.
"""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
ROOT = Path(__file__).resolve().parents[1]
needs_cxx = pytest.mark.skipif(shutil.which("g++") is None, reason="needs a C++ compiler for the kernel shim")
ALL = ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges", "sources_top", "sources_sides"]
TOP = ["top_cu", "top_bare", "edges", "sources_top", "sources_sides"]
NATURAL = {"name": "Natural", "type": "convection", "h_mode": "natural", "h": 10, "emissivity": 0.9}
GREASE = {"name": "thermal grease", "t": 0.05, "k": 3}


def _project(tmp_path, boundaries=None, geometry=None, materials=None):
    from kitherm import project as P
    src = ROOT / "examples" / "buck_dcdc"
    shutil.copytree(src, tmp_path / "buck", ignore=shutil.ignore_patterns("thermal_sim"))
    pp = tmp_path / "buck" / "buck_dcdc.thermal.json"
    d = json.loads(pp.read_text())
    d.update(method="voxel", voxel={"cell_mm": 1.0, "dz_part_mm": 0.5})
    d["geometry"]["copper_source"] = "builtin"
    # These cases test fixed grids, independent of the example's grid check.
    d.setdefault("solver", {}).setdefault("adapt", {})["enabled"] = False
    d["geometry"].update(geometry or {})
    d["materials"].update(materials or {})
    if boundaries is not None:
        d["boundaries"] = boundaries
    pp.write_text(json.dumps(d))
    return P.load(pp)


def _solve(proj):
    from kitherm.voxel.solve import results, solve_project
    res, r, theta, recs, prts = solve_project(proj, solver="shim", log=lambda *a: None)
    return results(proj, "t", res, r, theta, recs, prts), prts


def test_series_interface_and_flux_analytic():
    """A 1 mm slab (k 2): 3000 W/m2 into its top, its bottom on a fixed
    temperature through an interface R'' (as project.effective_bc makes it:
    convection with h = 1 / R''). Top face = q (R'' + t / k), exactly."""
    from kitherm.voxel.fv import Model, assemble, boundary_faces, energy_balance
    from kitherm.voxel.grid import Grid
    from kitherm.voxel.linalg import direct_solve
    from kitherm.voxel.solve import face_theta
    from kitherm import project as P
    g = Grid(np.linspace(0, 3e-3, 4), np.linspace(0, 2e-3, 3), np.linspace(0, 1e-3, 11))
    k = np.full(g.shape, 2.0)
    m = Model(g, k, k.copy(), k.copy(), np.zeros(g.shape))
    f = boundary_faces(m)
    bc = P.effective_bc({"name": "plate", "type": "fixed", "T": 25, "surfaces": [],
                         "interface": [GREASE, {"name": "gap pad", "t": 0.5, "k": 3}], "contact_h": 5000})
    R = 0.05e-3 / 3 + 0.5e-3 / 3 + 1 / 5000
    assert bc["type"] == "convection" and bc["via_interface"] and abs(bc["R_interface"] - R) < 1e-12
    q = 3000.0
    op, b, recs = assemble(m, [(f["+z"], "flux", {"q": q, "name": "heater"}),
                               (f["-z"], "conv", {"h": bc["h"], "theta": 0.0, "name": "plate"})])
    theta, _ = direct_solve(op, b)
    top = theta.reshape(g.shape)[-1].ravel()[0] + q * (g.dz[-1] / 2) / 2.0
    assert abs(top - q * (R + 1e-3 / 2.0)) < 1e-9 * q
    p = recs[1][2]
    tf = face_theta(f["-z"], theta, p)
    assert np.allclose(tf, q * R)                       # the board's bottom face sits q R'' above the plate
    eb = energy_balance(m, recs, theta)
    assert abs(eb["error"]) < 1e-12


def test_voxel_uses_the_mesh_methods_boundary_parts(tmp_path):
    """Mask split, interface layers and masked: none come from elmer.bc_parts,
    so the parts (type, h, R'') match the mesh method's for the same groups."""
    from kitherm import elmer, mask as M
    from kitherm.voxel import raster as RA, surfaces as SU
    plate = {"name": "Cold plate", "type": "fixed", "T": 25, "surfaces": ["bottom_cu", "bottom_bare"],
             "interface": [GREASE]}
    proj = _project(tmp_path, [plate, dict(NATURAL, surfaces=TOP)])
    r = RA.build(proj, h=1e-3, dz_diel=0.2e-3, dz_body=0.5e-3, log=lambda *a: None)
    groups = SU.classify(r)
    groups, split, op = SU.split_mask(groups, proj, r.frame, log=lambda *a: None)
    assert split.get("bottom_cu") == "bottom_cu_open"
    prts = SU.parts(proj, groups, split, op, SU.board_info(r, proj))
    ref = elmer.bc_parts(proj, {g: i + 1 for i, g in enumerate(sorted(groups))}, split, op, log=lambda *a: None,
                         info=SU.board_info(r, proj))
    assert [(p["name"], p.get("part"), p["type"], round(p.get("h") or 0, 6)) for p in prts] == \
           [(p["name"], p.get("part"), p["type"], round(p.get("h") or 0, 6)) for p in ref]
    masked = next(p for p in prts if p["name"] == "Cold plate" and p.get("part") == "masked")
    rm = M.mask_resistance(proj, "B", op)
    assert abs(masked["R_interface"] - (0.05e-3 / 3 + rm)) < 1e-12
    exposed = next(p for p in prts if p["name"] == "Cold plate" and p.get("part") == "exposed")
    assert abs(exposed["R_interface"] - 0.05e-3 / 3) < 1e-12 and "bottom_cu_open" in exposed["groups"]
    # masked: none -> the masked faces are not in any part (insulated)
    proj2 = _project(tmp_path / "b", [dict(plate, masked="none"), dict(NATURAL, surfaces=TOP)])
    prts2 = SU.parts(proj2, groups, split, op, SU.board_info(r, proj2))
    plate2 = [g for p in prts2 if p["name"] == "Cold plate" for g in p["groups"]]
    assert "bottom_cu" not in plate2 and "bottom_cu_open" in plate2


@pytest.mark.slow
@needs_cxx
def test_cold_plate_interfaces_on_the_buck(tmp_path):
    """Cold plate under the buck: each interface layer adds its resistance
    (Q2 rises in order), masked faces insulated is hotter still, every case
    balances, and the mask off (no mask resistance) is the coolest."""
    plate = {"name": "Cold plate", "type": "fixed", "T": 25, "surfaces": ["bottom_cu", "bottom_bare"]}
    nat = dict(NATURAL, surfaces=TOP)
    cases = {
        "nomask": ([plate, nat], {"solder_mask": "none"}),
        "plain": ([plate, nat], None),
        "grease": ([dict(plate, interface=[GREASE]), nat], None),
        "gap": ([dict(plate, interface=[{"name": "gap pad", "t": 0.5, "k": 3}]), nat], None),
        "insulated": ([dict(plate, interface=[GREASE], masked="none"), nat], None),
    }
    q2 = {}
    for name, (bcs, geo) in cases.items():
        res, prts = _solve(_project(tmp_path / name, bcs, geo))
        assert abs(res["energy_error_pct"]) < 0.1, name
        q2[name] = next(s["T_max_C"] for s in res["sources"] if s["ref"] == "Q2")
        bp = next(b for b in res["boundaries"] if b["name"] == "Cold plate")
        assert bp["heat_out_W"] > 0.8 * res["power_in_W"], name     # most of the heat goes to the plate
        if name != "nomask":
            assert {"exposed", "masked"} <= set(bp["parts"]) or name == "insulated", (name, bp["parts"])
    assert q2["nomask"] < q2["plain"] < q2["grease"] < q2["gap"], q2
    assert q2["insulated"] > q2["grease"], q2
    assert 25 < q2["nomask"] < 60, q2


@pytest.mark.slow
@needs_cxx
def test_heat_flux_and_part_top_h(tmp_path):
    """A heat flux into the bottom faces adds q A to the heat in; a high h on
    Q2's top alone cools Q2 most."""
    tops_but_q2 = ["top_cu", "top_bare", "bottom_cu", "bottom_bare", "edges", "src_Q1_top", "src_L4_top", "src_U1_top",
                   "sources_sides"]
    base, _ = _solve(_project(tmp_path / "a", [dict(NATURAL, surfaces=ALL)]))
    top, _ = _solve(_project(tmp_path / "b", [dict(NATURAL, surfaces=tops_but_q2),
                                               {"name": "Q2 top", "type": "convection", "h": 500, "emissivity": 0,
                                                "surfaces": ["src_Q2_top"]}]))
    t0 = {s["ref"]: s["T_max_C"] for s in base["sources"]}
    t1 = {s["ref"]: s["T_max_C"] for s in top["sources"]}
    assert t1["Q2"] < t0["Q2"] - 5 and max(t0[r] - t1[r] for r in t0) == t0["Q2"] - t1["Q2"]
    fl, _ = _solve(_project(tmp_path / "c", [dict(NATURAL, surfaces=TOP),
                                              {"name": "Heater", "type": "flux", "q": 500, "surfaces": ["bottom_cu", "bottom_bare"]}]))
    area = sum(fl["surfaces"][g]["area_mm2"] for g in fl["surfaces"] if g.startswith("bottom_")) * 1e-6
    assert abs(fl["power_in_W"] - (3.5 + 500 * area)) < 1e-6 * fl["power_in_W"]
    assert abs(fl["energy_error_pct"]) < 0.1
    heater = next(b for b in fl["boundaries"] if b["name"] == "Heater")
    assert abs(heater["heat_out_W"] + 500 * area) < 1e-6        # heat in: negative heat out


@pytest.mark.slow
@needs_cxx
def test_region_crop(tmp_path):
    """A rectangle around Q1, Q2 and L4: the grid covers it only, U1 (outside)
    is left out with its heat, the cut sides are board edges."""
    from kitherm import project as P
    proj = _project(tmp_path, [dict(NATURAL, surfaces=ALL)], {"region": [132.7, 104.9, 157.1, 124.4]})
    assert P.validate(proj) == []
    res, _ = _solve(proj)
    assert [d["ref"] for d in res["left_out"]] == ["U1"]
    assert {s["ref"] for s in res["sources"]} == {"Q1", "Q2", "L4"}
    assert abs(res["power_in_W"] - 3.0) < 1e-9 and abs(res["energy_error_pct"]) < 0.1
    whole, _ = _solve(_project(tmp_path / "w", [dict(NATURAL, surfaces=ALL)]))
    t = P.load_board(proj).thickness
    assert abs(res["surfaces"]["edges"]["area_mm2"] / (2 * (24.4 + 19.5) * t) - 1) < 0.05    # the cut sides
    assert res["cells"] < whole["cells"]


def test_mesh_air_keeps_cold_plates_behind_layers():
    """The mesh method's airflow replaces only convection boundaries: a cold plate behind interface
    layers or the mask (solved as convection, via_interface) keeps its faces (airbox.air_bcs)."""
    from kitherm import airbox
    bcs = [dict(name="plate", type="convection", via_interface=True, h=6e4, groups=["bottom_cu_open"]),
           dict(name="plate", type="fixed", groups=["bottom_cu"]),
           dict(name="air", type="convection", h=10, groups=["top_cu"])]
    assert [b["groups"] for b in airbox.air_bcs(bcs)] == [["top_cu"]]


@pytest.mark.slow
@needs_cxx
def test_cold_plate_with_airflow(tmp_path, monkeypatch):
    """Voxel air with a cold plate under the board (through grease) and a heater flux: the plate's faces
    get no air and do not radiate, the heat balances over air, radiation, plate and flux."""
    from kitherm.voxel.solve import run
    monkeypatch.setenv("KITHERM_VOXEL_BACKEND", "shim")
    from kitherm import project as P
    proj = _project(tmp_path, [{"name": "Cold plate", "type": "fixed", "T": 25, "surfaces": ["bottom_cu", "bottom_bare"],
                                "interface": [GREASE]},
                               dict(NATURAL, surfaces=["top_cu", "top_bare", "edges", "src_Q1_top", "src_Q2_top",
                                                       "src_L4_top", "sources_sides"]),
                               {"name": "Heater", "type": "flux", "q": 300, "surfaces": ["src_U1_top"]}])
    d = json.loads(Path(proj["_path"]).read_text())
    d["voxel"].update(air_cell_mm=3.0, air_dz_part_mm=0.5)
    d["airflow"] = {"enabled": True, "method": "simulation", "speed_m_s": 2.0, "inlet": "-x", "turbulence": "lvel",
                    "obstacles": {"enabled": False}}
    Path(proj["_path"]).write_text(json.dumps(d))
    proj = P.load(proj["_path"])
    assert P.validate(proj) == []
    _, res = run(proj, "air", log=lambda *a: None)
    assert res["airflow"]["status"] == "settled"
    assert abs(res["energy_error_pct"]) < 0.2, res["energy_error_pct"]
    b = {x["name"]: x for x in res["boundaries"]}
    assert b["Cold plate"]["type"] == "fixed" and b["Cold plate"]["heat_out_W"] > 0.8 * 3.5
    assert {"exposed", "masked"} <= set(b["Cold plate"]["parts"])
    assert b["Heater"]["heat_out_W"] < 0 and res["power_in_W"] > 3.5
    assert not set(b["air"]["groups"]) & set(b["Cold plate"]["groups"])
    t = {s["ref"]: s["T_max_C"] for s in res["sources"]}
    assert 25 < t["Q2"] < 60, t


def test_air_mask_only_on_solid_air_faces(tmp_path):
    """The solder mask's t/k goes in series only on faces between a solid cell and air, never between
    two solid cells (a group such as top_bare holds +z faces, copper walls and hole walls together)."""
    from kitherm import project as P
    from kitherm.voxel import airdomain as AD
    proj = _project(tmp_path, [dict(NATURAL, surfaces=ALL)])
    d = json.loads(Path(proj["_path"]).read_text())
    d["voxel"].update(air_cell_mm=3.0, air_dz_part_mm=0.5)
    d["airflow"] = {"enabled": True, "method": "simulation", "speed_m_s": 2.0, "inlet": "-x", "obstacles": {"enabled": False}}
    Path(proj["_path"]).write_text(json.dumps(d))
    proj = P.load(proj["_path"])
    dom = AD.build(proj, h=3e-3, log=lambda *a: None, obstacles=False, dz_body=0.5e-3)
    assert {gn for gn, f, rm in dom["masked"]} >= {"top_bare", "top_cu"}
    assert any(f.dir == "mixed" for gn, f, rm in dom["masked"])
    g, solid = dom["grid"], dom["solid"]
    G0, _ = AD.conductances(g, dom["k"], [], dom["G_over"], solid)
    G1, n = AD.conductances(g, dom["k"], dom["masked"], dom["G_over"], solid)
    assert n > 0
    n_ch = 0
    for ax in range(3):
        ch = np.nonzero(~np.isclose(G0[ax], G1[ax], rtol=1e-12, atol=0))
        n_ch += len(ch[0])
        assert np.all(G1[ax][ch] < G0[ax][ch])
        a = 2 - ax                                     # array axis of x / y / z
        hi = list(ch); hi[a] = hi[a] + 1
        s_lo, s_hi = solid[ch], solid[tuple(hi)]
        assert np.all(s_lo != s_hi), f"axis {ax}: the mask on {int((s_lo == s_hi).sum())} solid-solid faces"
    # every masked face with a solid-air conductance changed once, nothing else (a copper layer's side wall
    # carries no in-plane conductance to air: its copper conducts through the sub-row G_over instead)
    n_open = 0
    for gn, f, rm in dom["masked"]:
        for ax, sel, idx in AD._face_index(f, g, ~solid):
            n_open += int((G0[ax][idx] > 0).sum())
    assert n_ch == n_open and n_open > 0.9 * n
