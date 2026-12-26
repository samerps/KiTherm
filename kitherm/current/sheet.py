"""The electrical solve of one net: a triangle mesh per copper layer (Gmsh),
the layers joined by the via and plated-hole barrels, linear finite elements.

Unknown: the voltage at each mesh node. The nodes on the outline of a pad that
carries a current are one unknown, so a pad is one voltage. Lengths are in mm, resistivity in
ohm mm, currents in A.
"""
from __future__ import annotations

import numpy as np

from .. import kicad
from ..fem import Linear, _default_kind
from . import copper as C

RHO20 = 1.724e-5      # ohm mm at 20 C: annealed copper, 100% IACS (1.724e-8 ohm m)
ALPHA = 3.93e-3       # 1/K at 20 C (IEC 60028)
TIE_TOL = 2e-3        # mm: a mesh node this close to a pad's or a drill's outline belongs to it
CIRCLE_ELEMENTS = 16  # triangles round a full circle: drill rims and round copper ends


def rho(T):
    """Copper's resistivity (ohm mm) at T (C)."""
    return RHO20 * (1 + ALPHA * (np.asarray(T, float) - 20.0))


class NotConnected(ValueError):
    """The net's copper does not join two pads that share a current."""


class Net:
    """The mesh of one net and its solve.

    faces_of(gmsh, barrels) -> ({layer: [(2, tag)]}, {(barrel, layer)} already
    drilled): copper.from_kicad or from_board. terminals: spec.Terminal list.
    layers: [(z centre, thickness)] of the copper layers in mm, top first."""

    def __init__(self, gmsh, faces_of, terminals, barrels, layers, plating: float, size: float, custom=True):
        self.terminals, self.barrels, self.layers = terminals, barrels, layers
        self.plating = plating
        nt, nl = len(terminals), len(layers)
        contacts = self._contacts(terminals, barrels, [t for _, t in layers], custom)
        gmsh.model.add("_kt_net")
        try:
            faces, drilled = faces_of(gmsh, barrels)
            # (from_kicad may have given a slot its real outline)
            for c in contacts:
                if c["barrel"] is not None:
                    c["ring"] = barrels[c["barrel"]].ring
            faces = C.cut(gmsh, faces, {k: [c["ring"] for c in contacts if c["layer"] == k
                                            and (c["barrel"], k) not in drilled] for k in faces})
            xy, tri, lay = self._mesh(gmsh, faces, size)
        finally:
            gmsh.model.remove()
        # the nodes on each pad's contact are one unknown; pads that touch share it
        parent = list(range(nt))

        def root(i):
            while parent[i] != i:
                i = parent[i]
            return i

        def join(i, j):
            i, j = sorted((root(i), root(j)))
            parent[j] = i
        node_layer = np.full(len(xy), -1)
        node_layer[tri] = lay[:, None]
        tied = np.full(len(xy), -1)
        rims: dict = {}                  # (barrel, layer) -> its rim's mesh nodes, or -1 - the terminal it lies in
        for k in range(nl):
            on = np.nonzero(node_layer == k)[0]
            on = on[np.argsort(xy[on, 0])]
            pads = [c for c in contacts if c["layer"] == k and c["id"] is not None]
            holes = [c for c in contacts if c["layer"] == k and c["id"] is None]
            for c in pads:
                hit = _nodes_on(xy, on, c["ring"], barrels[c["barrel"]] if c["barrel"] is not None else None)
                for q in np.unique(tied[hit][tied[hit] >= 0]):
                    join(q, c["id"])
                tied[hit] = c["id"]
            for i, a in enumerate(pads):
                for b in pads[i + 1:]:
                    if root(a["id"]) != root(b["id"]) and C.touch(a["ring"], b["ring"]):
                        join(a["id"], b["id"])
            for c in holes:
                hit = _nodes_on(xy, on, c["ring"], barrels[c["barrel"]])
                inside = next((p for p in pads if C.touch(p["ring"], c["ring"])), None)
                if inside is not None:                   # a via in a soldered pad
                    tied[hit] = inside["id"]
                    rims[c["barrel"], k] = -1 - inside["id"]
                elif len(hit):
                    rims[c["barrel"], k] = hit
        self.term_node = np.array([root(i) for i in range(nt)])
        self.node = np.where(tied >= 0, self.term_node[np.maximum(tied, 0)], nt + np.arange(len(xy)))
        self.n = nt + len(xy)
        self.xy, self.tri, self.tri_layer = xy, tri, lay
        # linear triangles: shape-function gradients (1/mm)
        p = xy[tri]
        a, b = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
        det = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
        self.area = np.abs(det) / 2
        self.thick = np.array([t for _, t in layers])[lay]
        g = np.empty((len(tri), 3, 2))
        g[:, 1] = np.stack([b[:, 1], -b[:, 0]], 1) / det[:, None]
        g[:, 2] = np.stack([-a[:, 1], a[:, 0]], 1) / det[:, None]
        g[:, 0] = -g[:, 1] - g[:, 2]
        self.grad = g
        self._join_layers(rims)

    def _join_layers(self, rims: dict):
        """The barrels. Between one layer it touches and the next a barrel is
        a resistor, fed evenly round its rim: it sees the rim's mean voltage.
        The rim itself stays a hole in the sheet, with the plating round it:
        a line of copper as wide as the plating and as high as the part of the
        barrel that helps the current past the hole (its first harmonic dies
        out over one radius along the barrel). Holding the rim at one voltage
        instead, as if the hole were solid copper, read 4% low on a net with
        vias in the current's way."""
        rows, cols, vals, shape, owner = [], [], [], [], []
        ring = []                        # (node, node, section / length, barrel)
        z = [c for c, _ in self.layers]
        for i, v in enumerate(self.barrels):
            ks = [k for k in range(v.layers[0], v.layers[1] + 1) if (i, k) in rims]
            ends = {}
            for k in ks:
                hit = rims[i, k]
                if not isinstance(hit, np.ndarray):
                    ends[k] = ([self.term_node[-1 - hit]], [1.0])
                    continue
                d = self.xy[hit] - (v.x, v.y)
                hit = hit[np.argsort(np.arctan2(d[:, 1], d[:, 0]))]
                nxt = np.roll(hit, -1)
                gap = np.hypot(*(self.xy[nxt] - self.xy[hit]).T)
                w = gap + np.roll(gap, 1)
                ends[k] = (self.node[hit], w / w.sum() if w.sum() > 0 else np.full(len(hit), 1 / len(hit)))
                r = v.rim / (2 * np.pi)
                high = self.layers[k][1]
                for to, stop in (([q for q in ks if q < k][-1:], v.layers[0]), ([q for q in ks if q > k][:1], v.layers[1])):
                    high += r * (np.tanh(abs(z[to[0]] - z[k]) / (2 * r)) if to else np.tanh(abs(z[stop] - z[k]) / r))
                near = (gap > 0) & (gap < v.rim / 4)
                ring += [(a, b, self.plating * high / g, i) for a, b, g in
                         zip(self.node[hit][near], self.node[nxt][near], gap[near])]
            for a, b in zip(ks, ks[1:]):
                for (nodes, w), sign in ((ends[a], 1.0), (ends[b], -1.0)):
                    rows += [len(shape)] * len(nodes)
                    cols += list(nodes)
                    vals += list(sign * np.asarray(w))
                shape.append(v.section(self.plating) / abs(z[a] - z[b]))
                owner.append(i)
        from scipy import sparse
        self.link = sparse.csr_matrix((vals, (rows, cols)), shape=(len(shape), self.n))    # link x node: V drop along it
        self.link_shape, self.link_barrel = np.array(shape, float), np.array(owner, int)
        self.ring = np.array([r[:2] for r in ring], int).reshape(-1, 2)
        self.ring_shape = np.array([r[2] for r in ring], float)
        self.ring_barrel = np.array([r[3] for r in ring], int)

    @staticmethod
    def _contacts(terminals, barrels, thickness, custom):
        """What is cut out of the sheets, as dict(id, layer, ring, barrel):
        the pads (id: the terminal) and the drill holes. A plated hole that is
        a terminal has its id on every layer (its soldered lead), any other
        hole None."""
        nl = len(thickness)
        out = []
        for q, t in enumerate(terminals):
            for p in t.pads:
                for k in _pad_layers(p, nl):
                    out += [dict(id=q, layer=k, ring=r, barrel=None) for r in C.pad_contacts(p, thickness[k], custom)]
        lead = {id(p): q for q, t in enumerate(terminals) for p in t.pads}
        for i, b in enumerate(barrels):
            for k in range(b.layers[0], b.layers[1] + 1):
                out.append(dict(id=lead.get(id(b.pad)), layer=k, ring=b.ring, barrel=i))
        return out

    @staticmethod
    def _mesh(gmsh, faces, size):
        """2D mesh of every face -> node x, y; triangles; each one's layer."""
        gmsh.model.occ.synchronize()
        tag = gmsh.model.addPhysicalGroup(2, [t for fs in faces.values() for _, t in fs])      # (mesh nothing else)
        opts = {"Mesh.MeshSizeMax": size, "Mesh.MeshSizeMin": 0.0, "Mesh.MeshSizeFromPoints": 0,
                "Mesh.MeshSizeFromCurvature": CIRCLE_ELEMENTS, "Mesh.MeshSizeExtendFromBoundary": 1,
                "Mesh.Algorithm": 6, "Mesh.ElementOrder": 1}
        keep = {o: gmsh.option.getNumber(o) for o in opts}
        try:
            for o, v in opts.items():
                gmsh.option.setNumber(o, v)
            gmsh.model.mesh.generate(2)
        finally:
            for o, v in keep.items():
                gmsh.option.setNumber(o, v)
        gmsh.model.removePhysicalGroups([(2, tag)])
        nt, xyz, _ = gmsh.model.mesh.getNodes()
        at = np.zeros(int(nt.max()) + 1, int)
        at[nt.astype(int)] = np.arange(len(nt))
        tris, lay = [], []
        for k, fs in faces.items():
            for _, f in fs:
                t = gmsh.model.mesh.getElementsByType(2, f)[1].astype(int)
                if not len(t):
                    raise RuntimeError(f"a copper shape on layer {k + 1} could not be meshed")
                tris.append(at[t].reshape(-1, 3))
                lay.append(np.full(len(tris[-1]), k))
        return xyz.reshape(-1, 3)[:, :2], np.concatenate(tris), np.concatenate(lay)

    # ------------------------------------------------------------ the solve
    def solve(self, currents: list, T=20.0, T_barrel=None) -> list[dict]:
        """One solution per list of amps (into the copper at each terminal,
        summing to zero). T: the copper's temperature in C, one value or one
        per triangle; T_barrel: one value or one per barrel (default: T's mean). Each: V per terminal (the first is 0), loss_W, of
        which via_W; w (W per triangle), J (A/mm2 per triangle), link_I,
        barrel_W (W per barrel); V_node (NaN on copper that carries nothing)."""
        from scipy import sparse
        from scipy.sparse.csgraph import connected_components
        if T_barrel is None:
            T_barrel = np.mean(T)
        r = np.broadcast_to(rho(T), self.area.shape)
        ke = np.einsum("eia,eja->eij", self.grad, self.grad) * (self.area * self.thick / r)[:, None, None]
        nd = self.node[self.tri]
        rb = np.broadcast_to(rho(T_barrel), (len(self.barrels),))
        g = self.link_shape / rb[self.link_barrel]
        gr = self.ring_shape / rb[self.ring_barrel]
        a, b = self.ring.T
        K = sparse.csr_matrix((np.concatenate([ke.ravel(), gr, gr, -gr, -gr]),
                               (np.concatenate([np.repeat(nd, 3, 1).ravel(), a, b, a, b]),
                                np.concatenate([np.tile(nd, (1, 3)).ravel(), a, b, b, a]))), shape=(self.n, self.n))
        K = (K + self.link.T @ sparse.diags(g) @ self.link).tocsr()
        K.sum_duplicates()
        pattern = sparse.csr_matrix((np.ones(K.nnz), K.indices, K.indptr), K.shape)
        lab = connected_components(pattern, directed=False)[1]
        used = [q for q in range(len(self.terminals)) if any(c[q] for c in currents)]
        ground = self.term_node[used[0]]
        for q in used:
            if lab[self.term_node[q]] != lab[ground]:
                raise NotConnected(f"{self.terminals[used[0]].name} and {self.terminals[q].name} are not joined by the "
                                   "net's copper")
        on = lab == lab[ground]
        free = np.nonzero(on & (np.arange(self.n) != ground))[0]
        A = K[free][:, free].tocsr()
        rhs = []
        for c in currents:
            f = np.zeros(self.n)
            np.add.at(f, self.term_node, c)
            rhs.append(f[free])
        kind = _default_kind(None)
        lin = Linear("scipy-direct" if kind == "lowmem" else kind, backend="cpu")
        out = []
        for x in lin.solve_many(A, rhs):
            V = np.full(self.n, np.nan)
            V[free], V[ground] = x, 0.0
            E = np.einsum("eia,ei->ea", self.grad, np.nan_to_num(V[nd]))
            J = np.linalg.norm(E, axis=1) / r
            w = J ** 2 * r * self.area * self.thick
            v0 = np.nan_to_num(V)
            i = (self.link @ v0) * g
            wb = np.bincount(self.link_barrel, i ** 2 / g, len(self.barrels)) + np.bincount(
                self.ring_barrel, gr * (v0[a] - v0[b]) ** 2, len(self.barrels))
            out.append(dict(V=[float(V[n]) for n in self.term_node], loss_W=float(w.sum() + wb.sum()), via_W=float(wb.sum()),
                            w=w, J=J, link_I=i, barrel_W=wb, V_node=V[self.node]))
        return out


def _nodes_on(xy, on, ring, barrel):
    """The mesh nodes (of `on`, sorted by x) on or inside a pad's contact or a
    drill hole. A round hole by its radius: KiCad's is a true circle."""
    ring = np.asarray(ring)
    (x0, y0), (x1, y1) = ring.min(0) - 0.02, ring.max(0) + 0.02
    xs = xy[on, 0]
    c = on[np.searchsorted(xs, x0):np.searchsorted(xs, x1, "right")]
    c = c[(xy[c, 1] >= y0) & (xy[c, 1] <= y1)]
    if barrel is not None and barrel.round:
        return c[np.hypot(xy[c, 0] - barrel.x, xy[c, 1] - barrel.y) <= barrel.drill / 2 + TIE_TOL]
    return c[_within(xy[c], ring, TIE_TOL + (C.SLOT_SAG if barrel is not None else 0.0))]


def _pad_layers(p: kicad.Pad, nl: int) -> list[int]:
    """The outer layers (indices) a pad is soldered on."""
    if p.type == "thru_hole":
        return sorted({0, nl - 1})
    return [nl - 1 if "B.Cu" in p.layers and "F.Cu" not in p.layers else 0]


def _within(pts, ring, tol):
    """Which points lie inside the ring or within tol of it."""
    if not len(pts):
        return np.zeros(0, bool)
    a, b = ring, np.roll(ring, -1, 0)
    d = b - a
    ap = pts[:, None] - a[None]
    s = np.clip((ap * d).sum(-1) / np.maximum((d * d).sum(-1), 1e-30), 0, 1)
    near = (np.hypot(*np.moveaxis(ap - s[..., None] * d, -1, 0)) <= tol).any(1)
    y = pts[:, None, 1]
    cross = (a[None, :, 1] > y) != (b[None, :, 1] > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        x = a[None, :, 0] + (y - a[None, :, 1]) * d[None, :, 0] / d[None, :, 1]
    return near | ((cross & (pts[:, None, 0] < x)).sum(1) % 2 == 1)
