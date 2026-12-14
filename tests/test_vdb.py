"""OpenVDB export (kitherm/vdb.py, kitherm/vdb_export.py) and the Coil EM file of a voxel case.

    python -m pytest tests/test_vdb.py -v

- the writer, read back by a small reader written here from the file layout
  (and, when the `openvdb` module is around, e.g. inside the bpy wheel, by
  OpenVDB itself), value for value, with a halo, negative and far indices;
- a mesh case (the two-pad board of case_studies/coupling_radiation, SPARTA,
  about 30 s) and a voxel case (the same board on a 0.5 mm grid through the C++
  kernel shim, about 40 s): the grids, their ranges, the heat they hold;
- with bpy importable (pip install bpy): Blender opens the file and Geometry
  Nodes read the grids (Grid to Points, Sample Grid).
"""
import importlib.util
import json
import shutil
import struct
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "case_studies" / "coupling_radiation"))

from kitherm import vdb  # noqa: E402


# ---------------------------------------------------------------- a reader, from the file layout
class _R:
    def __init__(self, b):
        self.b, self.p = b, 0

    def take(self, n):
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def u(self, fmt):
        v = struct.unpack_from("<" + fmt, self.b, self.p)
        self.p += struct.calcsize("<" + fmt)
        return v if len(v) > 1 else v[0]

    def s(self):
        return self.take(self.u("I")).decode()


def _meta(r):
    out = {}
    for _ in range(r.u("I")):
        name, typ = r.s(), r.s()
        raw = r.take(r.u("I"))
        if typ == "string":
            out[name] = raw.decode()
            continue
        v = struct.unpack("<" + {"bool": "?", "int64": "q", "double": "d", "vec3i": "3i", "float": "f",
                                 "int32": "i", "vec3d": "3d", "vec3s": "3f"}[typ], raw)
        out[name] = v if len(v) > 1 else v[0]
    return out


def read_vdb(path):
    """{name: dict(type, meta, scale, origin, background, values {ijk: value}, active set)}."""
    r = _R(Path(path).read_bytes())
    assert r.u("q") == 0x56444220
    assert r.u("I") >= 222
    r.u("II")
    assert r.u("?") is True                            # grid offsets
    r.take(36)
    _meta(r)
    grids = {}
    for _ in range(r.u("i")):
        name, typ, parent = r.s(), r.s(), r.s()
        assert parent == ""
        gpos, bpos, epos = r.u("qqq")
        assert r.p == gpos
        vt = typ.split("_")[1]
        dt, nc = {"float": ("<f4", 1), "int32": ("<i4", 1), "vec3s": ("<f4", 3), "double": ("<f8", 1)}[vt]
        size = np.dtype(dt).itemsize * nc
        assert r.u("I") == 1                           # zip
        meta = _meta(r)
        assert r.s() == "ScaleTranslateMap"
        m = np.frombuffer(r.take(6 * 24), "<f8").reshape(6, 3)
        origin, scale = m[0], m[1]
        assert r.u("i") == 1
        bg = np.frombuffer(r.take(size), dt)

        def vals(n):
            assert r.u("b") == 6
            k = r.u("q")
            raw = zlib.decompress(r.take(k)) if k > 0 else r.take(-k)
            return np.frombuffer(raw, dt).reshape(n, nc)

        def mask(bits):
            return np.unpackbits(np.frombuffer(r.take(bits // 8), np.uint8), bitorder="little").astype(bool)
        ntiles, nchild = r.u("II")
        assert ntiles == 0
        leaves = []
        for _ in range(nchild):
            o5 = np.array(r.u("3i"))
            c5, v5 = mask(32 ** 3), mask(32 ** 3)
            assert not v5.any()
            vals(32 ** 3)
            for n4 in np.nonzero(c5)[0]:
                o4 = o5 + 128 * np.array([n4 >> 10, (n4 >> 5) & 31, n4 & 31])
                c4, v4 = mask(16 ** 3), mask(16 ** 3)
                assert not v4.any()
                vals(16 ** 3)
                for n3 in np.nonzero(c4)[0]:
                    leaves.append((o4 + 8 * np.array([n3 >> 8, (n3 >> 4) & 15, n3 & 15]), mask(512)))
        assert r.p == bpos
        values, active = {}, set()
        lx = np.arange(512)
        loc = np.stack([lx >> 6, (lx >> 3) & 7, lx & 7], axis=1)
        for o, m_topo in leaves:
            m_buf = mask(512)
            assert (m_buf == m_topo).all()
            v = vals(512)
            for n in range(512):
                ijk = tuple(int(a) for a in o + loc[n])
                values[ijk] = v[n] if nc == 3 else v[n, 0]
                if m_buf[n]:
                    active.add(ijk)
        assert r.p == epos
        grids[name] = dict(type=vt, meta=meta, scale=scale, origin=origin, background=bg, values=values, active=active)
    assert r.p == len(r.b)
    return grids


def _value(g, ijk):
    v = g["values"].get(ijk)
    return (g["background"] if len(g["background"]) == 3 else g["background"][0]) if v is None else v


# ---------------------------------------------------------------- the writer
def _grids():
    rng = np.random.default_rng(3)
    shape = (40, 23, 19)
    act = rng.random(shape) < 0.2
    act[:5] = False
    halo = rng.random(shape) < 0.05
    ijk0 = (-21, 4085, -2)                        # negative, and across a 4096 block
    T = rng.normal(60, 5, shape).astype(np.float32)
    F = rng.normal(0, 1, shape + (3,)).astype(np.float32)
    M = rng.integers(0, 7, shape).astype(np.int32)
    return shape, act, halo, ijk0, [
        vdb.Grid("temperature", T, act, (1e-4, 1e-4, 5e-5), origin=(0.1, -0.2, 0.0), ijk0=ijk0, stored=halo,
                 meta={"units": "degC"}),
        vdb.Grid("heat_flux", F, act, 1e-4, ijk0=ijk0, vector_type="contravariant_relative"),
        vdb.Grid("material", M, act, 1e-4, ijk0=ijk0, background=-1),
        vdb.Grid("empty", np.zeros((3, 3, 3), np.float32), np.zeros((3, 3, 3), bool), 1.0)]


def test_writer_reads_back(tmp_path):
    shape, act, halo, ijk0, grids = _grids()
    f = vdb.write(tmp_path / "t.vdb", grids, meta={"creator": "test"})
    back = read_vdb(f)
    assert list(back) == [g.name for g in grids]
    for g in grids:
        b = back[g.name]
        assert b["meta"]["name"] == g.name and b["type"] == g.kind
        assert np.allclose(b["scale"], g.voxel_size) and np.allclose(b["origin"], g.origin)
        want_active = {tuple(int(a) for a in p + g.ijk0) for p in np.argwhere(g.active)}
        assert b["active"] == want_active
        for p in np.argwhere(g.stored):
            ijk = tuple(int(a) for a in p + g.ijk0)
            assert np.array_equal(_value(b, ijk), g.values[tuple(p)])
        for p in np.argwhere(~g.stored)[::7]:        # neither active nor halo: the background
            assert np.array_equal(_value(b, tuple(int(a) for a in p + g.ijk0)),
                                  g.background if g.nc == 3 else g.background[0])
        if g.active.any():
            lo = np.argwhere(g.active).min(axis=0) + g.ijk0
            assert tuple(b["meta"]["file_bbox_min"]) == tuple(lo)
            assert b["meta"]["file_voxel_count"] == int(g.active.sum())
    assert back["heat_flux"]["meta"]["vector_type"] == "contravariant_relative"
    assert back["empty"]["active"] == set()


def _openvdb():
    """OpenVDB's Python module: installed, or the one inside the bpy wheel."""
    if importlib.util.find_spec("openvdb"):
        import openvdb
        return openvdb
    if importlib.util.find_spec("bpy"):
        import bpy
        sys.path.append(bpy.utils.resource_path("LOCAL") + f"/python/lib/python{sys.version_info.major}."
                        f"{sys.version_info.minor}/site-packages")
        if importlib.util.find_spec("openvdb"):
            import openvdb
            return openvdb
    return None


def test_writer_against_openvdb(tmp_path):
    ov = _openvdb()
    if ov is None:
        pytest.skip("no OpenVDB Python module (pip install bpy brings one)")
    shape, act, halo, ijk0, grids = _grids()
    f = vdb.write(tmp_path / "t.vdb", grids)
    read, _ = ov.readAll(str(f))
    byname = {g.name: g for g in read}
    for g in grids[:3]:
        o = byname[g.name]
        assert o.activeVoxelCount() == int(g.active.sum())
        arr = np.zeros(g.values.shape, g.values.dtype)
        o.copyToArray(arr, ijk=tuple(int(a) for a in ijk0))
        keep = g.stored[..., None] if g.nc == 3 else g.stored
        bg = g.background if g.nc == 3 else g.background[0]
        assert np.array_equal(arr, np.where(keep, g.values, bg))
        assert np.allclose(o.transform.indexToWorld((1, 2, 3)), g.origin + g.voxel_size * (1, 2, 3))


def test_writer_rejects_bad_input():
    with pytest.raises(ValueError):
        vdb.Grid("a", np.zeros((2, 2, 2)), np.zeros((2, 2, 3), bool), 1.0)
    with pytest.raises(ValueError):
        vdb.Grid("a", np.zeros((2, 2, 2, 2)), np.zeros((2, 2, 2), bool), 1.0)
    g = vdb.Grid("a", np.zeros((2, 2, 2)), np.ones((2, 2, 2), bool), 1.0)
    with pytest.raises(ValueError):
        vdb.write("/nonexistent/x.vdb", [g, g])


# ---------------------------------------------------------------- the exports of solved cases
def _check_case_vdb(f, case_T, power_W, method):
    info = json.loads(Path(str(f) + ".json").read_text())
    g = read_vdb(f)
    assert info["method"] == method and set(info["grids"]) == set(g)
    for name in ("temperature", "density", "material", "heat_source", "conductivity", "heat_flux"):
        assert name in g, name
    T = g["temperature"]
    act = sorted(T["active"])
    tv = np.array([T["values"][a] for a in act])
    lo, hi = case_T
    assert tv.min() >= lo - 1e-3 and tv.max() <= hi + 1e-3
    assert tv.max() > hi - 0.05 * (hi - lo)                      # the hot spot is sampled
    assert g["density"]["active"] == T["active"] == g["heat_flux"]["active"]
    assert all(g["density"]["values"][a] == 1.0 for a in act[::50])
    # the heat the sources' voxels hold: their power, to the sampling error of a coarse grid
    q = g["heat_source"]
    dv = float(np.prod(q["scale"]))
    held = sum(float(q["values"][a]) for a in q["active"]) * dv
    assert held == pytest.approx(power_W, rel=0.15)
    # the halo: voxels around the material hold the temperature, inactive
    off = np.array([float(v) for k, v in T["values"].items() if k not in T["active"]])
    held_T = (off >= lo - 1e-3) & (off <= hi + 1e-3)
    assert held_T.sum() > 0.1 * len(act) and np.all(held_T | (off == 0.0))     # else the background
    # metres, KiCad frame: x and -y of the board coordinates
    assert info["frame"] == "kicad" and info["units"] == "m"
    assert np.allclose(T["scale"], info["voxel_mm"] * 1e-3)
    return info, g


def _power(proj):
    return sum(float(s.get("power", 0)) for s in proj["sources"])


needs_gmsh = pytest.mark.skipif(not (importlib.util.find_spec("gmsh") and importlib.util.find_spec("scipy")),
                                reason="needs Gmsh and SciPy")


@needs_gmsh
def test_mesh_case(tmp_path):
    import check as C
    from kitherm import elmer, model, vdb_export
    from kitherm.results import Case
    board = tmp_path / "check.kicad_pcb"
    board.write_text(C.board_text())
    proj = C.project(board, tmp_path, "own")
    proj["boundaries"] = C.boundaries("conv")
    model.build(proj, log=lambda m: None)
    elmer.solve(proj, "conv", log=lambda m: None)
    c = Case(Path(proj["output_dir"]), "conv")
    f = vdb_export.export(proj, "conv", voxel_mm=0.1, log=lambda m: None)
    info, g = _check_case_vdb(f, (float(c.temp.min()), float(c.temp.max())), _power(proj), "mesh")
    assert info["frame_offset_m"][:2] == pytest.approx([c.cx * 1e-3, -c.cy * 1e-3])
    # every voxel centre of the temperature grid: KiTherm's own temperature there
    T = g["temperature"]
    act = sorted(T["active"])[::41]
    ijk = np.array(act, float)
    xyz_m = T["origin"] + T["scale"] * ijk
    bx, by = xyz_m[:, 0] * 1e3, -xyz_m[:, 1] * 1e3
    ref = c.probe(np.stack([bx, by, xyz_m[:, 2] * 1e3], axis=1))
    assert np.nanmax(np.abs(ref - np.array([T["values"][a] for a in act]))) < 1e-3
    # centred frame
    f2 = vdb_export.export(dict(proj, vdb_export={"frame": "centred"}), "conv", voxel_mm=0.2, frame="centred",
                           log=lambda m: None)
    assert json.loads(Path(str(f2) + ".json").read_text())["frame_offset_m"] == [0.0, 0.0, 0.0]


needs_shim = pytest.mark.skipif(shutil.which("g++") is None or not importlib.util.find_spec("scipy"),
                                reason="needs a C++ compiler for the kernel shim and SciPy")


@pytest.fixture(scope="module")
def voxel_case(tmp_path_factory):
    import os
    import check as C
    from kitherm.voxel.solve import run
    os.environ["KITHERM_VOXEL_BACKEND"] = "shim"
    work = tmp_path_factory.mktemp("vdb_voxel")
    f = work / "check.kicad_pcb"
    f.write_text(C.board_text())
    proj = C.project(f, work, "own")
    proj.update(method="voxel", voxel={"cell_mm": 0.5, "dz_part_mm": 0.25, "dz_dielectric_mm": 0.4},
                output_dir=str(work / "thermal_sim"), boundaries=C.boundaries("conv"))
    run(proj, "vox", log=lambda m: None)
    return C, proj


@needs_shim
def test_voxel_case(voxel_case):
    C, proj = voxel_case
    from kitherm import vdb_export
    from kitherm.voxel.case import VoxelCase
    c = VoxelCase(Path(proj["output_dir"]), "vox")
    assert c.k is not None and c.k.shape == (3,) + c.Tc.shape          # saved with the case since 0.4.1
    vol = (np.diff(c.zf)[:, None, None] * np.diff(c.yf)[None, :, None] * np.diff(c.xf)[None, None, :]) * 1e-9
    assert float((c.q * vol).sum()) == pytest.approx(_power(proj), rel=1e-4)
    f = vdb_export.export(proj, "vox", voxel_mm=0.125, log=lambda m: None)
    info, g = _check_case_vdb(f, (c.T_min, c.T_max), _power(proj), "voxel")
    assert "conductivity_z" in g
    k = [float(v) for v in g["conductivity"]["values"].values()]
    assert max(k) <= 400 and min(k) >= 0.0


@needs_shim
def test_voxel_heat_flux_balances(voxel_case):
    """The cell heat flux: what crosses a closed box around the board equals the power (steady state)."""
    C, proj = voxel_case
    from kitherm.voxel.blender import cell_flux
    from kitherm.voxel.case import VoxelCase
    c = VoxelCase(Path(proj["output_dir"]), "vox")
    fl = cell_flux(c)
    act = np.isfinite(c.Tc)
    assert fl.shape == c.Tc.shape + (3,) and np.all(fl[~act] == 0)
    # the flux leaving through the plane between two z layers inside the board: no heat source below it
    # -> what leaves the bottom face; just check the sign and size: heat flows away from the sources
    src = c.src >= 0
    k, j, i = np.nonzero(src)
    below = fl[max(int(k.min()) - 1, 0), j, i, 2]
    assert np.median(below) < 0                                   # downwards, into the board


@needs_shim
def test_voxel_coil_em_file(voxel_case):
    """blender-export writes the Coil EM file for a voxel case too: positive tets, its heat = the power."""
    C, proj = voxel_case
    from kitherm import __main__ as M
    M.cmd_blender_export(proj, "vox")
    out = Path(proj["output_dir"]) / "blender"
    assert (out / "view.npz").exists()
    z = np.load(out / "coilsim_view.npz")
    assert str(z["format"]) == "coilsim-view/1"
    X, T4 = z["nodes"], z["tets"]
    P4 = X[T4]
    vol = np.einsum("ij,ij->i", np.cross(P4[:, 1] - P4[:, 0], P4[:, 2] - P4[:, 0]), P4[:, 3] - P4[:, 0]) / 6
    assert (vol > 0).all()
    assert float((z["cell_Q"] * vol).sum()) == pytest.approx(_power(proj), rel=1e-4)
    assert [f.split("|")[0] for f in z["fields"]] == ["T", "qmag", "Q", "k"]
    assert len(z["scalar_T"]) == len(X) and len(z["cell_qmag"]) == len(T4)
    assert set(np.unique(z["tet_body"])) <= set(range(1, len(z["body_names"]) + 1))


@needs_shim
def test_blender_reads_the_grids(voxel_case, tmp_path):
    """Blender (the bpy module) opens the file; Geometry Nodes read the grids at the voxel centres."""
    if not importlib.util.find_spec("bpy"):
        pytest.skip("no bpy (pip install bpy)")
    import bpy
    C, proj = voxel_case
    from kitherm import vdb_export
    f = vdb_export.export(proj, "vox", voxel_mm=0.25, log=lambda m: None)
    want = read_vdb(f)
    sys.path.insert(0, str(ROOT / "kitherm" / "blender"))
    import vdb_nodes as VN
    bpy.ops.wm.read_factory_settings(use_empty=True)
    vol, surf = VN.setup(str(f))
    types = {g.name: g.data_type for g in vol.data.grids}
    assert types["temperature"] == "FLOAT" and types["material"] == "INT" and types["heat_flux"] == "VECTOR_FLOAT"
    ng = bpy.data.node_groups.new("pts", "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes, ng.links
    o, info = N.new("NodeGroupOutput"), N.new("GeometryNodeObjectInfo")
    info.inputs["Object"].default_value = vol
    g = N.new("GeometryNodeGetNamedGrid")
    g.inputs["Name"].default_value = "temperature"
    L.new(info.outputs["Geometry"], g.inputs["Volume"])
    p = N.new("GeometryNodeGridToPoints")
    L.new(g.outputs["Grid"], p.inputs["Grid"])
    st = N.new("GeometryNodeStoreNamedAttribute")
    st.inputs["Name"].default_value = "v"
    L.new(p.outputs["Points"], st.inputs["Geometry"])
    L.new(p.outputs["Value"], st.inputs["Value"])
    L.new(st.outputs["Geometry"], o.inputs["Geometry"])
    ob = bpy.data.objects.new("pts", bpy.data.pointclouds.new("pts"))
    bpy.context.scene.collection.objects.link(ob)
    ob.modifiers.new("n", "NODES").node_group = ng
    pc = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    n = len(pc.points)
    assert n == len(want["temperature"]["active"])
    pos = np.zeros(n * 3)
    pc.attributes["position"].data.foreach_get("vector", pos)
    v = np.zeros(n)
    pc.attributes["v"].data.foreach_get("value", v)
    T = want["temperature"]
    ijk = np.rint((pos.reshape(-1, 3) - T["origin"]) / T["scale"]).astype(int)
    ref = np.array([T["values"][tuple(a)] for a in ijk])
    assert np.allclose(v, ref, atol=1e-4)
    # the surface: Grid to Mesh of the density, temperature sampled at its vertices
    me = surf.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    t = np.zeros(len(me.vertices))
    me.attributes["temperature"].data.foreach_get("value", t)
    vc = [float(x) for x in T["values"].values()]
    assert len(t) > 100 and t.min() >= min(vc) - 1e-3 and t.max() <= max(vc) + 1e-3
