"""The automatic voxel cell size (kitherm/voxel/autosize.py), cell counting
without rasterising (raster.layout / grid_counter), "auto" in the settings,
and the grid check of one size (refine.check / estimate).

Boards: case_studies/voxel_parts (spokes, qfn), case_studies/voxel_autosize
(spokes45, trace0, trace45) and the buck example. The check runs on the C++
kernel shim on a coarse grid (a few seconds).
"""
import copy
import json
import math
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import kicad, project as P          # noqa: E402
from kitherm.voxel import autosize as A, raster as RA, refine as RF, solve as S   # noqa: E402


def _proj(rel, **voxel):
    f = ROOT / rel
    p = json.loads(f.read_text())
    p["_path"] = str(f)
    p["method"] = "voxel"
    if voxel:
        p["voxel"] = voxel
    else:
        p.pop("voxel", None)
    return p


def _track(width, angle, off=0.0):
    """A 2 x 2 mm pad, a track of `width` leaving it at `angle` (deg), a 4 x 4 mm block at its end."""
    r = A.RES_MM
    t = math.radians(angle)
    ux, uy = math.cos(t), math.sin(t)
    pad = [(-1, -1 + off), (1, -1 + off), (1, 1 + off), (-1, 1 + off)]
    tr = kicad.track_polygon(0, off, 4 * ux, off + 4 * uy, width)
    ex, ey = 4 * ux, off + 4 * uy
    blk = [(ex, ey - 2), (ex + 4, ey - 2), (ex + 4, ey + 2), (ex, ey + 2)]
    x0, y0, nx, ny = -3, -5, int(14 / r), int(12 / r)
    return A._raster([[pad], [tr], [blk]], x0, y0, nx, ny, r), A._raster([[pad]], x0, y0, nx, ny, r)


# ------------------------------------------------------------------ bottlenecks
@pytest.mark.parametrize("width", [0.2, 0.25, 0.3, 0.4])
@pytest.mark.parametrize("angle", [0, 30, 45])
def test_a_track_leaving_a_pad_is_measured(width, angle):
    """The narrowest copper on the way out: the track's width within two raster pixels."""
    for off in (0.0, 0.007, 0.013):
        cu, seed = _track(width, angle, off)
        w = A.bottleneck(cu, seed, A.RES_MM, 1.0)
        assert w is not None and abs(w - width) <= 2 * A.RES_MM + 1e-9, (width, angle, off, w)


def test_copper_beside_a_wider_path_is_no_bottleneck():
    """A thin track in parallel with a wide one does not set the size; a pad in a pour has none."""
    r = A.RES_MM
    pad = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    wide = kicad.track_polygon(0, 0, 4, 0, 1.6)
    thin = kicad.track_polygon(0, 0.9, 0, 4, 0.2)
    blk = [(4, -2), (8, -2), (8, 6), (4, 6)]
    x0, y0, nx, ny = -3, -5, int(14 / r), int(14 / r)
    cu = A._raster([[pad], [wide], [thin], [blk]], x0, y0, nx, ny, r)
    seed = A._raster([[pad]], x0, y0, nx, ny, r)
    assert A.bottleneck(cu, seed, r, 1.0) is None
    pour = A._raster([[[(-5, -5), (9, -5), (9, 9), (-5, 9)]]], x0, y0, nx, ny, r)
    assert A.bottleneck(pour, seed, r, 1.0) is None
    # the pad alone, narrower than the widest width looked at: the pad itself
    small = A._raster([[[(-0.15, -1), (0.15, -1), (0.15, 1), (-0.15, 1)]]], x0, y0, nx, ny, r)
    w = A.bottleneck(small, small, r, 1.0)
    assert w is not None and abs(w - 0.3) <= 2 * r + 1e-9


def test_heat_pads_skip_signal_pins():
    """A QFN's exposed pad carries its heat, not its 32 pins; a single-pad part keeps its pad."""
    p = _proj("case_studies/voxel_parts/qfn.thermal.json")
    fp = P.load_board(p).footprint("U1")
    assert {pd.number for pd, _ in A.heat_pads(fp, "F.Cu")} == {"33"}
    p = _proj("case_studies/voxel_parts/spokes.thermal.json")
    assert {pd.number for pd, _ in A.heat_pads(P.load_board(p).footprint("U1"), "F.Cu")} == {"1"}


# ------------------------------------------------------------------ the size
def test_boards_get_their_sizes():
    """Spokes (0.4 mm, straight or at 45 degrees) and a 0.25 mm track set the size from the
    copper; the QFN's pins do not; the buck lands on 0.2 mm from U1's body."""
    def pick(rel):
        a = A.choose(_proj(rel))
        assert a["cell_mm"] in A.NICE_MM and A.MIN_MM <= a["cell_mm"] <= A.MAX_MM
        return a
    for rel in ("case_studies/voxel_parts/spokes.thermal.json", "case_studies/voxel_autosize/spokes45.thermal.json"):
        a = pick(rel)
        cu = [f for f in a["features"] if f["kind"] == "copper"]
        assert cu and abs(cu[0]["width_mm"] - 0.4) <= 0.05
        assert a["driver"]["kind"] == "copper" and a["cell_mm"] == A.nice_floor(0.4 / A.CELLS_ACROSS)
    for rel in ("case_studies/voxel_autosize/trace0.thermal.json", "case_studies/voxel_autosize/trace45.thermal.json"):
        a = pick(rel)
        cu = [f for f in a["features"] if f["kind"] == "copper"]
        assert cu and abs(cu[0]["width_mm"] - 0.25) <= 0.06
    a = pick("case_studies/voxel_parts/qfn.thermal.json")
    assert not [f for f in a["features"] if f["kind"] == "copper"]           # only the exposed pad: 3.3 mm
    a = pick("examples/buck_dcdc/buck_dcdc.thermal.json")
    assert a["driver"]["ref"] == "U1" and a["cell_mm"] == A.nice_floor(3.5 / A.CELLS_PER_SOURCE)
    assert a["cells"] > 1e6 and not a["coarsened"]


def test_budget_coarsens_the_cells():
    """A cell budget below the grid's count makes the cells larger until it fits, and says so."""
    p = _proj("case_studies/voxel_parts/spokes.thermal.json")
    fine = A.choose(p)
    p["voxel"] = {"max_cells": 0.1}                                         # M cells
    a = A.choose(p)
    assert a["cell_mm"] > fine["cell_mm"] and a["cells"] <= 0.1e6 and not a["over_budget"]
    assert a["coarsened"]["from_mm"] == fine["cell_mm"] and a["coarsened"]["cells"] > 0.1e6
    assert "coarsened" not in A.summary(fine) and "over the" in A.summary(a)


def test_nice_sizes():
    assert A.nice_floor(0.21) == 0.2 and A.nice_floor(0.195) == 0.2 and A.nice_floor(0.18) == 0.15
    assert A.nice_floor(0.01) == A.NICE_MM[0] and A.nice_up(0.2) == 0.25 and A.nice_up(A.NICE_MM[-1]) is None


# ------------------------------------------------------------------ settings and the grid
def test_settings_auto_and_manual():
    p = _proj("case_studies/voxel_parts/spokes.thermal.json")
    for v in (None, {}, {"cell_mm": "auto"}, {"cell_mm": 0}, {"cell_mm": ""}):
        q = dict(p, voxel=v) if v is not None else p
        s = S.settings(q)
        assert isinstance(s["cell_mm"], float) and s["auto"]["cell_mm"] == s["cell_mm"]
        assert S.settings(q, resolve=False)["cell_mm"] == "auto"
    s = S.settings(dict(p, voxel={"cell_mm": 0.35}))
    assert s["cell_mm"] == 0.35 and "auto" not in s
    with pytest.raises(ValueError):
        S.settings(dict(p, voxel={"dz_part_mm": "thin"}))


@pytest.mark.parametrize("rel,vox", [
    ("examples/buck_dcdc/buck_dcdc.thermal.json", {"cell_mm": 0.7}),
    ("examples/buck_dcdc/buck_dcdc.thermal.json", {"cell_mm": 0.9, "cell_part_mm": 0.3, "dz_part_max_mm": 0.4}),
    ("case_studies/voxel_parts/qfn.thermal.json", {"cell_mm": 0.5, "dz_dielectric_mm": 0.3}),
])
def test_cell_count_matches_the_grid(rel, vox):
    """grid_counter counts what raster.build makes, without rasterising."""
    p = _proj(rel, **vox)
    s = S.settings(p)
    r = RA.build(p, log=lambda *a: None, **S.build_args(s))
    assert RA.grid_counter(p, settings=s)(s["cell_mm"]) == r.model.grid.size


# ------------------------------------------------------------------ the grid check of one size
def test_estimate_recovers_the_error():
    for p_ in (1.0, 2.0):
        T = lambda h: 50.0 + 4.0 * h ** p_
        e, p, how = RF.estimate(T(0.3), T(0.2), T(0.15))
        assert how == "three grids" and abs(p - p_) < 1e-6 and abs(e - 4.0 * 0.2 ** p_) < 1e-9
    e, p, how = RF.estimate(60.0, 58.0, 59.0)                               # not one way: a bound
    assert how.startswith("not one way") and abs(e) >= 2.0


@pytest.mark.skipif(shutil.which("g++") is None, reason="needs a C++ compiler for the kernel shim")
def test_check_on_the_shim(tmp_path, monkeypatch):
    """Three solves, the case keeps the project's grid, results.json gets grid_check;
    studies read the automatic size the case was solved with."""
    monkeypatch.setenv("KITHERM_VOXEL_BACKEND", "shim")
    p = _proj("case_studies/voxel_parts/spokes.thermal.json", cell_mm=0.8, dz_part_mm=0.4, dz_dielectric_mm=0.5)
    p["board"] = str(ROOT / "case_studies/voxel_parts" / p["board"])
    p["output_dir"] = str(tmp_path / "out")
    c = RF.check(p, "chk", log=lambda *a: None)
    assert [r["factor"] for r in c["rows"]] == [1.5, 1.0, 0.75]
    assert c["rows"][0]["cells"] < c["rows"][1]["cells"] < c["rows"][2]["cells"]
    s = c["sources"][0]
    assert s["ref"] == "U1" and s["T"] == c["rows"][1]["T_max"]["U1"] and isinstance(s["ok"], bool)
    res = json.loads((tmp_path / "out" / "chk" / "results.json").read_text())
    assert res["grid_check"]["cell_mm"] == 0.8 and abs(res["sources"][0]["T_max_C"] - s["T"]) < 1e-3
    # auto: the case remembers its size; studies use it even if the rule would now say otherwise
    from kitherm.voxel import studies as ST
    from kitherm.voxel.case import VoxelCase
    q = copy.deepcopy(p)
    q["voxel"] = {"max_cells": 0.05, "dz_part_mm": 0.4, "dz_dielectric_mm": 0.5}     # auto, coarsened to fit
    S.run(q, "auto", log=lambda *a: None)
    vc = VoxelCase(P.output_dir(q), "auto")
    used = vc.meta["voxel"]
    assert used["auto"]["coarsened"] and used["cell_mm"] == used["auto"]["cell_mm"]
    assert ST.case_grid(q, vc)["voxel"]["cell_mm"] == used["cell_mm"]
    note = json.loads((tmp_path / "out" / "auto" / "results.json").read_text())["notes"]
    assert any("automatic" in n for n in note)
