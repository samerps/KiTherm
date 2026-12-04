"""Contacts (a cold plate through the solder mask or a TIM: h of thousands)
are lumped in the own solver's assembly, so a thin, poorly conducting layer
cannot dip below the plate temperature (issue #22: the buck DC-DC example
with the cold-plate preset read 23.99 C under a 25 C plate). Ordinary
convection (h of tens) keeps the consistent face matrix, as Elmer."""
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.sparse.linalg import spsolve

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import fem  # noqa: E402

LUMP_H = fem.ROBIN_LUMP_H          # the shipped threshold (the tests patch the module attribute)


def _slab(n=9, L=8e-3, t=0.15e-3, nz=2):
    """A thin laminate slab (m): 1 mm in-plane cells, 75 um thick (flat tets);
    bottom faces id 1, one top corner cell id 2 (the heat), the rest id 3."""
    xs, zs = np.linspace(0, L, n), np.linspace(0, t, nz + 1)
    idx = lambda i, j, k: (k * n + j) * n + i  # noqa: E731
    X = np.array([[x, y, z] for z in zs for y in xs for x in xs])
    six = [(0, 1, 3, 7), (0, 1, 7, 5), (0, 5, 7, 4), (0, 3, 2, 7), (0, 2, 6, 7), (0, 6, 4, 7)]
    tets, tris, bnd = [], [], []
    for k in range(nz):
        for j in range(n - 1):
            for i in range(n - 1):
                c = [idx(i + a, j + b, k + d) for d in (0, 1) for b in (0, 1) for a in (0, 1)]
                tets += [[c[q] for q in s] for s in six]
    for j in range(n - 1):
        for i in range(n - 1):
            for k, gid in ((0, 1), (nz, 2 if i == 0 and j == 0 else 3)):
                a, b, c, d = idx(i, j, k), idx(i + 1, j, k), idx(i, j + 1, k), idx(i + 1, j + 1, k)
                tris += [[a, b, d], [a, d, c]]
                bnd += [gid, gid]
    return X, np.array(tets), np.array(tris), np.array(bnd)


def _solve(h, monkeypatch, lump_h):
    monkeypatch.setattr(fem, "ROBIN_LUMP_H", lump_h)
    X, tet, tri, bnd = _slab()
    setup = dict(k={1: np.diag([0.3] * 3)}, q={}, sigma=5.67e-8,
                 bcs=[dict(ids=[1], type="convection", h=h, Te=25.0, eps=0.0, Tr=25.0),
                      dict(ids=[2], type="flux", q=20000.0)])
    K, f, *_ = fem.assemble(X, tet, np.ones(len(tet), int), tri, bnd, setup)
    return K, spsolve(K.tocsc(), f)


def test_contact_stays_above_the_plate(monkeypatch):
    _, T_old = _solve(12500.0, monkeypatch, float("inf"))     # every Robin term consistent (before)
    assert T_old.min() < 25.0 - 0.05                           # the undershoot this guards against
    _, T = _solve(12500.0, monkeypatch, LUMP_H)
    assert T.min() >= 25.0 - 1e-9 and T.max() > 30.0


def test_convection_keeps_the_consistent_matrix(monkeypatch):
    K_default, _ = _solve(10.0, monkeypatch, LUMP_H)
    K_consistent, _ = _solve(10.0, monkeypatch, float("inf"))
    assert abs(K_default - K_consistent).max() == pytest.approx(0.0)


def test_lumping_keeps_the_total(monkeypatch):
    """Lumped or not, the contact removes the same heat at a uniform field."""
    K_l, _ = _solve(12500.0, monkeypatch, 1000.0)
    K_c, _ = _solve(12500.0, monkeypatch, float("inf"))
    one = np.ones(K_l.shape[0])
    assert np.allclose(K_l @ one, K_c @ one)
