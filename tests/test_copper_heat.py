"""The loss of the project's currents as heat (kitherm/current/heat.py): both
thermal methods against the exact answer on a copper strip, runaway, vias,
the coupling study, regions, and the FR4's in-plane conductivity.

The voxel runs use the C++ kernel shim (no GPU)."""
import json
import shutil

import numpy as np
import pytest

pytest.importorskip("scipy")

from _need import needs_gmsh  # noqa: E402
from kitherm import project as P  # noqa: E402
from kitherm.current import heat  # noqa: E402
from kt_project import make_project  # noqa: E402

needs_cxx = pytest.mark.skipif(shutil.which("g++") is None, reason="needs a C++ compiler for the kernel shim")
METHODS = [pytest.param("mesh", marks=needs_gmsh), pytest.param("voxel", marks=[needs_gmsh, needs_cxx])]
LENGTH, WIDTH, CU, CORE = 40.0, 6.0, 0.035, 1.53          # mm
K_CU, K_FR4, PLATE = 398.0, 0.3, 25.0
quiet = lambda m: None  # noqa: E731


def rect(x0, y0, x1, y1):
    return f"(pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1}))"


def zone(net, layer, *box):
    return (f'(zone (net "{net}") (layer "{layer}") (hatch edge 0.5) (connect_pads yes (clearance 0.2)) (min_thickness 0.2)'
            f' (fill yes) (polygon {rect(*box)}) (filled_polygon (layer "{layer}") {rect(*box)}))\n')


def part(ref, x, net="N", w=1.0):
    return (f'(footprint "Lib:P" (layer "F.Cu") (at {x} {WIDTH / 2}) (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))'
            f' (pad "1" smd rect (at 0 0) (size {w} {WIDTH}) (layers "F.Cu") (net "{net}")))\n')


def strip(folder, amps, vias=False, **extra):
    """A board covered with copper on both sides: net N on top, a cold plate
    at 25 C under GND. The current runs from J1 at one end to J2 at the other;
    with vias, through ten of them to the bottom and back up through ten."""
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / "strip.kicad_pcb"
    holes = [(x, y) for x in (12.0, 28.0) for y in np.arange(0.5, WIDTH, 1.0).tolist()] if vias else []
    copper = ([zone("N", "F.Cu", 0, 0, 13, WIDTH), zone("N", "F.Cu", 27, 0, LENGTH, WIDTH), zone("N", "B.Cu", 0, 0, LENGTH, WIDTH)]
              if vias else [zone("N", "F.Cu", 0, 0, LENGTH, WIDTH), zone("GND", "B.Cu", 0, 0, LENGTH, WIDTH)])
    f.write_text(
        '(kicad_pcb (version 20260206) (generator "test") (general (thickness 1.6))\n'
        '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user) (35 "F.Fab" user))\n'
        f'(setup (stackup (layer "F.Cu" (type "copper") (thickness {CU})) (layer "core" (type "core") (thickness {CORE}))'
        f' (layer "B.Cu" (type "copper") (thickness {CU}))))\n'
        + part("J1", 0.5) + part("J2", LENGTH - 0.5)
        + f'(gr_rect (start 0 0) (end {LENGTH} {WIDTH}) (stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts"))\n'
        + "".join(f'(via (at {x} {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "N"))\n' for x, y in holes)
        + "".join(copper) + ")\n")
    p = P.default_project(f)
    p["_path"] = str(folder / "strip.thermal.json")
    p["geometry"].update(copper_source="builtin", solder_mask="none")
    p["mesh"].update(fine=0.5, copper=0.8, max=2.0, copper_far=1.5, per_part=False)
    p["voxel"] = dict(cell_mm=0.5, dz_dielectric_mm=0.2)
    p["boundaries"] = [dict(name="plate", type="fixed", T=PLATE, surfaces=["bottom_cu", "bottom_bare"])]
    p["currents"] = [dict(net="N", kind="dc", pads=[dict(pad="J1.1", A=amps), dict(pad="J2.1", A="rest")])]
    p.update(extra)
    return p


def source(p, ref="J2", watts=1.0):
    s = P.new_source(P.load_board(p).footprint(ref), "custom", watts)
    s["body"].update(w=1.0, h=WIDTH, cx=0.0, cy=0.0, t=1.0, k=20.0)
    s.update(contact="pads", attach={"t": 0.05, "k": 58.0})
    return s


def solve(p, method, case="c", log=quiet):
    p["method"] = method
    assert P.validate(p) == []
    if method == "voxel":
        from kitherm.voxel.solve import run
        return run(p, case, log=log, solver="shim")[1]
    from kitherm import elmer, model, results
    out = P.output_dir(p) / "model.json"
    if not out.exists() or json.loads(out.read_text())["hash"] != model.geometry_hash(p, P.board_path(p)):
        model.build(p, log=quiet)
    elmer.solve(p, case, log=log)
    return results.open_case(P.output_dir(p), case).analyse()


def exact(amps, n=2000):
    """The strip's hottest temperature and loss: heat along the copper, down
    through the core, resistance rising with temperature (1D, both ends
    insulated, no loss under the soldered pads)."""
    dx = LENGTH / n
    x = (np.arange(n) + 0.5) * dx
    on = (x > 1.0) & (x < LENGTH - 1.0)
    q = 1.724e-5 * (amps / WIDTH) ** 2 / CU * on                          # W/mm2 at 20 C
    down = K_FR4 * 1e-3 / CORE
    along = K_CU * 1e-3 * CU / dx ** 2
    A = np.diag(np.full(n, 2 * along) + down - q * 3.93e-3)
    A[0, 0] -= along
    A[-1, -1] -= along
    i = np.arange(n - 1)
    A[i, i + 1] = A[i + 1, i] = -along
    T = np.linalg.solve(A, q * (1 - 20 * 3.93e-3) + down * PLATE)
    return T.max(), float((q * (1 + 3.93e-3 * (T - 20))).sum() * dx * WIDTH)


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("amps", [15, 40])
def test_strip_against_the_exact_answer(tmp_path, method, amps):
    r = solve(strip(tmp_path, amps), method)
    T, W = exact(amps)
    assert r["T_max_C"] - PLATE == pytest.approx(T - PLATE, rel=0.015)
    assert r["copper"]["loss_W"] == pytest.approx(W, rel=0.01)
    assert r["power_in_W"] == pytest.approx(r["copper"]["loss_W"]) and abs(r["energy_error_pct"]) < 1e-3 and not r["problems"]
    n = r["copper"]["nets"]["N"]
    assert n["loss_W"] == pytest.approx(W, rel=0.01) and n["T_max_C"] == pytest.approx(r["T_max_C"], abs=0.5)
    assert any("Current in copper adds" in x for x in r["notes"])


@pytest.mark.parametrize("method", METHODS)
def test_runaway_stops_and_leaves_no_results(tmp_path, method):
    p = strip(tmp_path, 75)
    with pytest.raises(heat.Runaway, match="no steady temperature"):
        solve(p, method)
    assert not (P.output_dir(p) / "c" / "results.json").exists() and not (P.output_dir(p) / "c" / "case.json").exists()


@pytest.mark.parametrize("method", METHODS)
def test_natural_convection_and_current_settle_together(tmp_path, method):
    air = [dict(name="air", type="convection", h_mode="natural", h=0.0, T=25.0, emissivity=0.9,
                surfaces=["top", "bottom_cu", "bottom_bare", "edges"])]
    r = solve(strip(tmp_path, 12, boundaries=air), method)
    assert r["T_max_C"] > 60 and abs(r["energy_error_pct"]) < 0.5
    assert r["copper"]["nets"]["N"]["loss_W"] == pytest.approx(r["copper"]["loss_W"], rel=0.004)


@needs_gmsh
@needs_cxx
def test_vias_and_both_methods(tmp_path):
    """The barrels' heat lands in the vias, and none is lost, in both models."""
    r = {m: solve(strip(tmp_path / m, 25, vias=True), m) for m in ("mesh", "voxel")}
    a, b = r["mesh"]["copper"], r["voxel"]["copper"]
    assert a["left_out_W"] == b["left_out_W"] == 0
    assert a["loss_W"] == pytest.approx(b["loss_W"], rel=0.01)
    n = a["nets"]["N"]
    assert len(n["vias"]) == 12 and sum(v["loss_W"] for v in n["vias"]) == pytest.approx(n["via_loss_W"])
    assert 0.02 < n["via_loss_W"] / n["loss_W"] < 0.5
    rise = [x["T_max_C"] - PLATE for x in r.values()]
    assert rise[0] == pytest.approx(rise[1], rel=0.04)


@needs_gmsh
@needs_cxx
def test_places_in_both_models(tmp_path):
    """The weights that spread the heat read back each source's own place."""
    from kitherm import elmer
    from kitherm.mesh_io import load_npz
    from kitherm.voxel import raster
    p = strip(tmp_path, 1, vias=True)
    solve(p, "mesh")
    case = P.output_dir(p) / "c"
    info = json.loads((case / "model.json").read_text())
    r = raster.build(p, h=0.5e-3, log=quiet)
    g = r.model.grid
    X = np.asarray(load_npz(case / "mesh" / "mesh.npz")["X"])
    Z, Y, Xc = np.meshgrid(g.zc, g.yc, g.xc, indexing="ij")
    for locate, xyz, near in ((heat.in_mesh(case, info), X, (0.02, 0.02, 0.02)),
                              (heat.in_grid(r), np.stack([Xc, Y, Z], -1).reshape(-1, 3) * 1e3, (0.26, 0.26, 0.11))):
        c = heat.CopperHeat(p, quiet).place(locate)
        (_, net, _, _), (A, inside) = c.nets[0], c.at[0]
        assert inside.all() and np.allclose(A.sum(axis=1), 1)
        at = A @ xyz
        nt = len(net.tri)
        want = net.xy[net.tri].mean(axis=1) - (LENGTH / 2, -WIDTH / 2)
        assert np.abs(at[:nt, :2] - want).max(0) == pytest.approx([0, 0], abs=near[0])
        z = np.where(net.tri_layer == 0, 1.6 - CU / 2, CU / 2)
        assert np.abs(at[:nt, 2] - z).max() < near[2]
        assert np.abs(at[nt:] - [(b.x - LENGTH / 2, b.y + WIDTH / 2, 0.8) for b in net.barrels]).max() < 0.26
        c.step(None)
        assert c.load.sum() == pytest.approx(c.data["loss_W"], rel=1e-12)
    assert elmer.node_temperatures(case).shape == (len(X),)


@needs_gmsh
def test_copper_outside_the_region_is_left_out(tmp_path):
    p = strip(tmp_path, 20)
    whole = solve(p, "mesh", "whole")["copper"]
    p["geometry"]["region"] = [0, 0, LENGTH / 2, WIDTH]
    lines = []
    half = solve(p, "mesh", "half", log=lines.append)
    c = half["copper"]
    assert c["left_out_W"] == pytest.approx(c["loss_W"], rel=0.05) and c["loss_W"] == pytest.approx(whole["loss_W"] / 2, rel=0.05)
    assert abs(half["energy_error_pct"]) < 1e-3
    assert any("outside the simulated region" in n for n in half["notes"]) and any("outside the model" in x for x in lines)


@pytest.mark.parametrize("method", METHODS)
def test_coupling_keeps_the_copper_loss(tmp_path, method, monkeypatch):
    """What-if at the case's own powers gives the case back; the parts'
    resistances are those without a current."""
    from kitherm import analysis
    monkeypatch.setenv("KITHERM_VOXEL_BACKEND", "shim")
    p = strip(tmp_path, 25)
    p["sources"] = [source(p, "J1", 0.5), source(p, "J2", 0.3)]
    on = solve(p, method, "on")
    cp = analysis.coupling(p, "on", log=quiet)
    assert cp["check"]["max_diff_K"] < 0.01
    net = analysis.network(p, "on", log=quiet)
    off = dict(p, currents=[])
    solve(off, method, "off")
    assert analysis.coupling(off, "off", log=quiet)["theta"]["J1"]["J1"] == pytest.approx(cp["theta"]["J1"]["J1"], rel=1e-4)
    plain = analysis.network(off, "off", log=quiet)
    assert net["sources"]["J1"]["elements"]["R_ja"] == pytest.approx(plain["sources"]["J1"]["elements"]["R_ja"], rel=1e-4)
    assert on["copper"]["loss_W"] > 0.5
    if method == "mesh":                      # one solve per source instead of one factorisation
        monkeypatch.setenv("KT_CPL_BATCH", "0")
        again = analysis.coupling(p, "on", log=quiet)
        assert again["check"]["max_diff_K"] < 0.01
        assert again["theta"]["J1"]["J2"] == pytest.approx(cp["theta"]["J1"]["J2"], rel=1e-4)


def test_elmer_is_refused(tmp_path):
    from kitherm import elmer
    with pytest.raises(RuntimeError, match="SPARTA solver only"):
        elmer.solve(strip(tmp_path, 1), "c", log=quiet, engine="elmer")


@needs_gmsh
def test_forced_air_follows_the_loss(tmp_path):
    """The board and air loop, with the loss from each round's temperatures."""
    from kitherm import airbox, results
    pp = make_project(tmp_path, airflow=True)
    bf = tmp_path / "smoke.kicad_pcb"
    bf.write_text(bf.read_text().replace('(size 9 2) (layers "F.Cu"))', '(size 9 2) (layers "F.Cu") (net "GND"))')
                  .replace("(size 9 2)", "(size 2 2)"))
    p = P.load(pp)
    p["currents"] = [dict(net="GND", kind="dc", pads=[dict(pad="Q1.1", A=40), dict(pad="Q1.2", A="rest")])]
    airbox.run_board_loop(p, "fan", log=quiet)
    r = results.open_case(P.output_dir(p), "fan").analyse()
    c = r["copper"]
    assert c["passes"] > 2 and abs(r["energy_error_pct"]) < 0.5
    assert r["power_in_W"] == pytest.approx(1.0 + c["loss_W"])
    n = c["nets"]["GND"]
    assert n["T_max_C"] > 40 and n["loss_W"] == pytest.approx(c["loss_W"], rel=0.01)
    # the saved h gives the same board back
    fr = airbox.run_frozen(dict(p, airflow=dict(p["airflow"], method="frozen", frozen_case="fan")), "saved", log=quiet)
    assert fr["sources"]["Q1"] == pytest.approx(r["sources"][0]["T_max_C"], abs=0.5) and abs(fr["energy_error_pct"]) < 0.5


@needs_gmsh
@needs_cxx
def test_forced_air_on_the_voxel_grid(tmp_path):
    air = {"enabled": True, "method": "simulation", "speed_m_s": 2.0, "inlet": "-x", "turbulence": "lvel"}
    p = strip(tmp_path, 20, airflow=air, boundaries=[dict(name="air", type="convection", h=10.0, T=25.0, emissivity=0.0,
                                                          surfaces=["top", "bottom_cu", "bottom_bare", "edges"])])
    p["voxel"].update(air_cell_mm=4.0, air_dz_part_mm=1.0)
    p["sources"] = [source(p, "J1", 0.05)]
    r = solve(p, "voxel")
    c = r["copper"]
    assert r["airflow"]["status"] == "settled" and abs(r["energy_error_pct"]) < 0.1
    assert r["power_in_W"] == pytest.approx(0.05 + c["loss_W"], rel=1e-6)
    assert c["nets"]["N"]["T_max_C"] == pytest.approx(r["T_max_C"], rel=0.02) and r["T_max_C"] > 30
    assert c["nets"]["N"]["loss_W"] == pytest.approx(c["loss_W"], rel=0.004)


# ------------------------------------------------------------ FR4 along the board

def test_dielectric_k():
    m = dict(dielectric_k={"a": 0.3, "b": 0.4}, dielectric_k_inplane={"b": 0.8})
    assert P.dielectric_k(m, "a") == (0.3, 0.3) and P.dielectric_k(m, "b") == (0.8, 0.4)
    assert P.dielectric_k(m) == pytest.approx((0.55, 0.35)) and P.dielectric_k({}, "x") == (0.3, 0.3) == P.dielectric_k({})


@needs_gmsh
@needs_cxx
def test_in_plane_k_in_both_methods(tmp_path):
    """A part on one end of a bare board: with twice the in-plane k both
    methods cool down by the same share; the default leaves k as it was."""
    from kitherm.voxel import raster
    drop = {}
    for method in ("mesh", "voxel"):
        T = []
        for kxy in (None, 0.9):
            p = strip(tmp_path / f"{method}{kxy}", 1, currents=[])
            p["materials"]["copper_k"] = 1.0
            if kxy:
                p["materials"]["dielectric_k_inplane"] = {"core": kxy}
            p["sources"] = [source(p, "J1", 0.2)]
            p["boundaries"] = [dict(name="air", type="convection", h=10.0, T=25.0, emissivity=0.0,
                                    surfaces=["top", "bottom_cu", "bottom_bare", "edges"])]
            T.append(solve(p, method)["T_max_C"] - 25)
        drop[method] = T[1] / T[0]
    assert drop["mesh"] == pytest.approx(drop["voxel"], rel=0.02) and drop["mesh"] < 0.8
    m = raster.build(p, h=0.5e-3, log=quiet).model
    k = m.grid.shape[0] // 2 - 2
    assert m.kx[k].max() == m.ky[k].max() == 0.9 and m.kz[k].max() == 0.3


@needs_gmsh
def test_another_copper_thickness_in_the_same_process(tmp_path):
    """The electrical meshes are kept between solves, but not when a sweep
    changes a layer's thickness."""
    p = strip(tmp_path, 10)
    thin = heat.CopperHeat(p, quiet).nets[0][1].thick.max()
    p["geometry"]["layer_thickness"] = {"F.Cu": 2 * CU}
    assert heat.CopperHeat(p, quiet).nets[0][1].thick.max() == pytest.approx(2 * thin)


def lone_track(folder, width=0.7, amps=4.0):
    """A bare track of net N across a 30 x 20 mm board, on a cold plate."""
    p = strip(folder, amps)
    f = folder / "strip.kicad_pcb"
    zones = f.read_text().index("(zone ")
    s = f.read_text()[:zones].replace(f"(end {LENGTH} {WIDTH})", "(end 30 20)").replace(f"(size 1.0 {WIDTH})", f"(size 1.0 {width})")
    s = s.replace(f"(at {LENGTH - 0.5} {WIDTH / 2})", "(at 29.5 10)").replace(f"(at 0.5 {WIDTH / 2})", "(at 0.5 10)")
    f.write_text(s + f'(segment (start 0.5 10) (end 29.5 10) (width {width}) (layer "F.Cu") (net "N"))\n)\n')
    p["mesh"] = dict(p["mesh"], fine=0.1, copper=0.5, max=2.0)
    p["voxel"] = dict(cell_mm=0.1, dz_dielectric_mm=0.1)
    return p


def slab_resistance(width, k, thick):
    """K per W/mm of an isothermal strip on a slab over a cold plate, no
    heat out of the top: half a stripline (conformal map, exact)."""
    from scipy.special import ellipk
    m = np.tanh(np.pi * width / (4 * thick)) ** 2
    return ellipk(1 - m) / (2 * k * 1e-3 * ellipk(m))


@pytest.mark.parametrize("method", METHODS)
def test_lone_track_against_the_exact_answer(tmp_path, method):
    """The laminate under the edges of a narrow track carries most of its
    rise: without finer elements there the mesh method read this one 40 % low.
    What is left (linear elements at the edge's singularity) is on the low side."""
    r = solve(lone_track(tmp_path / "b"), method)
    R = slab_resistance(0.7, K_FR4, CORE)
    q = 1.724e-5 * 4.0 ** 2 / (0.7 * CU)                    # W/mm at 20 C
    rise = q * R * (1 + 3.93e-3 * (PLATE - 20)) / (1 - 3.93e-3 * q * R)
    assert r["copper"]["T_max_C"] - PLATE == pytest.approx(rise, rel=0.13 if method == "mesh" else 0.06)


@needs_gmsh
def test_track_edges_and_the_mesh_fingerprint(tmp_path):
    """Only the nets decide the finer mesh, not the amps; without a current
    on a track a project keeps its mesh."""
    from kitherm import model
    p = lone_track(tmp_path / "b")
    f = P.board_path(p)
    first = model.geometry_hash(p, f)
    p["currents"][0]["pads"][0]["A"] = 9
    assert model.geometry_hash(p, f) == first
    off = dict(p, mesh=dict(p["mesh"], track_edges=False))
    none = dict(p, currents=[])
    assert len({first, model.geometry_hash(off, f), model.geometry_hash(none, f)}) == 3
    plain = strip(tmp_path / "zone", 5.0)                   # copper areas only
    z = P.board_path(plain)
    assert model.geometry_hash(plain, z) == model.geometry_hash(dict(plain, currents=[]), z)
    fine, coarse = (model.build(q, log=quiet)["elements"] for q in (p, off))
    assert fine > 2 * coarse


@needs_gmsh
def test_adaptive_mesh_without_heat_sources(tmp_path):
    """The copper's temperature is followed when current is the only heat."""
    from kitherm import adapt
    p = lone_track(tmp_path / "b")
    P.save(p, p["_path"])
    history = adapt.run(p, passes=1, log=quiet)
    assert [list(row["T_max"]) for row in history] == [["copper"], ["copper"]]
    assert history[1]["change_K"] >= 0
