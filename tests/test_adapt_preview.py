"""Adaptive meshing (adapt.py) and the Mesh step's pictures (preview.py)
on the small smoke-test board (kt_project.py).

- adapt.run: the coarse start and two refinements; the final mesh is kept
  and reused by the next run (one solve); --again starts over;
- the error estimate and the new sizes: finer where the error is, about
  `growth` x the elements; the geometric prediction of the rest;
- MeshPreview: the top / bottom / layer / section PNGs (cached), the 3D
  shells, the via rings.

About 10 s on one core.

    python -m pytest tests/test_adapt_preview.py -v
"""
import json
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kt_project as K  # noqa: E402

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
try:
    from kitherm.gmsh_loader import import_gmsh
    import_gmsh()
except Exception:          # noqa: BLE001
    pytest.skip("Gmsh is not available", allow_module_level=True)

from kitherm import adapt, model, results  # noqa: E402
from kitherm import project as P  # noqa: E402
from kitherm.preview import MeshPreview, read_msh  # noqa: E402

LOG = []


@pytest.fixture(scope="module")
def adapted(tmp_path_factory):
    pp = K.make_project(tmp_path_factory.mktemp("adapt"), power=1.0)
    proj = P.load(pp)
    hist = adapt.run(proj, "baseline", passes=2, log=LOG.append)
    return proj, hist


def test_adapt_passes(adapted):
    proj, hist = adapted
    assert [h["pass_"] for h in hist][:2] == [0, 1] and len(hist) <= 3
    assert all(h["T_max"]["Q1"] > 25.0 and h["error_pct"] > 0 for h in hist)
    assert hist[1]["elements"] != hist[0]["elements"]           # re-meshed with the estimated sizes
    assert "change_K" in hist[1]
    out = P.output_dir(proj)
    st = json.loads((out / adapt.STATE).read_text())
    assert st["case"] == "baseline" and st["elements"] == json.loads((out / "model.json").read_text())["elements"]
    r = json.loads((out / "baseline" / "adapt.json").read_text())
    assert r["history"] == hist
    assert not (out / "adapt_pass.json").exists() and not (out / "adapt_sizes.npz").exists()


def test_adapted_mesh_is_reused(adapted):
    proj, hist = adapted
    assert adapt.adapted_mesh(proj) is not None
    msgs = []
    again = adapt.run(proj, "other", passes=2, log=msgs.append)
    assert again == hist
    assert any("reusing the adapted mesh" in m for m in msgs)
    r = json.loads((P.output_dir(proj) / "other" / "adapt.json").read_text())
    assert r["reused"]["case"] == "baseline"
    # another mesh setting: the adapted mesh no longer applies
    assert adapt.adapted_mesh(dict(proj, mesh=dict(proj["mesh"], max=1.5))) is None


def test_estimate_and_new_sizes(adapted):
    proj, _ = adapted
    c = results.Case(P.output_dir(proj), "baseline")
    est = adapt.estimate(c)
    assert 0 < est["rel"] < 1
    assert len(est["eta2"]) == len(c.T) and (est["V"] > 0).all()
    hn, growth, err = adapt.new_sizes(est, 1.8, 0.1, 2.0)
    assert growth == pytest.approx(1.8, rel=0.05) and err < est["rel"]
    assert (hn >= 0.1 - 1e-12).all() and (hn <= 2.0 + 1e-12).all()
    # the worst elements get smaller, the best larger (or capped)
    worst, best = np.argmax(est["eta2"]), np.argmin(est["eta2"])
    assert hn[worst] < est["h"][worst] and hn[best] >= min(est["h"][best], 2.0) - 1e-9
    sm = adapt.size_map(c, hn, np.ones(len(hn), bool), 0.2)
    assert len(sm["h"]) == len(c.X) and sm["h"].max() <= 0.2 + 1e-12


def test_remaining():
    h = [dict(T_max={"Q1": 50.0}), dict(T_max={"Q1": 52.0})]
    r = adapt.remaining(h, dict(T_max={"Q1": 52.5}))                  # 2.0, then 0.5: r = 0.25
    assert r["Q1"] == pytest.approx(0.5 * 0.25 / 0.75)
    assert adapt.remaining(h, dict(T_max={"Q1": 54.0})) is None        # not shrinking
    assert adapt.remaining(h[:1], dict(T_max={"Q1": 52.5})) is None    # one change only
    assert adapt.remaining(h, dict(T_max={"Q1": 52.0}))["Q1"] == 0.0    # no change


def test_again_starts_over(tmp_path):
    pp = K.make_project(tmp_path, power=1.0)
    proj = P.load(pp)
    model.build(proj, log=LOG.append)
    h0 = adapt.run(proj, "baseline", passes=0, log=LOG.append)
    assert len(h0) == 1 and h0[0]["pass_"] == 0
    msgs = []
    h1 = adapt.run(proj, "baseline", passes=1, log=msgs.append, again=True)
    assert not any("reusing" in m for m in msgs)
    assert [h["pass_"] for h in h1] == [0, 1]


# ------------------------------------------------------------------ preview
def test_mesh_pictures(adapted):
    proj, _ = adapted
    out = P.output_dir(proj)
    mp = MeshPreview(out)
    for side in ("top", "bottom"):
        f, meta = mp.surface(side)
        assert f.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and meta["triangles"] > 0 and meta["vias"] == 1
        assert mp.surface(side)[1] == json.loads(json.dumps(meta))     # the cached picture (its saved meta)
    names = [lv["name"] for lv in mp.info["levels"]]
    assert "F.Cu" in names and "dielectric 2" in names
    f, meta = mp.layer("dielectric 2")
    assert meta["cells"] > 0 and meta["vias"] == 1 and f.exists()
    f, meta = mp.layer("In1.Cu", vias=False)
    assert meta["cells"] > 0 and meta["vias"] == 0
    with pytest.raises(ValueError):
        mp.layer("no such layer")
    f, meta = mp.section("x")                                           # through the board's middle
    assert meta["cells"] > 0 and meta["zscale"] >= 1.0
    f, meta = mp.section("y", 104.0, zscale=4)                          # through the via
    assert meta["vias"] == 1 and meta["zscale"] == 4
    with pytest.raises(ValueError):
        mp.section("x", 500.0)                                          # off the board


def test_mesh_shells(adapted):
    proj, _ = adapted
    blob = MeshPreview(P.output_dir(proj)).shells()
    n = struct.unpack("<I", blob[:4])[0]
    head = json.loads(blob[4:4 + n])
    assert len(blob) > 4 + n and json.dumps(head)
    names, xyz, tri, tag, tets, _ = read_msh(P.output_dir(proj) / "model.msh")
    assert len(xyz) and len(tri) and len(tets)
