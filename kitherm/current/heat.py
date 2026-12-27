"""The copper loss as heat in a thermal model, and the loop between the two:
copper's resistance rises 0.39% per K, so the loss depends on the temperatures
it causes.

Every triangle of the electrical mesh and every via barrel is a heat source at
its own place. ``in_mesh`` and ``in_grid`` find the unknowns of a thermal
model (the nodes of a tetrahedron, or a voxel) that surround a place; the same
weights spread a source's watts over them and read its temperature back, so
no heat is lost on the way and the mesh and voxel methods get the same loss.

A thermal solver uses it like this:

    copper = CopperHeat(proj, log); copper.place(in_mesh(...))
    copper.step(None)                   # all copper at the ambient temperature
    while True:
        T = <solve with copper.load, W per unknown>
        if copper.step(T): break        # the loss that T gives is the loss it was solved with
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np

from .. import kicad
from .. import project as P
from . import run, sheet, spec, view

SETTLED = 0.003       # the loop ends when less than this share of the loss is still moving, in size or in place
MAX_PASSES = 15
MAX_RISE = 10.0       # x the cold loss: copper far beyond its melting point
REACH = 0.1           # mm: the thermal model's copper outline may be this far from the electrical one's
RING, STEP_Z = 6, 0.1     # a barrel's heat: points round the drill, and at most this many mm apart along it
FILE = "copper_loss"  # <case>/copper_loss.npz (W per unknown) and .json (the tables), written by save()
_NETS: dict = {}      # the electrical meshes of the last board, for the next solve of this process


class Runaway(RuntimeError):
    """The copper heats up faster than the board carries the heat away."""


def _nets(proj: dict, board: kicad.Board, log) -> list:
    """[(name, sheet.Net, currents per kind, source)] of the project."""
    path = P.board_path(proj)
    geo, mat = proj.get("geometry") or {}, proj.get("materials") or {}
    base = (str(path), path.stat().st_mtime_ns, geo.get("copper_source"), geo.get("custom_pads"), mat.get("via_plating"),
            tuple(board.layer_z().items()))
    for k in [k for k in _NETS if k[0] != base]:
        del _NETS[k]
    out = []
    for name, (terminals, sets) in spec.by_net(proj, board).items():
        key = (base, name, tuple(t.name for t in terminals))
        if key not in _NETS:
            log(f"currents: meshing the copper of {name} ...")
            _NETS[key] = run.build(proj, board, name, terminals, log=log)
        net, source = _NETS[key]
        net.terminals = terminals
        out.append((name, net, sets, source))
    return out


class CopperHeat:
    """The loss of the project's currents in one thermal model.

    load   W per unknown of the model, for the next solve
    data   the tables (JSON), as results.json gives them ("copper"); loss_W is
           load's sum, the nets' losses are at the last solved temperatures"""

    def __init__(self, proj: dict, log=print):
        self.log = log
        self.board = P.load_board(proj)
        errs = spec.validate(proj, self.board)
        if errs:
            raise ValueError("problems with the project's currents:\n  " + "\n  ".join(errs))
        self.ambient = float(proj.get("ambient_C", 25.0))
        self.nets = _nets(proj, self.board, log)
        self.at: list = []
        self.load = self.data = None
        self.sols: list = []                    # the last electrical solutions, per net (sheet.Net.solve)
        self.passes, self.cold = 0, 0.0         # thermal solves so far; W with the copper at ambient
        self.gains: list = []                   # (W put into the model, W the copper then loses), nothing else changing

    def place(self, locate):
        """locate(layer index or None, xyz) -> (rows, unknowns, weights,
        number of unknowns): where in the thermal model the points lie (x, y:
        board mm with y up, z: mm above the board's bottom); the weights of
        a point add up to 1, a point outside the model has no row."""
        from scipy import sparse
        cu = self.board.copper_layers()
        lz = self.board.layer_z()
        self.at = []
        for name, net, _, _ in self.nets:
            nt, nb = len(net.tri), len(net.barrels)
            rows, cols, vals, n = [], [], [], 0

            ctr = net.xy[net.tri].mean(axis=1)
            for k in np.unique(net.tri_layer):
                on = np.nonzero(net.tri_layer == k)[0]
                z = np.full(len(on), sum(lz[cu[k]]) / 2)
                r, c, v, n = locate(int(k), np.column_stack([ctr[on], z]))
                rows, cols, vals = [*rows, on[r]], [*cols, c], [*vals, v]
            pts, owner = [], []
            for i, b in enumerate(net.barrels):
                z0, z1 = lz[cu[b.layers[1]]][0], lz[cu[b.layers[0]]][1]
                m = max(1, int(np.ceil((z1 - z0) / STEP_Z)))
                ring = np.asarray(b.ring)[np.linspace(0, len(b.ring), RING, endpoint=False).astype(int)]
                xy = 0.3 * np.array([b.x, b.y]) + 0.7 * ring            # (inside a polygon that stands for the drill)
                z = z0 + (np.arange(m) + 0.5) * (z1 - z0) / m
                pts.append(np.column_stack([np.tile(xy, (m, 1)), np.repeat(z, RING)]))
                owner.append(np.full(m * RING, i))
            if pts:
                owner = np.concatenate(owner)
                r, c, v, n = locate(None, np.concatenate(pts))
                rows, cols, vals = [*rows, nt + owner[r]], [*cols, c], [*vals, v]
            A = sparse.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(nt + nb, n))
            A.sum_duplicates()
            s = np.asarray(A.sum(axis=1)).ravel()
            A = sparse.diags(np.divide(1.0, s, out=np.zeros_like(s), where=s > 0)) @ A
            self.at.append((A, s > 0))
        return self

    def _solve(self, T):
        """(load, data) with the copper at the model's temperatures T (C per
        unknown; None: all at the ambient temperature)."""
        load, tables, left, hot = 0.0, {}, 0.0, -np.inf
        self.sols = []
        for (name, net, sets, source), (A, inside) in zip(self.nets, self.at):
            nt = len(net.tri)
            Te = np.full(A.shape[0], self.ambient)
            if T is not None and inside.any():
                Te = A @ T
                Te[~inside] = Te[inside].mean()
            try:
                sols = net.solve(list(sets.values()), Te[:nt], Te[nt:])
            except sheet.NotConnected as e:
                raise ValueError(f"{name}: {e}") from None
            self.sols.append(sols)
            w = np.concatenate([sum(s["w"] for s in sols), sum(s["barrel_W"] for s in sols)])
            load = load + A.T @ w
            out = float(w[~inside].sum())
            left += out
            on = inside & (w > 0)
            t = tables[name] = run.table(net, sets, sols)
            t.update(source=source, triangles=nt, T_mean_C=float(w @ Te / w.sum()) if w.any() else None, left_out_W=out,
                     T_max_C=float(Te[on].max()) if on.any() else None)
            hot = max(hot, t["T_max_C"] or -np.inf)
        return load, dict(loss_W=float(np.sum(load)), left_out_W=left, T_max_C=float(hot), nets=tables)

    def step(self, T, moved: bool = False) -> bool:
        """The loss at the temperatures of the last thermal solve (T as in
        _solve). True when it is the loss that solve had: load stays as it was,
        data has the tables at the final temperatures. Else load is new and
        the model has to be solved again. moved: something else changes for
        the next solve too (a convection h). Raises Runaway when there is no
        steady state."""
        load, data = self._solve(T)
        w = data["loss_W"]
        if self.load is None:
            self.log(f"copper loss with all copper at {self.ambient:g} C: {w:.4g} W"
                     + (f"; {data['left_out_W']:.3g} W more lies outside the model" if data["left_out_W"] > 1e-9 else ""))
            self._use(load, data, w)
            return False
        had = self.data["loss_W"]
        self.gains.append((had, w))
        if np.abs(load - self.load).sum() <= SETTLED * w:
            self.data = dict(data, loss_W=had, passes=self.passes)
            return True
        # W more loss per W more heat: from 1 up there is no steady state
        gain = [(b[1] - a[1]) / (b[0] - a[0]) if b[0] != a[0] else 0.0 for a, b in zip(self.gains, self.gains[1:])]
        if len(gain) > 1 and min(gain[-2:]) >= 1 or len(self.gains) >= MAX_PASSES or w > MAX_RISE * self.cold:
            worst = max(data["nets"], key=lambda n: data["nets"][n]["T_max_C"] or -np.inf)
            raise Runaway(
                "the currents heat the copper more than the board can cool it: the hotter it gets, the more it loses "
                f"(from {self.cold:.3g} W cold to {w:.3g} W after {self.passes} passes, {worst} at {data['T_max_C']:.0f} C "
                "and still rising), so there is no steady temperature. Lower the current, or give it more copper or cooling")
        # straight to where the loss put in and the loss that comes out would meet
        new = had + (w - had) / (1 - gain[-1]) if gain and 0 < gain[-1] < 0.9 and not moved else w
        if moved:
            self.gains = []
        self.log(f"copper loss, pass {self.passes + 1}: {had:.4g} -> {new:.4g} W (copper up to {data['T_max_C']:.1f} C)")
        self._use(load * (new / w), data, new)
        return False

    def _use(self, load, data: dict, w: float):
        self.passes += 1
        self.cold = self.cold or w
        self.load, self.data = load, dict(data, loss_W=w, passes=self.passes)

    def save(self, case_dir: Path, pictures: bool = False):
        """The load and its tables into a case folder: fem.py adds the load
        to the heat, results.py reads the tables. pictures: current density and
        voltage per layer too (view.py), once the loss is final."""
        i = np.nonzero(self.load)[0]
        np.savez(Path(case_dir) / f"{FILE}.npz", i=i, W=self.load[i])
        (Path(case_dir) / f"{FILE}.json").write_text(json.dumps(self.data, indent=1))
        if pictures:
            view.save(Path(case_dir) / view.FILE, view.fields(
                self.board, [(name, net, sets, s) for (name, net, sets, _), s in zip(self.nets, self.sols)]))


def make(proj: dict, locate, log=print) -> CopperHeat | None:
    """The project's copper loss in a thermal model, not solved yet; None
    without currents. locate: called without arguments, gives place()'s."""
    return CopperHeat(proj, log).place(locate()) if spec.enabled(proj) else None


def read(case_dir: Path) -> dict | None:
    """The tables of a solved case; None when it had no currents."""
    f = Path(case_dir) / f"{FILE}.json"
    return json.loads(f.read_text()) if f.exists() else None


def read_load(case_dir: Path, n: int):
    """W per unknown (n of them) of a case; None when it has no currents."""
    f = Path(case_dir) / f"{FILE}.npz"
    if not f.exists():
        return None
    with np.load(f) as z:
        out = np.zeros(n)
        out[z["i"]] = z["W"]
    return out


def copy(src: Path, dst: Path):
    """The copper loss of one case, as it is, into another on the same model."""
    for f in (f"{FILE}.npz", f"{FILE}.json"):
        if (Path(src) / f).exists():
            shutil.copy2(Path(src) / f, Path(dst) / f)


def summary(data: dict) -> dict:
    """The tables in short: the nets, the largest loss first, and every via
    with a current, the busiest first (drop and resistance: of the DC, or of
    the ripple of a net without DC)."""
    nets, vias = [], []
    for name, t in sorted(data["nets"].items(), key=lambda x: -x[1]["loss_W"]):
        s = t["sets"].get("dc") or t["sets"]["ripple"]
        nets.append(dict(net=name, loss_mW=1e3 * t["loss_W"], drop_mV=1e3 * s["drop_V"], R_uohm=1e6 * s["resistance_ohm"],
                         density_A_per_mm2=t["J_A_per_mm2"], T_max_C=t["T_max_C"]))
        vias += [dict(net=name, x_mm=v["x"], y_mm=v["y"], drill_mm=v["drill"], current_A=v["I_A"],
                      loss_mW=1e3 * v["loss_W"]) for v in t["vias"] if v["I_A"] > 0]
    return dict(nets=nets, vias=sorted(vias, key=lambda v: -v["current_A"]))


def note(data: dict) -> str:
    """One line for a result's notes."""
    nets = ", ".join(f"{n} {run._si(t['loss_W'], 'W')}" for n, t in sorted(data["nets"].items(), key=lambda x: -x[1]["loss_W"]))
    out = f"Current in copper adds {run._si(data['loss_W'], 'W')} ({nets}), at the copper's own temperature"
    if data["left_out_W"] > 1e-3 * data["loss_W"]:
        out += f"; {run._si(data['left_out_W'], 'W')} more lies outside the simulated region"
    if any("ripple" in t["sets"] for t in data["nets"].values()):
        out += "; ripple loss leaves out skin and proximity effects"
    return out + "."


# ---------------------------------------------------------------- the two thermal models
def _copper(levels: list) -> list[str]:
    """The copper layers' names, top first."""
    return [L["name"] for L in reversed(levels) if L["type"] == "copper"]


def _tets_at(X, tet, pts, reach):
    """The points inside these tetrahedra, or within reach (mm) of them:
    (points found, their tetrahedra, barycentric weights)."""
    from scipy.spatial import cKDTree

    from ..results import Locator
    if not len(tet) or not len(pts):
        return np.zeros(0, int), np.zeros(0, int), np.zeros((0, 4))
    loc = Locator(X[tet])
    found = [loc.find(pts[a:a + 50_000]) for a in range(0, len(pts), 50_000)]
    t, w = np.concatenate([f[0] for f in found]), np.concatenate([f[1] for f in found])
    miss = np.nonzero(t < 0)[0]
    if len(miss) and reach > 0:
        # just outside: the nearest place in one of the tetrahedra around it
        k = min(24, len(tet))
        near = cKDTree(X[tet].mean(axis=1)).query(pts[miss], k=k)[1].reshape(len(miss), k)
        lam = np.einsum("mkij,mkj->mki", loc.Dinv[near], pts[miss][:, None] - X[tet[near, 0]])
        b = np.clip(np.concatenate([1 - lam.sum(-1, keepdims=True), lam], -1), 0, None)
        b /= b.sum(-1, keepdims=True)
        off = np.linalg.norm(np.einsum("mki,mkij->mkj", b, X[tet[near]]) - pts[miss][:, None], axis=-1)
        best = off.argmin(1)
        ok = off[np.arange(len(miss)), best] <= reach
        t[miss[ok]] = near[np.arange(len(miss)), best][ok]
        w[miss[ok]] = b[np.arange(len(miss)), best][ok]
    hit = np.nonzero(t >= 0)[0]
    return hit, t[hit], w[hit]


def in_mesh(case_dir: Path, info: dict):
    """place()'s locate for the mesh method: a case folder with its
    mesh/mesh.npz. A triangle's heat goes into its layer's copper, a barrel's
    into the via; where the model has neither (a net left out of it), into
    whatever part of the board is there."""
    from ..elmer import read_names
    from ..mesh_io import load_npz
    m = load_npz(Path(case_dir) / "mesh" / "mesh.npz")
    X, tet, body = np.asarray(m["X"], float), np.asarray(m["bulk"]), np.asarray(m["body"])
    ids = read_names(Path(case_dir) / "mesh")[0]
    vols = info["volumes"]
    layers = _copper(info["levels"])
    cx, cy = info["frame"]["cx"], info["frame"]["cy"]

    def of(test):
        return tet[np.isin(body, [i for n, i in ids.items() if test(vols.get(n) or {})])]

    def locate(k, xyz):
        pts = np.column_stack([xyz[:, 0] - cx, xyz[:, 1] + cy, xyz[:, 2]])
        first = of(lambda v: v.get("kind") == "via") if k is None else of(
            lambda v: v.get("kind") == "copper" and v.get("layer") == layers[k])
        rows, cols, vals = [], [], []
        left = np.arange(len(pts))
        for part in (first, None):
            if not len(left):
                break
            if part is None:
                part = of(lambda v: v.get("kind") in ("copper", "dielectric", "via"))
                (lo, hi) = pts[left].min(0) - REACH, pts[left].max(0) + REACH
                part = part[((X[part].max(1) >= lo) & (X[part].min(1) <= hi)).all(1)]
            hit, t, w = _tets_at(X, part, pts[left], REACH)
            rows.append(np.repeat(left[hit], 4))
            cols.append(part[t].ravel())
            vals.append(w.ravel())
            left = np.delete(left, hit)
        return np.concatenate(rows), np.concatenate(cols), np.concatenate(vals), len(X)
    return locate


def in_grid(r):
    """place()'s locate for the voxel method (a raster.Raster): the cell that
    holds the point or, where that cell has no copper of the layer, the cell
    next to it with the most."""
    g = r.model.grid
    nz, ny, nx = g.shape
    act = r.model.active
    fr = r.frame["frame"]
    zs = r.frame["z_shift"]
    level = {L["name"]: L for L in r.levels}
    layers = _copper(r.levels)

    def locate(k, xyz):
        x, y = (xyz[:, 0] - fr["cx_mm"]) * 1e-3, (xyz[:, 1] + fr["cy_mm"]) * 1e-3
        i, j = np.searchsorted(g.xf, x, "right") - 1, np.searchsorted(g.yf, y, "right") - 1
        kk = np.searchsorted(g.zf, xyz[:, 2] * 1e-3 + zs, "right") - 1
        ok = (i >= 0) & (i < nx) & (j >= 0) & (j < ny)
        row = np.nonzero(ok)[0]
        i, j, kk = i[ok], j[ok], kk[ok]
        best = np.where(act[kk, j, i], 1e-9, 0.0)
        if k is not None:
            # (the share of copper first; any cell of the board counts a little)
            L = level[layers[k]]
            frac = r.frac[layers[k]]
            best = best + frac[j, i]
            I, J = i.copy(), j.copy()
            for dj in (-1, 0, 1):
                for di in (-1, 0, 1):
                    jj, ii = np.clip(j + dj, 0, ny - 1), np.clip(i + di, 0, nx - 1)
                    v = np.where(act[kk, jj, ii], frac[jj, ii], 0.0)
                    take = (best < 1e-6) & (v > 0) | (v > best) & (frac[j, i] <= 0)
                    I[take], J[take], best[take] = ii[take], jj[take], v[take]
            i, j = I, J
            # a net left out of the model on an outer layer: the laminate under it
            bare = best <= 0
            down = L["k0"] - 1 if L["k0"] > r.levels[0]["k0"] else L["k1"]
            kk = np.where(bare, down, kk)
        good = act[kk, j, i]
        return row[good], ((kk * ny + j) * nx + i)[good], np.ones(int(good.sum())), g.size
    return locate
