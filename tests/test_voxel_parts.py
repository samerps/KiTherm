"""STEP part models and local refinement on the voxel grid (plan phases 4-5):
how overlapping solids share cells, how mixed cells conduct, and the graded
grid lines. Pure NumPy; the solves are in test_voxel_method.py and
case_studies/voxel_parts."""
import numpy as np
import pytest


@pytest.fixture
def multi_die_part(monkeypatch):
    from types import SimpleNamespace
    from kitherm import parts3d as X
    from kitherm.voxel import partgrid as PG

    ids = [("s1", None), ("die2_region_r1", "die_region"), ("die2", "die"),
           ("die1", "die"), ("die1_attach", "attach"), ("substrate", "substrate")]
    info = dict(ok=True, model={}, rows=[dict(id=i, added=a) for i, a in ids])
    meshes = {}
    for n, (ident, _) in enumerate(ids):
        tri = _box(n, n + 0.5, 0, 0.5, 0, 0.5)
        meshes[ident] = (tri.reshape(-1, 3), np.arange(tri.size // 3).reshape(-1, 3))
    monkeypatch.setattr(X, 'part_info', lambda *a, **kw: info)
    monkeypatch.setattr(X, '_row_meshes', lambda i: meshes)
    monkeypatch.setattr(X, 'placement', lambda *a: np.eye(4)[:3].ravel())
    monkeypatch.setattr(X, 'board_placement', lambda *a: None)
    monkeypatch.setattr(X, 'pad_contacts', lambda *a: [])
    board = SimpleNamespace(footprint=lambda ref: SimpleNamespace(side='top', pads=[]))
    src = dict(ref='U1', attach={}, body_model=dict(solids=[
        dict(id=i, name=i, k=130, role='source' if a in ('die', 'die_region') else 'conductor',
             power=0.7 if a in ('die', 'die_region') else 0) for i, a in ids]))
    return PG, board, src, meshes


def test_read_multi_die_part_preserves_sources_and_refines_regions(multi_die_part):
    PG, board, src, meshes = multi_die_part
    p = PG.read_part({}, board, src, 0, 0, 0)
    assert [s['id'] for s in p['solids']] == [
        's1', 'substrate', 'die1_attach', 'die2', 'die1', 'die2_region_r1']
    assert sum(s['power'] for s in p['solids']) == pytest.approx(2.1)
    for ident in ('die1', 'die2', 'die2_region_r1'):
        for ax in (0, 1):
            points = meshes[ident][0][:, ax] * 1e-3
            assert points.min() in p['lines'][ax]
            assert points.max() in p['lines'][ax]


def test_missing_part_solid_reports_ref_and_id(multi_die_part):
    PG, board, src, meshes = multi_die_part
    del meshes['die1']
    with pytest.raises(ValueError, match='U1: configured solids.*die1'):
        PG.read_part({}, board, src, 0, 0, 0)


def _box(x0, x1, y0, y1, z0, z1):
    """A closed triangle surface of a box (m)."""
    v = np.array([[x, y, z] for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)], float)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tri = [(a, b, c) for a, b, c, d in quads] + [(a, c, d) for a, b, c, d in quads]
    return v[np.array(tri)]


def _part(solids, ks=58.0):
    allt = np.concatenate([s["tri"].reshape(-1, 3) for s in solids])
    return dict(ref="X", side="top", solids=solids, solder=[], ks=ks, zb=0.0,
                box=(allt.min(0), allt.max(0)), levels=[])


def _grid(n=8, h=1e-3, nz=4, dz=1e-3):
    from kitherm.voxel.grid import Grid
    return Grid(np.arange(n + 1) * h, np.arange(n + 1) * h, np.arange(nz + 1) * dz)


def _fill(part, g, s=4):
    from kitherm.voxel import partgrid as PG
    sh = g.shape
    kx, ky, kz, q, fill = (np.zeros(sh) for _ in range(5))
    own, att = PG.fill_part(part, g, g.zc, g.xf, g.yf, s, kx, ky, kz, q, fill)
    return own, kx, ky, kz, q


def test_later_solid_wins_where_solids_overlap():
    """A moulding drawn over its tab (as KiCad's TO-252 is): the tab, listed
    later, keeps its cells, as in the mesh method's fragment."""
    g = _grid()
    mould = dict(id="s1", name="moulding", k=0.8, power=0.0, tri=_box(0, 8e-3, 0, 8e-3, 0, 4e-3))
    tab = dict(id="s2", name="tab", k=260.0, power=0.0, tri=_box(2e-3, 6e-3, 2e-3, 6e-3, 0, 2e-3))
    own, kx, ky, kz, q = _fill(_part([mould, tab]), g)
    assert own["s2"][0:2, 2:6, 2:6].all() and not own["s1"][0:2, 2:6, 2:6].any()
    assert np.allclose(kz[0:2, 2:6, 2:6], 260.0) and np.allclose(kz[2:, 2:6, 2:6], 0.8)
    own, *_ = _fill(_part([tab, mould]), g)            # listed the other way round: the moulding wins
    assert own["s1"][0:2, 2:6, 2:6].all()


def test_mixed_cell_conducts_like_its_materials():
    """A cell half tab, half moulding (split along x): along x the halves are
    in series, along y and z in parallel."""
    g = _grid(n=4, nz=1)
    mould = dict(id="s1", name="moulding", k=1.0, power=0.0, tri=_box(0, 4e-3, 0, 4e-3, 0, 1e-3))
    tab = dict(id="s2", name="tab", k=100.0, power=0.0, tri=_box(0, 1.5e-3, 0, 4e-3, 0, 1e-3))
    own, kx, ky, kz, q = _fill(_part([mould, tab]), g)
    c = (0, 2, 1)                                        # x in [1, 2] mm: half tab, half moulding
    assert kx[c] == pytest.approx(2 / (1 / 100 + 1 / 1))
    assert ky[c] == pytest.approx(50.5) and kz[c] == pytest.approx(50.5)


def test_heat_goes_to_the_die_share_of_each_cell():
    g = _grid(n=4, nz=1)
    die = dict(id="die", name="die", k=149.0, power=2.0, tri=_box(0.5e-3, 3.5e-3, 0.5e-3, 3.5e-3, 0, 1e-3))
    own, kx, ky, kz, q = _fill(_part([die]), g)
    assert q.sum() == pytest.approx(2.0)
    assert q[0, 1, 1] == pytest.approx(2 * q[0, 0, 1])   # a full cell against a half-filled edge cell
    assert q[0, 0, 0] == 0                               # a quarter-filled corner is air: no heat there


def test_local_lines_follow_the_zones():
    from kitherm.voxel.raster import local_lines
    must = [-25e-3, 25e-3, -3e-3, 3e-3, -0.4e-3, 0.4e-3]
    x = local_lines(must, [(-4e-3, 4e-3)], 0.8e-3, 0.1e-3, 1.25)
    d = np.diff(x)
    for m in must:
        assert np.abs(x - m).min() < 1e-12                 # every mandatory line is a grid line
    inside = (x[:-1] >= -4e-3) & (x[1:] <= 4e-3)
    assert d[inside].max() <= 0.1e-3 * 1.05
    assert d.max() <= 0.8e-3 * 1.05
    assert (d[1:] / d[:-1]).max() < 1.25 * 1.15 and (d[:-1] / d[1:]).max() < 1.25 * 1.15
    assert len(x) < 0.5 * (50 / 0.1)                       # far fewer than uniform 0.1 mm cells


def test_part_cells_grow_in_z():
    from kitherm.voxel.raster import _span
    st = _span(10e-3, 0.1e-3, 1.25, 0.5e-3)
    assert st.sum() == pytest.approx(10e-3)
    assert st[0] < 0.11e-3 and st[-1] < 0.11e-3 and st.max() <= 0.55e-3
    assert len(st) < 40


def test_attach_fill_reaches_the_laminate():
    """Where no copper lies under a box source's attach (contact: whole body,
    no copper), the attach fills the outer copper level down to the laminate,
    as the mesh method does; where copper lies, the copper stays."""
    from kitherm.voxel.grid import Grid
    from kitherm.voxel.raster import _fill_gap, face_G_inplane
    g = Grid(np.arange(9) * 0.5e-3, np.arange(9) * 0.5e-3, np.array([0, 35e-6]))
    sh = g.shape
    kx, ky, kz, fill = np.zeros(sh), np.zeros(sh), np.zeros(sh), np.zeros(sh)
    sq = lambda a, b: [np.array([[a, a], [b, a], [b, b], [a, b]])]
    cu = [sq(0.0, 1e-3)]                                   # copper in the corner cells 0-1
    att = [sq(0.5e-3, 3.5e-3)]                             # the attach over cells 1-6
    Gx, Gy = face_G_inplane(cu, g.xf, g.yf, 4, 385.0, 0.0, 35e-6)
    G = {0: (Gx, Gy)}
    m = _fill_gap(att, cu, 385.0, 58.0, g, 0, 4, kx, ky, kz, fill, G)
    assert m[3, 3] and kz[0, 3, 3] == pytest.approx(58.0) and fill[0, 3, 3] == pytest.approx(1.0)
    assert not m[0, 0]                                     # copper only, no attach: left alone
    assert not m[1, 1]                                     # all copper under the attach: the copper's cell stays
    # in-plane between two attach cells: k t w / dx
    assert G[0][0][3, 3] == pytest.approx(58.0 * 35e-6 * 0.5e-3 / 0.5e-3)
    assert G[0][0][3, 6] == 0.0 and not m[3, 7]           # past the attach: air
