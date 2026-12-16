# Mesh vs voxel illustration data: a 2D section through a power MOSFET on a 4-layer board over a cold plate.
# Writes how.json: materials, triangles (Delaunay on a graded point set), rectilinear voxel cells, and
# temperature snapshots (implicit transient to steady) sampled per triangle / per cell.
import json, sys, numpy as np
OUT = sys.argv[1] if len(sys.argv) > 1 else "assets"   # writes OUT/how.json and OUT/how.js
from scipy.spatial import Delaunay, cKDTree
from scipy import sparse
from scipy.sparse.linalg import splu
from scipy.ndimage import distance_transform_edt
rng = np.random.default_rng(3)
W, H = 10.0, 2.7
MAT = ["air", "board", "copper", "solder", "mould", "die", "ceramic"]
K = [0.03, 0.35, 390, 50, 0.9, 150, 30]
C = [0.001, 1.9, 3.45, 1.7, 1.7, 1.6, 2.5]
rects = []  # (x0,x1,z0,z1,mat) painted in order
rects += [(0, W, 0, 1.6, 1)]
for z0 in (0.0, 0.5, 1.0): rects += [(0, W, z0, z0 + .1, 2)]
rects += [(0.4, 7.3, 1.5, 1.6, 2), (8.0, 9.6, 1.5, 1.6, 2)]          # top copper: pour under the part, a pad pair
for xc in (3.55, 4.45, 5.35, 6.25): rects += [(xc - .15, xc + .15, 0, 1.6, 2)]   # vias (filled, for the picture)
rects += [(2.5, 7.5, 1.7, 2.7, 4), (3.0, 7.0, 1.6, 1.7, 3), (3.2, 6.8, 1.7, 1.85, 2), (4.0, 6.0, 1.85, 2.1, 5)]
rects += [(8.2, 8.5, 1.6, 1.68, 3), (9.1, 9.4, 1.6, 1.68, 3), (8.2, 9.4, 1.68, 2.05, 6)]   # small chip part
def mat_at(x, z):
    m = np.zeros(np.broadcast(x, z).shape, int)
    for x0, x1, z0, z1, k in rects:
        m[(x >= x0) & (x < x1) & (z >= z0) & (z < z1)] = k
    return m
# ---- heat: finite volumes on a fine grid
d = 0.02; nx, nz = int(W / d), int(H / d)
xc = (np.arange(nx) + .5) * d; zc = (np.arange(nz) + .5) * d
X, Z = np.meshgrid(xc, zc); M = mat_at(X, Z); k = np.array(K)[M]; c = np.array(C)[M]
q = np.where(M == 5, 1.0, 0.0); q /= q.sum()
N = nx * nz; idx = np.arange(N).reshape(nz, nx)
rows, cols, vals = [], [], []; diag = np.zeros(N)
def link(a, b, ka, kb):
    g = 2 * ka * kb / (ka + kb); ia, ib = idx[a].ravel(), idx[b].ravel(); g = g.ravel()
    rows.extend([ia, ib]); cols.extend([ib, ia]); vals.extend([-g, -g]); np.add.at(diag, ia, g); np.add.at(diag, ib, g)
link((slice(None), slice(0, -1)), (slice(None), slice(1, None)), k[:, :-1], k[:, 1:])
link((slice(0, -1), slice(None)), (slice(1, None), slice(None)), k[:-1], k[1:])
diag[idx[0]] += 2 * k[0]                                # cold plate under the bottom copper (T = 0)
A = sparse.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(N, N)) + sparse.diags(diag)
b = q.ravel() * 1000
Ts = splu(A.tocsc()).solve(b); Tmax = Ts[(M == 5).ravel()].max()
snaps = []; T = np.zeros(N); cap = c.ravel() * 1.0
times = np.concatenate([[0], np.geomspace(0.002, 40, 29)])
tprev = 0; lus = {}
for tt in times:
    dt = tt - tprev; tprev = tt
    if dt > 0:
        lu = splu((A + sparse.diags(cap / dt)).tocsc()); T = lu.solve(b + cap / dt * T)
    snaps.append(T.copy())
snaps[-1] = Ts
def sample(px, pz):
    i = np.clip((pz / d).astype(int), 0, nz - 1); j = np.clip((px / d).astype(int), 0, nx - 1)
    return np.array([np.clip(s.reshape(nz, nx)[i, j] / Tmax, 0, 1) for s in snaps])
# ---- mesh: points on every material edge, then graded interior points
edge = np.zeros_like(M, bool); edge[:, 1:] |= M[:, 1:] != M[:, :-1]; edge[1:] |= M[1:] != M[:-1]
dist = distance_transform_edt(~edge) * d
def hfun(x, z):
    i = np.clip((z / d).astype(int), 0, nz - 1); j = np.clip((x / d).astype(int), 0, nx - 1)
    return np.clip(0.09 + 0.6 * dist[i, j], 0.09, 0.6)
pts = []
def HE(x0, z0, x1, z1):  # edge spacing: fine on the package and vias, coarser along the long layer faces
    xm = (x0 + x1) / 2
    return 0.09 if (abs(x1 - x0) < 1e-9 or 2.3 < xm < 7.7 or z0 > 1.55) else 0.16
def seg(x0, z0, x1, z1):
    L = np.hypot(x1 - x0, z1 - z0); n = max(1, int(np.ceil(L / HE(x0,z0,x1,z1))))
    for s in np.linspace(0, 1, n + 1): pts.append((x0 + (x1 - x0) * s, z0 + (z1 - z0) * s))
for x0, x1, z0, z1, _ in rects:
    for a in [(x0, z0, x1, z0), (x1, z0, x1, z1), (x1, z1, x0, z1), (x0, z1, x0, z0)]: seg(*a)
P = np.array(pts); P[:, 0] = P[:, 0].clip(0, W)
P = P[np.unique(np.round(P / 0.01).astype(int), axis=0, return_index=True)[1]]
P = P[mat_at(P[:, 0], P[:, 1] - 1e-6) + mat_at(P[:, 0] - 1e-6, P[:, 1]) + mat_at(P[:, 0] + 1e-6, P[:, 1] + 1e-6) + mat_at(P[:, 0], P[:, 1]) > 0] if False else P
pl = list(map(tuple, P)); tree = cKDTree(P)
cand = rng.uniform([0, 0], [W, H], (120000, 2)); cand = cand[mat_at(cand[:, 0], cand[:, 1]) > 0]
hc = hfun(cand[:, 0], cand[:, 1]); order = np.argsort(hc); acc = []
from collections import defaultdict
g = defaultdict(list); cs = 0.07
def near(p, r):
    gi, gj = int(p[0] / cs), int(p[1] / cs); rr = int(np.ceil(r / cs))
    for a in range(gi - rr, gi + rr + 1):
        for bb in range(gj - rr, gj + rr + 1):
            for q2 in g[(a, bb)]:
                if (q2[0] - p[0]) ** 2 + (q2[1] - p[1]) ** 2 < r * r: return True
    return False
for p in P: g[(int(p[0] / cs), int(p[1] / cs))].append(p)
for i in order:
    p = cand[i]; r = 0.9 * hc[i]
    if not near(p, r): acc.append(p); g[(int(p[0] / cs), int(p[1] / cs))].append(p)
P = np.vstack([P, np.array(acc)])
tri = Delaunay(P).simplices; cen = P[tri].mean(1); tm = mat_at(cen[:, 0], cen[:, 1])
keep = tm > 0; tri, cen, tm = tri[keep], cen[keep], tm[keep]
TT = sample(cen[:, 0], cen[:, 1])
# ---- voxels: 0.2 mm columns, rows on every layer face (max 0.2 mm)
xs = np.arange(0, W + 1e-9, 0.2)
zf = sorted({0, .1, .5, .6, 1.0, 1.1, 1.5, 1.6, 1.7, 1.85, 2.1, 2.7})
zs = [zf[0]]
for a, b2 in zip(zf[:-1], zf[1:]):
    n = int(np.ceil((b2 - a) / 0.2 - 1e-9)); zs += list(np.linspace(a, b2, n + 1)[1:])
zs = np.array(zs); vox = []
for i in range(len(xs) - 1):
    for j in range(len(zs) - 1):
        cx, cz = (xs[i] + xs[i + 1]) / 2, (zs[j] + zs[j + 1]) / 2; m = int(mat_at(np.array(cx), np.array(cz)))
        if m: vox.append((xs[i], xs[i + 1], zs[j], zs[j + 1], m, cx, cz))
vox = np.array(vox); VT = sample(vox[:, 5], vox[:, 6])
r3 = lambda a: np.round(a, 3).tolist()
json.dump({"W": W, "H": H, "mat": MAT, "rects": rects,
           "pts": r3(P), "tri": tri.tolist(), "tm": tm.tolist(), "tT": (TT * 255).astype(int).T.tolist(),
           "vox": r3(vox[:, :5]), "vT": (VT * 255).astype(int).T.tolist(), "xs": r3(xs), "zs": r3(zs)},
          open(f"{OUT}/how.json", "w"))
open(f"{OUT}/how.js", "w").write("window.HOWD=" + open(f"{OUT}/how.json").read() + ";")
print("points", len(P), "tris", len(tri), "voxels", len(vox), "Tmax", Tmax)
