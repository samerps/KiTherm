"""The app's Voxel grid step (kitherm/voxel/gridview.py, server api voxel_grid / board).

- With the air simulated, the step shows the air run's grid (the air box, its
  cells, the parts in the air's way), the same grid kitherm.voxel.air solves on,
  not the board's.
- The grid follows the board file: saved again (in KiCad), the grid's key
  changes, a plane asked for with the old key says it is stale, and the board
  is fetched again.
"""
import base64
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
ROOT = Path(__file__).resolve().parents[1]
AIR = {"enabled": True, "method": "simulation", "speed_m_s": 1.0, "inlet": "-x"}


def _project(tmp_path, **over):
    from kitherm import project as P
    shutil.copytree(ROOT / "examples" / "buck_dcdc", tmp_path / "buck", ignore=shutil.ignore_patterns("thermal_sim"))
    pp = tmp_path / "buck" / "buck_dcdc.thermal.json"
    d = json.loads(pp.read_text())
    d.update(method="voxel", voxel={"cell_mm": 1.0, "dz_part_mm": 0.5, "air_cell_mm": 2.0})
    d["geometry"]["copper_source"] = "builtin"
    d.update(over)
    pp.write_text(json.dumps(d))
    return P.load(pp)


def _plane(pl):
    return np.frombuffer(base64.b64decode(pl["data"]), np.uint8).reshape(pl["rows"], pl["cols"])


def _drop_zones(board_file: Path, layer: str) -> int:
    """Take the copper zones on one layer out of a .kicad_pcb (as deleting them in KiCad would)."""
    s = board_file.read_text()
    out, i, n = [], 0, 0
    while True:
        m = s.find("\n\t(zone", i)
        if m < 0:
            out.append(s[i:])
            break
        d, k = 0, m + 1
        while True:
            c = s[k]
            if c == "(":
                d += 1
            elif c == ")":
                d -= 1
                if d == 0:
                    break
            elif c == '"':
                k = s.index('"', k + 1)
            k += 1
        blk = s[m:k + 1]
        out.append(s[i:m])
        if f'(layer "{layer}")' in blk:
            n += 1
        else:
            out.append(blk)
        i = k + 1
    board_file.write_text("".join(out))
    return n


def test_grid_with_the_air_is_the_air_runs_grid(tmp_path):
    """Airflow on: the step's grid is the air box's (air.solve_air's grid: airdomain.build with
    air.grid_args), every cell that is no solid is air, the parts in the air's way are blocked."""
    from kitherm.voxel import air as A, airdomain as AD, gridview
    proj = _project(tmp_path, airflow=AIR)
    G = gridview.describe(proj)
    full = gridview.build(proj)
    dom = AD.build(proj, log=lambda *a: None, obstacles=True, **A.grid_args(A.settings(proj)))
    g = dom["grid"]
    for a, b in ((G["xf"], g.xf), (G["yf"], g.yf), (G["zf"], g.zf)):
        assert np.allclose(a, b * 1e3, atol=1e-3)
    cls = full["cls"]
    assert ((cls == 6) == dom["fluid"]).all()                   # air: what the air run solves as air
    assert ((cls == 7) == dom["blocked"]).all()                 # the parts in the air's way
    assert ((cls >= 1) & (cls <= 5)).sum() == G["stats"]["active"] == int(dom["solid"].sum())
    assert not (cls == 0).any()                                 # no cell is left out with the air
    a = G["air"]
    assert a["cell_mm"] == 2.0 and a["inlet"] == "-x" and a["cells"] == int(dom["fluid"].sum())
    assert a["obstacle_cells"] == int(dom["blocked"].sum()) > 0
    box = [v * 1e3 for v in dom["box"]]
    assert np.allclose(a["box"], box, atol=1e-2)
    assert G["xf"][0] <= box[0] + 1e-3 and G["xf"][-1] >= box[1] - 1e-3        # the grid spans the air box
    assert {o["ref"] for o in G["obstacles"]} == {o["ref"] for o in dom["obstacles"]}
    assert G["stats"]["memory_MB"] is None                      # 400 B a cell is the board-only solve's
    # a section through the hottest part: air above and below the board, the board and the part
    q2 = next(p for p in G["parts"] if p["ref"] == "Q2")
    s = _plane(gridview.plane(proj, "y", (q2["j"][0] + q2["j"][1]) // 2, G["key"]))
    assert s.shape == (G["stats"]["nz"], G["stats"]["nx"]) and {1, 2, 5, 6} <= set(np.unique(s).tolist())
    assert (s[0] == 6).all() and (s[-1] == 6).all()             # the box's bottom and top rows are air
    # the obstacle's own cells, where the step labels it
    ob = G["obstacles"][0]
    blk = full["cls"][ob["k"][0]:ob["k"][1] + 1, ob["j"][0]:ob["j"][1] + 1, ob["i"][0]:ob["i"][1] + 1]
    assert (blk == 7).mean() > 0.5


def test_grid_without_the_air_is_the_boards(tmp_path):
    """Airflow off: the board's grid at the Grid step's cell size, no air classes, and switching
    the air on gives another grid (the key follows the airflow settings)."""
    from kitherm.voxel import gridview
    proj = _project(tmp_path)
    G = gridview.describe(proj)
    assert G["air"] is None and G["obstacles"] == [] and G["stats"]["memory_MB"] > 0
    cls = gridview.build(proj)["cls"]
    assert cls.max() <= 5 and (cls == 0).any()
    proj["airflow"] = dict(AIR)
    G2 = gridview.describe(proj)
    assert G2["key"] != G["key"] and G2["air"] and G2["stats"]["nx"] != G["stats"]["nx"]


def test_grid_follows_the_board_file(tmp_path):
    """The board saved again (here: F.Cu's zones deleted): stamp() tells, a plane asked for with the
    grid's old key is refused as stale (no plane of a grid of another shape), and the grid made again
    has lost the zones' copper."""
    from kitherm import project as P
    from kitherm.voxel import gridview
    proj = _project(tmp_path)
    G = gridview.describe(proj)
    st0 = gridview.stamp(proj)
    assert st0["key"] == G["key"] and st0["board_stamp"] == G["board_stamp"] == P.board_stamp(proj) != ""
    top = next(l for l in G["levels"] if l["name"] == "F.Cu")
    cu0 = (_plane(gridview.plane(proj, "z", top["k0"], G["key"])) == 2).sum()
    bf = P.board_path(proj)
    t = bf.stat().st_mtime_ns
    assert _drop_zones(bf, "F.Cu") > 0
    os.utime(bf, ns=(t + 2_000_000_000, t + 2_000_000_000))          # a later save, whatever the clock's step
    st1 = gridview.stamp(proj)
    assert st1["board_stamp"] != st0["board_stamp"] and st1["key"] != st0["key"]
    stale = gridview.plane(proj, "z", top["k0"], G["key"])
    assert stale == {"stale": True, "key": st1["key"]}
    G1 = gridview.describe(proj)
    assert G1["key"] == st1["key"]
    cu1 = (_plane(gridview.plane(proj, "z", top["k0"], G1["key"])) == 2).sum()
    assert cu1 < 0.5 * cu0                                           # the pours are gone
    assert gridview.plane(proj, "z", top["k0"])["rows"] == G1["stats"]["ny"]    # no key: as before


def test_server_refetches_the_board_and_checks_the_grid(tmp_path):
    """api board gives the board again with its stamp; api voxel_grid with stamp makes no grid;
    api open gives the board's stamp the browser compares against."""
    from kitherm import project as P, server
    proj = _project(tmp_path)
    pp = proj["_path"]
    h = server.Handler.__new__(server.Handler)
    o = h.api_open({}, {"path": pp})
    assert o["board_stamp"] == P.board_stamp(proj)
    body = lambda: {"project": json.loads(json.dumps({k: v for k, v in proj.items() if not k.startswith("_")})),  # noqa: E731
                    "project_path": pp}
    calls = []
    from kitherm.voxel import gridview
    real = gridview.build
    gridview.build = lambda *a, **k: calls.append(1) or real(*a, **k)
    try:
        st = h.api_voxel_grid({}, dict(body(), stamp=1))
    finally:
        gridview.build = real
    assert calls == [] and set(st) == {"key", "board_stamp"}
    bf = P.board_path(proj)
    n_fp = len(o["board"]["footprints"])
    z0 = len(o["board"]["zones"].get("F.Cu", []))
    assert z0 > 0
    t = bf.stat().st_mtime_ns
    _drop_zones(bf, "F.Cu")
    os.utime(bf, ns=(t + 2_000_000_000, t + 2_000_000_000))
    b = h.api_board({}, body())
    assert b["board_stamp"] != o["board_stamp"] and len(b["board"]["footprints"]) == n_fp
    assert len(b["board"]["zones"].get("F.Cu", [])) == 0                 # the 3D view gets the new board
