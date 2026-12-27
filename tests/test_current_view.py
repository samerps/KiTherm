"""The currents as pictures (kitherm/current/view.py): density and voltage per
pixel, thin copper, the file and its browser payload, the copper check and
when it is out of date, and the report's pages."""
import json
import struct

import numpy as np
import pytest

pytest.importorskip("scipy")

from _need import needs_gmsh  # noqa: E402
from kitherm import project as P  # noqa: E402
from kitherm.current import heat, view  # noqa: E402
from test_copper_heat import CU, LENGTH, WIDTH, quiet, solve, strip  # noqa: E402


def test_a_track_thinner_than_a_pixel_has_no_gaps():
    n = 60                                          # a 0.2 pixel wide track, slanted, along 50 pixels
    x = np.linspace(0, 50, n)
    xy = np.concatenate([np.column_stack([x, 3 + 0.13 * x]), np.column_stack([x, 3.2 + 0.13 * x])])
    i = np.arange(n - 1)
    tri = np.concatenate([np.column_stack([i, i + 1, i + n]), np.column_stack([i + 1, i + n + 1, i + n])])
    img = np.zeros(50 * 20, bool)
    for at, _, b in view._paint(xy, tri, 50, 20):
        img[at] = True
        assert np.allclose(b.sum(1), 1)
    assert img.reshape(20, 50).any(axis=0).all()


def test_painting_covers_a_plane_once_and_interpolates(monkeypatch):
    monkeypatch.setattr(view, "CHUNK", 50)          # in many small pieces
    xy, tri = np.array([[0, 0], [30, 0], [30, 20], [0, 20.0]]), np.array([[0, 1, 2], [0, 2, 3]])
    v = np.full(600, np.nan)
    for at, t, b in list(view._paint(xy, tri, 30, 20))[1:]:
        v[at] = (xy[tri[t]][:, :, 0] * b).sum(1)
    assert np.allclose(v.reshape(20, 30), np.arange(30) + 0.5)


@needs_gmsh
def test_pictures_of_a_strip(tmp_path):
    """Uniform current: the same density everywhere, the voltage falling evenly
    from pad to pad; nothing on the bottom layer."""
    p = strip(tmp_path, 12)
    r = view.check(p, T=20.0, log=quiet)
    f = view.load(view.check_files(p)[1])
    h = f["head"]
    assert h["layers"] == ["F.Cu", "B.Cu"] and f["net"].shape == (2, h["h"], h["w"]) and h["nets"][0]["name"] == "N"
    assert not f["net"][1].any() and h["peak"][1] == 0
    x = h["x0"] + (np.arange(h["w"]) + 0.5) * h["px"]
    mid = (x > 3) & (x < LENGTH - 3)
    assert (f["net"][0][:, mid] == 1).all()
    J = f["J"][0][:, mid] * h["J_step"]
    assert J == pytest.approx(12 / (WIDTH * CU), rel=0.01)
    V = f["V"][0][:, mid].mean(axis=0) * h["V_step"][1]
    along = 1.724e-5 * 12 / (WIDTH * CU) * 1e3                      # mV per mm at 20 C
    assert np.polyfit(x[mid], V, 1)[0] == pytest.approx(along, rel=0.01)
    assert h["nets"][0]["drop_mV"] == pytest.approx(1e3 * r["nets"]["N"]["sets"]["dc"]["drop_V"], rel=1e-3)
    assert h["J_show"] >= 12 / (WIDTH * CU)

    b = view.payload(f)                                         # no layer named: the one with the highest density
    n, px = struct.unpack("<I", b[:4])[0], h["w"] * h["h"]
    assert json.loads(b[4:4 + n])["layer"] == "F.Cu" and len(b) == 4 + n + 5 * px
    assert np.array_equal(np.frombuffer(b, "<u2", px, 4 + n + px).reshape(h["h"], h["w"]), f["J"][0])
    assert json.loads(view.payload(f, "B.Cu")[4:4 + n])["layer"] == "B.Cu"          # (as long a name)


@needs_gmsh
def test_check_is_fresh_until_something_it_uses_changes(tmp_path):
    p = strip(tmp_path, 12)
    assert view.last_check(p) is None
    r = view.check(p, T=60.0, log=quiet)
    c = view.last_check(p)
    assert c["fresh"] and c["T_C"] == 60 and c["loss_W"] == pytest.approx(r["loss_W"])
    p["currents"][0]["pads"][0]["A"] = 12.0                     # the browser writes 12, Python 12.0
    p["ambient_C"] = 50.0
    assert view.last_check(p)["fresh"]
    p["geometry"]["layer_thickness"] = {"F.Cu": 0.07}
    assert not view.last_check(p)["fresh"]
    p["geometry"]["layer_thickness"] = {}
    for a in (13, None):                                        # another current; one not typed yet
        p["currents"][0]["pads"][0]["A"] = a
        assert not view.last_check(p)["fresh"]


@needs_gmsh
def test_solved_case_has_pictures_tables_and_report_pages(tmp_path):
    pytest.importorskip("matplotlib")
    from kitherm import report
    p = strip(tmp_path, 15, vias=True)
    r = solve(p, "mesh")
    case = P.output_dir(p) / "c"
    f = view.load(case / view.FILE)
    assert f["net"][1].any() and f["net"][0].any()              # over the vias to the bottom layer
    s = heat.summary(r["copper"])
    n = s["nets"][0]
    assert n["net"] == "N" and n["loss_mW"] == pytest.approx(1e3 * r["copper"]["nets"]["N"]["loss_W"])
    assert n["R_uohm"] == pytest.approx(n["loss_mW"] * 1e3 / 15 ** 2)
    amps = [v["current_A"] for v in s["vias"]]
    assert len(amps) == 12 and amps == sorted(amps, reverse=True) and sum(amps) == pytest.approx(2 * 15, rel=0.01)
    names = {f.name for f in report.export(p, "c", log=quiet)}
    assert {"00_summary.png", "02_current_density.png", "03_copper.png", "report.pdf"} <= names
