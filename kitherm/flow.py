"""The air's flow without Elmer: steady incompressible Navier-Stokes on the
tiled air mesh, assembled here and solved with SPARTA (SciPy's SuperLU
without it).

The discretisation is Elmer FlowSolve's: linear tets, equal-order velocity
and pressure, SUPG on the momentum and PSPG on the continuity equation, with
  tau = [ (2|a|/h)^2 + (4 nu / h^2)^2 ]^-1/2
(element mean advection velocity a, h the element's length along it), Picard
iterations on the advection velocity with under-relaxation.

The solver is segregated, so it never factors the coupled system (4 unknowns
per node: 15-30 GB of LU on a real board, see flow_feasibility.py). Each
Picard step's linear (Oseen) system
    [ A_k    B1_k ] [u_k]   [f_k]
    [ B2_k   C    ] [ p ] = [f_p]      k = x, y, z
goes to FGMRES with a block upper-triangular preconditioner:
- A_k, one scalar convection-diffusion matrix per velocity component (the
  same matrix with that component's Dirichlet rows taken out), factored
  exactly by SPARTA's LU;
- the Schur complement C - B2 A^-1 B1 approximated by a pressure Laplacian
  weighted by the stabilisation's tau (the size of the local inverse of the
  momentum operator), factored once per step with SPARTA's LDL^T.
The converged answer is the coupled stabilised system's, the preconditioner
only sets how fast it gets there.

Boundary kinds (airflow.flow_bcs): inlet (velocity), outlet and open
(traction-free), slip-x / -y / -z (that velocity component 0), wall
(no-slip).

Writes the flow as airbox.solve_flow does for Elmer: velocity.npy (per air
node, m/s) and flow.json."""
from __future__ import annotations

import time

import numpy as np

KIND_ORDER = ("slip-x", "slip-y", "slip-z", "inlet", "wall")     # later kinds win at shared nodes


def _rss_mb(field="VmHWM"):
    """Memory in MB: the current resident size (VmRSS) or the peak (VmHWM),
    from /proc on Linux; elsewhere (macOS) the peak from getrusage, and None
    for the current size."""
    try:
        for line in open("/proc/self/status"):
            if line.startswith(field + ":"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    if field != "VmHWM":
        return None
    try:
        import resource
        import sys
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r / 2 ** 20 if sys.platform == "darwin" else r / 1024      # bytes on macOS, KB on Linux
    except Exception:      # noqa: BLE001
        return None


class FlowNotSettled(RuntimeError):
    """The iterations ended without the flow settling (an unsteady wake, or
    too few steps): no flow is returned. .info: the solve's record."""

    def __init__(self, msg, info, u=None, p=None):
        super().__init__(msg)
        self.info, self.u, self.p = info, u, p


def _mem_text():
    now, peak = _rss_mb("VmRSS"), _rss_mb()
    if peak is None:
        return "memory n/a"
    return (f"memory {now / 1024:.2f} GB (peak {peak / 1024:.2f})" if now is not None
            else f"peak memory {peak / 1024:.2f} GB")


KAPPA, E_WALL = 0.41, 8.6        # Spalding's law of the wall


def lvel_nut(speed, L, nu, n_newton=40):
    """LVEL (Agonafer, Gan-Li & Spalding 1996), the algebraic turbulence model
    of electronics-cooling codes: each point's eddy viscosity from its
    distance L to the nearest wall and its speed, through Spalding's law of
    the wall,
        y+ = u+ + (1/E) [exp(k u+) - 1 - k u+ - (k u+)^2/2 - (k u+)^3/6],
    with Re_L = speed L / nu = u+ y+ solved for u+, and
        nu_t / nu = dy+/du+ - 1 = (k/E) [exp(k u+) - 1 - k u+ - (k u+)^2/2].
    Laminar near walls and at low speed (nu_t -> 0), turbulent far from
    them. Returns nu_t (m2/s) per point."""
    Re = np.maximum(np.asarray(speed, float) * np.asarray(L, float) / nu, 0.0)
    up = np.sqrt(Re)                                   # y+ = u+ near the wall
    big = Re > 100
    up[big] = np.log(E_WALL * np.sqrt(Re[big])) / KAPPA   # the log layer, a start
    for _ in range(n_newton):
        ku = np.minimum(KAPPA * up, 60.0)
        ex = np.exp(ku)
        yp = up + (ex - 1 - ku - ku ** 2 / 2 - ku ** 3 / 6) / E_WALL
        dyp = 1 + KAPPA * (ex - 1 - ku - ku ** 2 / 2) / E_WALL
        f = up * yp - Re
        df = yp + up * dyp
        step = f / np.maximum(df, 1e-300)
        up = np.maximum(up - step, 0.5 * up)
        if np.all(np.abs(step) <= 1e-8 * np.maximum(up, 1e-12)):
            break
    ku = np.minimum(KAPPA * up, 60.0)
    return nu * KAPPA * (np.exp(ku) - 1 - ku - ku ** 2 / 2) / E_WALL


def wall_distance(m: dict, kinds: dict) -> np.ndarray:
    """Each node's distance (m) to the nearest no-slip wall node (kinds 'wall')."""
    from scipy.spatial import cKDTree
    inv = {v: k for k, v in m["boundaries"].items()}
    names = np.array([inv[i] for i in m["bnd_id"]], dtype=object)
    walls = [g for g, k in kinds.items() if k == "wall"]
    wn = np.unique(m["bnd"][np.isin(names, walls)].ravel())
    X = np.asarray(m["X"], float) * 1e-3
    if len(wn) == 0:
        return np.full(len(X), np.inf)
    return cKDTree(X[wn]).query(X, k=1)[0]


class _Pattern:
    """The node-node sparsity of a tet mesh, and where each element entry
    lands in it (so assembly is one bincount per matrix)."""

    def __init__(self, tet, n):
        from scipy import sparse
        r = np.repeat(tet, 4, axis=1).ravel()
        c = np.tile(tet, (1, 4)).ravel()
        key = r.astype(np.int64) * n + c
        uk, self.pos = np.unique(key, return_inverse=True)
        self.n = n
        rows, cols = uk // n, uk % n
        self.nnz = len(uk)
        m = sparse.csr_matrix((np.arange(1, self.nnz + 1, dtype=float), (rows, cols)), shape=(n, n))
        # csr data order against the sorted keys (equal: sorted by row, then col)
        assert np.all(m.data == np.arange(1, self.nnz + 1))
        self.indptr, self.indices = m.indptr, m.indices
        self.diag = np.searchsorted(uk, np.arange(n, dtype=np.int64) * (n + 1))      # (i, i) in the data
        self.keys = uk
        self.tperm = np.searchsorted(uk, cols * n + rows)        # the transpose's data (the pattern is symmetric)

    def matrix(self, vals):
        from scipy import sparse
        d = np.bincount(self.pos, weights=vals.ravel(), minlength=self.nnz)
        return sparse.csr_matrix((d, self.indices, self.indptr), shape=(self.n, self.n))


def _csr(data, pat, n):
    from scipy import sparse
    return sparse.csr_matrix((data, pat.indices, pat.indptr), shape=(n, n))


def _submap(pat, n, rows, cols):
    """Where the rows x cols block of a matrix on `pat` takes its values from:
    (data index, indices, indptr, shape), int32."""
    M = _csr(np.arange(1, pat.nnz + 1, dtype=float), pat, n)
    if rows is not None:
        M = M[rows]
    if cols is not None:
        M = M[:, cols]
    M = M.tocsr()
    M.sort_indices()
    return ((M.data - 1).astype(np.int64), M.indices.astype(np.int32), M.indptr.astype(np.int32), M.shape)


def _sub(data, mp):
    from scipy import sparse
    idx, ind, ptr, shp = mp
    return sparse.csr_matrix((data[idx], ind, ptr), shape=shp)


class _LU:
    """A factorisation reused across Picard steps (same pattern, new values):
    SPARTA (analysis once) or SciPy's SuperLU. These factors only
    precondition FGMRES, so no refinement: on Apple's GPU (Metal, single
    precision) the outer iteration absorbs the rounding. backend: as
    fem.sparta_backend ("auto": the GPU when SPARTA can use one). A GPU
    factor SPARTA calls unusable, or a non-finite solve, falls back to the
    CPU for good."""

    def __init__(self, sym=False, backend=None, log=None):
        self.sym, self.F, self.kind, self.M = sym, None, None, None
        self.log = log or (lambda m: None)
        self.gpu = False
        try:
            from .sparta_loader import import_sparta
            self.sp = import_sparta()
            self.kind = "sparta"
        except ImportError:
            self.sp = None
            self.kind = "scipy"
            return
        from .fem import sparta_backend
        want = sparta_backend(backend)
        if want != "cpu":
            try:
                self.gpu = bool(self.sp.gpu_available())
            except Exception:      # noqa: BLE001
                self.gpu = False
            if want == "gpu" and not self.gpu:
                self.log("  flow: SPARTA has no usable GPU here; the CPU")

    @property
    def backend(self):
        return None if self.kind != "sparta" else ("gpu" if self.gpu else "cpu")

    def _matrix(self, A):
        from scipy import sparse
        return sparse.tril(A, format="csc") if self.sym else sparse.csc_matrix(A)

    def factor(self, A):
        from scipy import sparse
        if self.kind != "sparta":
            from scipy.sparse import linalg as sla
            self.F = sla.splu(sparse.csc_matrix(A))
            return
        sp = self.sp
        M = self._matrix(A)
        self.M = M if self.gpu else None             # kept for a fall-back to the CPU
        if self.F is None:
            kw = (dict(triangle="lower", mtype=sp.MatrixType.REAL_SYMMETRIC) if self.sym else
                  dict(triangle="full", mtype=sp.MatrixType.REAL_UNSYMMETRIC))
            self.F = sp.analyze(M, force_cpu=not self.gpu, refinement_steps=0, **kw)
            self.F.factorize()
        else:
            self.F.factorize(matrix=M)
        q = getattr(self.F, "quality", None) if self.gpu else None
        if q is not None and getattr(q, "usable", True) is False:
            self._to_cpu(f"GPU factor {getattr(q, 'verdict', 'unusable')}")

    def _to_cpu(self, why):
        self.log(f"  flow: {why}; the CPU from here")
        M, self.gpu = self.M, False
        self.destroy()
        self.M = None
        self.factor(M if not self.sym else M + sparse_triu_from_lower(M))

    def solve(self, b):
        if b.ndim == 2 and self.kind == "sparta":
            x = np.real(self.F.solve_many(np.asfortranarray(b)))
        else:
            x = np.real(self.F.solve(b))
        if self.gpu and not np.all(np.isfinite(x)):
            self._to_cpu("GPU solve not finite")
            return self.solve(b)
        return x

    def destroy(self):
        if self.kind == "sparta" and self.F is not None:
            try:
                self.F.destroy()
            except Exception:      # noqa: BLE001
                pass
        self.F = None


def sparse_triu_from_lower(L):
    """The strict upper triangle of a symmetric matrix stored as its lower one."""
    from scipy import sparse
    return sparse.triu(L.T, k=1, format="csc")


def dirichlet(m: dict, kinds: dict, U: float, axis: int = 0, sign: float = 1.0):
    """Per velocity component: fixed nodes (n,) and their values."""
    n = len(m["X"])
    fixed = np.zeros((3, n), bool)
    val = np.zeros((3, n))
    inv = {v: k for k, v in m["boundaries"].items()}
    names = np.array([inv[i] for i in m["bnd_id"]], dtype=object)
    for kind in KIND_ORDER:
        groups = [g for g, k in kinds.items() if k == kind]
        if not groups:
            continue
        nodes = np.unique(m["bnd"][np.isin(names, groups)].ravel())
        if kind == "inlet":
            for k in range(3):
                fixed[k, nodes] = True
                val[k, nodes] = sign * U if k == axis else 0.0
        elif kind == "wall":
            fixed[:, nodes] = True
            val[:, nodes] = 0.0
        else:
            k = "xyz".index(kind[-1])
            fixed[k, nodes] = True
            val[k, nodes] = 0.0
    return fixed, val


def open_nodes(m: dict, kinds: dict) -> np.ndarray:
    """Nodes on traction-free faces (outlet, open): the pressure's level."""
    inv = {v: k for k, v in m["boundaries"].items()}
    names = np.array([inv[i] for i in m["bnd_id"]], dtype=object)
    groups = [g for g, k in kinds.items() if k in ("outlet", "open")]
    return np.unique(m["bnd"][np.isin(names, groups)].ravel())


def fgmres(matvec, b, x0, prec, rtol=1e-6, restart=40, maxiter=600, hist=None, eta=None):
    """Right-preconditioned flexible GMRES. Stops at |r| <= rtol |b|, or
    |r| <= eta |r0| (an inexact Picard step). Returns x, iterations,
    relative residual |r| / |b| (true, of the unpreconditioned system)."""
    nb = np.linalg.norm(b)
    if nb == 0:
        return np.zeros_like(b), 0, 0.0
    x = x0.copy()
    r = b - matvec(x)
    beta = np.linalg.norm(r)
    stop_at = max(rtol * nb, (eta or 0.0) * beta)
    its = 0
    while its < maxiter and beta > stop_at:
        V = [r / beta]
        Z = []
        H = np.zeros((restart + 1, restart))
        g = np.zeros(restart + 1)
        g[0] = beta
        cs, sn = np.zeros(restart), np.zeros(restart)
        j = 0
        for j in range(restart):
            z = prec(V[j])
            Z.append(z)
            w = matvec(z)
            for i in range(j + 1):                      # modified Gram-Schmidt
                H[i, j] = w @ V[i]
                w -= H[i, j] * V[i]
            H[j + 1, j] = np.linalg.norm(w)
            V.append(w / H[j + 1, j] if H[j + 1, j] > 0 else w)
            for i in range(j):                          # Givens rotations
                t = cs[i] * H[i, j] + sn[i] * H[i + 1, j]
                H[i + 1, j] = -sn[i] * H[i, j] + cs[i] * H[i + 1, j]
                H[i, j] = t
            d = np.hypot(H[j, j], H[j + 1, j])
            cs[j], sn[j] = (H[j, j] / d, H[j + 1, j] / d) if d > 0 else (1.0, 0.0)
            H[j, j] = d
            g[j + 1] = -sn[j] * g[j]
            g[j] = cs[j] * g[j]
            its += 1
            if hist is not None:
                hist.append(abs(g[j + 1]) / nb)
            if abs(g[j + 1]) <= stop_at or its >= maxiter:
                break
        k = j + 1
        y = np.linalg.solve(np.triu(H[:k, :k]), g[:k])
        for i in range(k):
            x += y[i] * Z[i]
        r = b - matvec(x)
        beta = np.linalg.norm(r)
    return x, its, float(beta / nb)


def solve(m: dict, kinds: dict, U: float, axis: int = 0, sign: float = 1.0, rho: float = 1.1614,
          mu: float = 1.846e-5, tol: float = 2e-3, max_it: int = 30, relax: float = 1.0, lin_rtol: float = 1e-5,
          schur: float = 1.5, schur_kind: str = "simplec", eta: float = 0.2, stab: str = "elmer", stress: bool = True, newton_after: int = 1000, anderson: int = 5, shared_lu: bool = True, schur_sym: bool = True, chunk: int = 100_000, force=None, dt: float | None = None, on_iter=None, prec_gs: bool = True, eta_first: bool = True, lag: int = 1, backend: str | None = None, eta_newton: float = 1e-3,
          polish_final: bool = True, polish_rtol: float = 1e-6, avg_steps: int = 0, stall_window: int = 8, cfl: float | None = None, stall_exit: bool = False, stall_ratio: float = 0.5, turbulence: str | None = None, nut_relax: float = 0.5, delta: float | None = None,
          newton_tol: float = 0.0, u0: np.ndarray | None = None, log=print, stop=None, level_tol: float | None = None,
          p0: np.ndarray | None = None,
          debug: dict | None = None, unsteady: dict | None = None) -> tuple[np.ndarray, np.ndarray, dict]:
    """The steady flow on the air mesh m (airflow mesh dict, X in mm).
    kinds: boundary name -> kind. U: the inlet speed (m/s) along `axis`,
    direction `sign`. tol: Picard stops when the relative change of the
    velocity is below it (Elmer's Nonlinear System Convergence Tolerance).
    schur: the weight of the Schur complement's approximation.
    force: a callable u -> body force per node (n, 3) N/m3, called every
    iteration (buoyancy: the air's temperature from that velocity); with
    turbulence, force(u, nut) (nut the eddy viscosity per node, m2/s).
    dt: pseudo-time steps (s) instead of steady iterations (still air).
    u0, p0: the start (a restart: the last solve's velocity and pressure;
    without p0 the pressure starts at zero, and with buoyancy, where it
    holds up the warm air's weight, the first step then knocks a settled
    velocity out by about 30 %).
    level_tol: also stop (settled "levelled") once the change is below this
    and has stopped falling (not halved in stall_window steps): a buoyant
    plume that drifts slowly with flutter at 1-1.5 % a step, where the first
    dip under tol is chance.
    stop: a callable returning True to abandon the solve.
    unsteady: the flow in time, averaged (a wake that sheds eddies has no
    steady state): dict(dt=s, dev=steps to develop, avg_min=, avg_max=
    steps to average, block=steps per block (10), probe=node indices whose
    speed is recorded, eta=0.02, lag=5). Every step is one Oseen solve
    with the time term (linearly implicit, BDF1), from u0; after `dev` steps
    the velocity is averaged in blocks, and the mean is returned once the
    means of the window's two halves differ by less than `tol` (else
    FlowNotSettled).
    Returns velocity (n, 3) m/s, pressure (n,) Pa, info."""
    from scipy import sparse
    from .fem import tet_geometry
    t_start = time.perf_counter()
    X = np.asarray(m["X"], float) * 1e-3
    tet = np.asarray(m["bulk"], np.int64)
    n = len(X)
    nu = mu / rho
    U_ref = max(abs(U), 0.05)
    sc = rho * U_ref                     # continuity rows to momentum units (N)
    info = dict(nodes=n, tets=len(tet), solver=None, iterations=0, changes=[], gmres=[], times={})
    if unsteady:
        us = dict(block=10, eta=0.02, lag=5, probe=[]) | dict(unsteady)
        dt, anderson, relax, newton_tol, newton_after = float(us["dt"]), 0, 1.0, 0.0, 10 ** 9
        polish_final, avg_steps, cfl, eta, lag, eta_first = False, 0, None, us["eta"], int(us["lag"]), True
        max_it = int(us["dev"]) + int(us["avg_max"])
        blocks, cur, probe_hist = [], [None, None, 0], []
        info["unsteady"] = dict(dt=dt, dev=int(us["dev"]), avg_min=int(us["avg_min"]), avg_max=int(us["avg_max"]))

    t0 = time.perf_counter()
    pat = _Pattern(tet, n)
    V, g, ok = tet_geometry(X, tet)
    V = np.where(ok, V, 0.0)
    fixed, val = dirichlet(m, kinds, U, axis, sign)
    free = ~fixed
    F = [np.flatnonzero(free[k]) for k in range(3)]
    nF = [len(f) for f in F]
    offs = np.cumsum([0] + nF)
    N = offs[-1] + n
    pfix = open_nodes(m, kinds)
    if len(pfix) == 0:
        pfix = np.array([0])
    Ml = np.bincount(tet.ravel(), weights=np.repeat(V / 4.0, 4), minlength=n)      # lumped mass (m3)
    turb = turbulence in ("lvel", "lvel-wake")
    Lw = wall_distance(m, kinds) if turb else None
    # wake-only LVEL: no eddy viscosity within one laminar boundary layer (delta,
    # m) of any wall, full beyond two: the boundary layers stay laminar (plain
    # LVEL read 5 % cool on TI AN-1520), the wakes behind tall parts are damped
    wake_f = np.clip(Lw / delta - 1.0, 0.0, 1.0) if turbulence == "lvel-wake" else None
    if turbulence == "lvel-wake" and not delta:
        raise ValueError("turbulence 'lvel-wake' needs delta (the laminar boundary layer's thickness, m)")
    nut = np.zeros(n)                            # the eddy viscosity per node (m2/s), LVEL
    h_node = np.cbrt(6 * Ml)                     # a node's length scale (m), for local pseudo-time steps
    pfree = np.ones(n, bool)
    pfree[pfix] = False
    info["times"]["setup_s"] = round(time.perf_counter() - t0, 2)
    log(f"  flow (own, SPARTA): {n} nodes, {len(tet)} tets, {N} unknowns; setup {info['times']['setup_s']:.1f} s")

    u = np.zeros((n, 3)) if u0 is None else np.array(u0, float)
    if u0 is None:
        u[:, axis] = sign * U
    for k in range(3):
        u[fixed[k], k] = val[k, fixed[k]]
    p = np.zeros(n) if p0 is None else np.array(p0, float)
    luA = [_LU(backend=backend, log=log) for _ in range(1 if shared_lu else 3)]
    Fany = np.flatnonzero(free.any(axis=0))
    posF = [np.searchsorted(Fany, F[k]) for k in range(3)]
    maps = {("ff", k): _submap(pat, n, F[k], F[k]) for k in range(3)}
    maps.update({("kl", k, l): _submap(pat, n, F[k], F[l]) for k in range(3) for l in range(3) if k != l})
    maps.update({("r", k): _submap(pat, n, F[k], None) for k in range(3)})
    maps.update({("c", k): _submap(pat, n, None, F[k]) for k in range(3)})
    maps["any"] = _submap(pat, n, Fany, Fany)
    luS = _LU(sym=schur_kind == "laplace" or schur_sym, backend=backend, log=log)
    info["solver"] = luS.kind

    # Elmer's stabilisation (FlowSolve, Franca & Frey): per element
    #   Re = min(1, mK |a| hK / (4 nu)),  tau = hK Re / (2 |a|)  (mK |a|-free
    #   limit mK hK^2 / (8 nu)),  delta = rho Re hK |a| (div-div),
    # hK the element's diameter (its longest edge), mK = 1/3 for linear tets.
    edges = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]
    hK = np.sqrt(np.max([((X[tet[:, i]] - X[tet[:, j]]) ** 2).sum(axis=1) for i, j in edges], axis=0))
    mK = 1.0 / 3.0

    # the parts that are geometry only, built once: the stress form's
    # mu (grad u + grad u^T) (k <= l) and the Galerkin pressure gradient
    cst = {}
    for c0 in range(0, len(tet), chunk):
        c1 = min(c0 + chunk, len(tet))
        V_, g_ = V[c0:c1], g[c0:c1]
        sl = pat.pos[16 * c0:16 * c1]
        muV = (mu * V_)[:, None, None]
        gg_ = np.einsum("eia,eja->eij", g_, g_)
        for k in range(3):
            for l in range(k, 3):
                e_ = muV * g_[:, :, l][:, :, None] * g_[:, :, k][:, None, :]
                if k == l:
                    e_ = e_ + muV * gg_
                d = np.bincount(sl, weights=e_.ravel(), minlength=pat.nnz)
                cst[f"M{k}{l}"] = cst.get(f"M{k}{l}", 0.0) + d
            e_ = np.broadcast_to(-(V_ / 4)[:, None, None] * g_[:, :, k][:, :, None], (c1 - c0, 4, 4))
            cst[f"G{k}"] = cst.get(f"G{k}", 0.0) + np.bincount(sl, weights=np.ascontiguousarray(e_).ravel(),
                                                                minlength=pat.nnz)

    def assemble(a, newton=False, f=None):
        """The step's matrices (CSR on the mesh's pattern), built in chunks
        of elements so the element arrays stay small."""
        acc = {}

        def add(name, ke, c0):
            d = np.bincount(pat.pos[16 * c0:16 * c0 + ke.size], weights=ke.ravel(), minlength=pat.nnz)
            acc[name] = d if name not in acc else acc[name] + d

        tau_all = np.empty(len(tet))
        fN = [np.zeros(n) for _ in range(3)] if newton else None
        fB = [np.zeros(n) for _ in range(4)] if f is not None else None
        for c0 in range(0, len(tet), chunk):
            c1 = min(c0 + chunk, len(tet))
            t_, V_, g_, hK_ = tet[c0:c1], V[c0:c1], g[c0:c1], hK[c0:c1]
            gg_ = np.einsum("eia,eja->eij", g_, g_)
            ae = a[t_]
            am = ae.mean(axis=1)
            an = np.linalg.norm(am, axis=1)
            ag = np.einsum("ea,eja->ej", am, g_)
            nte = nut[t_].mean(axis=1) if turb else 0.0            # the eddy viscosity, per element
            nue = nu + nte
            if stab == "elmer":
                Re = np.minimum(1.0, mK * an * hK_ / (4 * nue))
                tau = np.where(an > 0, hK_ * Re / (2 * np.maximum(an, 1e-300)), mK * hK_ ** 2 / (8 * nue))
                delta = rho * Re * hK_ * an
            else:
                s_ = np.abs(ag).sum(axis=1)
                h = np.where(s_ > 1e-300, 2 * an / np.maximum(s_, 1e-300), np.cbrt(6 * np.maximum(V_, 1e-300)))
                h = np.maximum(h, 1e-12)
                tau = 1.0 / np.sqrt((2 * an / h) ** 2 + (4 * nue / h ** 2) ** 2)
                delta = np.zeros_like(tau)
            tau_all[c0:c1] = tau
            w = (ae + ae.sum(axis=1, keepdims=True)) * (V_[:, None, None] / 20.0)
            add("A", rho * np.einsum("eia,eja->eij", w, g_) + (rho * nue * V_ * np.ones(len(V_)))[:, None, None] * gg_
                * (0.0 if stress else 1.0) + (rho * rho * tau * V_)[:, None, None] * ag[:, :, None] * ag[:, None, :], c0)
            if turb and stress:
                # the eddy viscosity's stress, rho nu_t (grad u + grad u^T), as cst's M with mu_t (k <= l)
                tV = (rho * nte * V_)[:, None, None]
                for k in range(3):
                    for l in range(k, 3):
                        e_ = tV * g_[:, :, l][:, :, None] * g_[:, :, k][:, None, :]
                        if k == l:
                            e_ = e_ + tV * gg_
                        add(f"T{k}{l}", e_, c0)
            # the div-div term, delta (div u)(div v): row component k, column l;
            # (l, k) is (k, l) transposed, so only k <= l is built
            if np.any(delta):
                dV = (delta * V_)[:, None, None]
                for k in range(3):
                    for l in range(k, 3):
                        add(f"D{k}{l}", dV * g_[:, :, k][:, :, None] * g_[:, :, l][:, None, :], c0)
            if newton:
                # Newton on the convection: rho (u.grad) a + rho (a.grad) u - rho (a.grad) a,
                # the first term rho (grad a)_kl M (component l into equation k),
                # the last onto the right-hand side (the stabilisation stays Picard)
                G = np.einsum("emk,eml->ekl", ae, g_)               # d a_k / d x_l, per element
                Me = (V_ / 20.0)[:, None, None] * (np.ones((4, 4)) + np.eye(4))[None]
                for k in range(3):
                    for l in range(3):
                        add(f"N{k}{l}", rho * G[:, k, l][:, None, None] * Me, c0)
                vj = np.einsum("ejl,ekl->ejk", ae, G)                # (a_j . grad) a_k at the nodes
                fe = rho * (V_ / 20.0)[:, None, None] * (vj + vj.sum(axis=1, keepdims=True))
                for k in range(3):
                    fN[k] += np.bincount(t_.ravel(), weights=fe[:, :, k].ravel(), minlength=n)
            # SUPG's pressure term (the Galerkin part is geometry only: built once);
            # the continuity rows are its transpose (below)
            rtV = (rho * tau * V_)[:, None, None]
            for k in range(3):
                add(f"B1{k}", rtV * ag[:, :, None] * g_[:, :, k][:, None, :], c0)
            add("C", sc * (tau / rho * V_)[:, None, None] * gg_, c0)
            if f is not None:
                # a body force (N/m3, per node): Galerkin, SUPG and PSPG terms
                fe = f[t_]                                       # (e, 4, 3)
                fm = fe.mean(axis=1)
                gal = (V_ / 20.0)[:, None, None] * (fe + fe.sum(axis=1, keepdims=True))
                for k in range(3):
                    fB[k] += np.bincount(t_.ravel(), minlength=n, weights=(
                        gal[:, :, k] + (rho * tau * V_ * fm[:, k])[:, None] * ag).ravel())
                fB[3] += np.bincount(t_.ravel(), minlength=n, weights=(
                    sc * (tau / rho * V_)[:, None] * np.einsum("eia,ea->ei", g_, fm)).ravel())

        def take(name):
            return acc.pop(name, None)
        Am = _csr(take("A"), pat, n)
        E = [[None] * 3 for _ in range(3)]
        for k in range(3):
            for l in range(k, 3):
                d = cst[f"M{k}{l}"] if stress else np.zeros(pat.nnz)
                dd = take(f"D{k}{l}")
                if dd is not None:
                    d = d + dd
                dt_ = take(f"T{k}{l}")
                if dt_ is not None:
                    d = d + dt_
                E[k][l] = d
                if l != k:
                    E[l][k] = d[pat.tperm]
        if newton:
            for k in range(3):
                for l in range(3):
                    E[k][l] = E[k][l] + take(f"N{k}{l}")
        E = [[_csr(E[k][l], pat, n) for l in range(3)] for k in range(3)]
        B1, B2 = [], []
        for k in range(3):
            st_ = take(f"B1{k}")
            B1.append(_csr(cst[f"G{k}"] + st_, pat, n))
            B2.append(_csr(sc * (st_ / rho - cst[f"G{k}"])[pat.tperm], pat, n))
        Cm = _csr(take("C"), pat, n)
        return Am, E, B1, B2, Cm, tau_all, fN, fB

    x = np.concatenate([u[F[k], k] for k in range(3)] + [p if p0 is not None else p * 0.0])   # a restart: its pressure too
    newton_off = False
    hist = []
    last_fac, was_newton = 0, False
    polish, settled, averaging, avg = False, None, False, []
    for it in range(1, max_it + 2):
        if it > max_it and not polish:
            break
        if stop and stop():
            raise RuntimeError("stopped by user")
        t_it = time.perf_counter()
        ch = info["changes"]
        newton = bool(not polish and not newton_off and (it > newton_after or (len(ch) > 0 and ch[-1] < newton_tol)))
        # the last step's matrices go before the new ones are built (memory)
        Am = E = B1 = B2 = Cm = Ak = Aff = Aoff = B1f = B2f = S = Abar = matvec = prec = None   # noqa: F841
        if turb:                                 # the eddy viscosity from this iterate's speed (lagged, as the advection)
            nn_ = lvel_nut(np.linalg.norm(u, axis=1), Lw, nu)
            if wake_f is not None:
                nn_ = nn_ * wake_f
            nut = nn_ if it == 1 else (1 - nut_relax) * nut + nut_relax * nn_
        # with turbulence the force gets the eddy viscosity too (buoyancy: the
        # air's turbulent conductivity in its temperature solve)
        t_f = time.perf_counter()
        fb = (force(u, nut) if turb else force(u)) if force is not None else None
        t_force = time.perf_counter() - t_f        # buoyancy: the air's temperature solve
        Am, E, B1, B2, Cm, tau, fN, fB = assemble(u, newton, fb)
        if dt:                                  # a pseudo-time step (BDF1) from the last iterate
            Am.data[pat.diag] += rho * Ml / dt
        if cfl:                                 # local pseudo-time steps: dt per node = cfl h / |u|
            dtl = cfl * h_node / np.maximum(np.linalg.norm(u, axis=1), max(abs(U), 0.05))
            Am.data[pat.diag] += rho * Ml / dtl
        # every matrix is on the mesh's one pattern: the blocks of the reduced
        # system are gathered through index maps made once (slicing a CSR
        # every step cost seconds)
        Ak = [_csr(Am.data + E[k][k].data, pat, n) for k in range(3)]
        Aff = [_sub(Ak[k].data, maps["ff", k]) for k in range(3)]
        Aoff = {(k, l): _sub(E[k][l].data, maps["kl", k, l]) for k in range(3) for l in range(3) if k != l}
        B1f = [_sub(B1[k].data, maps["r", k]) for k in range(3)]
        B2f = [_sub(B2[k].data, maps["c", k]) for k in range(3)]
        # right-hand side from the Dirichlet values
        gD = [np.where(fixed[k], val[k], 0.0) for k in range(3)]
        fu = []
        for k in range(3):
            r = Ak[k] @ gD[k]
            for l in range(3):
                if l != k:
                    r = r + E[k][l] @ gD[l]
            if fN is not None:
                r = r - fN[k]
            if fB is not None:
                r = r - fB[k]
            if dt:
                r = r - rho * Ml / dt * u[:, k]
            if cfl:
                r = r - rho * Ml / dtl * u[:, k]
            fu.append(-r[F[k]])
        fp = -sum(B2[k] @ gD[k] for k in range(3))
        if fB is not None:
            fp = fp + fB[3]
        b = np.concatenate(fu + [fp])
        del fu, fp, B1, B2, E
        t_as = time.perf_counter() - t_it - t_force
        if debug is not None:
            debug.setdefault("rss", []).append(("assembled", _rss_mb("VmRSS"), _rss_mb()))
        # preconditioner: the three momentum LUs, the weighted pressure Laplacian
        t1 = time.perf_counter()
        # the preconditioner's factors: new every `lag` steps (FGMRES takes a
        # slightly stale one; the operator itself is always the step's own)
        refactor = it == 1 or polish or (it - last_fac) >= lag or (newton and not was_newton)
        if refactor:
            last_fac, was_newton = it, newton
            if shared_lu:
                # one factor for the three components: the mean of their diagonal
                # blocks, Dirichlet only where every component is fixed (walls,
                # inlet); on a slip face the other components' rows are kept and
                # their answers there dropped
                Abar = _sub((Ak[0].data + Ak[1].data + Ak[2].data) / 3.0, maps["any"])
                luA[0].factor(Abar)
                if debug is not None:
                    debug["Abar"] = Abar
                Abar = None
            else:
                for k in range(3):
                    luA[k].factor(Aff[k])
            Ak = Am = None
            if schur_kind in ("simple", "simplec"):
                # SIMPLE(C): C - schur sum_k B2_k D_k^-1 B1_k, D_k the diagonal
                # (simple) or the absolute row sums (simplec) of A_k
                # kept on the mesh's own stencil (the product reaches two rings of
                # neighbours: 4x the fill, and fewer iterations without it)
                # one product for the three components, read onto the pattern
                W = np.concatenate([1.0 / (Aff[k].diagonal() if schur_kind == "simple" else
                                           np.asarray(abs(Aff[k]).sum(axis=1)).ravel()) for k in range(3)])
                B1c = sparse.vstack(B1f, format="csr")
                B1c.data *= np.repeat(W, np.diff(B1c.indptr))
                P_ = sparse.hstack(B2f, format="csr") @ B1c
                del B1c
                P_.sort_indices()
                pk = np.repeat(np.arange(n, dtype=np.int64), np.diff(P_.indptr)) * n + P_.indices
                j = np.minimum(np.searchsorted(pk, pat.keys), len(pk) - 1)
                pv = np.where(pk[j] == pat.keys, P_.data[j], 0.0)
                del P_, pk, j
                sd = Cm.data - schur * pv
                if schur_sym:                       # LDL^T: half the factor's memory
                    sd = 0.5 * (sd + sd[pat.tperm])
                S = _csr(sd, pat, n)
            else:
                # the tau-weighted pressure Laplacian; the outlet's nodes stay in
                # (the pressure there is an unknown of the coupled system): a
                # diagonal there instead of p = 0
                dg = np.zeros(n)
                dg[pfix] = (Cm.diagonal() * schur).mean()
                S = (Cm * schur + sparse.diags(dg)).tocsr()
            luS.factor(S)
        Ak = Am = None
        if debug is None:
            S = None
        t_fac = time.perf_counter() - t1
        if debug is not None:
            debug.setdefault("rss", []).append(("factored", _rss_mb("VmRSS"), _rss_mb()))

        def matvec(xx):     # noqa: F811 (set to None above to free the last step's)
            pp = xx[offs[3]:]
            out = np.empty_like(xx)
            fpv = Cm @ pp
            for k in range(3):
                uk = xx[offs[k]:offs[k + 1]]
                out[offs[k]:offs[k + 1]] = Aff[k] @ uk + B1f[k] @ pp
                fpv += B2f[k] @ uk
            for (k, l), M in Aoff.items():
                out[offs[k]:offs[k + 1]] += M @ xx[offs[l]:offs[l + 1]]
            out[offs[3]:] = fpv
            return out

        def prec(rr):       # noqa: F811
            out = np.empty_like(rr)
            pp = luS.solve(rr[offs[3]:])
            out[offs[3]:] = pp
            if shared_lu and prec_gs:
                # block Gauss-Seidel over the components: each one's solve
                # sees the couplings to the ones already solved
                for k in range(3):
                    rk = rr[offs[k]:offs[k + 1]] - B1f[k] @ pp
                    for l in range(k):
                        M = Aoff.get((k, l))
                        if M is not None:
                            rk = rk - M @ out[offs[l]:offs[l + 1]]
                    R1 = np.zeros(len(Fany))
                    R1[posF[k]] = rk
                    out[offs[k]:offs[k + 1]] = luA[0].solve(R1)[posF[k]]
            elif shared_lu:
                R3 = np.zeros((len(Fany), 3))
                for k in range(3):
                    R3[posF[k], k] = rr[offs[k]:offs[k + 1]] - B1f[k] @ pp
                Z3 = luA[0].solve(R3)
                for k in range(3):
                    out[offs[k]:offs[k + 1]] = Z3[posF[k], k]
            else:
                for k in range(3):
                    out[offs[k]:offs[k + 1]] = luA[k].solve(rr[offs[k]:offs[k + 1]] - B1f[k] @ pp)
            return out

        if debug is not None:
            debug.update(Aff=Aff, Aoff=Aoff, B1f=B1f, B2f=B2f, Cm=Cm, b=b, x=x, offs=offs, F=F, S=S, matvec=matvec, prec=prec,
                         fixed=fixed, val=val, pfree=pfree)
            return u, p, info
        t2 = time.perf_counter()
        xn, gits, res = fgmres(matvec, b, x, prec, rtol=polish_rtol if polish else lin_rtol,
                               eta=None if polish else (eta_newton if newton else eta) if (it > 1 or eta_first) else None,
                               maxiter=2000 if polish else 600)
        t_gm = time.perf_counter() - t2
        un = u.copy()
        for k in range(3):
            un[F[k], k] = xn[offs[k]:offs[k + 1]]
        pn = xn[offs[3]:]
        du = un - u
        change = float(2 * np.linalg.norm(du) / max(np.linalg.norm(un) + np.linalg.norm(u), 1e-300))
        if polish:
            # the final solve: the Oseen system on the settled (or averaged)
            # velocity, solved tightly, its answer returned as it is (an exact
            # discrete solution: mass conserved whatever the iterations did)
            u, p = un, pn
            info["changes"].append(change)
            info["gmres"].append(dict(its=gits, res=res, assemble_s=round(t_as, 2), factor_s=round(t_fac, 2),
                                      gmres_s=round(t_gm, 2), final=True))
            log(f"  flow final solve: change {change:.2e}; GMRES {gits} its (res {res:.1e}); "
                f"assemble {t_as:.1f} s, factor {t_fac:.1f} s, GMRES {t_gm:.1f} s; {_mem_text()}")
            break
        if unsteady:
            u, p = un, pn                       # the next time level
            x = np.concatenate([u[F[k], k] for k in range(3)] + [p])
            info["iterations"] = it
            info["changes"].append(change)
            info["gmres"].append(dict(its=gits, res=res, assemble_s=round(t_as, 2), factor_s=round(t_fac, 2),
                                      gmres_s=round(t_gm, 2)))
            if len(us["probe"]):
                probe_hist.append(np.linalg.norm(u[us["probe"]], axis=1))
            if on_iter is not None:
                on_iter(it, u, p, change)
            msg = ""
            if it > us["dev"]:
                cur[0] = u.copy() if cur[0] is None else cur[0] + u
                cur[1] = p.copy() if cur[1] is None else cur[1] + p
                cur[2] += 1
                if cur[2] == us["block"]:
                    blocks.append(tuple(cur))
                    cur = [None, None, 0]
                    na = len(blocks) * us["block"]
                    if na >= us["avg_min"] and len(blocks) >= 2:
                        h = len(blocks) // 2
                        m1 = sum(b_[0] for b_ in blocks[:h]) / (h * us["block"])
                        m2 = sum(b_[0] for b_ in blocks[-h:]) / (h * us["block"])
                        d = float(2 * np.linalg.norm(m1 - m2) / max(np.linalg.norm(m1) + np.linalg.norm(m2), 1e-300))
                        info["unsteady"]["halves_diff"] = d
                        msg = f"; the mean over {na} steps: halves differ {d:.2e}"
                        if d < tol:
                            u = sum(b_[0] for b_ in blocks) / na
                            p = sum(b_[1] for b_ in blocks) / na
                            settled = "time-averaged"
                            info["unsteady"].update(avg_steps=na, window_s=na * dt)
            if it % 10 == 0 or settled or it == max_it or msg:
                log(f"  flow in time: step {it} (t = {1e3 * it * dt:.1f} ms{', developing' if it <= us['dev'] else ''}), "
                    f"change per step {change:.2e}, GMRES {gits} its{msg}; {time.perf_counter() - t_start:.0f} s, "
                    f"{_mem_text()}")
            if settled:
                break
            continue
        w_ = 1.0 if newton else relax
        u_old, p_old = u, p
        if anderson and not newton and it > 1:
            # Anderson acceleration of the Picard map G(x) (x: velocity and
            # pressure): x+ = G(x) - dG gamma, gamma the least-squares fit of
            # the residuals f = G(x) - x (velocity part, which sets the change)
            # with mixing beta = relax: x+ = x + beta f - (dX + beta dF) gamma
            xg = np.concatenate([un[F[k], k] for k in range(3)] + [pn])
            xc = np.concatenate([u[F[k], k] for k in range(3)] + [p])
            fall = xg - xc
            f = fall[:offs[3]]
            hist.append((xc, fall))
            if len(hist) > anderson + 1:
                hist.pop(0)
            xg = xc + relax * fall
            if len(hist) > 1:
                dF = np.stack([hist[i + 1][1][:offs[3]] - hist[i][1][:offs[3]] for i in range(len(hist) - 1)], axis=1)
                gam = np.linalg.lstsq(dF, f, rcond=1e-10)[0]
                for i in range(len(hist) - 1):
                    xg -= gam[i] * ((hist[i + 1][0] - hist[i][0]) + relax * (hist[i + 1][1] - hist[i][1]))
            u = u.copy()
            for k in range(3):
                u[F[k], k] = xg[offs[k]:offs[k + 1]]
            p = xg[offs[3]:].copy()
        else:
            hist.clear()
            u = u + w_ * du
            p = p + w_ * (pn - p) if it > 1 else pn
        x = np.concatenate([u[F[k], k] for k in range(3)] + [p])
        info["iterations"] = it
        info["changes"].append(change)
        info["gmres"].append(dict(its=gits, res=res, assemble_s=round(t_as, 2), factor_s=round(t_fac, 2),
                                  gmres_s=round(t_gm, 2), force_s=round(t_force, 2)))
        fx = f"body force {t_force:.1f} s, " if force is not None else ""
        dtx = f"pseudo-time step {dt:.3g} s; " if dt and not unsteady else ""
        log(f"  flow it {it} of at most {max_it}{' (Newton)' if newton else ''}: change {change:.2e} (stops at "
            f"{tol:.0e}); {dtx}GMRES {gits} its (res {res:.1e}); {fx}assemble {t_as:.1f} s, factor {t_fac:.1f} s, "
            f"GMRES {t_gm:.1f} s; {_mem_text()}")
        if newton and len(ch) > 1 and change > ch[-2]:
            newton_off = True                   # Newton made it worse (an unsteady wake?): undo, Picard from here
            u, p = u_old, p_old
            x = np.concatenate([u[F[k], k] for k in range(3)] + [p])
            log("  flow: the Newton step grew the change: undone, Picard from here")
            continue
        if on_iter is not None:
            on_iter(it, u, p, change)
        nxt = None
        solved = gits < 600 or res <= 0.5            # a step whose solve stalled moved too little to judge by
        if not solved:
            log(f"  flow: step {it}'s linear solve stopped at its limit (residual {res:.1e}): not a sign of settling")
        elif change < tol:
            nxt = "converged"
        elif level_tol and change < level_tol and len(ch) > stall_window and ch[-1] > 0.5 * ch[-1 - stall_window]:
            nxt = "levelled"
            log(f"  flow: the change has stopped falling ({100 * min(ch[-stall_window:]):.1f}-"
                f"{100 * max(ch[-stall_window:]):.1f} % over the last {stall_window} steps) and is now "
                f"{100 * change:.1f} %, under {100 * level_tol:g} %: taken as settled (aiming for {100 * tol:g} %)")
        elif averaging:
            avg.append((u.copy(), p.copy()))
            if len(avg) >= avg_steps:
                # settled on average? the means of the window's two halves agree
                h = len(avg) // 2
                m1 = np.mean([a[0] for a in avg[:h]], axis=0)
                m2 = np.mean([a[0] for a in avg[h:]], axis=0)
                d = float(2 * np.linalg.norm(m1 - m2) / max(np.linalg.norm(m1) + np.linalg.norm(m2), 1e-300))
                info["average_change"] = d
                log(f"  flow: the mean over {len(avg)} steps changes by {d:.2e} between its halves "
                    f"({'settled' if d < tol else 'not settled'}, stop at {tol:.0e})")
                if d < tol:
                    u = np.mean([a[0] for a in avg], axis=0)
                    p = np.mean([a[1] for a in avg], axis=0)
                    nxt = "averaged"
                else:
                    break
        elif stall_exit and len(ch) > stall_window and ch[-1] > stall_ratio * ch[-1 - stall_window]:
            # the change has not halved in stall_window steps: no steady flow
            # here (the caller solves it in time instead); stop now
            log(f"  flow: the change has fallen by less than {1 - stall_ratio:.0%} in {stall_window} steps: not settling")
            break
        elif avg_steps and len(ch) > stall_window and ch[-1] > 0.5 * ch[-1 - stall_window]:
            # the change has not halved in stall_window steps: an oscillating
            # wake, not convergence. Average the next avg_steps iterates
            averaging, avg = True, [(u.copy(), p.copy())]
            hist.clear()
            log(f"  flow: the change has not halved in {stall_window} steps (an oscillating wake?): "
                f"averaging the next {avg_steps} steps")
        if nxt:
            settled = nxt
            info["iterations"] = it
            if not polish_final:
                break
            polish = True
            x = np.concatenate([u[F[k], k] for k in range(3)] + [p])
    for lu in luA + [luS]:
        lu.destroy()
    info["backend"] = luA[0].backend
    if turb:
        info["nut"] = nut
        info["turbulence"] = dict(model="LVEL" + (" (wake-only)" if wake_f is not None else ""), delta_m=delta,
                                  nut_over_nu_max=float(nut.max() / nu),
                                  nut_over_nu_p50=float(np.median(nut) / nu), nut_over_nu_p90=float(np.percentile(nut, 90) / nu))
    info["settled"] = settled
    info["converged"] = settled is not None
    real = [c for c, g in zip(info["changes"], info["gmres"]) if not g.get("final")]
    info["last_change"] = real[-1] if real else None
    info["seconds"] = round(time.perf_counter() - t_start, 1)
    info["peak_rss_mb"] = _rss_mb()
    info["tau_range"] = [float(tau.min()), float(tau.max())]
    if unsteady and len(probe_hist) > us["dev"] + 8:
        # the dominant frequency at the probes (the shedding), from their speed after the development
        sig = np.array(probe_hist[int(us["dev"]):])
        sig = sig - sig.mean(axis=0)
        spec = np.abs(np.fft.rfft(sig, axis=0)) ** 2
        fr = np.fft.rfftfreq(len(sig), dt)
        tot = spec[1:].sum(axis=1)
        info["unsteady"]["frequency_hz"] = float(fr[1:][np.argmax(tot)]) if tot.any() else None
        info["unsteady"]["probe_rms_m_s"] = [float(v) for v in np.sqrt((sig ** 2).mean(axis=0))]
    if unsteady and settled is None:
        last = info["unsteady"].get("halves_diff")
        raise FlowNotSettled(f"the time-averaged airflow did not settle: {len(real)} steps "
                             f"({1e3 * len(real) * dt:.0f} ms), the halves of the average still differ by "
                             f"{100 * (last or 1):.1f} % (it stops at {100 * tol:g} %)", info, u=u, p=p)
    if settled is None:
        last = ", ".join(f"{100 * c:.1f}" for c in real[-5:])
        raise FlowNotSettled(f"the airflow did not settle: {len(real)} steps, the change still "
                             f"{100 * (info['last_change'] or 0):.1f} % (the last: {last} %; it stops at "
                             f"{100 * tol:g} %)" + (f"; averaged over {avg_steps} steps, the halves still differ by "
                                                    f"{100 * info['average_change']:.1f} %"
                                                    if info.get("average_change") is not None else ""),
                             info, u=u, p=p)
    return u, p, info
