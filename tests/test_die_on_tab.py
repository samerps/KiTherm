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


DPAK = STEP.parents[2] / "power_packages" / "tools" / "TO-252-2.step"


def _rows_of(step, split):
    from kitherm import parts3d
    gmsh = _gmsh()
    gmsh.initialize(readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    try:
        return [dict(r, bbox=parts3d._rows_bbox(gmsh, r["vols"])) for r in parts3d.load_shapes(gmsh, step, split)]
    finally:
        gmsh.finalize()


@pytest.mark.skipif(not DPAK.exists(), reason="the DPAK model missing")
def test_die_on_pad_centred_on_the_covered_tab():
    """A DPAK's tab reaches out of one side of the moulding: the die is centred
    on the part of the tab under the body (x -1.13..3.11), not on the body's
    centre (x 0), where it hung 0.37 mm over the tab's inner edge."""
    by = {r["id"]: r for r in _rows_of(DPAK, {"die": {"w": 3.0, "l": 3.0, "t": 0.25}})}
    die, att = by["die"], by["die_attach"]
    assert 0.5 * (die["bbox"][0] + die["bbox"][3]) == pytest.approx(0.5 * (-1.13 + 3.11), abs=0.02)
    assert 0.5 * (die["bbox"][1] + die["bbox"][4]) == pytest.approx(0.0, abs=0.02)
    assert att["bbox"][2] == pytest.approx(0.5, abs=2e-3)                # on the tab's top
    assert "past the pad's edge" not in die["place"]
    # offsets count from there; a die pushed off the tab says so
    by = {r["id"]: r for r in _rows_of(DPAK, {"die": {"w": 3.0, "l": 3.0, "t": 0.25, "dx": -1.0}})}
    assert "reaches 0.38 mm past the pad's edge" in by["die"]["place"]


TO247 = STEP.parents[2] / "power_packages" / "tools" / "TO-247-3_Vertical.step"


@pytest.mark.skipif(not TO247.exists(), reason="the TO-247 model missing")
def test_die_on_tab_slides_clear_of_the_mounting_hole():
    """The KiCad TO-247's mounting hole goes through the moulding in front of
    the tab, where the middle of the tab's face would put the die: it slides
    down until it is inside the moulding. With an offset given it stops."""
    die = {r["id"]: r for r in _rows_of(TO247, {"1": [METAL], "die": {"on": "tab", "w": 6.0, "l": 6.0, "t": 0.25}})}["die"]
    assert "moved down 1.50 mm" in die["place"]
    assert die["bbox"][5] == pytest.approx(17.09, abs=0.01)
    with pytest.raises(ValueError, match="reaches out of"):
        _rows_of(TO247, {"1": [METAL], "die": {"on": "tab", "w": 6.0, "l": 6.0, "t": 0.25, "dy": 1.0}})
