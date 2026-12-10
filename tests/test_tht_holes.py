"""Through-hole parts: non-plated holes and plated holes on the bottom copper.

A 2-layer board with a TO-220-like part from a STEP model (made here with
Gmsh): one solid, a body with a tab hole over a non-plated mounting hole
(pad size = drill, so no copper), and two leads bent down through plated
holes. On the board's bottom side, as on the board that found both faults:

  - the solder used to go under the non-plated hole as well; with KiCad's
    copper (none at an NPTH) it floated in the tab hole, touching nothing,
    and the build stopped ("touches nothing that leads to the board"); the
    built-in reader hid it by putting a copper disc there;
  - KiCad's bottom copper was read on its outer face, where a plated hole
    shows only its bore, so no plated hole was filled and the leads were cut
    off from the bottom copper.

The build tests need Gmsh (skipped without it); the KiCad-copper one also
needs kicad-cli (KiCad 9+) and zstandard for the embedded model."""
from typing import Optional
import json
import re
import uuid
from pathlib import Path

import pytest

from kitherm import kicad

DRILL, PAD, NPTH = 1.0, 1.8, 3.2
LEADS = [(0.0, 0.0), (5.08, 0.0)]      # footprint frame (mm)
HOLE = (2.54, -8.0)                    # the tab hole over the non-plated hole


def _pad(**kw):
    base = dict(number="1", type="thru_hole", shape="circle", x=0.0, y=0.0, w=1.8, h=1.8, angle=0.0,
                layers=["F.Cu", "B.Cu"], net="", drill=1.0)
    base.update(kw)
    return kicad.Pad(**base)


def test_npth_pad_copper_and_solder():
    assert kicad.pad_has_copper(_pad()) and kicad.pad_solderable(_pad())
    bare = _pad(number="", type="np_thru_hole", w=3.2, h=3.2, drill=3.2)
    assert not kicad.pad_has_copper(bare) and not kicad.pad_solderable(bare)
    ring = _pad(number="", type="np_thru_hole", w=6.0, h=6.0, drill=3.2)     # an unplated copper ring
    assert kicad.pad_has_copper(ring) and not kicad.pad_solderable(ring)
    assert kicad.pad_has_copper(_pad(type="smd", drill=0.0))


# ---- build the synthetic board ------------------------------------------------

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


def _zstd_ok():
    try:
        import zstandard  # noqa: F401
        return True
    except ImportError:
        try:
            from compression import zstd  # noqa: F401
            return True
        except ImportError:
            return False


def _step(path: Path):
    """One solid, as KiCad's library models are: a body (10.2 x 10 x 4 mm)
    with a 3.6 mm tab hole, and two leads bent down through the board (model
    frame: y up, z = 0 on the board surface)."""
    from kitherm.gmsh_loader import import_gmsh
    gmsh = import_gmsh()
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("tht")
        occ = gmsh.model.occ
        body = occ.addBox(-2.56, 2.0, 0.3, 10.2, 10.0, 4.0)
        hole = occ.addCylinder(HOLE[0], -HOLE[1], 0.0, 0, 0, 5.0, 1.8)
        body = occ.cut([(3, body)], [(3, hole)])[0]
        leads = []
        for x, y in LEADS:
            leads.append((3, occ.addBox(x - 0.4, -y - 0.25, -3.0, 0.8, 0.5, 4.0)))     # down through the board
            leads.append((3, occ.addBox(x - 0.4, -y - 0.25, 0.5, 0.8, 3.0, 0.5)))      # bent into the body
        occ.fuse(body, leads)
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _board(path: Path, step: Path, side: str):
    from kitherm import models3d
    u = lambda: str(uuid.uuid4())         # noqa: E731
    lay = "F" if side == "top" else "B"
    pads = "".join(f"""		(pad "{i + 1}" thru_hole circle (at {x} {y}) (size {PAD} {PAD}) (drill {DRILL})
			(layers "*.Cu" "*.Mask") (net "N{i + 1}") (uuid "{u()}"))
""" for i, (x, y) in enumerate(LEADS))
    pads += f"""		(pad "" np_thru_hole circle (at {HOLE[0]} {HOLE[1]}) (size {NPTH} {NPTH}) (drill {NPTH})
			(layers "*.Cu" "*.Mask") (uuid "{u()}"))
"""
    fp = f"""	(footprint "Test:TO220_like"
		(layer "{lay}.Cu")
		(uuid "{u()}")
		(at 120 115)
		(property "Reference" "Q1" (at 0 -14 0) (layer "{lay}.SilkS") (uuid "{u()}"))
		(property "Value" "THT" (at 0 3 0) (layer "{lay}.Fab") (uuid "{u()}"))
		(fp_rect (start -2.56 -12) (end 7.64 1.2) (stroke (width 0.1) (type solid)) (fill no) (layer "{lay}.Fab") (uuid "{u()}"))
{pads}		(model "kicad-embed://{step.name}"
			(offset (xyz 0 0 0))
			(scale (xyz 1 1 1))
			(rotate (xyz 0 0 0))
		)
	)
"""
    stack = """			(layer "F.Cu" (type "copper") (thickness 0.035))
			(layer "dielectric 1" (type "core") (thickness 1.53) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
			(layer "B.Cu" (type "copper") (thickness 0.035))"""
    zone = lambda layer, net, x0, y0, x1, y1: f"""	(zone (net "{net}") (layer "{layer}") (uuid "{u()}") (hatch edge 0.5)
		(connect_pads yes (clearance 0.2)) (min_thickness 0.2) (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3))
		(polygon (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})))
		(filled_polygon (layer "{layer}") (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})))
	)
"""   # noqa: E731
    path.write_text(f"""(kicad_pcb
	(version 20260206)
	(generator "kitherm_test")
	(generator_version "10.0")
	(general (thickness 1.6) (legacy_teardrops no))
	(paper "A4")
	(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (1 "F.Mask" user) (3 "B.Mask" user) (5 "F.SilkS" user)
		(7 "B.SilkS" user) (25 "Edge.Cuts" user) (35 "F.Fab" user) (33 "B.Fab" user))
	(setup (stackup
{stack}
			(copper_finish "None") (dielectric_constraints no)))
{fp}{zone("F.Cu", "N1", 112, 116, 118.5, 125)}{zone("B.Cu", "N1", 112, 116, 118.5, 125)}	(gr_rect (start 105 95) (end 135 130) (stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "{u()}"))
	(embedded_fonts no)
{models3d.embedded_files_block({step.name: step.read_bytes()})})
""")
    return path


def _project(bf: Path, copper_source: str, fillet: Optional[float] = 0.0):
    from kitherm import parts3d
    from kitherm import project as P
    proj = P.default_project(bf)
    proj["_path"] = str(bf.with_suffix(".thermal.json"))
    proj["geometry"]["copper_source"] = copper_source
    B = P.load_board(proj)
    src = P.new_source(B.footprint("Q1"), "smd_package", 2.0)
    proj["sources"] = [src]
    info = parts3d.part_info(proj, "Q1", log=lambda m: None)
    assert info.get("ok"), info.get("note")
    pads = {d["pad"]: d for d in info["pads"]}
    assert "" not in pads                              # the non-plated hole is not a solder pad
    assert pads["1"]["contact"] and pads["2"]["contact"]
    solids = [dict(id=r["id"], name=r["name"], rgb=r["rgb"], volume_mm3=r["volume"], role="source",
                   material="IC package body (effective)", k=20.0, power=2.0) for r in info["rows"]]
    src["contact"], src["attach"] = "pads", {"t": 0.05, "k": 58.0}
    src["body_model"] = dict(enabled=True, file="", split={}, key=info["key"], path=info["path"], solids=solids)
    if fillet is not None:                 # None: the default fillet (model.FILLET_DEFAULT)
        src["body_model"]["fillet"] = fillet
    proj["mesh"] = dict(fine=0.3, copper=0.5, max=2.0)
    return proj


@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
@pytest.mark.skipif(not _zstd_ok(), reason="zstandard not available (embedded 3D model)")
@pytest.mark.parametrize("copper_source", ["builtin", "kicad"])
def test_tht_part_on_bottom_builds(tmp_path, copper_source):
    if copper_source == "kicad" and not _kicad_ok():
        pytest.skip("kicad-cli not available")
    from kitherm import model
    step = tmp_path / "to220_like.step"
    _step(step)
    bf = _board(tmp_path / "tht.kicad_pcb", step, "bottom")
    proj = _project(bf, copper_source)
    lines = []
    info = model.build(proj, out_dir=tmp_path / "out", log=lines.append)
    assert info["elements"] > 0
    vols = json.loads((tmp_path / "out" / "model.json").read_text())["volumes"]
    # solder under the two plated pads only (each 1.8 mm round, 0.1 mm, less the lead):
    # with the 3.2 mm non-plated hole it was 0.8 mm3 more
    assert 0.3 < vols["att_Q1"]["volume_mm3"] < 0.6
    if copper_source == "kicad":
        assert not any("not available" in l for l in lines), lines     # not the built-in fallback
        filled = {m.group(1): int(m.group(2)) for l in lines
                  for m in [re.search(r"copper (\S+): .* from KiCad, (\d+) drill holes filled", l)] if m}
        assert filled == {"F.Cu": 2, "B.Cu": 2}, filled
    else:
        # the bottom copper: the zone and the two pads, no disc at the non-plated hole
        pads_cu = 2 * 3.14159 * (PAD / 2) ** 2 * 0.035
        zone_cu = 6.5 * 9 * 0.035
        assert vols["cu_B_Cu"]["volume_mm3"] < zone_cu + pads_cu + 0.05


@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
@pytest.mark.skipif(not _zstd_ok(), reason="zstandard not available (embedded 3D model)")
def test_tht_fillet_and_hole_fill(tmp_path):
    """The default solder fillets on the far side (cones round the leads) and
    the component holes in their own via_pth_* groups, filled with solder."""
    from kitherm import elmer, model
    step = tmp_path / "to220_like.step"
    _step(step)
    bf = _board(tmp_path / "tht.kicad_pcb", step, "bottom")
    vols = {}
    for f in (0.0, None):
        proj = _project(bf, "builtin", fillet=f)
        out = tmp_path / f"out_{f}"
        info = model.build(proj, out_dir=out, log=lambda m: None)
        assert info["elements"] > 0
        vols[f] = json.loads((out / "model.json").read_text())["volumes"]
    # two cones, 0.5 mm high, from inside the 1.8 mm pad to r 0.5 (the drill), less the lead in them
    r1 = 0.9 - model.FILLET_INSET
    cone = 3.14159 * model.FILLET_DEFAULT / 3 * (r1 ** 2 + r1 * 0.5 + 0.5 ** 2)
    added = vols[None]["att_Q1"]["volume_mm3"] - vols[0.0]["att_Q1"]["volume_mm3"]
    assert 1.2 * cone < added < 2 * cone + 1e-6, (added, cone)
    pth = {k: v for k, v in vols[None].items() if v.get("pth")}
    assert list(pth) == ["via_pth_1"] and pth["via_pth_1"]["count"] == 2
    assert not any(k.startswith("via_") and not k.startswith("via_pth") for k in vols[None])  # the board has no vias
    proj = _project(bf, "builtin")
    info = {"volumes": vols[None]}
    k_fill = elmer.body_conductivity("via_pth_1", info, proj)
    proj["materials"]["pth_fill_k"] = 0.0
    k_empty = elmer.body_conductivity("via_pth_1", info, proj)
    assert k_empty == pytest.approx(model.via_k_eff(DRILL, 0.025, 398.0))
    assert k_fill == pytest.approx(model.via_k_eff(DRILL, 0.025, 398.0, 58.0))


@pytest.mark.skipif(not _gmsh_ok(), reason="Gmsh not available")
@pytest.mark.skipif(not _zstd_ok(), reason="zstandard not available (embedded 3D model)")
def test_tht_near_side_solder_inside_the_pad(tmp_path, monkeypatch):
    """The solder on a through-hole pad's own side stays FILLET_INSET inside
    the pad: its polygon's chords touching KiCad's true arcs left crescents of
    bare copper round it, which crashed Gmsh's threaded surface mesher (the
    KiCad TO-247's oval pads, case_studies/power_packages)."""
    import math
    from kitherm import model
    step = tmp_path / "to220_like.step"
    _step(step)
    bf = _board(tmp_path / "tht.kicad_pcb", step, "bottom")
    att = {}
    full = model.FILLET_INSET
    for inset in (0.0, full):
        monkeypatch.setattr(model, "FILLET_INSET", inset)
        out = tmp_path / f"out_{inset}"
        model.build(_project(bf, "builtin"), out_dir=out, log=lambda m: None)
        att[inset] = json.loads((out / "model.json").read_text())["volumes"]["att_Q1"]["cad_volume_mm3"]

    def gon(r):                                  # pad_polygon's 16-gon
        return 8 * r * r * math.sin(2 * math.pi / 16)
    ring = 2 * (gon(PAD / 2) - gon(PAD / 2 - full)) * 0.1    # two pads, 2 x 50 um of solder
    assert att[0.0] - att[full] == pytest.approx(ring, rel=0.02)
