"""A die on the side of a tab standing up (parts3d.add_die, on = "tab"):
the KiCad library TO-220-3_Vertical model (case_studies/to220_vertical),
its metal split off the body by colour. The die stands against the tab's
face under the moulding, reaching into the body; without a split there is
no tab face to stand on."""
from pathlib import Path

import pytest

STEP = Path(__file__).resolve().parents[1] / "case_studies" / "to220_vertical" / "tools" / "TO-220-3_Vertical.step"
METAL = "d2d1c7"


def _gmsh():
    try:
        from kitherm.gmsh_loader import import_gmsh
        return import_gmsh()
    except Exception:      # noqa: BLE001
        return None


pytestmark = pytest.mark.skipif(_gmsh() is None or not STEP.exists(), reason="Gmsh or the TO-220 model missing")


def _rows(split):
    from kitherm import parts3d
    gmsh = _gmsh()
    gmsh.initialize(readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    try:
        rows = parts3d.load_shapes(gmsh, STEP, split)
        return [dict(r, bbox=parts3d._rows_bbox(gmsh, r["vols"]),
                     volume=sum(gmsh.model.occ.getMass(3, v) for v in r["vols"])) for r in rows]
    finally:
        gmsh.finalize()


def test_die_on_tab_face():
    rows = _rows({"1": [METAL], "die": {"on": "tab", "w": 4.0, "l": 4.0, "t": 0.25, "attach_t": 0.025}})
    by = {r["id"]: r for r in rows}
    die, att, tab = by["die"], by["die_attach"], by["s1c" + METAL]
    # the tab's front face (y 1.887 in the model) faces -y into the moulding
    assert "facing -y" in die["place"] and die["on"] == "tab"
    assert att["bbox"][4] == pytest.approx(1.887, abs=2e-3)            # the attach against the tab
    assert att["bbox"][1] == pytest.approx(1.887 - 0.025, abs=2e-3)
    assert die["bbox"][4] == pytest.approx(att["bbox"][1], abs=1e-6)   # the die in front of the attach
    assert die["bbox"][4] - die["bbox"][1] == pytest.approx(0.25, abs=1e-4)
    assert die["bbox"][3] - die["bbox"][0] == pytest.approx(4.0, abs=1e-4)   # w along the tab (x)
    assert die["bbox"][5] - die["bbox"][2] == pytest.approx(4.0, abs=1e-4)   # l up it (z)
    body = by["s1"]
    assert body["bbox"][2] <= die["bbox"][2] and die["bbox"][5] <= body["bbox"][5]   # within the moulding's height
    assert tab["bbox"][1] < 1.9                                         # the tab piece is untouched in front
    # the die and attach were cut out of the body
    plain = {r["id"]: r for r in _rows({"1": [METAL]})}
    cut = plain["s1"]["volume"] - body["volume"]
    assert cut == pytest.approx(4 * 4 * 0.275, rel=1e-3)


def test_die_on_tab_needs_the_tab_split_off():
    with pytest.raises(ValueError, match="split the tab"):
        _rows({"die": {"on": "tab"}})


def test_die_on_tab_too_big():
    with pytest.raises(ValueError, match="goes outside"):
        _rows({"1": [METAL], "die": {"on": "tab", "w": 30.0}})
