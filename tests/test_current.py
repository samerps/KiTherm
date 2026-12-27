"""Current in the copper (kitherm/current): exact resistances, the currents in
the project file, `kitherm current`. A full 3D solve of a buck board net is
compared too (test_buck_nets_match_a_3d_solve)."""
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

from _need import gmsh_or_none, kicad_cli_ok, needs_gmsh  # noqa: E402
from kitherm import kicad  # noqa: E402
from kitherm.current import copper as C  # noqa: E402
from kitherm.current import run as R  # noqa: E402
from kitherm.current import sheet, spec  # noqa: E402
from kt_project import make_project  # noqa: E402

T_CU = 0.035
RHO = 1.724e-5            # ohm mm


def pad(number, x, y, w, h, angle=0.0, shape="rect", kind="smd", layers=("F.Cu",), drill=0.0, net="N"):
    return kicad.Pad(number, kind, shape, x, y, w, h, angle, list(layers), net, drill)


def board(pads, tracks=(), zones=(), vias=(), copper=("F.Cu", "B.Cu"), t=T_CU, gap=1.5):
    stack = []
    for c in copper:
        stack += [kicad.Layer(c, "copper", t), kicad.Layer(f"d {c}", "dielectric", gap)]
    fp = kicad.Footprint("Lib:X", "X1", "", "F.Cu", 0, 0, 0, list(pads))
    return kicad.Board(Path("x.kicad_pcb"), [[(-50, -50), (50, -50), (50, 50), (-50, 50)]], stack[:-1], [fp],
                       list(vias), list(zones), [], list(tracks))


def solve(b, currents, size=0.5, T=20.0, plating=0.025):
    """The net "N" of board b, amps by pad number; (Net, solution)."""
    gmsh = gmsh_or_none()
    terms = [spec.Terminal(f"X1.{n}", spec.find_pads(b, "N", f"X1.{n}")) for n in currents]
    z = b.layer_z()
    layers = [(sum(z[c]) / 2, z[c][1] - z[c][0]) for c in b.copper_layers()]
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        net = sheet.Net(gmsh, lambda g, h: (C.from_board(g, b, "N", h), set()), terms, C.barrels(b, "N"), layers, plating, size)
    finally:
        gmsh.finalize()
    return net, net.solve([list(currents.values())], T)[0]


@needs_gmsh
@pytest.mark.parametrize("width,length", [(0.2, 20.0), (1.0, 40.0)])
@pytest.mark.parametrize("angle", [0, 30, 45])
def test_straight_track(width, length, angle):
    """A track between two pads of its own width, at any angle: rho L / (w t)."""
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    pads = [pad(n, d * c, d * s, 1.0, width, -angle) for n, d in (("1", 0.0), ("2", length))]
    b = board(pads, tracks=[("F.Cu", "N", 0.0, 0.0, length * c, length * s, width)])
    _, r = solve(b, {"1": -2.0, "2": 2.0})
    want = RHO * (length - 1.0 + 2 * C.PAD_EDGE * T_CU) / (width * T_CU)
    assert r["V"][1] / 2.0 == pytest.approx(want, rel=0.005)
    assert r["loss_W"] == pytest.approx(4.0 * r["V"][1] / 2.0, rel=1e-6)       # I V = the heat in the copper


@needs_gmsh
def test_two_round_pads_on_a_plane():
    """Two discs of radius a, d apart, in a wide sheet: rho acosh(d / 2a) / (pi t).
    The contact is the pad less PAD_EDGE x t, so the pad is drawn that much larger."""
    d, a = 6.0, 0.5
    w = 2 * (a + C.PAD_EDGE * T_CU)
    plane = kicad.Poly("F.Cu", "N", kicad.circle_points(0, 0, 60, 256))
    b = board([pad("1", -d / 2, 0, w, w, shape="circle"), pad("2", d / 2, 0, w, w, shape="circle")],
              zones=[plane])
    _, r = solve(b, {"1": -1.0, "2": 1.0})
    assert r["V"][1] == pytest.approx(RHO * math.acosh(d / (2 * a)) / (math.pi * T_CU), rel=0.01)


@needs_gmsh
def test_via_barrel_between_two_layers():
    """Two pads right on a via, one on each side: the current crosses the
    barrel alone, pi (r^2 - (r - t)^2) of copper."""
    b = board([pad("1", 0, 0, 1, 1), pad("2", 0, 0, 1, 1, layers=("B.Cu",))], tracks=[("F.Cu", "N", 0, 0, 3, 0, 0.5),
              ("B.Cu", "N", 0, 0, 3, 0, 0.5)], vias=[kicad.Via(0, 0, 0.6, 0.3, "N")])
    _, r = solve(b, {"1": -1.0, "2": 1.0})
    want = RHO * (1.5 + T_CU) / (math.pi * (0.15 ** 2 - 0.125 ** 2))
    assert r["V"][1] == pytest.approx(want, rel=1e-6)
    assert r["via_W"] == pytest.approx(r["loss_W"], rel=1e-6)
    assert r["link_I"] == pytest.approx([-1.0]) or r["link_I"] == pytest.approx([1.0])


@needs_gmsh
def test_two_vias_halve_the_barrel_resistance():
    """Four layers: each via runs through its own lands on the inner two, and
    a second one beside it halves the resistance."""
    kw = dict(copper=("F.Cu", "In1.Cu", "In2.Cu", "B.Cu"), gap=0.4)
    pads = [pad("1", 0, 0, 2, 1), pad("2", 0, 0, 2, 1, layers=("B.Cu",))]
    tr = [("F.Cu", "N", 0, 0, 3, 0, 0.5), ("B.Cu", "N", 0, 0, 3, 0, 0.5)]
    _, r1 = solve(board(pads, tr, vias=[kicad.Via(-0.5, 0, 0.6, 0.3, "N")], **kw), {"1": -1.0, "2": 1.0})
    _, r2 = solve(board(pads, tr, vias=[kicad.Via(x, 0, 0.6, 0.3, "N") for x in (-0.5, 0.5)], **kw), {"1": -1.0, "2": 1.0})
    want = RHO * (3 * 0.4 + 3 * T_CU) / (math.pi * (0.15 ** 2 - 0.125 ** 2))
    assert r1["V"][1] == pytest.approx(want, rel=1e-4)
    assert r2["V"][1] == pytest.approx(want / 2, rel=1e-4)


@needs_gmsh
def test_a_through_hole_terminal_joins_the_layers():
    """The lead soldered into a plated hole brings the current to every layer:
    two tracks in parallel, no current in its barrel."""
    p1 = pad("1", 0, 0, 1.0, 1.0, kind="thru_hole", layers=("F.Cu", "B.Cu"), drill=0.6)
    p2 = pad("2", 20, 0, 1.0, 1.0, kind="thru_hole", layers=("F.Cu", "B.Cu"), drill=0.6)
    tr = [(c, "N", 0, 0, 20, 0, 1.0) for c in ("F.Cu", "B.Cu")]
    net, r = solve(board([p1, p2], tr), {"1": -1.0, "2": 1.0})
    assert r["V"][1] == pytest.approx(RHO * 19.0 / (2 * 1.0 * T_CU), rel=0.005)
    assert len(net.link_shape) == 0


@needs_gmsh
@pytest.mark.parametrize("plating", [0.001, 0.1])
def test_a_via_in_the_way_is_a_hole_with_a_plated_wall(plating):
    """A via in the middle of a wide track: a hole of radius a adds
    -2 pi a^2 beta rho / (w^2 t) to its resistance, beta = (q - 1) / (q + 1),
    where q is the wall's conductance past the hole over that of the copper
    the hole took away. (The solid copper disc it once was, beta = 1, always
    lowers it.)"""
    w, a, gap = 6.0, 0.3, 1.5
    pads = [pad("1", -8, 0, 1, w), pad("2", 8, 0, 1, w)]
    tr = [("F.Cu", "N", -8, 0, 8, 0, w)]
    _, plain = solve(board(pads, tr, gap=gap), {"1": -1.0, "2": 1.0}, size=0.2, plating=plating)
    _, holed = solve(board(pads, tr, vias=[kicad.Via(0, 0, 1.0, 2 * a, "N")], gap=gap), {"1": -1.0, "2": 1.0}, size=0.2,
                     plating=plating)
    high = T_CU + a * math.tanh((gap + T_CU) / (2 * a))
    q = plating * high / (a * T_CU)
    want = -2 * math.pi * a ** 2 * (q - 1) / (q + 1) * RHO / (w ** 2 * T_CU)
    assert holed["V"][1] - plain["V"][1] == pytest.approx(want, rel=0.1)


@needs_gmsh
def test_temperature_scales_the_resistance():
    b = board([pad("1", 0, 0, 1, 1), pad("2", 10, 0, 1, 1)], [("F.Cu", "N", 0, 0, 10, 0, 1.0)])
    _, cold = solve(b, {"1": -1.0, "2": 1.0})
    _, hot = solve(b, {"1": -1.0, "2": 1.0}, T=100.0)
    assert hot["loss_W"] / cold["loss_W"] == pytest.approx(1 + 3.93e-3 * 80, rel=1e-9)


@needs_gmsh
def test_pads_without_copper_between_them():
    b = board([pad("1", 0, 0, 1, 1), pad("2", 10, 0, 1, 1)], [("F.Cu", "N", 0, 0, 3, 0, 1.0), ("F.Cu", "N", 7, 0, 10, 0, 1.0)])
    with pytest.raises(sheet.NotConnected, match="X1.1 and X1.2"):
        solve(b, {"1": -1.0, "2": 1.0})


@needs_gmsh
@pytest.mark.parametrize("net,pads,ohm", [("SW", ("Q2.5", "L4.1"), 81.7e-6), ("VOUT", ("L4.2", "J2.2"), 370.2e-6)])
def test_buck_nets_match_a_3d_solve(net, pads, ohm):
    """The buck example's nets against Elmer (StatCurrentSolve, second-order
    tetrahedra) on KiCad 10's STEP export of each net, with its hollow plated
    barrels; the pads' faces, and J2's bore, held at a voltage."""
    from kitherm import project as P
    proj = P.load(ROOT / "examples" / "buck_dcdc" / "buck_dcdc.thermal.json")
    proj["geometry"]["copper_source"] = "builtin"
    proj["currents"] = [entry((pads[0], 10), (pads[1], "rest"), net=net)]
    r = R.run(proj, log=lambda m: None)["nets"][net]
    assert r["sets"]["dc"]["resistance_ohm"] == pytest.approx(ohm, rel=0.03)
    assert r["loss_W"] == pytest.approx(100 * ohm, rel=0.03)


@needs_gmsh
@pytest.mark.skipif(not kicad_cli_ok(), reason="kicad-cli not available")
def test_kicads_copper_agrees_with_the_board_file(tmp_path):
    """The buck's VOUT from kicad-cli and from the board file, J2's hole round
    and as a slot (whose length only KiCad's copper shows)."""
    from kitherm import project as P
    src = ROOT / "examples" / "buck_dcdc"
    pcb = (src / "buck_dcdc.kicad_pcb").read_text()
    a = pcb.index('(pad "2" thru_hole circle', pcb.index('"Reference" "J2"'))
    slot = pcb[:a] + pcb[a:].replace("thru_hole circle", "thru_hole oval", 1).replace(
        "(size 1.7 1.7)", "(size 1.7 2.4)", 1).replace("(drill 1.2)", "(drill oval 1.2 1.9)", 1)
    for name, text in (("round", pcb), ("slot", slot)):
        got = {}
        for source in ("kicad", "builtin"):
            d = tmp_path / name / source
            d.mkdir(parents=True)
            (d / "b.kicad_pcb").write_text(text)
            proj = json.loads((src / "buck_dcdc.thermal.json").read_text())
            proj.update(board="b.kicad_pcb", currents=[entry(("L4.2", 10), ("J2.2", "rest"), net="VOUT")])
            proj["geometry"]["copper_source"] = source
            (d / "b.thermal.json").write_text(json.dumps(proj))
            got[source] = R.run(P.load(d / "b.thermal.json"), log=print)["nets"]["VOUT"]
        assert got["kicad"]["source"] == "KiCad"
        ratio = got["kicad"]["loss_W"] / got["builtin"]["loss_W"]
        # (the board file's reader takes a slot for a round hole of its width: less rim for the lead to feed)
        assert abs(ratio - 1) < 0.01 if name == "round" else 0.95 < ratio < 0.99


# ------------------------------------------------------------ the project's currents

def entry(*pads, net="N", kind="dc", **kw):
    return dict(net=net, kind=kind, pads=[dict(pad=p, A=a) for p, a in pads], **kw)


def test_rest_and_sums():
    assert spec.amps(entry(("a", 3), ("b", "rest"), ("c", -1))) == [3, -2, -1]
    assert spec.amps(entry(("a", 0.1), ("b", 0.2), ("c", -0.3))) == [0.1, 0.2, -0.3]      # rounding is no error
    with pytest.raises(ValueError, match="add up to 1 A"):
        spec.amps(entry(("a", 3), ("b", -2)))
    with pytest.raises(ValueError, match="only one pad"):
        spec.amps(entry(("a", "rest"), ("b", "rest")))
    with pytest.raises(ValueError, match="number of amps"):
        spec.amps(entry(("a", "lots"), ("b", "rest")))


@pytest.mark.parametrize("bad,why", [
    (entry(("X1.1", 1), ("X1.2", "rest"), net="Z"), "no such net"),
    (entry(("X1.1", 1), ("X1.9", "rest")), "has no pad 9"),
    (entry(("X1.1", 1), ("U7.1", "rest")), "no such part"),
    (entry(("X1.1", 1), ("X1.3", "rest")), "not on net N"),
    (entry(("X1.1", 1), ("X1", "rest")), "name the same pad"),
    (entry(("X1.1", 1)), "at least two pads"),
    (entry(("X1.1", 0), ("X1.2", "rest")), "every current is zero"),
    (entry(("X1.1", 1), ("X1.2", "rest"), kind="ac"), "'dc' or 'ripple'"),
])
def test_validate_names_the_problem(bad, why):
    b = board([pad("1", 0, 0, 1, 1), pad("2", 5, 0, 1, 1), pad("3", 9, 0, 1, 1, net="M")])
    good = entry(("X1.1", 1), ("X1.2", "rest"), kind="ripple")
    assert spec.validate(dict(currents=[good]), b) == []
    errs = spec.validate(dict(currents=[good, bad]), b)
    assert any(why in e for e in errs), errs
    assert spec.validate(dict(currents=[good, dict(bad, enabled=False)]), b) == []


def test_dc_and_ripple_share_the_terminals():
    b = board([pad(n, x, 0, 1, 1) for n, x in (("1", 0), ("2", 5), ("3", 9))])
    p = dict(currents=[entry(("X1.1", 2), ("X1.2", "rest")), entry(("X1.3", 1), ("X1.2", "rest"), kind="ripple")])
    terms, sets = spec.by_net(p, b)["N"]
    assert [t.name for t in terms] == ["X1.1", "X1.2", "X1.3"]
    assert sets == dict(dc=[2, -2, 0], ripple=[0, -1, 1])


# ------------------------------------------------------------ the command

def cli(*args):
    # one Gmsh thread: with more, two runs can mesh the same copper a triangle or two
    # apart, and their losses then differ by about 1e-6
    return subprocess.run([sys.executable, "-m", "kitherm", *map(str, args)], cwd=ROOT, capture_output=True, text=True,
                          timeout=120, env=dict(os.environ, KT_THREADS="1"))


@needs_gmsh
def test_command(tmp_path):
    """Two pads on the test board's GND plane: set, solve, remove."""
    pp = make_project(tmp_path)
    bf = tmp_path / "smoke.kicad_pcb"
    bf.write_text(bf.read_text().replace('(size 9 2) (layers "F.Cu"))', '(size 9 2) (layers "F.Cu") (net "GND"))')
                  .replace("(size 9 2)", "(size 2 2)"))
    r = cli("current", pp)
    assert r.returncode == 1 and "no currents yet" in r.stderr
    r = cli("current", pp, "set", "GND", "Q1.1=10", "Q1.2=-9")
    assert r.returncode == 1 and "add up to" in r.stderr
    assert "currents" not in json.loads(pp.read_text())                 # nothing saved
    assert cli("current", pp, "set", "GND", "Q1.1=10", "Q1.2=rest").returncode == 0
    assert cli("current", pp, "set", "GND", "Q1.1=5", "Q1.2=rest", "--ripple").returncode == 0
    r = cli("current", pp, "--json")
    assert r.returncode == 0, r.stderr
    n = json.loads(r.stdout)["nets"]["GND"]
    dc, ac = n["sets"]["dc"], n["sets"]["ripple"]
    assert dc["resistance_ohm"] == pytest.approx(ac["resistance_ohm"], rel=1e-6)
    assert n["loss_W"] == pytest.approx(dc["loss_W"] + ac["loss_W"]) and ac["loss_W"] == pytest.approx(dc["loss_W"] / 4)
    assert dc["loss_W"] == pytest.approx(10 * dc["drop_V"], rel=1e-6)
    # 2mm pads with 6 mm of a 16 mm wide plane between them: between a 16 mm and a 2 mm wide strip
    assert RHO * 6 / (16 * T_CU) < dc["resistance_ohm"] < RHO * 6 / (2 * T_CU)
    hot = json.loads(cli("current", pp, "--json", "--temp", "100").stdout)
    assert hot["loss_W"] == pytest.approx(n["loss_W"] * (1 + 3.93e-3 * 80), rel=1e-6)
    assert cli("current", pp, "remove", "GND").returncode == 0
    assert "currents" not in json.loads(pp.read_text())


def test_thermal_validation_covers_the_currents(tmp_path):
    from kitherm import project as P
    proj = P.load(make_project(tmp_path, currents=[entry(("Q1.1", 1), ("Q1.7", "rest"), net="GND")]))
    assert any("Q1 has no pad 7" in e for e in P.validate(proj))
    assert R.spec.enabled(proj)
