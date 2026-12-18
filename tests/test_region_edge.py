"""A region edge lying on (or within a hair of) a copper edge.

KiCad's STEP export puts copper vertices 1 nm to 1 um off the board grid, so
a region edge on a copper edge used to leave a sliver face under 1 um wide
and the volume mesh failed ("Invalid boundary mesh (overlapping facets)").
model._clear_region_edges moves such an edge 10 um outward first.

    python -m pytest tests/test_region_edge.py -v

The build tests need Gmsh (skipped without it); the KiCad-copper one also
needs kicad-cli 9+ (KICAD_CLI, or on the PATH).
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kitherm import model  # noqa: E402
from synthetic_board import write_board  # noqa: E402


def stub_board(zones=(), tracks=(), vias=(), bbox=(100.0, 100.0, 160.0, 140.0)):
    x0, y0, x1, y1 = bbox
    return SimpleNamespace(
        zones=[SimpleNamespace(layer=l, net="", pts=pts) for l, pts in zones],
        graphics=[], tracks=list(tracks), footprints=[],
        vias=[SimpleNamespace(x=x, y=y, size=s) for x, y, s in vias],
        bbox=bbox, outline=[[(x0, y0), (x1, y0), (x1, y1), (x0, y1)]])


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_edge_on_offgrid_copper_moves_out():
    b = stub_board(zones=[("In1.Cu", rect(120, 110, 141.9994, 130))])
    msgs = []
    r = model._clear_region_edges(b, [110, 105, 142, 135], msgs.append)
    assert r == [110, 105, 142.01, 135]
    assert len(msgs) == 1 and "x1 142 -> 142.01" in msgs[0] and "0.6 um" in msgs[0]


def test_far_copper_leaves_region_alone():
    b = stub_board(zones=[("F.Cu", rect(120, 110, 141.98, 130))])      # 20 um away
    assert model._clear_region_edges(b, [110, 105, 142, 135], lambda m: None) == [110, 105, 142, 135]


def test_copper_beyond_edge_ends_is_ignored():
    # a vertex on the line x = 142, but 5 mm below the region: no sliver
    b = stub_board(zones=[("F.Cu", rect(130, 102, 142, 103))])
    assert model._clear_region_edges(b, [110, 110, 142, 135], lambda m: None) == [110, 110, 142, 135]


def test_flattened_arc_crossing_the_edge_is_ignored():
    # a round copper pour crossing x = 142, flattened into 720 points: some lie
    # within 5 um of the line, but the crop cuts straight through it
    import math
    circle = [(141.0 + 3 * math.cos(2 * math.pi * k / 720), 120 + 3 * math.sin(2 * math.pi * k / 720))
              for k in range(720)]
    b = stub_board(zones=[("F.Cu", circle)])
    assert model._clear_region_edges(b, [110, 105, 142, 135], lambda m: None) == [110, 105, 142, 135]


def test_edge_along_a_notch_of_wider_copper_moves():
    # the pour reaches x = 150, but one of its edges runs along x = 142.0003
    notch = [(120, 110), (150, 110), (150, 118), (142.0003, 118), (142.0003, 125), (120, 125)]
    b = stub_board(zones=[("F.Cu", notch)])
    assert model._clear_region_edges(b, [110, 105, 142, 135], lambda m: None)[2] == 142.01


def test_edge_at_board_edge_is_not_moved():
    b = stub_board(zones=[("F.Cu", rect(150, 110, 160, 130))], bbox=(100, 100, 160, 140))
    assert model._clear_region_edges(b, [110, 105, 160, 135], lambda m: None) == [110, 105, 160, 135]


def test_all_four_edges_tracks_and_vias():
    b = stub_board(zones=[("F.Cu", rect(110.0004, 120, 115, 125))],          # left edge
                   tracks=[("B.Cu", "", 130, 120, 130, 135 - 0.125, 0.25)],  # round end on the top edge (y1)
                   vias=[(140, 105.3, 0.6)])                                  # via land on the bottom edge (y0)
    r = model._clear_region_edges(b, [110, 105, 150, 135], lambda m: None)
    assert r == [109.99, 104.99, 150, 135.01]


def test_moved_edge_landing_on_more_copper_moves_again():
    b = stub_board(zones=[("F.Cu", rect(120, 110, 142, 130)), ("B.Cu", rect(120, 110, 142.0105, 130))])
    assert model._clear_region_edges(b, [110, 105, 142, 135], lambda m: None)[2] == 142.02


# ---- build and mesh the synthetic board ---------------------------------------

def _gmsh_ok():
    try:
        from kitherm.gmsh_loader import import_gmsh
        import_gmsh()
        return True
    except Exception:      # noqa: BLE001
        return False


def _kicad_ok():
    from kitherm import kicad_step
    return bool(kicad_step.find_cli()["cmd"])


@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
@pytest.mark.parametrize("copper_source,off", [("builtin", 0.0), ("builtin", 0.003), ("kicad", 0.0),
                                               ("kicad", 0.0006)])
def test_zone_ending_on_crop_line_meshes(tmp_path, copper_source, off):
    if copper_source == "kicad" and not _kicad_ok():
        pytest.skip("kicad-cli not available")
    from kitherm import project as P
    bf = write_board(tmp_path / "edge.kicad_pcb",
                     {"F.Cu": 110, "In1.Cu": 110 - off, "In2.Cu": 110 - off, "B.Cu": 110})
    proj = P.default_project(bf)
    proj["_path"] = str(tmp_path / "edge.thermal.json")
    proj["geometry"].update(copper_source=copper_source, region=[95, 104, 110, 125])
    proj["mesh"] = dict(fine=0.2, copper=0.3, max=1.0)
    lines = []
    info = model.build(proj, out_dir=tmp_path / "out", log=lines.append)
    saved = json.loads((tmp_path / "out" / "model.json").read_text())
    assert info["elements"] > 0 and saved["elements"] == info["elements"]
    assert saved["region"] == [95, 104, 110.01, 125]
    assert any("region x1 110 -> 110.01" in l for l in lines)
    if copper_source == "kicad":
        assert any("from KiCad" in l for l in lines)
        assert not [l for l in lines if "not available" in l]      # not the built-in fallback


@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
def test_overlap_hint_describes_the_surfaces_gmsh_names(tmp_path, monkeypatch):
    """A failed volume mesh that names two surfaces: the log says where they are."""
    from kitherm import project as P
    from kitherm.gmsh_loader import import_gmsh
    gmsh = import_gmsh()
    real = gmsh.model.mesh.generate

    def generate(dim=3):
        if dim == 3:
            raise Exception("Invalid boundary mesh (overlapping facets) on surface 1 surface 2")
        return real(dim)
    monkeypatch.setattr(gmsh.model.mesh, "generate", generate)
    bf = write_board(tmp_path / "edge.kicad_pcb", {"F.Cu": 110, "B.Cu": 110})
    proj = P.default_project(bf)
    proj["_path"] = str(tmp_path / "edge.thermal.json")
    proj["geometry"].update(copper_source="builtin", region=[95, 104, 110, 125])
    proj["mesh"] = dict(fine=0.3, copper=0.5, max=1.5)
    lines = []
    with pytest.raises(RuntimeError, match="moving the region's edges away"):
        model.build(proj, out_dir=tmp_path / "out", log=lines.append)
    for f in (1, 2):
        assert any(f"surface {f}: x " in l and "(KiCad coords)" in l and "it bounds: " in l for l in lines), lines
